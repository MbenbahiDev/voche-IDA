from datetime import date
from uuid import UUID
from fastapi import APIRouter, HTTPException, Depends, File, Form, UploadFile, status
from app.core.roles import is_security
from typing import List, Optional
from app.api.dependencies.connections import get_connection

from app.models.doctor_model import DoctorModel
from app.schemas.doctor import (
    PendingVerificationResponse, VerificationRequest, VerificationResponse, VerificationReview,
)
from app.schemas.files import PrivateFileLink
from app.api.middleware.auth_middleware import auth_middleware, auth_middleware_onboarding
from app.services.audit_service import AuditService
from app.services.verification_service import (
    decide_licence, document_link, submit_licence, tell_admins_licence_submitted,
)

router = APIRouter(prefix="/doctors", tags=["Doctor Verification"])

@router.post("/verification", response_model=VerificationResponse, status_code=status.HTTP_201_CREATED)
async def submit_verification(
    request: VerificationRequest,
    current_user: dict = Depends(auth_middleware),
    conn=Depends(get_connection)
):
    model = DoctorModel(conn)
    
    # Check if already pending or approved
    existing = await model.get_verification_by_user(current_user["id"])
    if existing and existing["status"] in ["pending", "approved"]:
        raise HTTPException(
            status_code=400, 
            detail=f"Verification already {existing['status']}"
        )
    
    result = await model.create_verification(current_user["id"], request.model_dump())
    await tell_admins_licence_submitted(conn, current_user["id"])
    return result

@router.post("/verification/upload", response_model=VerificationResponse, status_code=status.HTTP_201_CREATED)
async def submit_verification_with_document(
    license_number: str = Form(..., min_length=1, max_length=100),
    institution: str = Form(..., min_length=1, max_length=255),
    country: str = Form(..., min_length=2, max_length=100),
    specialization: str = Form(..., min_length=2, max_length=100),
    issuing_region: Optional[str] = Form(None, max_length=100),
    expiration_date: Optional[date] = Form(None),
    file: UploadFile = File(...),
    current_user: dict = Depends(auth_middleware_onboarding),
    conn=Depends(get_connection)
):
    """Submit a licence for review, with its document (PDF, JPG, PNG or WEBP, 5 MB max)."""
    return await submit_licence(conn, current_user["id"], {
        "license_number": license_number,
        "institution": institution,
        "country": country,
        "specialization": specialization,
        "issuing_region": issuing_region,
        "expiration_date": expiration_date,
    }, file)

@router.get("/verification/{verification_id}/document", response_model=PrivateFileLink)
async def get_verification_document(
    verification_id: UUID,
    current_user: dict = Depends(auth_middleware),
    conn=Depends(get_connection)
):
    """A link to a licence document that works for a few minutes.
    Only Security, admins and the doctor who uploaded it can get one."""
    verification = await DoctorModel(conn).get_verification(str(verification_id))
    if not verification or not verification.get("document_url"):
        raise HTTPException(status_code=404, detail="Document not found")
    if not is_security(current_user) and verification["user_id"] != current_user["id"]:
        raise HTTPException(status_code=403, detail="You do not have access to this document")

    link = await document_link(verification["document_url"], "licence")
    await AuditService(conn).log_team_file_access(
        current_user, "licence", "verification", str(verification_id), owner_id=verification["user_id"],
    )
    return link

@router.get("/verification", response_model=VerificationResponse)
async def get_my_verification(
    current_user: dict = Depends(auth_middleware_onboarding),
    conn=Depends(get_connection)
):
    model = DoctorModel(conn)
    result = await model.get_verification_by_user(current_user["id"])
    if not result:
        raise HTTPException(status_code=404, detail="No verification found")
    return result

@router.get("/verifications/pending", response_model=List[PendingVerificationResponse])
@router.get("/admin/verifications", response_model=List[PendingVerificationResponse])
async def list_pending_verifications(
    current_user: dict = Depends(auth_middleware),
    conn=Depends(get_connection)
):
    if not is_security(current_user):
        raise HTTPException(status_code=403, detail="Security access required")
        
    model = DoctorModel(conn)
    result = await model.get_pending_verifications()
    return result

@router.patch("/verifications/{verification_id}", response_model=VerificationResponse)
@router.patch("/admin/verifications/{verification_id}", response_model=VerificationResponse)
async def review_verification(
    verification_id: UUID,
    review: VerificationReview,
    current_user: dict = Depends(auth_middleware),
    conn=Depends(get_connection)
):
    """Approve or reject a pending licence (Security and admins). Rejecting needs a reason.
    The doctor gets a notification and an email, and the decision is audit-logged."""
    if not is_security(current_user):
        raise HTTPException(status_code=403, detail="Security access required")

    return await decide_licence(
        conn, str(verification_id), current_user, review.status.value, review.rejection_reason
    )
