"""
Who may connect with, or message, whom (milestone 2.3). Connections and chats both ask here.

In order:
1. Nobody can contact someone who blocked them, or someone they blocked.
2. Industry accounts need their company account and company verified (the company gate, 3c).
3. The firewall: companies and patients or caregivers can never connect, and can only write to each
   other inside a Request the VOCHE Team approved: the company posted it and the patient or
   caregiver answered it. This is checked both ways.
4. A Request's author and the people who answered it can always write to each other about it.
5. Otherwise the other person's message_permission decides: everyone; same_community (people in the
   same organisation or working group, and connections); connections; nobody.

Refusals are worded so they never reveal that someone blocked you.
"""
from typing import Any, Dict, Optional

from app.services.company_gate import company_status

PERMISSIONS = ("everyone", "same_community", "connections", "nobody")

# A Request people can still be in touch about: on the marketplace, or ended normally
REQUEST_CONTACT_STATUSES = ("open", "responses_received", "matched", "closed", "feedback_completed")

FIREWALL = ("Companies and patients or caregivers can only be in touch through a Request "
            "the VOCHE Team approved.")
NOT_FOR_YOU = "You can't contact this person."
COMPANY_FIRST = "Your company account needs to be verified first."

_PERMISSION_REFUSALS = {
    "nobody": "This person doesn't take new messages.",
    "connections": "This person only takes messages from their connections.",
    "same_community": ("This person only takes messages from their connections and from people in "
                       "their organisations or working groups."),
}


async def person(conn, user_id: Any) -> Optional[Dict[str, Any]]:
    """Someone who can take part in messaging: an active account."""
    row = await conn.fetchrow(
        """
        SELECT id, display_name, user_type, audience, platform_role, is_verified, message_permission, status
        FROM users WHERE id = $1 AND status NOT IN ('deleted', 'suspended', 'pending_deletion')
        """,
        user_id,
    )
    return dict(row) if row else None


def is_company(user: Dict[str, Any]) -> bool:
    return user.get("user_type") == "industry"


def is_patient_side(user: Dict[str, Any]) -> bool:
    """Patients and caregivers (audience 'patient')."""
    return user.get("audience") == "patient"


def firewall_applies(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    return (is_company(a) and is_patient_side(b)) or (is_company(b) and is_patient_side(a))


async def blocked_between(conn, a_id: Any, b_id: Any) -> bool:
    return bool(await conn.fetchval(
        """
        SELECT 1 FROM user_blocks
        WHERE (blocker_id = $1 AND blocked_id = $2) OR (blocker_id = $2 AND blocked_id = $1)
        """,
        a_id, b_id,
    ))


async def connected(conn, a_id: Any, b_id: Any) -> bool:
    return bool(await conn.fetchval(
        """
        SELECT 1 FROM user_connections
        WHERE status = 'accepted'
          AND LEAST(requester_id, addressee_id) = LEAST($1::uuid, $2::uuid)
          AND GREATEST(requester_id, addressee_id) = GREATEST($1::uuid, $2::uuid)
        """,
        a_id, b_id,
    ))


async def share_community(conn, a_id: Any, b_id: Any) -> bool:
    """Approved members of the same organisation, or members of the same working group.
    Groups (Developer 1) will count too once they exist."""
    return bool(await conn.fetchval(
        """
        SELECT 1 FROM organization_members a
        JOIN organization_members b ON b.org_id = a.org_id AND b.user_id = $2 AND b.status = 'approved'
        WHERE a.user_id = $1 AND a.status = 'approved'
        UNION ALL
        SELECT 1 FROM working_group_members a
        JOIN working_group_members b ON b.group_id = a.group_id AND b.user_id = $2
        WHERE a.user_id = $1 AND COALESCE(a.status, 'approved') = 'approved' AND COALESCE(b.status, 'approved') = 'approved'
        LIMIT 1
        """,
        a_id, b_id,
    ))


async def request_link(conn, a: Dict[str, Any], b: Dict[str, Any], request_id: Any) -> Optional[Dict[str, Any]]:
    """The Request, if one of the two posted it and the other answered it (answer not withdrawn),
    and people can still be in touch about it."""
    row = await conn.fetchrow(
        """
        SELECT r.id, r.title, r.status, r.posted_by_user_id, r.security_reviewed_at, r.is_sponsored
        FROM requests r
        JOIN request_responses rr ON rr.request_id = r.id AND rr.status <> 'withdrawn'
        WHERE r.id = $1 AND r.status = ANY($4::varchar[])
          AND ((r.posted_by_user_id = $2 AND rr.responder_user_id = $3)
            OR (r.posted_by_user_id = $3 AND rr.responder_user_id = $2))
        """,
        request_id, a["id"], b["id"], list(REQUEST_CONTACT_STATUSES),
    )
    return dict(row) if row else None


async def company_ready(conn, user: Dict[str, Any]) -> bool:
    return not is_company(user) or (await company_status(conn, user)).allowed


async def connect_refusal(conn, me: Dict[str, Any], other: Optional[Dict[str, Any]]) -> Optional[str]:
    """Why `me` can't ask `other` to connect, or None if they can."""
    if not other:
        return NOT_FOR_YOU
    if str(me["id"]) == str(other["id"]):
        return "That's you."
    if await blocked_between(conn, me["id"], other["id"]):
        return NOT_FOR_YOU
    if firewall_applies(me, other):
        return FIREWALL
    if not await company_ready(conn, me):
        return COMPANY_FIRST
    return None


async def message_refusal(conn, me: Dict[str, Any], other: Optional[Dict[str, Any]],
                          request_id: Any = None) -> Optional[str]:
    """Why `me` can't start or continue a chat with `other` (about a Request, if given), or None."""
    if not other:
        return NOT_FOR_YOU
    if str(me["id"]) == str(other["id"]):
        return "That's you."
    if await blocked_between(conn, me["id"], other["id"]):
        return NOT_FOR_YOU
    if not await company_ready(conn, me):
        return COMPANY_FIRST

    if request_id:
        link = await request_link(conn, me, other, request_id)
        if not link:
            return "You can only write about a Request one of you posted and the other answered."
        # Company Requests always go through the Security check: only an approved one opens the firewall
        if firewall_applies(me, other) and not link["security_reviewed_at"]:
            return FIREWALL
        return None

    if firewall_applies(me, other):
        return FIREWALL

    permission = other.get("message_permission") or "same_community"
    if permission == "everyone":
        return None
    if permission == "nobody":
        return _PERMISSION_REFUSALS["nobody"]
    if await connected(conn, me["id"], other["id"]):
        return None
    if permission == "same_community" and await share_community(conn, me["id"], other["id"]):
        return None
    return _PERMISSION_REFUSALS[permission]
