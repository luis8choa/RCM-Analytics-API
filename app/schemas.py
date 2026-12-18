from datetime import date, datetime, timezone
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from app.security import validate_webhook_url

Role = Literal["admin", "biller", "coder", "collector"]
ClaimStatus = Literal["paid", "denied", "pending", "appealed"]
AlertMetric = Literal["denial_rate", "ar_days"]
AlertOperator = Literal["gt", "lt", "gte", "lte"]

# bcrypt only uses the first 72 bytes (and bcrypt>=5 raises beyond that).
MAX_PASSWORD_BYTES = 72


# ── Auth ──────────────────────────────────────────────
class Token(BaseModel):
    access_token: str
    token_type: str


class TokenData(BaseModel):
    email: str | None = None


# ── Staff ─────────────────────────────────────────────
class StaffBase(BaseModel):
    name: str
    email: EmailStr
    role: str
    department: str


class StaffCreate(StaffBase):
    role: Role
    password: str = Field(min_length=8)

    @field_validator("password")
    @classmethod
    def password_fits_bcrypt(cls, value: str) -> str:
        if len(value.encode("utf-8")) > MAX_PASSWORD_BYTES:
            raise ValueError(f"Password must be at most {MAX_PASSWORD_BYTES} bytes")
        return value


class StaffResponse(StaffBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    is_active: bool
    created_at: datetime


# ── Claims ────────────────────────────────────────────
class ClaimBase(BaseModel):
    patient_id: str
    cpt_code: str
    payer: str
    expected_amount: float
    status: str
    submitted_at: datetime


class ClaimCreate(ClaimBase):
    # Stricter than ClaimBase on purpose: responses must still serialize
    # whatever is already stored, but new input has to be clean.
    patient_id: str = Field(min_length=1, max_length=50)
    # 5-digit CPT or HCPCS Level II (letter + 4 digits)
    cpt_code: str = Field(pattern=r"^(\d{5}|[A-Z]\d{4})$")
    payer: str = Field(min_length=1, max_length=100)
    expected_amount: float = Field(gt=0, allow_inf_nan=False)
    status: ClaimStatus
    department: str | None = Field(default=None, min_length=1, max_length=100)
    paid_at: datetime | None = None
    paid_amount: float | None = Field(default=None, ge=0, allow_inf_nan=False)

    @field_validator("submitted_at", "paid_at")
    @classmethod
    def assume_utc(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value

    @model_validator(mode="after")
    def payment_matches_status(self):
        if self.status != "paid":
            if self.paid_at is not None or self.paid_amount is not None:
                raise ValueError("paid_at and paid_amount require status 'paid'")
        elif self.paid_at is None:
            raise ValueError("A paid claim requires paid_at")
        elif self.paid_at < self.submitted_at:
            raise ValueError("paid_at cannot be earlier than submitted_at")
        return self


class ClaimResponse(ClaimBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    department: str | None
    paid_amount: float | None
    paid_at: datetime | None
    denial_reason: str | None
    created_at: datetime


# ── Analytics ─────────────────────────────────────────
class DenialRateItem(BaseModel):
    payer: str
    total: int = Field(description="Adjudicated claims: paid + denied + appealed")
    denied: int = Field(description="Denied + appealed claims")
    rate: float = Field(description="denied / total * 100; pending excluded")


class TrendPoint(BaseModel):
    week: date  # Monday of the ISO week
    total_claims: int = Field(description="All claims submitted that week")
    denial_rate: float | None = Field(
        description="Same definition as /claims/denial-rate; null if the week "
        "has no adjudicated claims"
    )


class ARDaysResponse(BaseModel):
    department: str | None
    average_ar_days: float = Field(
        description="Average days from submission to payment over paid claims "
        "(days to payment). This is not the accounting Days in A/R ratio."
    )
    benchmark_days: float = 40.0
    status: str


class AgingBucket(BaseModel):
    bucket: str
    count: int
    total_amount: float


# ── Staff Analytics ───────────────────────────────────
class StaffProductivity(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    staff_id: int
    name: str
    role: str
    claims_processed: int
    total_amount: float
    daily_average: float
    team_average: float
    performance: str


class StaffErrorRate(BaseModel):
    staff_id: int
    name: str
    total_actions: int
    errors: int
    error_rate: float


class StaffWorkload(BaseModel):
    staff_id: int
    name: str
    pending_claims: int
    top_payer: str | None

    # ── Alerts ────────────────────────────────────────────
class AlertConfigBase(BaseModel):
    metric: str
    threshold: float
    operator: str
    webhook_url: str


class AlertConfigCreate(AlertConfigBase):
    metric: AlertMetric
    threshold: float = Field(ge=0, allow_inf_nan=False)
    operator: AlertOperator
    webhook_url: str

    @field_validator("webhook_url")
    @classmethod
    def webhook_url_is_safe(cls, value: str) -> str:
        return validate_webhook_url(value)  # UnsafeWebhookURL is a ValueError -> 422


class AlertConfigResponse(AlertConfigBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    is_active: bool
    created_at: datetime


class AlertTriggered(BaseModel):
    alert_id: int
    metric: str
    current_value: float
    threshold: float
    operator: str
    triggered_at: str
    webhook_sent: bool