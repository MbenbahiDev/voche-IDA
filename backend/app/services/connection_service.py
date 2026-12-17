"""
Connections and blocks (milestone 2.3). Who may ask whom is in messaging_rules.py.

- Asking someone who already asked you accepts their request.
- Someone who declined you can't be asked again by you; they can still ask you later.
- Blocking removes any connection between the two, and stops requests and messages both ways.
  The blocked person isn't told.
"""
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from app.core.trust import person_trust_label
from app.models.connection_model import ConnectionModel
from app.schemas.notification import NotificationType
from app.services import messaging_rules as rules
from app.services.approval_service import tell_user

_NOT_FOUND = "Connection not found"
CONNECTIONS_LINK = "/messages?tab=connections"


def person_out(user_id: Any, name: Optional[str], user_type: Optional[str], verified: Optional[bool]) -> Dict[str, Any]:
    return {"id": user_id, "display_name": name or "A member", "user_type": user_type,
            "trust_label": person_trust_label(user_type, verified)}


def connection_out(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "person": person_out(row["other_id"], row["other_name"], row["other_type"], row["other_verified"]),
        "status": row["status"],
        "direction": row["direction"],
        "created_at": row["created_at"],
        "responded_at": row["responded_at"],
    }


async def _out(conn, me: Dict[str, Any], connection_id: str) -> Dict[str, Any]:
    return connection_out(await ConnectionModel(conn).one_for_user(str(me["id"]), connection_id))


async def _name(conn, user_id: Any) -> str:
    return await conn.fetchval("SELECT display_name FROM users WHERE id = $1", user_id) or "A member"


async def _tell(conn, user_id: Any, title: str, message: str) -> None:
    await tell_user(conn, user_id, NotificationType.CONNECTION_UPDATE,
                    {"title": title, "message": message, "link": CONNECTIONS_LINK})


# ----------------------------------------------------------------------
# Connections
# ----------------------------------------------------------------------
async def ask(conn, user: Dict[str, Any], other_id: str) -> Dict[str, Any]:
    me = await rules.person(conn, user["id"])
    other = await rules.person(conn, other_id)
    if not other:
        raise HTTPException(status_code=404, detail="Person not found")
    refusal = await rules.connect_refusal(conn, me, other)
    if refusal:
        raise HTTPException(status_code=403, detail=refusal)

    model = ConnectionModel(conn)
    accepted = False
    async with conn.transaction():
        existing = await model.between(me["id"], other["id"], lock=True)
        mine = existing and str(existing["requester_id"]) == str(me["id"])
        if existing and existing["status"] == "accepted":
            raise HTTPException(status_code=409, detail="You're already connected.")
        if existing and existing["status"] == "pending" and mine:
            raise HTTPException(status_code=409, detail="You've already asked. They haven't answered yet.")
        if existing and existing["status"] == "declined" and mine:
            raise HTTPException(status_code=409, detail="This person didn't accept your request, so you can't ask again.")
        if existing and existing["status"] == "pending":
            # They asked me first: asking back accepts it
            await model.set_status(str(existing["id"]), "accepted")
            connection_id, accepted = str(existing["id"]), True
        else:
            connection_id = await model.ask(me["id"], other["id"])

    name = await _name(conn, me["id"])
    if accepted:
        await _tell(conn, other["id"], "Connection accepted", f"{name} accepted your connection request.")
    else:
        await _tell(conn, other["id"], "New connection request", f"{name} would like to connect with you.")
    return await _out(conn, user, connection_id)


async def answer(conn, user: Dict[str, Any], connection_id: str, accept: bool) -> Dict[str, Any]:
    """The person who was asked accepts or declines."""
    model = ConnectionModel(conn)
    async with conn.transaction():
        row = await model.get(connection_id, lock=True)
        if not row or str(row["addressee_id"]) != str(user["id"]):
            raise HTTPException(status_code=404, detail=_NOT_FOUND)
        if row["status"] != "pending":
            raise HTTPException(status_code=409, detail="This request has already been answered.")
        other = await rules.person(conn, row["requester_id"])
        if accept and (not other or await rules.blocked_between(conn, user["id"], row["requester_id"])):
            raise HTTPException(status_code=403, detail=rules.NOT_FOR_YOU)
        await model.set_status(connection_id, "accepted" if accept else "declined")

    if accept:
        await _tell(conn, row["requester_id"], "Connection accepted",
                    f"{await _name(conn, user['id'])} accepted your connection request.")
    return await _out(conn, user, connection_id)


async def remove(conn, user: Dict[str, Any], connection_id: str) -> None:
    """End a connection, or take back a request that hasn't been answered. Nobody is told."""
    model = ConnectionModel(conn)
    async with conn.transaction():
        row = await model.get(connection_id, lock=True)
        me = str(user["id"])
        if not row or me not in (str(row["requester_id"]), str(row["addressee_id"])):
            raise HTTPException(status_code=404, detail=_NOT_FOUND)
        if row["status"] == "pending" and str(row["requester_id"]) != me:
            raise HTTPException(status_code=409, detail="Decline the request instead.")
        if row["status"] == "declined":
            raise HTTPException(status_code=409, detail="There is no connection to remove.")
        await model.delete(connection_id)


async def connections(conn, user: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [connection_out(row) for row in await ConnectionModel(conn).for_user(str(user["id"]), ["accepted"])]


async def pending(conn, user: Dict[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
    rows = await ConnectionModel(conn).for_user(str(user["id"]), ["pending"])
    return {
        "incoming": [connection_out(r) for r in rows if r["direction"] == "incoming"],
        "outgoing": [connection_out(r) for r in rows if r["direction"] == "outgoing"],
    }


# ----------------------------------------------------------------------
# Blocks
# ----------------------------------------------------------------------
async def block(conn, user: Dict[str, Any], other_id: str) -> None:
    if str(other_id) == str(user["id"]):
        raise HTTPException(status_code=422, detail="You can't block yourself.")
    if not await conn.fetchval("SELECT 1 FROM users WHERE id = $1 AND status <> 'deleted'", other_id):
        raise HTTPException(status_code=404, detail="Person not found")
    model = ConnectionModel(conn)
    async with conn.transaction():
        await model.block(user["id"], other_id)
        await model.delete_between(user["id"], other_id)


async def unblock(conn, user: Dict[str, Any], other_id: str) -> None:
    if not await ConnectionModel(conn).unblock(user["id"], other_id):
        raise HTTPException(status_code=404, detail="You haven't blocked this person.")


async def blocked(conn, user: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [
        {"person": person_out(r["id"], r["display_name"], r["user_type"], r["is_verified"]), "blocked_at": r["blocked_at"]}
        for r in await ConnectionModel(conn).blocked_by(str(user["id"]))
    ]


# ----------------------------------------------------------------------
# Who can message me, and where I stand with someone
# ----------------------------------------------------------------------
async def settings(conn, user: Dict[str, Any]) -> Dict[str, Any]:
    return {"message_permission": await conn.fetchval("SELECT message_permission FROM users WHERE id = $1", user["id"])}


async def save_settings(conn, user: Dict[str, Any], permission: str) -> Dict[str, Any]:
    await conn.execute("UPDATE users SET message_permission = $2, updated_at = NOW() WHERE id = $1", user["id"], permission)
    return {"message_permission": permission}


async def relationship(conn, user: Dict[str, Any], other_id: str, request_id: Optional[str] = None) -> Dict[str, Any]:
    me = await rules.person(conn, user["id"])
    other = await rules.person(conn, other_id)
    if not other or not me:
        raise HTTPException(status_code=404, detail="Person not found")
    row = await ConnectionModel(conn).between(me["id"], other["id"])
    if not row or row["status"] == "declined":
        state = "none"
    elif row["status"] == "accepted":
        state = "accepted"
    else:
        state = "pending_outgoing" if str(row["requester_id"]) == str(me["id"]) else "pending_incoming"

    connect_refusal = None
    if state == "none":
        connect_refusal = await rules.connect_refusal(conn, me, other)
        if not connect_refusal and row and row["status"] == "declined" and str(row["requester_id"]) == str(me["id"]):
            connect_refusal = "This person didn't accept your request."
    message_refusal = await rules.message_refusal(conn, me, other, request_id)
    return {
        "person": person_out(other["id"], other["display_name"], other["user_type"], other["is_verified"]),
        "connection": state,
        "connection_id": row["id"] if row and state != "none" else None,
        "blocked_by_me": await ConnectionModel(conn).has_blocked(me["id"], other["id"]),
        "can_connect": state == "none" and connect_refusal is None,
        "connect_refusal": connect_refusal if state == "none" else None,
        "can_message": message_refusal is None,
        "message_refusal": message_refusal,
    }
