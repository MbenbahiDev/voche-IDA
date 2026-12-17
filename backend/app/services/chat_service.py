"""
Chats and messages (milestone 2.3, step 5b). Who may contact whom is in messaging_rules.py.

- A direct chat is two people: one per pair, or one per pair and Request when it is about a Request.
  Starting one checks the other person's message_permission; writing in it later checks blocks, the
  company gate and the company–patient firewall each time.
- A group chat belongs to a Request: its author runs it and can add people who answered the Request,
  up to 50 people in all. A company and a patient or caregiver can only be in the same group when the
  company posted the Request and the VOCHE Team approved it.
- Messages are text only (up to 4000 characters). The sender can delete one; nobody can edit.
- New messages reach the other members' open tabs straight away (live events, through Redis when
  there is more than one instance); unread counts keep the rest in step.
"""
import logging
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from app.models.chat_model import ChatModel
from app.models.request_model import RequestModel
from app.schemas.messaging import MAX_GROUP, MAX_MESSAGE
from app.services import messaging_rules as rules
from app.services.connection_manager import manager as live
from app.services.connection_service import person_out

logger = logging.getLogger(__name__)

RATE_MESSAGES, RATE_SECONDS = 30, 60          # at most 30 messages a minute
MAX_NEW_CHATS_PER_DAY = 30
_NOT_FOUND = "Chat not found"
GROUP_CLOSED = "This Request was cancelled or refused, so its group chat is closed."
NOT_ADDABLE = ("Some of these people can't be added: everyone in a group chat must have answered the Request, "
               "and companies can only be with patients or caregivers in a Request they posted.")


# ----------------------------------------------------------------------
# What the pages get
# ----------------------------------------------------------------------
def message_out(row: Dict[str, Any], viewer_id: Any) -> Dict[str, Any]:
    deleted = row["is_deleted"]
    return {
        "id": row["id"],
        "channel_id": row["channel_id"],
        "sender": person_out(row["sender_id"], row["sender_name"], row["sender_type"], row["sender_verified"])
        if row["sender_id"] else None,
        "body": None if deleted else row["body"],
        "is_deleted": deleted,
        "is_mine": str(row["sender_id"]) == str(viewer_id),
        "created_at": row["created_at"],
    }


def chat_out(row: Dict[str, Any], members: List[Dict[str, Any]], viewer_id: Any,
             send_refusal: Optional[str] = None, with_send: bool = False) -> Dict[str, Any]:
    last = None
    if row["last_id"]:
        last = {
            "body": None if row["last_deleted"] else row["last_body"],
            "is_deleted": row["last_deleted"],
            "is_mine": str(row["last_sender_id"]) == str(viewer_id),
            "created_at": row["last_created_at"],
        }
    out = {
        "id": row["id"],
        "channel_type": row["channel_type"],
        "title": row["title"],
        "request": {"id": row["request_id"], "title": row["request_title"], "status": row["request_status"]}
        if row["request_id"] else None,
        "members": [
            {"person": person_out(m["id"], m["display_name"], m["user_type"], m["is_verified"]),
             "role": m["role"], "joined_at": m["joined_at"]}
            for m in members
        ],
        "member_count": row["member_count"],
        "my_role": row["my_role"],
        "unread": row["unread"],
        "last_message": last,
        "created_at": row["created_at"],
        "last_message_at": row["last_message_at"],
    }
    if with_send:
        out["can_send"] = send_refusal is None
        out["send_refusal"] = send_refusal
    return out


async def _chat_row(conn, user: Dict[str, Any], channel_id: str) -> Dict[str, Any]:
    rows = await ChatModel(conn).for_member(str(user["id"]), channel_id)
    if not rows:
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    return rows[0]


async def send_refusal(conn, me: Dict[str, Any], chat: Dict[str, Any], members: List[Dict[str, Any]]) -> Optional[str]:
    """Why `me` can't write in this chat now, or None. Checked on every message."""
    if not await rules.company_ready(conn, me):
        return rules.COMPANY_FIRST
    if chat["channel_type"] == "group_chat":
        if chat["request_status"] not in rules.REQUEST_CONTACT_STATUSES:
            return GROUP_CLOSED
        return None

    other = next((m for m in members if str(m["id"]) != str(me["id"])), None)
    if not other or other["status"] in ("deleted", "suspended", "pending_deletion"):
        return "This person is no longer on VOCHE."
    if await rules.blocked_between(conn, me["id"], other["id"]):
        return rules.NOT_FOR_YOU
    if rules.firewall_applies(me, other):
        link = await rules.request_link(conn, me, other, chat["request_id"]) if chat["request_id"] else None
        if not link or not link["security_reviewed_at"]:
            return rules.FIREWALL
    return None


async def get_chat(conn, user: Dict[str, Any], channel_id: str) -> Dict[str, Any]:
    row = await _chat_row(conn, user, channel_id)
    members = (await ChatModel(conn).members([row["id"]]))[str(row["id"])]
    me = await rules.person(conn, user["id"])
    refusal = await send_refusal(conn, me, row, members) if me else rules.NOT_FOR_YOU
    return chat_out(row, members, user["id"], refusal, with_send=True)


async def list_chats(conn, user: Dict[str, Any]) -> List[Dict[str, Any]]:
    model = ChatModel(conn)
    rows = await model.for_member(str(user["id"]))
    members = await model.members([row["id"] for row in rows])
    return [chat_out(row, members[str(row["id"])], user["id"]) for row in rows]


async def unread(conn, user: Dict[str, Any]) -> Dict[str, int]:
    return await ChatModel(conn).unread_total(str(user["id"]))


# ----------------------------------------------------------------------
# Starting chats
# ----------------------------------------------------------------------
async def start_direct(conn, user: Dict[str, Any], other_id: str, request_id: Optional[str]) -> Dict[str, Any]:
    """Open the chat with someone (about a Request, if given), creating it the first time."""
    model = ChatModel(conn)
    me = await rules.person(conn, user["id"])
    other = await rules.person(conn, other_id)
    if not me or not other:
        raise HTTPException(status_code=404, detail="Person not found")
    existing = await model.find_direct(me["id"], other["id"], request_id)
    if existing:
        return await get_chat(conn, user, existing)

    refusal = await rules.message_refusal(conn, me, other, request_id)
    if refusal:
        raise HTTPException(status_code=403, detail=refusal)
    if await model.chats_started_today(me["id"]) >= MAX_NEW_CHATS_PER_DAY:
        raise HTTPException(status_code=429, detail="You've started a lot of chats today. Try again tomorrow.")
    async with conn.transaction():
        channel_id = await model.create_direct(me["id"], other["id"], request_id)
    return await get_chat(conn, user, channel_id)


async def _group_refusal(conn, request: Dict[str, Any], people: List[Dict[str, Any]], owner: Dict[str, Any]) -> bool:
    """True if these people can't all be in the Request's group chat."""
    answered = {str(row["responder_user_id"]) for row in await conn.fetch(
        "SELECT responder_user_id FROM request_responses WHERE request_id = $1 AND status <> 'withdrawn'",
        request["id"],
    )}
    for person in people:
        if str(person["id"]) == str(owner["id"]):
            continue
        if str(person["id"]) not in answered or await rules.blocked_between(conn, owner["id"], person["id"]):
            return True
    companies = [p for p in people if rules.is_company(p)]
    if any(rules.is_patient_side(p) for p in people) and companies:
        # Only the company that posted an approved Request can be with patients or caregivers
        if any(str(c["id"]) != str(owner["id"]) for c in companies) or not request["security_reviewed_at"]:
            return True
    return False


async def _people(conn, user_ids: List[Any]) -> List[Dict[str, Any]]:
    found = []
    for user_id in dict.fromkeys(str(u) for u in user_ids):
        person = await rules.person(conn, user_id)
        if not person:
            raise HTTPException(status_code=422, detail=NOT_ADDABLE)
        found.append(person)
    return found


async def create_group(conn, user: Dict[str, Any], request_id: str, title: Optional[str],
                       member_ids: List[Any]) -> Dict[str, Any]:
    request = await RequestModel(conn).get(request_id)
    if not request or str(request["posted_by_user_id"]) != str(user["id"]):
        raise HTTPException(status_code=404, detail="Request not found")
    if request["status"] not in rules.REQUEST_CONTACT_STATUSES:
        raise HTTPException(status_code=409, detail="Group chats are for Requests on the marketplace or closed normally.")
    owner = await rules.person(conn, user["id"])
    if not await rules.company_ready(conn, owner):
        raise HTTPException(status_code=403, detail=rules.COMPANY_FIRST)
    people = await _people(conn, [m for m in member_ids if str(m) != str(owner["id"])])
    if not people:
        raise HTTPException(status_code=422, detail="Add at least one person.")
    if await _group_refusal(conn, request, [owner, *people], owner):
        raise HTTPException(status_code=422, detail=NOT_ADDABLE)

    model = ChatModel(conn)
    async with conn.transaction():
        channel_id = await model.create_group(owner["id"], request_id, title or request["title"])
        await model.add_members(channel_id, [p["id"] for p in people])
    return await get_chat(conn, user, channel_id)


async def add_members(conn, user: Dict[str, Any], channel_id: str, member_ids: List[Any]) -> Dict[str, Any]:
    model = ChatModel(conn)
    async with conn.transaction():
        chat = await model.lock(channel_id)
        if not chat or chat["channel_type"] != "group_chat" or str(chat["created_by"]) != str(user["id"]) \
                or not await model.is_member(channel_id, user["id"]):
            raise HTTPException(status_code=404, detail=_NOT_FOUND)
        request = await RequestModel(conn).get(str(chat["request_id"])) if chat["request_id"] else None
        if not request or request["status"] not in rules.REQUEST_CONTACT_STATUSES:
            raise HTTPException(status_code=409, detail=GROUP_CLOSED)
        current = (await model.members([channel_id]))[channel_id]
        owner = await rules.person(conn, user["id"])
        new = [p for p in await _people(conn, member_ids) if str(p["id"]) not in {str(m["id"]) for m in current}]
        if len(current) + len(new) > MAX_GROUP:
            raise HTTPException(status_code=422, detail=f"A group chat can have at most {MAX_GROUP} people.")
        everyone = [owner, *[await rules.person(conn, m["id"]) or m for m in current], *new]
        if await _group_refusal(conn, request, everyone, owner):
            raise HTTPException(status_code=422, detail=NOT_ADDABLE)
        await model.add_members(channel_id, [p["id"] for p in new])
    return await get_chat(conn, user, channel_id)


async def remove_member(conn, user: Dict[str, Any], channel_id: str, member_id: str) -> None:
    """Leave a group chat, or (its owner) take someone out of it."""
    model = ChatModel(conn)
    chat = await _chat_row(conn, user, channel_id)
    me = str(user["id"])
    if chat["channel_type"] != "group_chat":
        raise HTTPException(status_code=409, detail="You can't leave a direct chat. Block the person to stop their messages.")
    if member_id == me and chat["my_role"] == "owner":
        raise HTTPException(status_code=409, detail="You run this group chat, so you can't leave it.")
    if member_id != me and chat["my_role"] != "owner":
        raise HTTPException(status_code=403, detail="Only the person who runs the group chat can take people out.")
    if not await model.remove_member(channel_id, member_id):
        raise HTTPException(status_code=404, detail="This person isn't in the chat.")


# ----------------------------------------------------------------------
# Messages
# ----------------------------------------------------------------------
async def messages(conn, user: Dict[str, Any], channel_id: str, before: Optional[str], limit: int) -> Dict[str, Any]:
    model = ChatModel(conn)
    if not await model.is_member(channel_id, user["id"]):
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    rows = await model.messages(channel_id, before, limit + 1)
    has_more = len(rows) > limit
    return {"data": [message_out(row, user["id"]) for row in rows[-limit:]], "has_more": has_more}


async def _push(members: List[Dict[str, Any]], build) -> None:
    """Send a live event to every member's open tabs. Never fails the caller."""
    try:
        await live.publish_many((str(m["id"]), build(m["id"])) for m in members)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Could not push a chat event: {e}")


async def send(conn, user: Dict[str, Any], channel_id: str, body: str) -> Dict[str, Any]:
    body = (body or "").strip()
    if not body or len(body) > MAX_MESSAGE:
        raise HTTPException(status_code=422, detail=f"A message has 1 to {MAX_MESSAGE} characters.")
    model = ChatModel(conn)
    chat = await _chat_row(conn, user, channel_id)
    members = (await model.members([chat["id"]]))[str(chat["id"])]
    me = await rules.person(conn, user["id"])
    if not me:
        raise HTTPException(status_code=403, detail=rules.NOT_FOR_YOU)
    refusal = await send_refusal(conn, me, chat, members)
    if refusal:
        raise HTTPException(status_code=403, detail=refusal)
    if await model.sent_recently(me["id"], RATE_SECONDS) >= RATE_MESSAGES:
        raise HTTPException(status_code=429, detail="You're sending messages very fast. Wait a moment.")

    async with conn.transaction():
        row = await model.add_message(channel_id, me["id"], body)
        await model.mark_read(channel_id, me["id"])

    await _push(members, lambda member_id: {
        "type": "chat_message", "channel_id": channel_id, "message": message_out(row, member_id),
    })
    return message_out(row, me["id"])


async def delete_message(conn, user: Dict[str, Any], channel_id: str, message_id: str) -> Dict[str, Any]:
    model = ChatModel(conn)
    row = await model.message(message_id)
    if not row or str(row["channel_id"]) != channel_id or str(row["sender_id"]) != str(user["id"]):
        raise HTTPException(status_code=404, detail="Message not found")
    if not await model.is_member(channel_id, user["id"]):
        raise HTTPException(status_code=404, detail="Message not found")
    if not row["is_deleted"]:
        await model.delete_message(message_id)
        members = (await model.members([channel_id]))[channel_id]
        await _push(members, lambda _: {"type": "chat_message_deleted", "channel_id": channel_id, "message_id": message_id})
    return message_out(await model.message(message_id), user["id"])


async def mark_read(conn, user: Dict[str, Any], channel_id: str) -> Dict[str, int]:
    model = ChatModel(conn)
    if not await model.is_member(channel_id, user["id"]):
        raise HTTPException(status_code=404, detail=_NOT_FOUND)
    await model.mark_read(channel_id, user["id"])
    return await model.unread_total(str(user["id"]))
