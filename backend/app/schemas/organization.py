from typing import List, Optional, Literal
from uuid import UUID
from datetime import datetime
from pydantic import BaseModel, HttpUrl, model_validator

from app.core.trust import organisation_trust_label

# --- Organizations ---

class OrganizationBase(BaseModel):
    org_name: str
    org_type: str
    country: str
    description: Optional[str] = None
    website: Optional[str] = None
    contact_email: str
    logo: Optional[str] = None

class OrganizationResponse(OrganizationBase):
    org_id: UUID
    membership_status: str
    verification_status: str = "unverified"  # by Security: unverified, pending, verified, rejected
    conflicts_of_interest: Optional[str] = None  # shown on the organisation's sponsored content
    is_ida_member: bool = False
    trust_label: Optional[str] = None

    @model_validator(mode="after")
    def _set_trust_label(self):
        self.trust_label = organisation_trust_label(self.verification_status)
        return self
    member_count: int
    joined_date: Optional[datetime] = None

class OrganizationListResponse(BaseModel):
    data: List[OrganizationResponse]
    meta: dict

class PublicMemberResponse(BaseModel):
    """A member as anyone can see them, signed in or not: never an email address."""
    id: UUID
    user_id: UUID
    role: str
    status: str
    joined_at: datetime
    user_name: Optional[str] = None

class OrganizationMemberResponse(PublicMemberResponse):
    """For the admins who decide on requests to join."""
    user_email: Optional[str] = None

class OrganizationMemberListResponse(BaseModel):
    data: List[OrganizationMemberResponse]
    meta: dict

# --- Working Groups ---

class WorkingGroupBase(BaseModel):
    name: str
    type: str
    privacy_level: str
    description: Optional[str] = None

class WorkingGroupResponse(WorkingGroupBase):
    group_id: UUID
    organization_id: Optional[UUID] = None
    member_count: int
    is_active: bool

class WorkingGroupListResponse(BaseModel):
    data: List[WorkingGroupResponse]
    meta: dict

# --- Organization Details ---

class OrganizationDetailResponse(OrganizationResponse):
    members: Optional[List[PublicMemberResponse]] = []
    working_groups: Optional[List[WorkingGroupResponse]] = []

class WorkingGroupDetailResponse(WorkingGroupResponse):
    members: Optional[List[PublicMemberResponse]] = []

# --- Join Responses ---

class JoinOrganizationResponse(BaseModel):
    status: str
    message: Optional[str] = None

class JoinWorkingGroupResponse(BaseModel):
    status: str
    message: Optional[str] = None

class MembershipDecisionRequest(BaseModel):
    action: Literal["accept", "refuse", "approved", "rejected"]
