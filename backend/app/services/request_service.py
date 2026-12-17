"""
The rules of the Request marketplace (milestone 2.1).

Lifecycle: draft -> pending_security_check (when needed) -> open -> responses_received -> matched
-> closed -> feedback_completed. Security can send a Request back (changes_requested) or refuse it
(rejected). The author can cancel it at any stage before the end. Every change is written to the
anonymous demand log.

Answers, matches and ratings are in request_response_service.py. When a Request ends, answers still
waiting are not chosen (declined), and everyone who answered hears about it.
"""
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

from fastapi import HTTPException

from app.core.roles import audience_for, is_security
from app.core.trust import organisation_trust_label, person_trust_label
from app.models.request_model import LISTED, RequestModel, ResponseModel, has_compensation
from app.schemas.notification import NotificationType
from app.schemas.request import (
    EDITABLE_STATUSES, FINAL_STATUSES, OFFERING_TYPES, RequestFields, RequestType, ReviewDecision,
)
from app.services.approval_service import tell_admins, tell_user
from app.services.audit_service import AuditService
from app.services.company_gate import company_status, require_company_verified
from app.services.moderation_service import flag_text

logger = logging.getLogger(__name__)

# Who is behind a Request: these audiences include patients and caregivers
PATIENT_AUDIENCES = {"patient", "everyone"}

_NOT_FOUND = "Request not found"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _value(item: Any) -> Any:
    return getattr(item, "value", item)


# ----------------------------------------------------------------------
# Who may post, and what the platform adds
# ----------------------------------------------------------------------
async def _author(conn, user_id: Any) -> Dict[str, Any]:
    row = await conn.fetchrow(
        "SELECT id, user_type, platform_role, audience, is_verified, status, display_name FROM users WHERE id = $1",
        user_id,
    )
    return dict(row)


async def _organisation(conn, org_id: Any) -> Optional[Dict[str, Any]]:
    if not org_id:
        return None
    row = await conn.fetchrow(
        "SELECT org_id, org_name, org_type, verification_status FROM organizations WHERE org_id = $1", org_id,
    )
    return dict(row) if row else None


def is_corporate(author: Dict[str, Any], org: Optional[Dict[str, Any]]) -> bool:
    """Posted by industry, or for a corporate organisation."""
    return author.get("user_type") == "industry" or bool(org and org.get("org_type") == "corporate")


def needs_security_check(request: Dict[str, Any], corporate: bool) -> bool:
    """Security checks corporate Requests, any payment, and anything aimed at patients or caregivers."""
    return corporate or has_compensation(request) or request["target_audience"] in PATIENT_AUDIENCES


def trust_label_for(author: Dict[str, Any], org: Optional[Dict[str, Any]], corporate: bool) -> Optional[str]:
    """The label shown on the Request. Empty when none of the 6 labels applies to its author."""
    if corporate:
        return "sponsored"
    if org and organisation_trust_label(org.get("verification_status")):
        return "verified_organisation"
    person = person_trust_label(author.get("user_type"), author.get("is_verified"))
    if person:
        return person
    if author.get("audience") == "patient":
        return "lived_experience"
    return None


async def _check_author(conn, user: Dict[str, Any], organisation_id: Optional[str]) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """Who may post: anyone who has chosen their user type, for an organisation they belong to.
    Industry, and anyone acting for a corporate organisation, need the company gate (3c).
    Returns the author and the organisation, which industry users get from their verified company."""
    author = await _author(conn, user["id"])
    if not author["user_type"]:
        raise HTTPException(status_code=403, detail="Choose your user type before posting a Request.")

    if author["user_type"] == "industry" and not organisation_id:
        organisation_id = (await company_status(conn, author)).organisation_id
        if not organisation_id:
            raise HTTPException(status_code=422, detail="Corporate Requests need the company you represent.")
    await require_company_verified(conn, author, organisation_id)

    org = await _organisation(conn, organisation_id)
    if organisation_id and not org:
        raise HTTPException(status_code=404, detail="Organisation not found")
    if org:
        member = await conn.fetchval(
            "SELECT 1 FROM organization_members WHERE org_id = $1 AND user_id = $2 AND status = 'approved'",
            org["org_id"], author["id"],
        )
        if not member:
            raise HTTPException(status_code=403, detail="You can only post for an organisation you belong to.")
    return author, org


def _fields(data: RequestFields, org: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if data.deadline_at and data.deadline_at <= _now():
        raise HTTPException(status_code=422, detail="The deadline must be in the future.")
    return {
        "request_type": data.request_type.value,
        "title": data.title,
        "description": data.description,
        "target_audience": data.audience.value,
        "offer_summary": data.offer_summary,
        "compensation_amount": data.compensation_amount,
        "compensation_currency": data.compensation_currency,
        "compensation_details": data.compensation_details,
        "participants_needed": data.participants_needed,
        "deadline_at": data.deadline_at,
        "language": data.language.value,
        "place_codes": data.place_codes,
        "topic_ids": data.topic_ids,
        "organisation_id": org["org_id"] if org else None,
    }


# ----------------------------------------------------------------------
# Seeing and answering
# ----------------------------------------------------------------------
def past_deadline(request: Dict[str, Any]) -> bool:
    return bool(request.get("deadline_at") and request["deadline_at"] <= _now())


def is_author(user: Optional[Dict[str, Any]], request: Dict[str, Any]) -> bool:
    return bool(user) and str(request.get("posted_by_user_id")) == str(user["id"])


def audiences_for(user: Dict[str, Any]) -> Optional[list]:
    """Target audiences a member can answer. None for the VOCHE Team: they see everything."""
    if is_security(user):
        return None
    own = audience_for(user.get("user_type"))
    return ["everyone", own] if own and own != "everyone" else ["everyone"]


async def has_responded(conn, user: Dict[str, Any], request_id: Any) -> bool:
    return bool(await conn.fetchval(
        "SELECT 1 FROM request_responses WHERE request_id = $1 AND responder_user_id = $2", request_id, user["id"],
    ))


async def can_view(conn, user: Dict[str, Any], request: Dict[str, Any]) -> bool:
    if is_author(user, request):
        return True
    if request["status"] == "draft":
        return False
    if is_security(user):
        return True
    if await has_responded(conn, user, request["id"]):
        return True
    audiences = audiences_for(user)
    return request["status"] in LISTED and request["target_audience"] in audiences


async def respond_check(conn, user: Dict[str, Any], request: Dict[str, Any]) -> Optional[str]:
    """Why this member can't answer the Request, or None if they can. Verification is checked here."""
    if is_author(user, request):
        return "This is your Request."
    if request["status"] not in LISTED:
        return "This Request is not taking answers."
    if past_deadline(request):
        return "The deadline has passed."
    if request["matched_count"] >= request["participants_needed"]:
        return "Enough people have been matched."
    if not user.get("user_type"):
        return "Choose your user type first."
    if request["target_audience"] not in (audiences_for(user) or [request["target_audience"]]):
        return "This Request is for another audience."
    status = await company_status(conn, user)
    if not status.allowed:
        return "Your company account needs to be verified first."
    if await has_responded(conn, user, request["id"]):
        return "You have already answered."
    return None


def to_out(request: Dict[str, Any], viewer: Optional[Dict[str, Any]],
           can_respond: bool = False, respond_blocked: Optional[str] = None,
           my_response: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """A Request as the viewer may see it. Security's note is for the author and the VOCHE Team.
    can_respond and respond_blocked come from respond_check, and my_response is the viewer's own
    answer: both are for the Request's own page."""
    mine = is_author(viewer, request)
    staff = is_security(viewer)
    org = None
    if request.get("organisation_id"):
        org = {
            "org_id": request["organisation_id"],
            "org_name": request["org_name"],
            "trust_label": organisation_trust_label(request.get("org_verification_status")),
            "conflicts_of_interest": request.get("org_conflicts_of_interest") if request["is_sponsored"] else None,
        }
    poster = None
    if request.get("posted_by_user_id"):
        poster = {
            "id": request["posted_by_user_id"],
            "display_name": request.get("poster_name") or "A member",
            "trust_label": person_trust_label(request.get("poster_type"), request.get("poster_verified")),
        }
    return {
        "id": request["id"],
        "request_type": request["request_type"],
        "is_offering": RequestType(request["request_type"]) in OFFERING_TYPES,
        "title": request["title"],
        "description": request["description"],
        "audience": request["target_audience"],
        "language": request["language"],
        "place_codes": list(request["place_codes"] or []),
        "topic_ids": list(request["topic_ids"] or []),
        "trust_label": request["trust_label"],
        "is_sponsored": request["is_sponsored"],
        "offer_summary": request["offer_summary"],
        "compensation_amount": request["compensation_amount"],
        "compensation_currency": request["compensation_currency"],
        "compensation_details": request["compensation_details"],
        "participants_needed": request["participants_needed"],
        "matched_count": request.get("matched_count") or 0,
        "response_count": request.get("response_count") or 0,
        "deadline_at": request["deadline_at"],
        "status": request["status"],
        "posted_by": poster,
        "organisation": org,
        "created_at": request["created_at"],
        "opened_at": request["opened_at"],
        "closed_at": request["closed_at"],
        "security_note": request["security_note"] if (mine or staff) else None,
        "security_reviewed_at": request["security_reviewed_at"] if (mine or staff) else None,
        "is_mine": mine,
        "can_edit": mine and request["status"] in [s.value for s in EDITABLE_STATUSES],
        "can_respond": can_respond,
        "respond_blocked_reason": respond_blocked,
        "my_response_id": my_response["id"] if my_response else None,
        # The author's shortlist is their own: the responder still sees "submitted"
        "my_response_status": ("submitted" if my_response["status"] == "shortlisted" else my_response["status"])
        if my_response else None,
    }


async def get_visible(conn, user: Dict[str, Any], request_id: str) -> Dict[str, Any]:
    request = await RequestModel(conn).get(request_id)
    if not request or not await can_view(conn, user, request):
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    return request


async def _own(conn, user: Dict[str, Any], request_id: str) -> Dict[str, Any]:
    """The author's Request, locked for a change."""
    request = await RequestModel(conn).lock(request_id)
    if not request or not is_author(user, request):
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    return request


# ----------------------------------------------------------------------
# The author
# ----------------------------------------------------------------------
async def create_request(conn, user: Dict[str, Any], data: RequestFields) -> Dict[str, Any]:
    _, org = await _check_author(conn, user, str(data.organisation_id) if data.organisation_id else None)
    model = RequestModel(conn)
    async with conn.transaction():
        request = await model.create(str(user["id"]), _fields(data, org))
        await model.log_demand(request, "created", None, "draft")
    return request


async def update_request(conn, user: Dict[str, Any], request_id: str, data: RequestFields) -> Dict[str, Any]:
    _, org = await _check_author(conn, user, str(data.organisation_id) if data.organisation_id else None)
    model = RequestModel(conn)
    async with conn.transaction():
        request = await _own(conn, user, request_id)
        if request["status"] not in [s.value for s in EDITABLE_STATUSES]:
            raise HTTPException(status_code=409, detail="Only drafts and Requests sent back by Security can be changed.")
        return await model.update_fields(request_id, _fields(data, org))


async def delete_draft(conn, user: Dict[str, Any], request_id: str) -> None:
    async with conn.transaction():
        request = await _own(conn, user, request_id)
        if request["status"] != "draft":
            raise HTTPException(status_code=409, detail="Only drafts can be deleted. Cancel it instead.")
        await RequestModel(conn).delete(request_id)


async def submit_request(conn, user: Dict[str, Any], request_id: str) -> Dict[str, Any]:
    """Send a draft (or a Request sent back) to Security, or straight to the marketplace."""
    model = RequestModel(conn)
    async with conn.transaction():
        request = await _own(conn, user, request_id)
        if request["status"] not in [s.value for s in EDITABLE_STATUSES]:
            raise HTTPException(status_code=409, detail="This Request has already been sent.")
        if past_deadline(request):
            raise HTTPException(status_code=422, detail="The deadline has passed. Choose a new one first.")
        author, org = await _check_author(conn, user, str(request["organisation_id"]) if request["organisation_id"] else None)

        corporate = is_corporate(author, org)
        check = needs_security_check(request, corporate)
        status = "pending_security_check" if check else "open"
        now = _now()
        await model.set_status(
            request_id, status,
            submitted_at=now, opened_at=None if check else now,
            trust_label=trust_label_for(author, org, corporate), is_sponsored=corporate,
        )
        updated = await model.get(request_id)
        await model.log_demand(updated, "submitted", request["status"], status)
        # Possible medical advice or side effects go to the VOCHE Team's queue; the Request isn't held
        await flag_text(
            conn, "request", request_id,
            updated["title"], updated["description"], updated.get("offer_summary"), updated.get("compensation_details"),
        )

    if check:
        await tell_admins(conn, NotificationType.REQUEST_UPDATE, {
            "title": "New Request to check",
            "message": f"\"{updated['title']}\" is waiting for the Security check.",
            "link": "/admin?tab=requests",
        }, include_security=True)
    return updated


async def cancel_request(conn, user: Dict[str, Any], request_id: str) -> Dict[str, Any]:
    model = RequestModel(conn)
    async with conn.transaction():
        request = await _own(conn, user, request_id)
        if request["status"] in [s.value for s in FINAL_STATUSES]:
            raise HTTPException(status_code=409, detail="This Request has already ended.")
        await model.set_status(request_id, "cancelled", closed_at=_now())
        declined = await ResponseModel(conn).decline_waiting(request_id)
        matched = [str(p["id"]) for p in await ResponseModel(conn).matched_people(request_id)]
        updated = await model.get(request_id)
        await model.log_demand(updated, "cancelled", request["status"], "cancelled")

    for user_id in declined + matched:
        await tell_user(conn, user_id, NotificationType.REQUEST_UPDATE, {
            "title": "A Request you answered was cancelled",
            "message": f"The author cancelled \"{updated['title']}\", so it no longer needs answers.",
            "link": f"/requests/{request_id}",
        })
    return updated


async def close_request(conn, user: Dict[str, Any], request_id: str) -> Dict[str, Any]:
    """The author stops taking answers."""
    async with conn.transaction():
        request = await _own(conn, user, request_id)
        if request["status"] not in LISTED:
            raise HTTPException(status_code=409, detail="Only Requests on the marketplace can be closed.")
        updated, declined = await close(conn, request, "closed_by_author")
    await after_close(conn, updated, declined, "closed_by_author")
    return updated


async def close(conn, request: Dict[str, Any], event: str) -> Tuple[Dict[str, Any], list]:
    """Close a Request inside the caller's transaction. Answers still waiting are not chosen.
    Returns the Request and who answered those, for after_close once the transaction is done."""
    model = RequestModel(conn)
    await model.set_status(str(request["id"]), "closed", closed_at=_now())
    declined = await ResponseModel(conn).decline_waiting(request["id"])
    updated = await model.get(str(request["id"]))
    await model.log_demand(updated, event, request["status"], "closed")
    return updated, declined


# What the author hears when a Request closes without them closing it
_CLOSED_FOR_AUTHOR = {
    "deadline_passed": ("Your Request has closed",
                        "The deadline of \"{title}\" has passed, so it no longer takes answers."),
    "all_matched": ("All places are filled",
                    "Everyone \"{title}\" needed has been matched, so it has closed."),
}


async def after_close(conn, request: Dict[str, Any], declined: list, event: str) -> None:
    """Tell the author (unless they closed it), the people matched (time to rate) and the people
    whose answers were not chosen."""
    title, link = request["title"], f"/requests/{request['id']}"
    matched = await ResponseModel(conn).matched_people(request["id"])
    if event in _CLOSED_FOR_AUTHOR:
        subject, message = _CLOSED_FOR_AUTHOR[event]
        message = message.format(title=title)
        if matched:
            message += " Rate the people you were matched with."
        await tell_user(conn, request["posted_by_user_id"], NotificationType.REQUEST_UPDATE,
                        {"title": subject, "message": message, "link": link})
    for person in matched:
        await tell_user(conn, person["id"], NotificationType.REQUEST_UPDATE, {
            "title": "Time to give feedback",
            "message": f"\"{title}\" has closed. Rate how it went with its author.",
            "link": link,
        })
    for user_id in declined:
        await tell_user(conn, user_id, NotificationType.REQUEST_UPDATE, {
            "title": "A Request you answered has closed",
            "message": f"\"{title}\" has closed and your answer wasn't chosen this time. Thank you for answering.",
            "link": link,
        })


async def close_expired_requests(conn) -> int:
    """Close the Requests whose deadline has passed, and tell their authors. Returns how many."""
    closed = 0
    for request_id in await RequestModel(conn).past_deadline():
        async with conn.transaction():
            request = await RequestModel(conn).lock(request_id)
            if not request or request["status"] not in LISTED or not past_deadline(request):
                continue
            updated, declined = await close(conn, request, "deadline_passed")
        closed += 1
        await after_close(conn, updated, declined, "deadline_passed")
    return closed


# ----------------------------------------------------------------------
# Security
# ----------------------------------------------------------------------
REVIEW_RESULT = {
    ReviewDecision.approve: ("open", "approved", "Your Request is on the marketplace",
                             "\"{title}\" passed the Security check and is now open to answers."),
    ReviewDecision.changes_requested: ("changes_requested", "changes_requested", "Your Request needs changes",
                                       "The VOCHE Team asks for changes to \"{title}\". Their note: {note}"),
    ReviewDecision.reject: ("rejected", "rejected", "Your Request was not approved",
                            "The VOCHE Team did not approve \"{title}\". Their note: {note}"),
}


async def review_request(conn, reviewer: Dict[str, Any], request_id: str, decision: ReviewDecision, note: str) -> Dict[str, Any]:
    """Security's decision, with a written note (fair pay included) that the author sees."""
    model = RequestModel(conn)
    status, action, title, message = REVIEW_RESULT[decision]
    async with conn.transaction():
        request = await model.lock(request_id)
        if not request:
            raise HTTPException(status_code=404, detail=_NOT_FOUND)
        if request["status"] != "pending_security_check":
            raise HTTPException(status_code=409, detail="This Request is not waiting for the Security check.")
        now = _now()
        await model.set_status(
            request_id, status,
            security_reviewed_by=reviewer["id"], security_reviewed_at=now, security_note=note,
            opened_at=now if status == "open" else None,
            closed_at=now if status == "rejected" else None,
        )
        updated = await model.get(request_id)
        await model.log_demand(updated, f"security_{action}", "pending_security_check", status)
        await AuditService(conn).log_action(
            user_id=str(reviewer["id"]), action=f"request.{action}", target_type="request", target_id=request_id,
            metadata={"title": updated["title"], "note": note, "author_id": str(updated["posted_by_user_id"])},
        )

    await tell_user(conn, updated["posted_by_user_id"], NotificationType.REQUEST_UPDATE, {
        "title": title,
        "message": message.format(title=updated["title"], note=note),
        "link": f"/requests/{request_id}",
    })
    return updated


# ----------------------------------------------------------------------
# Demand numbers for the VOCHE Team
# ----------------------------------------------------------------------
async def demand_numbers(conn, days: int) -> Dict[str, Any]:
    """Counts from the anonymous demand log: what kinds of Requests, for whom and where, and how
    many get answered and matched. Every type is listed, with zeros, so the numbers line up."""
    from app.models.request_model import DemandModel

    raw = await DemandModel(conn).numbers(days)
    totals = raw["totals"]
    posted = totals["posted"]
    per_type = {row["request_type"]: row for row in raw["by_type"]}
    zero = {"posted": 0, "opened": 0, "answers": 0, "with_a_match": 0}
    return {
        "days": days,
        "open_now": raw["open_now"],
        "waiting_for_review": raw["waiting_for_review"],
        "totals": {key: totals[key] for key in (
            "posted", "opened", "answers", "with_a_match", "closed", "feedback_completed", "cancelled",
            "rejected", "changes_requested",
        )},
        "paid_share": round(totals["posted_paid"] / posted, 3) if posted else None,
        "sponsored_share": round(totals["posted_sponsored"] / posted, 3) if posted else None,
        "median_hours_to_first_answer": round(raw["median_hours"], 1) if raw["median_hours"] is not None else None,
        "by_type": [
            {"request_type": t.value, **{k: (per_type.get(t.value) or zero)[k] for k in zero}}
            for t in RequestType
        ],
        "by_audience": raw["by_audience"],
        "top_places": raw["top_places"],
    }
