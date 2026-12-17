from pydantic import BaseModel, EmailStr, Field
from typing import Optional

# --- Request Schemas ---

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8)
    first_name: str
    last_name: str
    user_type: str = Field(..., pattern="^(patient|caregiver|healthcare_professional|researcher|student|civil_society|policymaker|industry|other)$")  # admins are never created by signup: see app/scripts/make_admin.py

class LoginRequest(BaseModel):
    email: EmailStr
    password: str

class GoogleSignInRequest(BaseModel):
    credential: str = Field(..., min_length=1, max_length=4096)  # ID token from Google Identity Services

class PasswordUpdateRequest(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=8)

class PasswordResetRequest(BaseModel):
    email: EmailStr

class PasswordResetConfirm(BaseModel):
    token: str
    new_password: str = Field(..., min_length=8)

# --- Response Schemas ---

class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user_type: Optional[str] = None  # None for a new Google user until onboarding
    message: Optional[str] = None
    is_new_user: bool = False