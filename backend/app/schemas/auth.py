from datetime import datetime
import re
from typing import Optional
from uuid import UUID
from pydantic import BaseModel, EmailStr, Field, ConfigDict, field_validator


ADMIN_EMAIL_DOMAIN = "@admin.io"
REG_NUMBER_REGEX = re.compile(r"^\d{2}[A-Za-z]{3}\d{4,5}$")


def _ensure_admin_email(email: str) -> str:
    normalized = email.strip().lower()
    if not normalized.endswith(ADMIN_EMAIL_DOMAIN) or len(normalized) <= len(ADMIN_EMAIL_DOMAIN):
        raise ValueError("Admin email must end with @admin.io")
    return normalized


class UserRegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8, description="Password must be at least 8 characters long")
    full_name: str = Field(..., min_length=1, max_length=255, description="Full name of the user")

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()

    @field_validator("full_name")
    @classmethod
    def strip_full_name(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("Full name cannot be blank or whitespace only")
        return stripped


class AdminRegisterRequest(UserRegisterRequest):
    @field_validator("email")
    @classmethod
    def validate_admin_domain(cls, v: str) -> str:
        return _ensure_admin_email(v)


class UserLoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()


class AdminLoginRequest(UserLoginRequest):
    @field_validator("email")
    @classmethod
    def validate_admin_domain(cls, v: str) -> str:
        return _ensure_admin_email(v)


class StudentProfileUpdateRequest(BaseModel):
    reg_number: str = Field(..., min_length=9, max_length=10)
    cgpa: float = Field(..., ge=0.0, le=10.0)
    tenth_percentage: float = Field(..., ge=0.0, le=100.0)
    twelfth_percentage: float = Field(..., ge=0.0, le=100.0)
    active_backlogs: int = Field(..., ge=0, le=50)

    @field_validator("reg_number")
    @classmethod
    def validate_reg_number(cls, v: str) -> str:
        normalized = v.strip().upper()
        if not REG_NUMBER_REGEX.fullmatch(normalized):
            raise ValueError(
                "Reg Number must match format like 24BCE1234 or 24BCE12345 (2 digits, 3 letters, then 4 or 5 digits only)."
            )
        return normalized


class UserResponse(BaseModel):
    id: UUID
    email: str
    full_name: str
    role: str = "student"
    reg_number: Optional[str] = None
    cgpa: Optional[float] = None
    tenth_percentage: Optional[float] = None
    twelfth_percentage: Optional[float] = None
    active_backlogs: Optional[int] = None
    profile_completed: bool = False
    last_login_at: Optional[datetime] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse
