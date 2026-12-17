from datetime import date, datetime
from enum import Enum
from typing import List, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class VerificationTarget(str, Enum):
    health_worker = "health_worker"
    organisation = "organisation"
    corporate_rep = "corporate_rep"


class VerificationDecisionType(str, Enum):
    approved = "approved"
    rejected = "rejected"
    revoked = "revoked"    # take back an approval


class VerificationDecision(BaseModel):
    decision: VerificationDecisionType
    notes: Optional[str] = Field(None, max_length=1000, description="Required to reject or revoke; told to the person")
    is_ida_member: Optional[bool] = Field(None, description="Organisations only: set when approving")

    @model_validator(mode="after")
    def _check(self):
        self.notes = (self.notes or "").strip() or None
        if self.decision != VerificationDecisionType.approved and not self.notes:
            raise ValueError("Give a reason when rejecting or revoking a verification.")
        return self


class VerificationItem(BaseModel):
    """One request, as Security and the person who sent it see it."""
    verification_id: UUID
    target_type: str
    status: str
    user_id: UUID
    display_name: Optional[str] = None
    email: Optional[str] = None
    user_type: Optional[str] = None
    organisation_id: Optional[UUID] = None
    organisation_name: Optional[str] = None
    organisation_type: Optional[str] = None
    organisation_status: Optional[str] = None
    is_ida_member: Optional[bool] = None
    license_number: str
    issuing_authority: Optional[str] = None
    role_title: Optional[str] = None
    conflicts_of_interest: Optional[str] = None
    institution: Optional[str] = None
    country: Optional[str] = None
    specialization: Optional[str] = None
    issuing_region: Optional[str] = None
    expiration_date: Optional[date] = None
    review_notes: Optional[str] = None
    rejection_reason: Optional[str] = None
    created_at: datetime
    reviewed_at: Optional[datetime] = None
    has_document: bool = False  # the file itself is only served by /verifications/{id}/document

    model_config = ConfigDict(from_attributes=True)

    @model_validator(mode="before")
    @classmethod
    def _set_has_document(cls, data):
        if isinstance(data, dict):
            return {**data, "has_document": bool(data.get("document_url"))}
        return data


class ManagedOrganisation(BaseModel):
    org_id: UUID
    org_name: str
    org_type: str
    verification_status: str
    trust_label: Optional[str] = None
    conflicts_of_interest: Optional[str] = None
    is_ida_member: bool = False
    latest_request: Optional[VerificationItem] = None


class CompanyGate(BaseModel):
    """Whether the user may post Requests, reply to them and send messages (app/services/company_gate.py)."""
    is_industry: bool
    allowed: bool
    missing: List[str] = []  # account, company, membership
    organisation_name: Optional[str] = None


class MyVerifications(BaseModel):
    """What the signed-in user can verify: their company account and the organisations they run."""
    company: Optional[VerificationItem] = None
    company_gate: Optional[CompanyGate] = None  # industry accounts only
    organisations: List[ManagedOrganisation] = []
