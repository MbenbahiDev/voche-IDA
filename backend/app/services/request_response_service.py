"""
Answers to Requests, matches, the VOCHE Team's suggestions and the two-way ratings (step 4b).

- An answer is a short message, with optional availability and up to 3 files (kept private).
- The author shortlists, matches or declines answers. Once as many people are matched as the
  Request needs, it closes. Unmatching puts the place back.
- The responder can withdraw while the Request is on the marketplace.
- Enablers (Security and Admin) can point the author to a good answer.
- Once a Request has closed, the author and each matched person rate each other (1 to 5).
  When every rating is in, the Request is feedback_completed.

Every change of status goes to the anonymous demand log, like the rest of the marketplace.
"""
import logging
import os
import uuid
from dataclasses import asdict
from typing import Any, Dict, List, Optional, Tuple

from asyncpg.exceptions import UniqueViolationError
from fastapi import HTTPException, UploadFile

from app.core.roles import is_security
from app.core.trust import person_trust_label
from app.models.request_model import LISTED, WAITING, FeedbackModel, RequestModel, ResponseModel
from app.schemas.notification import NotificationType
from app.schemas.request import FeedbackCreate, ResponseDecision
from app.services import request_service as requests
from app.services import storage_service
from app.services.approval_service import tell_user
from app.services.audit_service import AuditService
from app.services.verification_service import CONTENT_TYPES, MAX_LICENCE_BYTES, detect_licence_type

logger = logging.getLogger(__name__)

PITCH_MIN, PITCH_MAX = 20, 5000
AVAILABILITY_MAX = 1000
MAX_FILES = 3
MAX_FILE_BYTES = MAX_LICENCE_BYTES  # 5 MB, PDF or image, like verification documents

_ANSWER_NOT_FOUND = "Answer not found"


def _person(user_id: Any, name: Optional[str], user_type: Optional[str], verified: Optional[bool]) -> Optional[Dict[str, Any]]:
    if not user_id:
        return None
    return {"id": user_id, "display_name": name or "A member", "trust_label": person_trust_label(user_type, verified)}


def response_out(row: Dict[str, Any], files: List[Dict[str, Any]], as_responder: bool = False) -> Dict[str, Any]:
    """An answer as the viewer may see it. The responder doesn't see the author's shortlist,
    nor whether the VOCHE Team suggested them."""
    status = row["status"]
    if as_responder and status == "shortlisted":
        status = "submitted"
    return {
        "id": row["id"],
        "request_id": row["request_id"],
        "responder": _person(row.get("responder_user_id"), row.get("responder_name"),
                             row.get("responder_type"), row.get("responder_verified")),
        "pitch_text": row["pitch_text"],
        "availability": row["availability"],
        "status": status,
        "suggested_by_voche_team": bool(row.get("suggested_by_enabler_id")) and not as_responder,
        "files": files,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


async def _out(conn, response_id: str, as_responder: bool = False) -> Dict[str, Any]:
    model = ResponseModel(conn)
    row = await model.get(response_id)
    files = await model.files_for([row["id"]])
    return response_out(row, files[str(row["id"])], as_responder)


async def _notify(conn, user_id: Any, title: str, message: str, request_id: Any) -> None:
    await tell_user(conn, user_id, NotificationType.REQUEST_UPDATE,
                    {"title": title, "message": message, "link": f"/requests/{request_id}"})


# ----------------------------------------------------------------------
# Keeping the Request's status in step with its answers
# ----------------------------------------------------------------------
async def refresh_status(conn, request: Dict[str, Any]) -> Tuple[Dict[str, Any], Optional[list]]:
    """Inside the caller's transaction: open -> responses_received -> matched, and back again when
    answers are withdrawn or unmatched. Once every place is filled the Request closes.
    Returns the Request and, if it just closed, who to tell (for requests.after_close)."""
    if request["status"] not in LISTED:
        return request, None
    counts = await ResponseModel(conn).counts(request["id"])
    if counts["matched"] >= request["participants_needed"]:
        return await requests.close(conn, request, "all_matched")

    if counts["matched"] > 0:
        target, event = "matched", "matched"
    elif counts["active"] > 0:
        target = "responses_received"
        event = "first_response" if request["status"] == "open" else "unmatched"
    else:
        target, event = "open", "reopened"
    if target == request["status"]:
        return request, None

    model = RequestModel(conn)
    await model.set_status(str(request["id"]), target)
    updated = await model.get(str(request["id"]))
    await model.log_demand(updated, event, request["status"], target)
    return updated, None


# ----------------------------------------------------------------------
# Answering
# ----------------------------------------------------------------------
def _file_name(original: Optional[str], file_type: str) -> str:
    """A safe name to show and download under: no folders, no odd characters, the real extension."""
    base = os.path.basename((original or "").replace("\\", "/")).strip()
    stem = base.rsplit(".", 1)[0] if "." in base else base
    stem = "".join(ch for ch in stem if ch.isprintable() and ch not in '<>:"/\\|?*').strip()[:100]
    return f"{stem or 'attachment'}.{file_type}"


async def _read_files(files: Optional[List[UploadFile]]) -> List[Tuple[bytes, str, str]]:
    """Check every file before anything is saved: at most 3, 5 MB each, PDF or image."""
    uploads = [f for f in (files or []) if f is not None and (f.filename or "").strip()]
    if len(uploads) > MAX_FILES:
        raise HTTPException(status_code=400, detail=f"Attach at most {MAX_FILES} files.")
    checked = []
    for upload in uploads:
        data = await upload.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            raise HTTPException(status_code=400, detail="Each file must be 5 MB or less.")
        file_type = detect_licence_type(data)
        if not file_type:
            raise HTTPException(status_code=400, detail="Files must be PDF, JPG, PNG or WEBP.")
        checked.append((data, file_type, _file_name(upload.filename, file_type)))
    return checked


async def _delete_quietly(keys: List[str]) -> None:
    for key in keys:
        try:
            await storage_service.get_private_storage().delete(key)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"Could not delete answer file {key}: {e}")


async def respond(conn, user: Dict[str, Any], request_id: str, pitch_text: str,
                  availability: Optional[str], files: Optional[List[UploadFile]]) -> Dict[str, Any]:
    pitch = (pitch_text or "").strip()
    if len(pitch) < PITCH_MIN:
        raise HTTPException(status_code=422, detail="Write at least 20 characters about what you can bring.")
    if len(pitch) > PITCH_MAX:
        raise HTTPException(status_code=422, detail="Keep your answer under 5000 characters.")
    availability = (availability or "").strip() or None
    if availability and len(availability) > AVAILABILITY_MAX:
        raise HTTPException(status_code=422, detail="Keep your availability under 1000 characters.")

    request = await requests.get_visible(conn, user, request_id)
    blocked = await requests.respond_check(conn, user, request)
    if blocked:
        raise HTTPException(status_code=403, detail=blocked)
    uploads = await _read_files(files)

    keys: List[str] = []
    try:
        stored = []
        for data, file_type, name in uploads:
            key = await storage_service.get_private_storage().save(
                f"requests/{request['id']}/{uuid.uuid4().hex}.{file_type}", data, CONTENT_TYPES[file_type],
            )
            keys.append(key)
            stored.append((key, name, CONTENT_TYPES[file_type], len(data)))

        model = ResponseModel(conn)
        async with conn.transaction():
            # Checked again under the lock: two answers can't take the last place, or arrive after it closed
            await RequestModel(conn).lock(request_id)
            request = await RequestModel(conn).get(request_id)
            blocked = await requests.respond_check(conn, user, request)
            if blocked:
                raise HTTPException(status_code=403, detail=blocked)
            try:
                response_id = await model.create(request_id, str(user["id"]), pitch, availability)
            except UniqueViolationError:
                raise HTTPException(status_code=403, detail="You have already answered.")
            for key, name, content_type, size in stored:
                await model.add_file(response_id, key, name, content_type, size)
            await RequestModel(conn).log_demand(request, "response_submitted", request["status"], request["status"])
            await refresh_status(conn, request)
    except Exception:
        await _delete_quietly(keys)
        raise

    name = await conn.fetchval("SELECT display_name FROM users WHERE id = $1", user["id"])
    await _notify(conn, request["posted_by_user_id"], "New answer to your Request",
                  f"{name or 'A member'} answered \"{request['title']}\".", request_id)
    return await _out(conn, response_id, as_responder=True)


async def withdraw(conn, user: Dict[str, Any], request_id: str, response_id: str) -> Dict[str, Any]:
    """The responder takes their answer back while the Request is on the marketplace.
    A matched place opens again."""
    async with conn.transaction():
        request = await RequestModel(conn).lock(request_id)
        response = await ResponseModel(conn).lock(response_id)
        if (not request or not response or str(response["request_id"]) != str(request["id"])
                or str(response["responder_user_id"]) != str(user["id"])):
            raise HTTPException(status_code=404, detail=_ANSWER_NOT_FOUND)
        if response["status"] == "withdrawn":
            raise HTTPException(status_code=409, detail="You have already withdrawn this answer.")
        if response["status"] == "declined":
            raise HTTPException(status_code=409, detail="This answer was not chosen, so there is nothing to withdraw.")
        if request["status"] not in LISTED:
            raise HTTPException(status_code=409, detail="This Request has ended, so the answer can't be withdrawn.")
        was_matched = response["status"] == "matched"
        await ResponseModel(conn).set_status(response_id, "withdrawn")
        current = await RequestModel(conn).get(request_id)
        await RequestModel(conn).log_demand(current, "response_withdrawn", current["status"], current["status"])
        await refresh_status(conn, current)

    name = await conn.fetchval("SELECT display_name FROM users WHERE id = $1", user["id"])
    message = f"{name or 'A member'} withdrew their answer to \"{request['title']}\"."
    if was_matched:
        message += " Their place is open again."
    await _notify(conn, request["posted_by_user_id"], "An answer was withdrawn", message, request_id)
    return await _out(conn, response_id, as_responder=True)


# ----------------------------------------------------------------------
# The author's choices
# ----------------------------------------------------------------------
# decision: (statuses it can start from, status it leads to)
_DECISIONS = {
    ResponseDecision.shortlist: (("submitted",), "shortlisted"),
    ResponseDecision.match: (WAITING, "matched"),
    ResponseDecision.unmatch: (("matched",), "shortlisted"),
    ResponseDecision.decline: (WAITING, "declined"),
}


async def decide(conn, user: Dict[str, Any], request_id: str, response_id: str,
                 decision: ResponseDecision) -> Dict[str, Any]:
    allowed_from, target = _DECISIONS[decision]
    async with conn.transaction():
        request = await requests._own(conn, user, request_id)  # locked, and 404 for anyone but the author
        response = await ResponseModel(conn).lock(response_id)
        if not response or str(response["request_id"]) != str(request["id"]):
            raise HTTPException(status_code=404, detail=_ANSWER_NOT_FOUND)
        if request["status"] not in LISTED:
            raise HTTPException(status_code=409, detail="This Request is no longer on the marketplace.")
        if response["status"] not in allowed_from:
            raise HTTPException(status_code=409, detail=f"This answer can't be {target.replace('_', ' ')} now.")

        if decision == ResponseDecision.match:
            if requests.past_deadline(request):
                raise HTTPException(status_code=409, detail="The deadline has passed.")
            # A company whose verification was revoked can't take anyone on
            await requests._check_author(conn, user, str(request["organisation_id"]) if request["organisation_id"] else None)
            if (await ResponseModel(conn).counts(request_id))["matched"] >= request["participants_needed"]:
                raise HTTPException(status_code=409, detail="All places are already filled.")

        await ResponseModel(conn).set_status(response_id, target)
        updated, declined = await refresh_status(conn, await RequestModel(conn).get(request_id))

    title = request["title"]
    if decision == ResponseDecision.match:
        await _notify(conn, response["responder_user_id"], "You've been matched",
                      f"The author of \"{title}\" chose your answer.", request_id)
    elif decision == ResponseDecision.decline:
        await _notify(conn, response["responder_user_id"], "Your answer wasn't chosen",
                      f"The author of \"{title}\" chose other answers this time. Thank you for answering.", request_id)
    elif decision == ResponseDecision.unmatch:
        await _notify(conn, response["responder_user_id"], "Your match was undone",
                      f"The author of \"{title}\" undid your match.", request_id)
    if declined is not None:
        await requests.after_close(conn, updated, declined, "all_matched")
    return await _out(conn, response_id)


# ----------------------------------------------------------------------
# Enablers: the VOCHE Team points the author to a good answer
# ----------------------------------------------------------------------
async def suggest(conn, enabler: Dict[str, Any], request_id: str, response_id: str) -> Dict[str, Any]:
    async with conn.transaction():
        request = await RequestModel(conn).lock(request_id)
        response = await ResponseModel(conn).lock(response_id)
        if not request or not response or str(response["request_id"]) != str(request["id"]):
            raise HTTPException(status_code=404, detail=_ANSWER_NOT_FOUND)
        if request["status"] not in LISTED:
            raise HTTPException(status_code=409, detail="This Request is no longer on the marketplace.")
        if response["status"] not in WAITING:
            raise HTTPException(status_code=409, detail="Only answers still waiting can be suggested.")
        if response["suggested_by_enabler_id"]:
            return await _out(conn, response_id)
        await ResponseModel(conn).set_suggested(response_id, enabler["id"])
        await AuditService(conn).log_action(
            user_id=str(enabler["id"]), action="request.answer_suggested", target_type="request",
            target_id=request_id, metadata={"title": request["title"], "response_id": response_id},
        )

    await _notify(conn, request["posted_by_user_id"], "The VOCHE Team suggests an answer",
                  f"Have a look at an answer the VOCHE Team picked out for \"{request['title']}\".", request_id)
    return await _out(conn, response_id)


# ----------------------------------------------------------------------
# Seeing answers and their files
# ----------------------------------------------------------------------
async def list_for_request(conn, user: Dict[str, Any], request_id: str) -> List[Dict[str, Any]]:
    """The author sees every answer still standing; the VOCHE Team also sees withdrawn ones."""
    request = await RequestModel(conn).get(request_id)
    staff = is_security(user)
    if not request or not (requests.is_author(user, request) or (staff and request["status"] != "draft")):
        raise HTTPException(status_code=404, detail=requests._NOT_FOUND)
    model = ResponseModel(conn)
    rows = await model.for_request(request_id, include_withdrawn=staff)
    files = await model.files_for([row["id"] for row in rows])
    return [response_out(row, files[str(row["id"])]) for row in rows]


async def mine(conn, user: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every answer the member gave, with the Request it answers."""
    model = ResponseModel(conn)
    rows = await model.by_responder(str(user["id"]))
    files = await model.files_for([row["id"] for row in rows])
    items = []
    for row in rows:
        item = response_out(row, files[str(row["id"])], as_responder=True)
        item["responder"] = None
        item["request"] = {
            "id": row["request_id"], "title": row["request_title"], "request_type": row["request_type"],
            "status": row["request_status"], "deadline_at": row["request_deadline_at"],
        }
        items.append(item)
    return items


async def file_link(conn, user: Dict[str, Any], request_id: str, response_id: str, file_id: str,
                    download: bool = False) -> Dict[str, Any]:
    """An expiring link to a file attached to an answer: for the responder, the VOCHE Team, and the
    author while the answer stands."""
    request = await RequestModel(conn).get(request_id)
    response = await ResponseModel(conn).get(response_id)
    if not request or not response or str(response["request_id"]) != str(request["id"]):
        raise HTTPException(status_code=404, detail="File not found")
    is_responder = str(response["responder_user_id"]) == str(user["id"])
    author_may = requests.is_author(user, request) and response["status"] != "withdrawn"
    if not (is_responder or author_may or is_security(user)):
        raise HTTPException(status_code=404, detail="File not found")
    item = await ResponseModel(conn).file(response_id, file_id)
    if not item:
        raise HTTPException(status_code=404, detail="File not found")
    link = await storage_service.private_link(item["file_key"], file_name=item["file_name"],
                                              content_type=item["content_type"], download=download)
    if link is None:
        raise HTTPException(status_code=404, detail="File not found")
    if not (is_responder or author_may):
        await AuditService(conn).log_team_file_access(
            user, "request_answer_file", "request", request_id, owner_id=response["responder_user_id"],
            details={"response_id": str(response_id), "file_id": str(file_id)},
        )
    return asdict(link)


# ----------------------------------------------------------------------
# Ratings
# ----------------------------------------------------------------------
async def _sides(conn, request: Dict[str, Any]) -> Tuple[Optional[str], List[Dict[str, Any]]]:
    author = str(request["posted_by_user_id"]) if request.get("posted_by_user_id") else None
    return author, await ResponseModel(conn).matched_people(request["id"])


async def feedback_summary(conn, user: Dict[str, Any], request_id: str) -> Dict[str, Any]:
    request = await RequestModel(conn).get(request_id)
    if not request:
        raise HTTPException(status_code=404, detail=requests._NOT_FOUND)
    me = str(user["id"])
    author, matched = await _sides(conn, request)
    matched_ids = {str(p["id"]) for p in matched}
    sees_all = me == author or is_security(user)
    if not (sees_all or me in matched_ids):
        raise HTTPException(status_code=404, detail=requests._NOT_FOUND)

    rows = await FeedbackModel(conn).for_request(request_id)
    items = [
        {
            "id": row["id"],
            "from_user": _person(row["from_user_id"], row["from_name"], row["from_type"], row["from_verified"]),
            "to_user": _person(row["to_user_id"], row["to_name"], row["to_type"], row["to_verified"]),
            "rating": row["rating"],
            "comment": row["comment"],
            "created_at": row["created_at"],
        }
        for row in rows
        if sees_all or me in (str(row["from_user_id"]), str(row["to_user_id"]))
    ]

    to_rate: List[Dict[str, Any]] = []
    if request["status"] == "closed":
        given = await FeedbackModel(conn).pairs(request_id)
        if me == author:
            to_rate = [_person(p["id"], p["display_name"], p["user_type"], p["is_verified"])
                       for p in matched if (me, str(p["id"])) not in given]
        elif me in matched_ids and author and (me, author) not in given:
            to_rate = [_person(request["posted_by_user_id"], request.get("poster_name"),
                               request.get("poster_type"), request.get("poster_verified"))]
    return {"items": items, "to_rate": to_rate}


async def give_feedback(conn, user: Dict[str, Any], request_id: str, data: FeedbackCreate) -> Dict[str, Any]:
    """The author rates each person they were matched with, and each of them rates the author."""
    me, to = str(user["id"]), str(data.to_user_id)
    async with conn.transaction():
        request = await RequestModel(conn).lock(request_id)
        if not request:
            raise HTTPException(status_code=404, detail=requests._NOT_FOUND)
        author, matched = await _sides(conn, request)
        matched_ids = {str(p["id"]) for p in matched}
        if me != author and me not in matched_ids:
            raise HTTPException(status_code=404, detail=requests._NOT_FOUND)
        if request["status"] == "feedback_completed":
            raise HTTPException(status_code=409, detail="Every rating for this Request is already in.")
        if request["status"] != "closed":
            raise HTTPException(status_code=409, detail="You can rate once the Request has closed.")
        if me == author and to not in matched_ids:
            raise HTTPException(status_code=422, detail="You can only rate the people you were matched with.")
        if me != author and to != author:
            raise HTTPException(status_code=422, detail="You can only rate the author of this Request.")

        if not await FeedbackModel(conn).add(request_id, me, to, data.rating, data.comment):
            raise HTTPException(status_code=409, detail="You have already rated this person.")

        expected = {(author, m) for m in matched_ids} | {(m, author) for m in matched_ids}
        if expected and expected <= await FeedbackModel(conn).pairs(request_id):
            await RequestModel(conn).set_status(request_id, "feedback_completed")
            current = await RequestModel(conn).get(request_id)
            await RequestModel(conn).log_demand(current, "feedback_completed", "closed", "feedback_completed")

    name = await conn.fetchval("SELECT display_name FROM users WHERE id = $1", user["id"])
    await _notify(conn, to, "You have new feedback",
                  f"{name or 'A member'} rated you {data.rating}/5 for \"{request['title']}\".", request_id)
    return await feedback_summary(conn, user, request_id)
