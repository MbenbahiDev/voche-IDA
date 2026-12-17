"""
Reports, the moderation queue and decisions.

Anyone signed in can report any content with POST /moderation/reports.
The queue and decisions are for admins. Escalation tags (pharmacovigilance, legal) are for the
VOCHE Team: Security and admins.
"""
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status as http_status
from app.core.roles import is_admin, is_security

from app.api.dependencies.connections import get_connection
from app.api.middleware.auth_middleware import auth_middleware
from app.schemas.moderation import (
    CreateReportRequest,
    DecideRequest,
    DecideResponse,
    EscalationFilter,
    EscalationResponse,
    EscalationSentRequest,
    QueueResponse,
    QueueStatus,
    ReportPriority,
    ReportTargetType,
    SetEscalationRequest,
)
from app.schemas.community import ReportResponse
from app.services.moderation_service import ModerationError, ModerationService

router = APIRouter(prefix="/moderation", tags=["Moderation"])


def _require_admin(current_user: dict = Depends(auth_middleware)) -> dict:
    if not is_admin(current_user):
        raise HTTPException(
            status_code=403,
            detail={
                "success": False,
                "error": {"code": "FORBIDDEN", "message": "Admin access required"},
            },
        )
    return current_user


def _require_team(current_user: dict = Depends(auth_middleware)) -> dict:
    """The VOCHE Team: Security staff and admins."""
    if not is_security(current_user):
        raise HTTPException(
            status_code=403,
            detail={
                "success": False,
                "error": {"code": "FORBIDDEN", "message": "VOCHE Team access required"},
            },
        )
    return current_user


def _http_error(e: ModerationError) -> HTTPException:
    return HTTPException(
        status_code=e.status_code,
        detail={"success": False, "error": {"code": e.code, "message": e.message}},
    )


@router.post("/reports", response_model=ReportResponse, status_code=http_status.HTTP_201_CREATED)
async def create_report(
    request: CreateReportRequest,
    conn=Depends(get_connection),
    current_user: dict = Depends(auth_middleware),
):
    """Report any content: a post, a trial, an event, a person, an organisation...

    404 if it doesn't exist or isn't public, 409 if you already reported it,
    400 (NOT_REPORTABLE) if that type of content doesn't exist on the platform yet.
    """
    try:
        return await ModerationService(conn).report(
            reporter_id=str(current_user["id"]),
            target_type=request.target_type.value,
            target_id=str(request.target_id),
            reason=request.reason.value,
            description=request.description,
        )
    except ModerationError as e:
        raise _http_error(e)


@router.get("/queue", response_model=QueueResponse)
async def moderation_queue(
    status: QueueStatus = Query(QueueStatus.open, description="open (default), closed, or one report status"),
    target_type: Optional[ReportTargetType] = Query(None),
    priority: Optional[ReportPriority] = Query(None),
    escalation: Optional[EscalationFilter] = Query(
        None, description="pharmacovigilance, legal, any (either tag) or waiting (tagged, not passed on yet)",
    ),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    conn=Depends(get_connection),
    current_user: dict = Depends(_require_admin),
):
    """Reports to review, most urgent first, with the reported content and its author's history."""
    return await ModerationService(conn).queue(
        status=status.value,
        target_type=target_type.value if target_type else None,
        priority=priority.value if priority else None,
        escalation=escalation.value if escalation else None,
        page=page,
        limit=limit,
    )


@router.post("/reports/{report_id}/escalation", response_model=EscalationResponse)
async def set_escalation(
    report_id: UUID,
    request: SetEscalationRequest,
    conn=Depends(get_connection),
    current_user: dict = Depends(_require_team),
):
    """Tag a report for pharmacovigilance (a possible side effect) or legal (possible medical advice),
    change the tag, or remove it with null. 409 once the report was passed on."""
    try:
        data = await ModerationService(conn).set_escalation(
            str(report_id), current_user,
            request.escalation.value if request.escalation else None, request.note,
        )
    except ModerationError as e:
        raise _http_error(e)
    return {"success": True, "data": data}


@router.post("/reports/{report_id}/escalation/sent", response_model=EscalationResponse)
async def mark_escalation_sent(
    report_id: UUID,
    request: EscalationSentRequest,
    conn=Depends(get_connection),
    current_user: dict = Depends(_require_team),
):
    """Record that a tagged report was passed on, with who it went to or a reference. Can't be undone."""
    try:
        data = await ModerationService(conn).mark_escalation_sent(str(report_id), current_user, request.note)
    except ModerationError as e:
        raise _http_error(e)
    return {"success": True, "data": data}


@router.post("/reports/{report_id}/decide", response_model=DecideResponse)
async def decide_report(
    report_id: UUID,
    request: DecideRequest,
    conn=Depends(get_connection),
    current_user: dict = Depends(_require_admin),
):
    """Approve, hide or delete the reported content, or warn, suspend or ban its author.

    Only posts and comments can be hidden or deleted here. For anything else, approve_content
    dismisses the report and resolve_report closes it as dealt with.
    Closes every open report on the same content, records the decision and notifies the author.
    """
    try:
        result = await ModerationService(conn).decide(
            report_id=str(report_id),
            moderator=current_user,
            action=request.action.value,
            reason=request.reason,
            duration_hours=request.duration_hours,
            remove_content=request.remove_content,
        )
    except ModerationError as e:
        raise _http_error(e)
    return {"success": True, "data": result}
