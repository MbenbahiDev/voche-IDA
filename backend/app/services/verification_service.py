"""
Verifications reviewed by Security: a health worker's licence, an organisation's registration,
and a company rep's account. Checks the uploaded file, stores it privately, records the request
in verifications, and applies Security's decision.
"""
import logging
import uuid
from dataclasses import asdict
from datetime import date
from typing import Any, Dict, Optional

from fastapi import HTTPException, UploadFile

from app.models.doctor_model import DoctorModel
from app.models.verification_model import VerificationModel
from app.models.user_model import UserModel
from app.schemas.notification import NotificationType
from app.services.approval_service import tell_admins, tell_user
from app.services.audit_service import AuditService
from app.services.storage_service import get_private_storage, private_link

logger = logging.getLogger(__name__)

MAX_LICENCE_BYTES = 5 * 1024 * 1024

CONTENT_TYPES = {
    "pdf": "application/pdf",
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
}


def detect_licence_type(data: bytes) -> Optional[str]:
    """Identify the file from its first bytes: the name and type sent by the browser can be faked."""
    if data.startswith(b"%PDF-"):
        return "pdf"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def content_type_for(key: str) -> str:
    return CONTENT_TYPES.get(key.rsplit(".", 1)[-1], "application/octet-stream")


async def document_link(key: str, name: str) -> Dict[str, Any]:
    """An expiring link to an uploaded document. Check who is asking before calling this."""
    link = await private_link(key, file_name=f"{name}.{key.rsplit('.', 1)[-1]}", content_type=content_type_for(key))
    if link is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return asdict(link)


async def store_licence(user_id: str, file: UploadFile, folder: Optional[str] = None) -> str:
    """Validate an uploaded document and save it privately. Returns its storage key."""
    data = await file.read(MAX_LICENCE_BYTES + 1)
    if len(data) > MAX_LICENCE_BYTES:
        raise HTTPException(status_code=400, detail="File size exceeds the maximum limit of 5MB.")
    file_type = detect_licence_type(data)
    if not file_type:
        raise HTTPException(status_code=400, detail="Invalid file type. Allowed: PDF, JPG, PNG, WEBP.")

    key = f"{folder or f'licenses/{user_id}'}/{uuid.uuid4().hex}.{file_type}"
    return await get_private_storage().save(key, data, CONTENT_TYPES[file_type])


async def delete_licence(key: Optional[str]) -> None:
    """Remove a stored licence. A failure is logged and never blocks the caller."""
    if not key:
        return
    try:
        await get_private_storage().delete(key)
    except Exception as e:
        logger.warning(f"Could not delete licence file {key}: {e}")


def check_expiration_date(expiration_date: Optional[date]) -> None:
    if expiration_date and expiration_date < date.today():
        raise HTTPException(status_code=400, detail="This license has already expired.")


async def submit_licence(conn, user_id: str, details: Dict[str, Any], file: UploadFile) -> Dict[str, Any]:
    """Create a verification request with its document."""
    model = DoctorModel(conn)
    existing = await model.get_verification_by_user(user_id)
    if existing and existing["status"] in ("pending", "approved"):
        raise HTTPException(status_code=400, detail=f"Verification already {existing['status']}")
    check_expiration_date(details.get("expiration_date"))

    key = await store_licence(user_id, file)
    try:
        row = await model.create_verification(user_id, {**details, "document_url": key})
    except Exception:
        await delete_licence(key)
        raise
    await tell_admins_licence_submitted(conn, user_id)
    return row


async def tell_admins_licence_submitted(conn, user_id: str) -> None:
    """Let admins know a licence is waiting for review."""
    name = await UserModel(conn).get_display_name(user_id, "A doctor")
    await tell_admins(conn, NotificationType.VERIFICATION_UPDATE, {
        "title": "New licence to review",
        "message": f"{name} sent a licence for verification.",
        "link": "/admin?tab=verifications",
    }, include_security=True)


async def decide_licence(conn, verification_id: str, admin: Dict[str, Any], status: str,
                         reason: Optional[str]) -> Dict[str, Any]:
    """The doctor routes' review: same rules as decide_verification."""
    request = await VerificationModel(conn).get(verification_id)
    if not request or request["target_type"] != "health_worker":
        raise HTTPException(status_code=404, detail="Verification not found")
    return await decide_verification(conn, verification_id, admin, status, reason)


# ======================================================================
# Organisations and company reps
# ======================================================================
DOCUMENTS_LINK = "/patientdashboard?tab=verification"


async def _tell_security(conn, title: str, message: str) -> None:
    await tell_admins(conn, NotificationType.VERIFICATION_UPDATE, {
        "title": title, "message": message, "link": "/admin?tab=verifications",
    }, include_security=True)


async def submit_organisation(conn, user: Dict[str, Any], org_id: str, details: Dict[str, Any],
                              file: UploadFile) -> Dict[str, Any]:
    """An organisation admin sends the organisation's registration for review."""
    org = await conn.fetchrow("SELECT org_name, verification_status FROM organizations WHERE org_id = $1", org_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organisation not found")
    if org["verification_status"] in ("pending", "verified"):
        raise HTTPException(status_code=409, detail=f"This organisation is already {org['verification_status']}")

    key = await store_licence(str(user["id"]), file, folder=f"organisations/{org_id}")
    try:
        async with conn.transaction():
            row = await VerificationModel(conn).create("organisation", str(user["id"]), {**details, "organisation_id": org_id, "document_url": key})
            await conn.execute(
                "UPDATE organizations SET verification_status = 'pending', updated_at = NOW() WHERE org_id = $1", org_id
            )
    except Exception:
        await delete_licence(key)
        raise
    await _tell_security(conn, "New organisation to verify", f"{org['org_name']} sent its registration for verification.")
    return await VerificationModel(conn).get(str(row["verification_id"]))


async def submit_company(conn, user: Dict[str, Any], details: Dict[str, Any], file: UploadFile) -> Dict[str, Any]:
    """An industry user asks Security to verify their account and the company they represent."""
    if user.get("user_type") != "industry":
        raise HTTPException(status_code=403, detail="Only industry accounts are verified this way")
    org = await conn.fetchrow("SELECT org_name FROM organizations WHERE org_id = $1", details["organisation_id"])
    if not org:
        raise HTTPException(status_code=404, detail="Organisation not found")
    model = VerificationModel(conn)
    existing = await model.latest("corporate_rep", user_id=str(user["id"]))
    if existing and existing["status"] in ("pending", "approved"):
        raise HTTPException(status_code=409, detail=f"Your account is already {existing['status']}")

    key = await store_licence(str(user["id"]), file, folder=f"companies/{user['id']}")
    try:
        row = await model.create("corporate_rep", str(user["id"]), {**details, "document_url": key})
    except Exception:
        await delete_licence(key)
        raise
    name = await UserModel(conn).get_display_name(str(user["id"]), "An industry member")
    await _tell_security(conn, "New company account to verify", f"{name} asked to be verified for {org['org_name']}.")
    return await model.get(str(row["verification_id"]))


# What changes when Security decides, and what the person is told
_MESSAGES = {
    ("health_worker", "approved"): ("Your licence is verified",
        "An admin approved your licence. Your posts now show the Verified health worker badge, and you can share resources."),
    ("health_worker", "rejected"): ("Your licence wasn't approved",
        "An admin couldn't approve your licence. Reason: {notes} You can send a new document from your dashboard."),
    ("health_worker", "revoked"): ("Your licence verification was removed",
        "The VOCHE team removed your licence verification. Reason: {notes}"),
    ("organisation", "approved"): ("{org} is verified",
        "The VOCHE team verified {org}. It now shows the Verified organisation badge."),
    ("organisation", "rejected"): ("{org} wasn't verified",
        "The VOCHE team couldn't verify {org}. Reason: {notes} You can send new documents from your dashboard."),
    ("organisation", "revoked"): ("{org} is no longer verified",
        "The VOCHE team removed the verification of {org}. Reason: {notes}"),
    ("corporate_rep", "approved"): ("Your company account is verified",
        "The VOCHE team verified you for {org}."),
    ("corporate_rep", "rejected"): ("Your company account wasn't verified",
        "The VOCHE team couldn't verify you for {org}. Reason: {notes} You can try again from your dashboard."),
    ("corporate_rep", "revoked"): ("Your company account is no longer verified",
        "The VOCHE team removed your verification for {org}. Reason: {notes}"),
}


async def decide_verification(conn, verification_id: str, reviewer: Dict[str, Any], decision: str,
                              notes: Optional[str] = None, is_ida_member: Optional[bool] = None) -> Dict[str, Any]:
    """Approve or reject a pending request, or revoke an approved one (Security and admins).
    Audit-logged; the person who sent it gets a notification and an email."""
    model = VerificationModel(conn)
    async with conn.transaction():
        request = await model.get(verification_id, for_update=True)
        if not request:
            raise HTTPException(status_code=404, detail="Verification not found")
        allowed_from = "approved" if decision == "revoked" else "pending"
        if request["status"] != allowed_from:
            raise HTTPException(status_code=409, detail=f"This verification is {request['status']}")
        if is_ida_member is not None and (request["target_type"] != "organisation" or decision != "approved"):
            raise HTTPException(status_code=400, detail="IDA membership is set when approving an organisation")

        target, user_id, org_id = request["target_type"], request["user_id"], request["organisation_id"]
        if target == "health_worker" and decision in ("approved", "rejected"):
            await DoctorModel(conn).review_verification(verification_id, str(reviewer["id"]), decision, notes if decision == "rejected" else None)
        await model.set_status(verification_id, decision, str(reviewer["id"]), notes)

        if target in ("health_worker", "corporate_rep") and decision == "revoked":
            await conn.execute(
                "UPDATE users SET is_verified = FALSE, "
                "verification = jsonb_set(COALESCE(verification, '{}'::jsonb), '{status}', '\"revoked\"'::jsonb) "
                "WHERE id = $1", user_id,
            )
        elif target == "corporate_rep" and decision == "approved":
            await conn.execute("UPDATE users SET is_verified = TRUE WHERE id = $1", user_id)
            await conn.execute(
                """
                INSERT INTO organization_members (org_id, user_id, role, status)
                VALUES ($1, $2, 'member', 'approved')
                ON CONFLICT (org_id, user_id) DO UPDATE SET status = 'approved', updated_at = NOW()
                """,
                org_id, user_id,
            )
        elif target == "organisation":
            status = {"approved": "verified", "rejected": "rejected", "revoked": "unverified"}[decision]
            await conn.execute(
                """
                UPDATE organizations SET verification_status = $2::varchar,
                    conflicts_of_interest = CASE WHEN $2::varchar = 'verified' THEN $3::text ELSE conflicts_of_interest END,
                    is_ida_member = COALESCE($4, is_ida_member), updated_at = NOW()
                WHERE org_id = $1
                """,
                org_id, status, request["conflicts_of_interest"], is_ida_member,
            )

        await AuditService(conn).log_action(
            user_id=str(reviewer["id"]),
            action=f"verification.{decision}",
            target_type=target if target != "health_worker" else "doctor_verification",
            target_id=verification_id,
            metadata={
                # license_number and reason are the names the audit log page shows
                "user_id": str(user_id), "organisation_id": str(org_id) if org_id else None,
                "doctor_id": str(user_id) if target == "health_worker" else None,
                "license_number": request["license_number"], "reason": notes, "is_ida_member": is_ida_member,
                "by_role": reviewer.get("platform_role"),
            },
        )

    title, message = _MESSAGES[(target, decision)]
    values = {"org": request["organisation_name"] or "your organisation", "notes": notes or ""}
    link = "/hcpdashboard" if target == "health_worker" else DOCUMENTS_LINK
    await tell_user(conn, user_id, NotificationType.VERIFICATION_UPDATE,
                    {"title": title.format(**values), "message": message.format(**values), "link": link})
    return await model.get(verification_id)


async def can_open_document(conn, user: Dict[str, Any], request: Dict[str, Any]) -> bool:
    """Security and admins, the person who sent it, and the admins of the organisation it is about."""
    from app.core.roles import is_security
    if is_security(user) or str(request["user_id"]) == str(user["id"]):
        return True
    if request["target_type"] == "organisation":
        return bool(await conn.fetchval(
            "SELECT EXISTS (SELECT 1 FROM organization_members WHERE org_id = $1 AND user_id = $2 "
            "AND status = 'approved' AND role IN ('admin', 'moderator'))",
            request["organisation_id"], user["id"],
        ))
    return False
