"""Device ingestion API — reserved integration surface for scales and bands.

Design decisions
----------------
- Tenant identity still comes from the Bearer JWT. A device payload may carry
  `device_id`, but never `user_id`; a spoofed `user_id` is ignored.
- Readings are written through the existing event log / sleep table. That keeps
  the dashboard, backup and report paths working without a second data model.
- `external_id` is the idempotency key. Hardware retries are common; a duplicate
  upload returns the original reading instead of adding another event.
- The endpoints are deliberately boring JSON. A phone gateway, a vendor cloud,
  or a Wi-Fi scale can all call the same contract.

Direct hardware authentication is a future step: a user JWT expires after 24h,
so a real device should exchange a short-lived pairing code for a long-lived,
device-scoped token. The data contract below stays the same; only the
`Authorization` dependency changes.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .v2 import current_user_id
from ..db.data_store import append_events_batch, read_events
from ..core.quotas import QuotaExceeded
from ..db.storage import get_storage

router = APIRouter(prefix="/api/v2/devices", tags=["v2 · devices"])

BUSINESS_TZ = timezone(timedelta(hours=8))

# Fields a scale may report. They are stored with the weight event, so the
# latest reading is available without a second schema/table.
SCALE_BODY_FIELDS = (
    "body_fat_percent",
    "muscle_mass_kg",
    "body_water_percent",
    "bone_mass_kg",
    "visceral_fat_level",
    "bmr_kcal",
    "bmi",
)

_CLOCK_RE = re.compile(r"^(\d{1,2}):(\d{2})$")
_QUALITY_ALIASES = {
    "good": "good", "好": "good", "良好": "good", "不错": "good",
    "fair": "fair", "一般": "fair", "还行": "fair",
    "poor": "poor", "差": "poor", "较差": "poor", "糟": "poor",
}


def _localize(value: Optional[datetime]) -> datetime:
    if value is None:
        return datetime.now(BUSINESS_TZ)
    if value.tzinfo is None:
        return value.replace(tzinfo=BUSINESS_TZ)
    return value.astimezone(BUSINESS_TZ)


def _iso(value: datetime) -> str:
    return value.isoformat(timespec="seconds")


def _clock(value: Optional[str]) -> Optional[str]:
    """Normalize `HH:MM` or a full ISO timestamp to the clock text the UI uses."""
    if not value:
        return ""
    text = str(value).strip()
    if "T" in text:
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return parsed.strftime("%H:%M")
        except ValueError:
            return None
    match = _CLOCK_RE.match(text)
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


def _date_from_text(value: Optional[str]) -> Optional[str]:
    """Take a calendar date from a full timestamp, or validate a bare date."""
    if not value:
        return None
    text = str(value).strip()
    if len(text) >= 10 and text[:4].isdigit() and text[4] == "-":
        candidate = text[:10]
    elif len(text) == 10:
        candidate = text
    else:
        return None
    try:
        return date.fromisoformat(candidate).isoformat()
    except ValueError:
        return None


def _sleep_window(
    bed_time: Optional[str], wake_time: Optional[str]
) -> tuple[Optional[str], Optional[str], Optional[float]]:
    """Return (bed clock, wake clock, hours) when both timestamps are usable.

    Handles both `23:10` and `2026-11-15T23:10:00+08:00`. For bare clock
    strings, a wake time earlier than bed time is treated as the next day.
    """
    bed_clock = _clock(bed_time) if bed_time else ""
    wake_clock = _clock(wake_time) if wake_time else ""
    if bed_clock is None or wake_clock is None:
        return None, None, None

    hours: Optional[float] = None
    if bed_time and wake_time and ("T" in bed_time or "T" in wake_time):
        try:
            bed_dt = _localize(datetime.fromisoformat(str(bed_time).replace("Z", "+00:00")))
            wake_dt = _localize(datetime.fromisoformat(str(wake_time).replace("Z", "+00:00")))
            if wake_dt > bed_dt:
                hours = round((wake_dt - bed_dt).total_seconds() / 3600, 2)
        except ValueError:
            hours = None
    elif bed_clock and wake_clock:
        bed_h, bed_m = map(int, bed_clock.split(":"))
        wake_h, wake_m = map(int, wake_clock.split(":"))
        bed_minutes = bed_h * 60 + bed_m
        wake_minutes = wake_h * 60 + wake_m
        if wake_minutes <= bed_minutes:
            wake_minutes += 24 * 60
        hours = round((wake_minutes - bed_minutes) / 60, 2)

    return bed_clock, wake_clock, hours


def _quality(value: Optional[str], hours: Optional[float]) -> str:
    if value:
        normalized = _QUALITY_ALIASES.get(str(value).strip().lower())
        if not normalized:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="quality 只支持 good / fair / poor（也接受 好 / 一般 / 差）",
            )
        return normalized
    if hours is None:
        return ""
    if hours >= 7.5:
        return "good"
    if hours >= 6:
        return "fair"
    return "poor"


# ── Request models ───────────────────────────────────────────────────────────

class DeviceReadingIn(BaseModel):
    """Fields shared by every device upload."""

    # Accept unknown vendor fields but never read them as identity/data. New
    # fields can be added to a payload without breaking old firmware.
    model_config = ConfigDict(extra="ignore")

    device_id: str = Field(
        min_length=1, max_length=64,
        description="设备唯一标识，厂商序列号或网关分配的 ID",
    )
    external_id: Optional[str] = Field(
        default=None, min_length=1, max_length=128,
        description="厂商侧幂等键；重试时保持不变，服务端据此去重",
    )
    measured_at: Optional[datetime] = Field(
        default=None,
        description="测量时间（ISO-8601，可带时区）；缺省用服务端当前时间",
    )
    device_model: Optional[str] = Field(default=None, max_length=64)
    firmware_version: Optional[str] = Field(default=None, max_length=64)


class ScaleReadingIn(DeviceReadingIn):
    weight_kg: float = Field(ge=20, le=400, description="体重，kg")
    body_fat_percent: Optional[float] = Field(default=None, ge=0, le=80)
    muscle_mass_kg: Optional[float] = Field(default=None, ge=0, le=150)
    body_water_percent: Optional[float] = Field(default=None, ge=0, le=100)
    bone_mass_kg: Optional[float] = Field(default=None, ge=0, le=20)
    visceral_fat_level: Optional[float] = Field(default=None, ge=0, le=60)
    bmr_kcal: Optional[float] = Field(default=None, ge=0, le=5000)
    bmi: Optional[float] = Field(default=None, ge=0, le=100)


class SleepStage(BaseModel):
    stage: str = Field(min_length=1, max_length=32)
    minutes: int = Field(ge=0, le=1440)


class BandSleepIn(DeviceReadingIn):
    sleep_date: Optional[str] = Field(
        default=None, pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="睡眠归属日期（通常为起床日）；缺省从 wake_time 或 measured_at 推导",
    )
    bed_time: Optional[str] = Field(default=None, max_length=40)
    wake_time: Optional[str] = Field(default=None, max_length=40)
    sleep_hours: Optional[float] = Field(default=None, gt=0, le=24)
    quality: Optional[str] = Field(default=None, max_length=16)
    stages: list[SleepStage] = Field(default_factory=list)
    deep_sleep_minutes: Optional[int] = Field(default=None, ge=0, le=1440)
    rem_sleep_minutes: Optional[int] = Field(default=None, ge=0, le=1440)
    light_sleep_minutes: Optional[int] = Field(default=None, ge=0, le=1440)
    awake_minutes: Optional[int] = Field(default=None, ge=0, le=1440)
    resting_heart_rate_bpm: Optional[int] = Field(default=None, ge=20, le=250)
    hrv_ms: Optional[float] = Field(default=None, ge=0, le=1000)
    spo2_percent: Optional[float] = Field(default=None, ge=50, le=100)

    @model_validator(mode="after")
    def _must_have_duration(self):
        if self.sleep_hours is None:
            if not (self.bed_time and self.wake_time):
                raise ValueError("sleep_hours 必填；或同时提供 bed_time 与 wake_time 由服务端计算")
            # The exact derivation happens in the route so it can reject malformed
            # clock strings with a clear HTTP error.
        return self


class BandVitalsIn(DeviceReadingIn):
    heart_rate_bpm: Optional[int] = Field(default=None, ge=20, le=250)
    resting_heart_rate_bpm: Optional[int] = Field(default=None, ge=20, le=250)
    hrv_ms: Optional[float] = Field(default=None, ge=0, le=1000)
    spo2_percent: Optional[float] = Field(default=None, ge=50, le=100)
    steps: Optional[int] = Field(default=None, ge=0, le=200000)
    active_calories_kcal: Optional[float] = Field(default=None, ge=0, le=10000)
    stress_level: Optional[int] = Field(default=None, ge=0, le=100)
    body_temperature_c: Optional[float] = Field(default=None, ge=30, le=45)

    @model_validator(mode="after")
    def _must_have_metric(self):
        if not any(
            value is not None
            for value in (
                self.heart_rate_bpm, self.resting_heart_rate_bpm, self.hrv_ms,
                self.spo2_percent, self.steps, self.active_calories_kcal,
                self.stress_level, self.body_temperature_c,
            )
        ):
            raise ValueError("至少提供一个生命体征字段")
        return self


# ── Event helpers ────────────────────────────────────────────────────────────

def _find_device_event(
    user_id: str, device_id: str, external_id: Optional[str], event_type: str
) -> Optional[dict]:
    if not external_id:
        return None
    for event in reversed(read_events(user_id)):
        payload = event.get("payload") or {}
        if (
            event.get("event_type") == event_type
            and payload.get("device_id") == device_id
            and payload.get("external_id") == external_id
        ):
            return event
    return None


def _device_events(user_id: str, event_type: str, limit: int) -> list[dict]:
    rows = [
        event for event in read_events(user_id)
        if event.get("event_type") == event_type
        and (event.get("payload") or {}).get("device_type") in ("scale", "band")
    ]
    rows.sort(
        key=lambda event: (
            event.get("event_time") or "", event.get("created_at") or ""
        ),
        reverse=True,
    )
    return rows[:limit]


def _scale_reading(event: dict) -> dict:
    payload = event.get("payload") or {}
    reading = {
        "reading_id": event.get("event_id"),
        "event_id": event.get("event_id"),
        "date": payload.get("date") or str(event.get("event_time") or "")[:10],
        "measured_at": payload.get("measured_at") or event.get("event_time"),
        "device_id": payload.get("device_id"),
        "external_id": payload.get("external_id"),
        "device_model": payload.get("device_model"),
        "firmware_version": payload.get("firmware_version"),
        "weight_kg": payload.get("value_kg"),
    }
    for key in SCALE_BODY_FIELDS:
        reading[key] = payload.get(key)
    return reading


def _sleep_reading(event: dict) -> dict:
    payload = event.get("payload") or {}
    reading = {
        "sleep_id": event.get("event_id"),
        "event_id": event.get("event_id"),
        "date": payload.get("date"),
        "measured_at": payload.get("measured_at") or event.get("event_time"),
        "device_id": payload.get("device_id"),
        "external_id": payload.get("external_id"),
        "device_model": payload.get("device_model"),
        "firmware_version": payload.get("firmware_version"),
        "sleep_hours": payload.get("sleep_hours"),
        "quality": payload.get("quality"),
        "bed_time": payload.get("bed_time"),
        "wake_time": payload.get("wake_time"),
    }
    for key in (
        "stages", "deep_sleep_minutes", "rem_sleep_minutes", "light_sleep_minutes",
        "awake_minutes", "resting_heart_rate_bpm", "hrv_ms", "spo2_percent",
    ):
        reading[key] = payload.get(key)
    return reading


def _vitals_reading(event: dict) -> dict:
    payload = event.get("payload") or {}
    return {
        "vitals_id": event.get("event_id"),
        "event_id": event.get("event_id"),
        "measured_at": payload.get("measured_at") or event.get("event_time"),
        "device_id": payload.get("device_id"),
        "external_id": payload.get("external_id"),
        "device_model": payload.get("device_model"),
        "firmware_version": payload.get("firmware_version"),
        **{
            key: payload.get(key)
            for key in (
                "heart_rate_bpm", "resting_heart_rate_bpm", "hrv_ms",
                "spo2_percent", "steps", "active_calories_kcal", "stress_level",
                "body_temperature_c",
            )
        },
    }


def _append_one(user_id: str, event: dict) -> dict:
    try:
        return append_events_batch(user_id, [event])[0]
    except QuotaExceeded as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"事件存储配额已满（{exc.used}/{exc.limit}）",
        )


# ── Scale endpoints ──────────────────────────────────────────────────────────

@router.post("/scale")
def ingest_scale(body: ScaleReadingIn, user_id: str = Depends(current_user_id)):
    """Upload one weight + optional body-composition reading."""
    measured_at = _localize(body.measured_at)
    timestamp = _iso(measured_at)
    day = measured_at.date().isoformat()

    existing = _find_device_event(
        user_id, body.device_id, body.external_id, "weight_recorded"
    )
    if existing:
        return {
            "success": True,
            "deduplicated": True,
            "reading": _scale_reading(existing),
            "user_id": user_id,
        }

    payload = body.model_dump(mode="json", exclude_none=True)
    payload["value_kg"] = body.weight_kg
    payload["date"] = day
    payload["measured_at"] = timestamp
    payload["device_type"] = "scale"
    payload.pop("weight_kg", None)

    event = {
        "event_type": "weight_recorded",
        "event_time": timestamp,
        "source": "device:scale",
        "payload": payload,
    }
    stored = _append_one(user_id, event)
    return {
        "success": True,
        "deduplicated": False,
        "reading": _scale_reading(stored),
        "user_id": user_id,
    }


@router.get("/scale/latest")
def latest_scale_reading(user_id: str = Depends(current_user_id)):
    events = _device_events(user_id, "weight_recorded", 1)
    return {
        "success": True,
        "reading": _scale_reading(events[0]) if events else None,
        "user_id": user_id,
    }


@router.get("/scale/history")
def scale_history(
    limit: int = Query(default=30, ge=1, le=365),
    user_id: str = Depends(current_user_id),
):
    events = _device_events(user_id, "weight_recorded", limit)
    return {
        "success": True,
        "count": len(events),
        "readings": [_scale_reading(event) for event in events],
        "user_id": user_id,
    }


# ── Band sleep endpoints ─────────────────────────────────────────────────────

@router.post("/band/sleep")
def ingest_band_sleep(body: BandSleepIn, user_id: str = Depends(current_user_id)):
    """Upload one sleep session. `external_id` prevents wake-up retry duplicates."""
    measured_at = _localize(body.measured_at)
    timestamp = _iso(measured_at)

    sleep_day = _date_from_text(body.sleep_date)
    if body.sleep_date and not sleep_day:
        raise HTTPException(status_code=422, detail="sleep_date 必须是 YYYY-MM-DD")
    if not sleep_day:
        sleep_day = _date_from_text(body.wake_time) or measured_at.date().isoformat()

    bed_clock, wake_clock, derived_hours = _sleep_window(
        body.bed_time, body.wake_time
    )
    if body.bed_time and bed_clock is None:
        raise HTTPException(status_code=422, detail="bed_time 格式应为 HH:MM 或 ISO-8601")
    if body.wake_time and wake_clock is None:
        raise HTTPException(status_code=422, detail="wake_time 格式应为 HH:MM 或 ISO-8601")

    hours = body.sleep_hours if body.sleep_hours is not None else derived_hours
    if hours is None:
        raise HTTPException(
            status_code=422,
            detail="无法计算睡眠时长：请提供 sleep_hours，或提供完整的 bed_time/wake_time",
        )
    if hours <= 0 or hours > 24:
        raise HTTPException(status_code=422, detail="睡眠时长必须在 0-24 小时之间")

    quality = _quality(body.quality, hours)

    existing = _find_device_event(
        user_id, body.device_id, body.external_id, "sleep_measured"
    )
    if existing:
        return {
            "success": True,
            "deduplicated": True,
            "sleep": _sleep_reading(existing),
            "user_id": user_id,
        }

    payload = body.model_dump(mode="json", exclude_none=True)
    payload["date"] = sleep_day
    payload["measured_at"] = timestamp
    payload["sleep_hours"] = round(float(hours), 2)
    payload["quality"] = quality
    payload["bed_time"] = bed_clock or ""
    payload["wake_time"] = wake_clock or ""
    payload["device_type"] = "band"
    payload.pop("sleep_date", None)

    event = {
        "event_type": "sleep_measured",
        "event_time": timestamp,
        "source": "device:band",
        "payload": payload,
    }
    stored = _append_one(user_id, event)

    # Reuse the same table the manual sleep entry uses, so dashboard/report
    # consumers need no special device branch.
    get_storage().sleep.append(user_id, {
        "date": sleep_day,
        "sleep_hours": payload["sleep_hours"],
        "quality": quality,
        "bed_time": payload["bed_time"],
        "wake_time": payload["wake_time"],
        "notes": f"device:{body.device_id}",
    })

    return {
        "success": True,
        "deduplicated": False,
        "sleep": _sleep_reading(stored),
        "user_id": user_id,
    }


@router.get("/band/sleep/latest")
def latest_band_sleep(user_id: str = Depends(current_user_id)):
    events = _device_events(user_id, "sleep_measured", 1)
    return {
        "success": True,
        "sleep": _sleep_reading(events[0]) if events else None,
        "user_id": user_id,
    }


@router.get("/band/sleep/history")
def band_sleep_history(
    limit: int = Query(default=30, ge=1, le=365),
    user_id: str = Depends(current_user_id),
):
    events = _device_events(user_id, "sleep_measured", limit)
    return {
        "success": True,
        "count": len(events),
        "sessions": [_sleep_reading(event) for event in events],
        "user_id": user_id,
    }


# ── Band vitals endpoints ────────────────────────────────────────────────────

@router.post("/band/vitals")
def ingest_band_vitals(body: BandVitalsIn, user_id: str = Depends(current_user_id)):
    """Upload a vitals snapshot (HR / HRV / SpO2 / steps / stress / temperature)."""
    measured_at = _localize(body.measured_at)
    timestamp = _iso(measured_at)
    day = measured_at.date().isoformat()

    existing = _find_device_event(
        user_id, body.device_id, body.external_id, "vitals_measured"
    )
    if existing:
        return {
            "success": True,
            "deduplicated": True,
            "vitals": _vitals_reading(existing),
            "user_id": user_id,
        }

    payload = body.model_dump(mode="json", exclude_none=True)
    payload["measured_at"] = timestamp
    payload["date"] = day
    payload["device_type"] = "band"

    event = {
        "event_type": "vitals_measured",
        "event_time": timestamp,
        "source": "device:band",
        "payload": payload,
    }
    stored = _append_one(user_id, event)
    return {
        "success": True,
        "deduplicated": False,
        "vitals": _vitals_reading(stored),
        "user_id": user_id,
    }


@router.get("/band/vitals/latest")
def latest_band_vitals(user_id: str = Depends(current_user_id)):
    events = _device_events(user_id, "vitals_measured", 1)
    return {
        "success": True,
        "vitals": _vitals_reading(events[0]) if events else None,
        "user_id": user_id,
    }
