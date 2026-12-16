"""
Requests: the marketplace where members and organisations ask for, or offer, help.

The 4 tags and the trust label follow docs/contracts/shared-blocks.md.
"""
from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import List, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schemas.blocks import Audience, BlockTags, Language, TrustLabel


class RequestType(str, Enum):
    # Seeking: the author needs people
    participants = "participants"        # seeking participants
    patient_input = "patient_input"      # patient or community input
    partner = "partner"                  # a partner or coordinator
    speaker = "speaker"                  # a speaker or expert
    translator = "translator"            # a translator or reviewer
    # Offering: the author gives something
    course = "course"
    mentoring = "mentoring"
    funding = "funding"


OFFERING_TYPES = {RequestType.course, RequestType.mentoring, RequestType.funding}


class RequestStatus(str, Enum):
    draft = "draft"
    pending_security_check = "pending_security_check"
    changes_requested = "changes_requested"
    rejected = "rejected"
    open = "open"
    responses_received = "responses_received"
    matched = "matched"
    closed = "closed"
    feedback_completed = "feedback_completed"
    cancelled = "cancelled"


# Members can find and answer these
LISTED_STATUSES = (RequestStatus.open, RequestStatus.responses_received, RequestStatus.matched)
# The author can still change these
EDITABLE_STATUSES = (RequestStatus.draft, RequestStatus.changes_requested)
# Nothing happens to these any more
FINAL_STATUSES = (RequestStatus.rejected, RequestStatus.closed, RequestStatus.feedback_completed,
                  RequestStatus.cancelled)


class RequestFields(BlockTags):
    """What the author writes. audience is the target audience (who can answer)."""
    request_type: RequestType
    title: str = Field(..., min_length=5, max_length=255)
    description: str = Field(..., min_length=20, max_length=10000)
    offer_summary: Optional[str] = Field(None, max_length=2000)
    compensation_amount: Optional[Decimal] = Field(None, ge=0, le=1_000_000, decimal_places=2)
    compensation_currency: Optional[str] = Field(None, pattern=r"^[A-Za-z]{3}$")
    compensation_details: Optional[str] = Field(None, max_length=2000)
    participants_needed: int = Field(1, ge=1, le=10000)
    deadline_at: Optional[datetime] = None
    organisation_id: Optional[UUID] = None

    @field_validator("title", "description", "offer_summary", "compensation_details")
    @classmethod
    def strip(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return value.strip() or None

    @field_validator("compensation_currency")
    @classmethod
    def upper(cls, value: Optional[str]) -> Optional[str]:
        return value.upper() if value else None

    @model_validator(mode="after")
    def amount_has_currency(self):
        if self.compensation_amount is not None and not self.compensation_currency:
            raise ValueError("Give the currency of the amount, for example USD or KES")
        if self.title is None or self.description is None:
            raise ValueError("A Request needs a title and a description")
        return self


class RequestCreate(RequestFields):
    pass


class RequestUpdate(RequestFields):
    """Drafts and Requests sent back by Security can be changed. Send every field."""
    pass


class ReviewDecision(str, Enum):
    approve = "approve"
    changes_requested = "changes_requested"
    reject = "reject"


class RequestReview(BaseModel):
    decision: ReviewDecision
    note: str = Field(..., min_length=5, max_length=2000,
                      description="Required: why, fair pay included. The author sees it.")

    @field_validator("note")
    @classmethod
    def strip(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 5:
            raise ValueError("Write a short note for the author")
        return value


class RequestPerson(BaseModel):
    id: Optional[UUID] = None
    display_name: str
    trust_label: Optional[TrustLabel] = None


class RequestOrganisation(BaseModel):
    org_id: UUID
    org_name: str
    trust_label: Optional[TrustLabel] = None
    conflicts_of_interest: Optional[str] = None


class RequestOut(BaseModel):
    """A Request as members see it. trust_label is empty when no label applies to its author."""
    id: UUID
    request_type: RequestType
    is_offering: bool
    title: str
    description: str
    audience: Audience
    language: Language
    place_codes: List[str]
    topic_ids: List[UUID]
    trust_label: Optional[TrustLabel] = None
    is_sponsored: bool
    offer_summary: Optional[str] = None
    compensation_amount: Optional[Decimal] = None
    compensation_currency: Optional[str] = None
    compensation_details: Optional[str] = None
    participants_needed: int
    matched_count: int = 0
    response_count: int = 0
    deadline_at: Optional[datetime] = None
    status: RequestStatus
    posted_by: Optional[RequestPerson] = None
    organisation: Optional[RequestOrganisation] = None
    created_at: datetime
    opened_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    # For the author and the VOCHE Team only
    security_note: Optional[str] = None
    security_reviewed_at: Optional[datetime] = None
    # For the person asking
    is_mine: bool = False
    can_edit: bool = False
    can_respond: bool = False
    respond_blocked_reason: Optional[str] = None


class RequestPage(BaseModel):
    data: List[RequestOut]
    total: int
    page: int
    page_size: int
