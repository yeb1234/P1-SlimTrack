"""Weather → outdoor training suitability.

Why a tool instead of letting the model "know" the weather: it does not know it.
A model asked "今天适合跑步吗" without data will invent a plausible answer, and a
plausible answer about weather is a safety problem (heat, ice, smog).

This module returns *conditions plus a verdict*, not raw numbers:
`good / caution / avoid`, the reasons, and the best window today. The rules live
here so the same input always yields the same verdict.

Provider: OpenWeatherMap when WEATHER_API_KEY is set, otherwise a deterministic
simulator. The simulator is clearly labelled `source: "simulated"` in every
response — a demo must never pretend made-up weather is real.
"""

import hashlib
import math
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

BUSINESS_TZ = timezone(timedelta(hours=8))

PROVIDER = os.getenv("WEATHER_PROVIDER", "auto").lower()      # auto | openweather | simulated
API_KEY = os.getenv("WEATHER_API_KEY", "")
# Force a scenario for demos/tests: rain | heat | smog | clear (empty = derive)
SCENARIO = os.getenv("WEATHER_SCENARIO", "").lower()
DEFAULT_CITY = os.getenv("WEATHER_DEFAULT_CITY", "北京")

# Rough annual mean temperature per city, used only by the simulator.
_CITY_BASE = {
    "北京": 13, "上海": 17, "广州": 23, "深圳": 23, "成都": 16, "杭州": 17,
    "武汉": 17, "西安": 14, "南京": 16, "重庆": 18, "天津": 13, "苏州": 17,
}

_LEVEL_ORDER = {"good": 0, "caution": 1, "avoid": 2}


def _worse(a: str, b: str) -> str:
    return a if _LEVEL_ORDER[a] >= _LEVEL_ORDER[b] else b


def _seed(city: str, day: str) -> int:
    digest = hashlib.md5(f"{city}:{day}".encode("utf-8")).hexdigest()
    return int(digest[:8], 16)


def _season_offset(month: int) -> float:
    """+12 in July, -12 in January (northern hemisphere)."""
    return 12 * math.cos((month - 7) / 12 * 2 * math.pi)


def simulate(city: str, day: str) -> dict:
    """Deterministic pseudo-weather: same city+day always gives the same result.

    Not random on purpose — a demo that changes every refresh looks broken, and
    tests need a stable target.
    """
    seed = _seed(city, day)
    date = datetime.fromisoformat(day)
    base = _CITY_BASE.get(city, 15)
    temp = base + _season_offset(date.month) * 0.7 + ((seed >> 4) % 7) - 3
    humidity = 40 + (seed >> 8) % 45
    wind = 5 + (seed >> 12) % 25
    aqi = 30 + (seed >> 16) % 120
    uv = round(max(0.0, 8 - abs(temp - 24) / 4 + ((seed >> 20) % 3)), 1)
    precip = 0.0
    if seed % 4 == 0:                      # ~25% of days are wet
        precip = round(1 + (seed >> 6) % 12, 1)
        humidity = min(95, humidity + 15)
    feels = temp + (2 if humidity > 75 and temp > 26 else 0) - (2 if wind > 25 else 0)

    scenario = SCENARIO
    if scenario == "rain":
        precip, humidity, feels = 8.5, 88, temp - 1
    elif scenario == "heat":
        temp, feels, humidity, uv = 34.0, 37.0, 70, 9.0
    elif scenario == "smog":
        aqi = 180
    elif scenario == "clear":
        precip, aqi, humidity = 0.0, 45, 55

    return {
        "city": city, "date": day,
        "temperature_c": round(temp, 1),
        "feels_like_c": round(feels, 1),
        "humidity": int(humidity),
        "precipitation_mm": precip,
        "wind_kph": round(float(wind), 1),
        "aqi": int(aqi),
        "uv_index": uv,
        "source": "simulated",
    }


def fetch_live(city: str, day: str) -> Optional[dict]:
    """OpenWeatherMap current conditions. Returns None when unavailable."""
    if not API_KEY:
        return None
    try:
        import httpx

        with httpx.Client(timeout=6, trust_env=False) as client:
            weather = client.get(
                "https://api.openweathermap.org/data/2.5/weather",
                params={"q": city, "appid": API_KEY, "units": "metric", "lang": "zh_cn"},
            )
            weather.raise_for_status()
            body = weather.json()

            aqi = None
            try:
                lat = body.get("coord", {}).get("lat")
                lon = body.get("coord", {}).get("lon")
                if lat is not None and lon is not None:
                    air = client.get(
                        "https://api.openweathermap.org/data/2.5/air_pollution",
                        params={"lat": lat, "lon": lon, "appid": API_KEY},
                    )
                    air.raise_for_status()
                    # OWM returns a 1-5 index; convert to a rough AQI so the rules
                    # below stay in one unit.
                    index = (air.json().get("list") or [{}])[0].get("main", {}).get("aqi")
                    aqi = {1: 40, 2: 80, 3: 120, 4: 170, 5: 220}.get(index)
            except Exception:
                aqi = None

        return {
            "city": city, "date": day,
            "temperature_c": round(float(body["main"]["temp"]), 1),
            "feels_like_c": round(float(body["main"]["feels_like"]), 1),
            "humidity": int(body["main"].get("humidity") or 0),
            "precipitation_mm": float((body.get("rain") or {}).get("1h") or 0),
            "wind_kph": round(float(body["wind"]["speed"]) * 3.6, 1),
            "aqi": aqi,
            "uv_index": None,               # not in the free current endpoint
            "source": "live",
        }
    except Exception:
        return None


def assess(temp: float, feels: float, precip: float, wind: float,
           aqi: Optional[int], uv: Optional[float]) -> tuple[str, list[str], str]:
    """Return (suitability, reasons, best_window)."""
    level = "good"
    reasons: list[str] = []

    if feels >= 35 or temp >= 33:
        level = _worse(level, "avoid")
        reasons.append(f"体感 {feels:.0f}°C，户外高强度有中暑风险")
    elif temp >= 29:
        level = _worse(level, "caution")
        reasons.append(f"气温 {temp:.0f}°C，建议避开 11:00–16:00")
    elif temp <= 0:
        level = _worse(level, "avoid")
        reasons.append(f"气温 {temp:.0f}°C，注意失温与路面结冰")
    elif temp <= 6:
        level = _worse(level, "caution")
        reasons.append(f"气温 {temp:.0f}°C，需要更长的热身")

    if precip >= 5:
        level = _worse(level, "avoid")
        reasons.append(f"降水 {precip:.1f}mm，路面湿滑、视线差")
    elif precip >= 1.5:
        level = _worse(level, "caution")
        reasons.append(f"有降水 {precip:.1f}mm，建议带雨具或改室内")

    if aqi is not None:
        if aqi >= 150:
            level = _worse(level, "avoid")
            reasons.append(f"空气质量指数 {aqi}，户外运动会明显增加吸入量")
        elif aqi >= 100:
            level = _worse(level, "caution")
            reasons.append(f"空气质量指数 {aqi}，敏感人群建议降低强度")

    if wind >= 50:
        level = _worse(level, "avoid")
        reasons.append(f"风速 {wind:.0f}km/h，注意高空坠物")
    elif wind >= 30:
        level = _worse(level, "caution")
        reasons.append(f"风速 {wind:.0f}km/h，骑行注意侧风")

    if uv is not None and uv >= 8:
        level = _worse(level, "caution")
        reasons.append(f"紫外线指数 {uv:.0f}，需要防晒")

    if temp >= 29:
        window = "06:00–08:00 或 19:30–21:00"
    elif temp <= 6:
        window = "10:00–16:00（气温最高的时段）"
    else:
        window = "07:00–09:00 或 17:00–19:00"

    return level, reasons, window


def get_outdoor_conditions(city: str = "", date: str = "") -> dict:
    """Conditions + verdict, with a short cache (weather doesn't change per second)."""
    from backend.core import cache

    city = (city or DEFAULT_CITY).strip()
    day = date or datetime.now(BUSINESS_TZ).date().isoformat()
    key = f"weather:{city}:{day}"

    cached = cache.get(key)
    if cached:
        return cached

    raw = fetch_live(city, day) if PROVIDER in ("auto", "openweather") else None
    if raw is None:
        raw = simulate(city, day)

    level, reasons, window = assess(
        raw["temperature_c"], raw["feels_like_c"], raw["precipitation_mm"],
        raw["wind_kph"], raw["aqi"], raw["uv_index"],
    )
    label = {"good": "适合户外", "caution": "谨慎户外", "avoid": "建议室内"}[level]

    head = (f"{city} {day} {raw['temperature_c']:.0f}°C"
            f"（体感 {raw['feels_like_c']:.0f}°C）"
            + (f"，降水 {raw['precipitation_mm']:.1f}mm" if raw["precipitation_mm"] else "")
            + (f"，AQI {raw['aqi']}" if raw["aqi"] is not None else ""))
    summary = f"{head} → {label}" + (f"：{reasons[0]}" if reasons else f"，最佳时段 {window}")
    if raw["source"] == "simulated":
        summary += "（演示数据，未接入实时天气）"

    result = {**raw, "suitability": level, "best_window": window,
              "reasons": reasons, "summary": summary}
    cache.set(key, result, ttl=900)
    return result
