"""
The company gate (Developer 2 plan, milestone 2.2): industry accounts can't post Requests, reply
to them or send messages until Security has verified both them and the company they represent.

Requests and messaging use it like this:

    @router.post("/requests")
    async def create_request(..., user=Depends(company_verified_required)):

or, when the action is on behalf of an organisation:

    await require_company_verified(conn, user, organisation_id=payload.organisation_id)

It checks the database every time, so a revoked verification blocks at once.
"""
from dataclasses import dataclass, field
from typing import List, Optional

from fastapi import Depends, HTTPException

from app.api.dependencies.connections import get_connection
from app.api.middleware.auth_middleware import auth_middleware

# What can still be missing, in the order the person has to fix it
ACCOUNT = "account"            # their company account isn't verified
COMPANY = "company"            # the company they represent isn't verified
MEMBERSHIP = "membership"      # they aren't verified for, or a member of, the organisation they act for

MESSAGES = {
    ACCOUNT: "The VOCHE team hasn't verified your company account yet.",
    COMPANY: "The VOCHE team hasn't verified your company yet. One of its admins can send its registration.",
    MEMBERSHIP: "You can only act for an organisation you are verified for.",
}


@dataclass
class CompanyStatus:
    is_industry: bool
    allowed: bool
    missing: List[str] = field(default_factory=list)
    organisation_id: Optional[str] = None      # the company they are verified for, or have applied for
    organisation_name: Optional[str] = None


async def company_status(conn, user: dict, organisation_id: Optional[str] = None) -> CompanyStatus:
    """Whether this user may post Requests, reply to them and send messages.

    Industry users need an approved company account, for a verified company. Anyone acting for a
    corporate organisation (organisation_id) needs that organisation to be verified and to belong to it.
    """
    is_industry = user.get("user_type") == "industry"
    missing: List[str] = []
    org_id, org_name = None, None

    if is_industry:
        rep = await conn.fetchrow(
            """
            SELECT v.status, v.organisation_id, o.org_name, o.verification_status
            FROM verifications v JOIN organizations o ON o.org_id = v.organisation_id
            WHERE v.user_id = $1 AND v.target_type = 'corporate_rep'
            ORDER BY v.created_at DESC LIMIT 1
            """,
            user["id"],
        )
        if rep:
            org_id, org_name = str(rep["organisation_id"]), rep["org_name"]
        if not rep or rep["status"] != "approved":
            missing.append(ACCOUNT)
        if not rep or rep["verification_status"] != "verified":
            missing.append(COMPANY)
        if organisation_id and rep and str(organisation_id) != org_id:
            missing.append(MEMBERSHIP)

    elif organisation_id:
        org = await conn.fetchrow(
            """
            SELECT o.org_name, o.org_type, o.verification_status,
                   EXISTS (SELECT 1 FROM organization_members m
                           WHERE m.org_id = o.org_id AND m.user_id = $2 AND m.status = 'approved') AS is_member
            FROM organizations o WHERE o.org_id = $1
            """,
            organisation_id, user["id"],
        )
        if org and org["org_type"] == "corporate":
            org_id, org_name = str(organisation_id), org["org_name"]
            if org["verification_status"] != "verified":
                missing.append(COMPANY)
            if not org["is_member"]:
                missing.append(MEMBERSHIP)

    return CompanyStatus(is_industry, not missing, missing, org_id, org_name)


async def require_company_verified(conn, user: dict, organisation_id: Optional[str] = None) -> None:
    """403 COMPANY_NOT_VERIFIED, saying what is missing, unless company_status allows it."""
    status = await company_status(conn, user, organisation_id)
    if not status.allowed:
        raise HTTPException(status_code=403, detail={
            "code": "COMPANY_NOT_VERIFIED",
            "message": " ".join(MESSAGES[m] for m in status.missing),
            "missing": status.missing,
        })


async def company_verified_required(
    current_user: dict = Depends(auth_middleware),
    conn=Depends(get_connection),
) -> dict:
    """Route dependency: the signed-in user, if the company gate lets them through."""
    await require_company_verified(conn, current_user)
    return current_user
