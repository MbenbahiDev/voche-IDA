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
    # The member's own answer, on the Request's page
    my_response_id: Optional[UUID] = None
    my_response_status: Optional["ResponseStatus"] = None


class RequestPage(BaseModel):
    data: List[RequestOut]
    total: int
    page: int
    page_size: int


# ----------------------------------------------------------------------
# Responses, matches and ratings (step 4b)
# ----------------------------------------------------------------------
class ResponseStatus(str, Enum):
    submitted = "submitted"
    shortlisted = "shortlisted"   # the author's own marker: the responder sees "submitted"
    matched = "matched"
    declined = "declined"
    withdrawn = "withdrawn"


class ResponseDecision(str, Enum):
    """What the author does with an answer."""
    shortlist = "shortlist"
    match = "match"
    unmatch = "unmatch"
    decline = "decline"


class ResponseDecisionIn(BaseModel):
    decision: ResponseDecision


class ResponseFile(BaseModel):
    id: UUID
    file_name: str
    content_type: str
    file_size: int


class ResponseOut(BaseModel):
    """An answer to a Request, as its author, the responder or the VOCHE Team sees it."""
    id: UUID
    request_id: UUID
    responder: Optional[RequestPerson] = None
    pitch_text: str
    availability: Optional[str] = None
    status: ResponseStatus
    suggested_by_voche_team: bool = False
    files: List[ResponseFile] = []
    created_at: datetime
    updated_at: datetime


class RequestSummary(BaseModel):
    id: UUID
    title: str
    request_type: RequestType
    status: RequestStatus
    deadline_at: Optional[datetime] = None


class MyResponseOut(ResponseOut):
    """One of the member's own answers, with the Request it answers."""
    request: RequestSummary


class FeedbackCreate(BaseModel):
    to_user_id: UUID
    rating: int = Field(..., ge=1, le=5)
    comment: Optional[str] = Field(None, max_length=1000)

    @field_validator("comment")
    @classmethod
    def strip(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return value.strip() or None


class FeedbackOut(BaseModel):
    id: UUID
    from_user: Optional[RequestPerson] = None
    to_user: Optional[RequestPerson] = None
    rating: int
    comment: Optional[str] = None
    created_at: datetime


class FeedbackSummary(BaseModel):
    """Ratings on a Request. Each side of a match sees the ratings they gave and received;
    the author and the VOCHE Team see them all. to_rate lists who the viewer can still rate."""
    items: List[FeedbackOut]
    to_rate: List[RequestPerson]


RequestOut.model_rebuild()


# ----------------------------------------------------------------------
# Demand numbers for the VOCHE Team (step 4d): counts only, from the anonymous demand log
# ----------------------------------------------------------------------
class DemandTotals(BaseModel):
    posted: int = 0              # Requests sent (to the Security check or straight to the marketplace)
    opened: int = 0              # Requests that reached the marketplace
    answers: int = 0
    with_a_match: int = 0        # Requests where at least one person was matched
    closed: int = 0
    feedback_completed: int = 0
    cancelled: int = 0
    rejected: int = 0
    changes_requested: int = 0


class DemandByType(BaseModel):
    request_type: RequestType
    posted: int = 0
    opened: int = 0
    answers: int = 0
    with_a_match: int = 0


class DemandCount(BaseModel):
    key: str      # an audience, or a place code (ANYWHERE when a Request names no place)
    posted: int


class DemandNumbers(BaseModel):
    """What is asked for and offered on the marketplace, with no names or personal details."""
    days: int
    open_now: int
    waiting_for_review: int
    totals: DemandTotals
    paid_share: Optional[float] = None        # of the Requests posted, the share with a payment
    sponsored_share: Optional[float] = None   # and the share posted by or for a company
    median_hours_to_first_answer: Optional[float] = None
    by_type: List[DemandByType]
    by_audience: List[DemandCount]
    top_places: List[DemandCount]
