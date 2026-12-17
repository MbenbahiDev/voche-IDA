"""
The Request marketplace: post, find and manage Requests, the Security check, and the answers,
matches and ratings (step 4b).
"""
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status

from app.api.dependencies.connections import get_connection
from app.api.middleware.auth_middleware import auth_middleware
from app.core.roles import is_security
from app.models.request_model import RequestModel, ResponseModel
from app.schemas.blocks import Language
from app.schemas.files import PrivateFileLink
from app.schemas.request import (
    DemandNumbers, FeedbackCreate, FeedbackSummary, MyResponseOut, RequestCreate, RequestOut, RequestPage, RequestReview,
    RequestType, RequestUpdate, ResponseDecisionIn, ResponseOut,
)
from app.services import request_response_service as answers
from app.services import request_service as service

router = APIRouter(prefix="/requests", tags=["Requests"])


def _security_only(current_user: dict = Depends(auth_middleware)) -> dict:
    if not is_security(current_user):
        raise HTTPException(status_code=403, detail="Security access required")
    return current_user


# ----------------------------------------------------------------------
# Finding Requests
# ----------------------------------------------------------------------
@router.get("", response_model=RequestPage)
async def list_requests(
    request_type: Optional[RequestType] = Query(None, alias="type"),
    language: Optional[Language] = None,
    place: Optional[str] = Query(None, max_length=20, description="A place code, such as KE or EAST_AFRICA"),
    topic_id: Optional[UUID] = None,
    q: Optional[str] = Query(None, max_length=100),
    sort: str = Query("newest", pattern="^(newest|deadline)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=50),
    current_user: dict = Depends(auth_middleware),
    conn=Depends(get_connection),
):
    """The marketplace: open Requests for the member's audience (and for everyone)."""
    rows, total = await RequestModel(conn).listed(
        audiences=service.audiences_for(current_user),
        request_type=request_type.value if request_type else None,
        language=language.value if language else None,
        place=place.strip().upper() if place else None,
        topic_id=str(topic_id) if topic_id else None,
        search=q.strip() if q and q.strip() else None,
        sort=sort, page=page, page_size=page_size,
    )
    return {"data": [service.to_out(row, current_user) for row in rows],
            "total": total, "page": page, "page_size": page_size}


@router.get("/mine", response_model=List[RequestOut])
async def my_requests(current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """Every Request the member posted, drafts included."""
    return [service.to_out(row, current_user) for row in await RequestModel(conn).by_author(str(current_user["id"]))]


@router.get("/responses/mine", response_model=List[MyResponseOut])
async def my_answers(current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """Every answer the member gave, with where each Request stands."""
    return await answers.mine(conn, current_user)


@router.get("/demand", response_model=DemandNumbers)
async def demand(days: int = Query(30, ge=1, le=365), staff: dict = Depends(_security_only), conn=Depends(get_connection)):
    """For the VOCHE Team: what is asked for and offered, answered and matched. Counts only, no people."""
    return await service.demand_numbers(conn, days)


@router.get("/review", response_model=List[RequestOut])
async def requests_to_review(reviewer: dict = Depends(_security_only), conn=Depends(get_connection)):
    """Requests waiting for the Security check, oldest first."""
    return [service.to_out(row, reviewer) for row in await RequestModel(conn).waiting_for_review()]


@router.get("/{request_id}", response_model=RequestOut)
async def get_request(request_id: UUID, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """What's being asked, what's offered, and whether the member can answer."""
    request = await service.get_visible(conn, current_user, str(request_id))
    blocked = await service.respond_check(conn, current_user, request)
    my_response = await ResponseModel(conn).mine_for(request["id"], current_user["id"])
    return service.to_out(request, current_user, can_respond=blocked is None, respond_blocked=blocked,
                          my_response=my_response)


# ----------------------------------------------------------------------
# The author
# ----------------------------------------------------------------------
@router.post("", response_model=RequestOut, status_code=status.HTTP_201_CREATED)
async def create_request(data: RequestCreate, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """Save a draft. Nobody else sees it until it is submitted."""
    return service.to_out(await service.create_request(conn, current_user, data), current_user)


@router.put("/{request_id}", response_model=RequestOut)
async def update_request(request_id: UUID, data: RequestUpdate,
                         current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """Change a draft, or a Request Security sent back."""
    return service.to_out(await service.update_request(conn, current_user, str(request_id), data), current_user)


@router.delete("/{request_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_draft(request_id: UUID, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    await service.delete_draft(conn, current_user, str(request_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{request_id}/submit", response_model=RequestOut)
async def submit_request(request_id: UUID, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """Corporate Requests, any payment, and Requests for patients or caregivers go to the Security check first."""
    return service.to_out(await service.submit_request(conn, current_user, str(request_id)), current_user)


@router.post("/{request_id}/cancel", response_model=RequestOut)
async def cancel_request(request_id: UUID, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    return service.to_out(await service.cancel_request(conn, current_user, str(request_id)), current_user)


@router.post("/{request_id}/close", response_model=RequestOut)
async def close_request(request_id: UUID, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """Stop taking answers."""
    return service.to_out(await service.close_request(conn, current_user, str(request_id)), current_user)


# ----------------------------------------------------------------------
# Security
# ----------------------------------------------------------------------
@router.post("/{request_id}/review", response_model=RequestOut)
async def review_request(request_id: UUID, decision: RequestReview,
                         reviewer: dict = Depends(_security_only), conn=Depends(get_connection)):
    """Approve, ask for changes or reject, with a note the author sees (fair pay included)."""
    request = await service.review_request(conn, reviewer, str(request_id), decision.decision, decision.note)
    return service.to_out(request, reviewer)


# ----------------------------------------------------------------------
# Answers
# ----------------------------------------------------------------------
@router.post("/{request_id}/responses", response_model=ResponseOut, status_code=status.HTTP_201_CREATED)
async def answer_request(
    request_id: UUID,
    pitch_text: str = Form(..., description="What you can bring, 20 to 5000 characters"),
    availability: Optional[str] = Form(None, description="When you are available"),
    files: Optional[List[UploadFile]] = File(None, description="Up to 3 files: PDF, JPG, PNG or WEBP, 5 MB each"),
    current_user: dict = Depends(auth_middleware),
    conn=Depends(get_connection),
):
    """Answer a Request. Who can answer is checked here: audience, verification, company gate."""
    return await answers.respond(conn, current_user, str(request_id), pitch_text, availability, files)


@router.get("/{request_id}/responses", response_model=List[ResponseOut])
async def request_answers(request_id: UUID, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """The answers to a Request: for its author and the VOCHE Team."""
    return await answers.list_for_request(conn, current_user, str(request_id))


@router.post("/{request_id}/responses/{response_id}/decision", response_model=ResponseOut)
async def decide_on_answer(request_id: UUID, response_id: UUID, body: ResponseDecisionIn,
                           current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """The author shortlists, matches, unmatches or declines an answer. Once every place is filled,
    the Request closes."""
    return await answers.decide(conn, current_user, str(request_id), str(response_id), body.decision)


@router.post("/{request_id}/responses/{response_id}/withdraw", response_model=ResponseOut)
async def withdraw_answer(request_id: UUID, response_id: UUID,
                          current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """The responder takes their answer back while the Request is on the marketplace."""
    return await answers.withdraw(conn, current_user, str(request_id), str(response_id))


@router.post("/{request_id}/responses/{response_id}/suggest", response_model=ResponseOut)
async def suggest_answer(request_id: UUID, response_id: UUID,
                         enabler: dict = Depends(_security_only), conn=Depends(get_connection)):
    """Enablers (Security and Admin) point the author to a good answer."""
    return await answers.suggest(conn, enabler, str(request_id), str(response_id))


@router.get("/{request_id}/responses/{response_id}/files/{file_id}", response_model=PrivateFileLink)
async def answer_file(request_id: UUID, response_id: UUID, file_id: UUID, download: bool = False,
                      current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """A link to a file attached to an answer. It stops working after a few minutes."""
    return await answers.file_link(conn, current_user, str(request_id), str(response_id), str(file_id), download)


# ----------------------------------------------------------------------
# Ratings
# ----------------------------------------------------------------------
@router.get("/{request_id}/feedback", response_model=FeedbackSummary)
async def request_feedback(request_id: UUID, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """The ratings on a Request, and who the member can still rate."""
    return await answers.feedback_summary(conn, current_user, str(request_id))


@router.post("/{request_id}/feedback", response_model=FeedbackSummary, status_code=status.HTTP_201_CREATED)
async def rate(request_id: UUID, data: FeedbackCreate,
               current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """Once a Request has closed, the author and each matched person rate each other (1 to 5)."""
    return await answers.give_feedback(conn, current_user, str(request_id), data)
