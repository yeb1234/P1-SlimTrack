"""Structured tool outputs.

Every model carries a `summary` field: the text an Agent can quote to the user,
while the remaining fields are machine-readable so the model can compute
instead of parsing prose. FastMCP turns these into `outputSchema` +
`structuredContent`, which is what the current MCP spec expects.
"""

from typing import Optional

from pydantic import BaseModel, Field


class ProfileBrief(BaseModel):
    name: str = ""
    gender: str = ""
    age: Optional[int] = None
    height_cm: Optional[float] = None
    weight_kg: Optional[float] = None
    goal_weight_kg: Optional[float] = None
    bmi: Optional[float] = None
    activity_level: str = ""
    tdee_kcal: str = ""
    daily_intake_kcal: str = ""
    exercise_preferences: list[str] = Field(default_factory=list)
    product_preferences: list[str] = Field(default_factory=list)
    caution_notes: str = ""


class WeightState(BaseModel):
    latest_kg: Optional[float] = None
    date: Optional[str] = None
    bmi: Optional[float] = None
    goal_kg: Optional[float] = None
    remaining_kg: Optional[float] = None
    change_7d_kg: Optional[float] = None
    change_30d_kg: Optional[float] = None


class NutritionState(BaseModel):
    date: str
    entry_count: int = 0
    kcal: float = 0
    protein_g: float = 0
    carbs_g: float = 0
    fat_g: float = 0
    water_ml: int = 0
    water_goal_ml: int = 2000
    water_ratio: Optional[float] = None
    intake_target_kcal: Optional[float] = None
    intake_ratio: Optional[float] = None


class SleepState(BaseModel):
    date: str
    hours: float = 0
    quality: str = ""
    bed_time: str = ""
    wake_time: str = ""
    entry_count: int = 0


class GoalProgress(BaseModel):
    target_weight_kg: Optional[float] = None
    current_weight_kg: Optional[float] = None
    remaining_kg: Optional[float] = None
    weekly_target_kg: Optional[float] = None
    target_intake_kcal: Optional[float] = None
    consumed_kcal: Optional[float] = None


class DailyContext(BaseModel):
    """One call answers: "今天状态怎么样？" """

    user_id: str
    date: str
    summary: str
    profile: ProfileBrief
    weight: WeightState
    nutrition: NutritionState
    sleep: SleepState
    goals: GoalProgress
    alerts: list[str] = Field(default_factory=list)


class WeightPoint(BaseModel):
    date: str
    kg: float


class WeightTrend(BaseModel):
    user_id: str
    days: int
    points: list[WeightPoint] = Field(default_factory=list)
    start_kg: Optional[float] = None
    latest_kg: Optional[float] = None
    change_kg: Optional[float] = None
    weekly_rate_kg: Optional[float] = None
    summary: str


class NutritionDay(BaseModel):
    date: str
    kcal: float = 0
    protein_g: float = 0
    carbs_g: float = 0
    fat_g: float = 0
    water_ml: int = 0


class NutritionHistory(BaseModel):
    user_id: str
    days: int
    average_kcal: float = 0
    average_protein_g: float = 0
    average_water_ml: int = 0
    logged_days: int = 0
    days_data: list[NutritionDay] = Field(default_factory=list)
    summary: str


class SleepNight(BaseModel):
    date: str
    hours: float = 0
    quality: str = ""


class SleepPattern(BaseModel):
    user_id: str
    days: int
    average_hours: float = 0
    logged_nights: int = 0
    nights: list[SleepNight] = Field(default_factory=list)
    summary: str


class DietaryConstraints(BaseModel):
    user_id: str
    dislikes: list[dict] = Field(default_factory=list)
    likes: list[dict] = Field(default_factory=list)
    allergies: list[str] = Field(default_factory=list)
    restrictions: list[str] = Field(default_factory=list)
    preferences_text: str = ""
    favorite_foods: str = ""
    summary: str


class GlucoseContext(BaseModel):
    """CGM / 指尖血糖读数与餐后反应。"""

    user_id: str
    days: int
    reading_count: int = 0
    average_mmol: Optional[float] = None
    peak_mmol: Optional[float] = None
    peak_context: str = ""
    by_context: dict = Field(default_factory=dict)
    flags: list[str] = Field(default_factory=list)
    summary: str


class ProteinDistribution(BaseModel):
    """蛋白质总量与按餐分配（增肌/减脂期的关键指标）。"""

    user_id: str
    date: str
    total_g: float = 0
    target_g: Optional[float] = None
    by_meal: dict = Field(default_factory=dict)
    largest_meal: str = ""
    largest_share: Optional[float] = None
    flags: list[str] = Field(default_factory=list)
    summary: str


class FoodLookup(BaseModel):
    """食物营养查询结果（按 100g + 常见份量）。"""

    query: str
    matched: list[dict] = Field(default_factory=list)
    note: str = "估算值，来自常见食物成分表；包装食品请以营养标签为准"
    summary: str


class ExerciseEstimate(BaseModel):
    kind: str
    label: str = ""
    minutes: int = 0
    weight_kg: float = 0
    met: float = 0
    kcal: int = 0
    assumed_weight: bool = False
    equivalents: list[str] = Field(default_factory=list)
    summary: str


class GoalProjection(BaseModel):
    user_id: str
    current_kg: Optional[float] = None
    goal_kg: Optional[float] = None
    remaining_kg: Optional[float] = None
    weekly_rate_kg: Optional[float] = None
    weeks_needed: Optional[float] = None
    eta_date: Optional[str] = None
    verdict: str = ""
    advice: str = ""
    summary: str


class OutdoorConditions(BaseModel):
    """天气 + 户外运动适宜度判定。"""

    city: str
    date: str
    temperature_c: float = 0
    feels_like_c: float = 0
    humidity: int = 0
    precipitation_mm: float = 0
    wind_kph: float = 0
    aqi: Optional[int] = None
    uv_index: Optional[float] = None
    suitability: str = ""      # good / caution / avoid
    best_window: str = ""
    reasons: list[str] = Field(default_factory=list)
    source: str = ""           # live / simulated
    summary: str


class TrainingLoad(BaseModel):
    user_id: str
    days: int
    sessions: int = 0
    total_minutes: int = 0
    total_volume_kg: float = 0
    sessions_per_week: float = 0
    by_kind: dict = Field(default_factory=dict)
    summary: str


class RecoveryStatus(BaseModel):
    user_id: str
    days: int
    average_sleep_hours: float = 0
    average_hrv_ms: Optional[float] = None
    average_resting_hr: Optional[float] = None
    short_sleep_nights: int = 0
    flags: list[str] = Field(default_factory=list)
    summary: str


class MedicationContext(BaseModel):
    user_id: str
    medications: list[dict] = Field(default_factory=list)
    last_taken: str = ""
    summary: str


class PeriodComparison(BaseModel):
    user_id: str
    current_days: int
    previous_days: int
    metrics: dict = Field(default_factory=dict)
    deltas: dict = Field(default_factory=dict)
    summary: str


class PlateauDiagnosis(BaseModel):
    """多因子归因：把"为什么不动了"拆成可验证的原因，而不是一句"再坚持"。"""

    user_id: str
    verdict: str
    weight_change_30d_kg: Optional[float] = None
    causes: list[dict] = Field(default_factory=list)
    actions: list[str] = Field(default_factory=list)
    summary: str


class EventList(BaseModel):
    user_id: str
    count: int
    summary: str
    events: list[dict] = Field(default_factory=list)


class WriteResult(BaseModel):
    ok: bool
    action: str
    user_id: str
    date: str
    recorded: bool
    duplicate: bool = False
    summary: str


class AIResult(BaseModel):
    ok: bool
    kind: str
    user_id: str
    content: str
    summary: str


class WeightRecommendation(BaseModel):
    current_bmi: Optional[float] = None
    standard_weight_kg: Optional[float] = None
    healthy_range_kg: Optional[str] = None
    achievable_target_kg: Optional[float] = None
    difficulty: str = ""
    advice: str = ""
    summary: str
