"""
Verifications reviewed by Security: health workers, organisations and company reps.

Health workers still send their licence with POST /doctors/verification/upload.
"""
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status

from app.api.dependencies.connections import get_connection
from app.api.middleware.auth_middleware import auth_middleware, auth_middleware_onboarding
from app.api.middleware.org_admin_middleware import require_org_admin
from app.core.roles import is_security
from app.core.trust import organisation_trust_label
from app.models.verification_model import VerificationModel
from app.schemas.verification import (
    CompanyGate, ManagedOrganisation, MyVerifications, VerificationDecision, VerificationItem, VerificationTarget,
)
from app.services.company_gate import company_status
from app.services.storage_service import get_private_storage
from app.services.verification_service import (
    can_open_document, content_type_for, decide_verification, submit_company, submit_organisation,
)

router = APIRouter(prefix="/verifications", tags=["Verifications"])


def _security_only(current_user: dict = Depends(auth_middleware)) -> dict:
    if not is_security(current_user):
        raise HTTPException(status_code=403, detail="Security access required")
    return current_user


# ----------------------------------------------------------------------
# For members
# ----------------------------------------------------------------------
@router.get("/mine", response_model=MyVerifications)
async def my_verifications(
    current_user: dict = Depends(auth_middleware_onboarding),
    conn=Depends(get_connection),
):
    """The signed-in user's company check (industry accounts) and the organisations they run."""
    model = VerificationModel(conn)
    company = await model.latest("corporate_rep", user_id=str(current_user["id"])) \
        if current_user.get("user_type") == "industry" else None
    organisations = []
    for org in await model.organisations_run_by(str(current_user["id"])):
        latest = await model.latest("organisation", organisation_id=str(org["org_id"]))
        organisations.append(ManagedOrganisation(
            **org, trust_label=organisation_trust_label(org["verification_status"]), latest_request=latest,
        ))
    gate = None
    if current_user.get("user_type") == "industry":
        status = await company_status(conn, current_user)
        gate = CompanyGate(is_industry=True, allowed=status.allowed, missing=status.missing,
                           organisation_name=status.organisation_name)
    return MyVerifications(company=company, company_gate=gate, organisations=organisations)


@router.post("/organisations/{org_id}", response_model=VerificationItem, status_code=status.HTTP_201_CREATED)
async def verify_organisation(
    org_id: UUID,
    registration_number: str = Form(..., min_length=1, max_length=100),
    issuing_authority: str = Form(..., min_length=2, max_length=255),
    conflicts_of_interest: Optional[str] = Form(None, max_length=5000),
    file: UploadFile = File(...),
    current_user: dict = Depends(require_org_admin),
    conn=Depends(get_connection),
):
    """An organisation admin sends its registration (PDF, JPG, PNG or WEBP, 5 MB max).
    Conflicts of interest are shown on the organisation's sponsored content once Security approves."""
    return await submit_organisation(conn, current_user, str(org_id), {
        "license_number": registration_number.strip(),
        "issuing_authority": issuing_authority.strip(),
        "conflicts_of_interest": (conflicts_of_interest or "").strip() or None,
    }, file)


@router.post("/company", response_model=VerificationItem, status_code=status.HTTP_201_CREATED)
async def verify_company_account(
    organisation_id: UUID = Form(...),
    role_title: str = Form(..., min_length=2, max_length=150),
    registration_number: str = Form(..., min_length=1, max_length=100),
    issuing_authority: str = Form(..., min_length=2, max_length=255),
    conflicts_of_interest: Optional[str] = Form(None, max_length=5000),
    file: UploadFile = File(...),
    current_user: dict = Depends(auth_middleware_onboarding),
    conn=Depends(get_connection),
):
    """An industry user asks to be verified for the company they represent.
    Until then they can't post Requests, reply to them or send messages."""
    return await submit_company(conn, current_user, {
        "organisation_id": organisation_id,
        "role_title": role_title.strip(),
        "license_number": registration_number.strip(),
        "issuing_authority": issuing_authority.strip(),
        "conflicts_of_interest": (conflicts_of_interest or "").strip() or None,
    }, file)


@router.get("/{verification_id}/document")
async def verification_document(
    verification_id: UUID,
    current_user: dict = Depends(auth_middleware_onboarding),
    conn=Depends(get_connection),
):
    """The uploaded document, for Security, the person who sent it and the organisation's admins."""
    request = await VerificationModel(conn).get(str(verification_id))
    if not request or not request.get("document_url"):
        raise HTTPException(status_code=404, detail="Document not found")
    if not await can_open_document(conn, current_user, request):
        raise HTTPException(status_code=403, detail="You do not have access to this document")
    key = request["document_url"]
    data = await get_private_storage().read(key)
    if data is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return Response(content=data, media_type=content_type_for(key), headers={
        "Content-Disposition": f'inline; filename="document.{key.rsplit(".", 1)[-1]}"',
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })


# ----------------------------------------------------------------------
# For Security
# ----------------------------------------------------------------------
@router.get("", response_model=List[VerificationItem])
async def list_verifications(
    status_filter: Optional[str] = Query("pending", alias="status", pattern="^(pending|approved|rejected|revoked)$"),
    target_type: Optional[VerificationTarget] = Query(None),
    conn=Depends(get_connection),
    reviewer: dict = Depends(_security_only),
):
    """Requests to review, oldest first (or decided ones, newest first)."""
    return await VerificationModel(conn).list(status_filter, target_type.value if target_type else None)


@router.patch("/{verification_id}", response_model=VerificationItem)
async def decide(
    verification_id: UUID,
    body: VerificationDecision,
    conn=Depends(get_connection),
    reviewer: dict = Depends(_security_only),
):
    """Approve or reject a pending request, or revoke an approved one. Rejecting and revoking need a reason."""
    return await decide_verification(
        conn, str(verification_id), reviewer, body.decision.value, body.notes, body.is_ida_member,
    )
