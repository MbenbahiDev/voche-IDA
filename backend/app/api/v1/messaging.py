"""
Messaging (milestone 2.3): who can message me, and where I stand with someone.
Chats and messages are added in step 5b.
"""
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends

from app.api.dependencies.connections import get_connection
from app.api.middleware.auth_middleware import auth_middleware
from app.schemas.connections import MessagingSettings, Relationship
from app.services import connection_service as service

router = APIRouter(prefix="/messaging", tags=["Messaging"])


@router.get("/settings", response_model=MessagingSettings)
async def get_settings(current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    return await service.settings(conn, current_user)


@router.put("/settings", response_model=MessagingSettings)
async def save_settings(body: MessagingSettings, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """Who can start a chat with me: everyone, same_community, connections or nobody."""
    return await service.save_settings(conn, current_user, body.message_permission.value)


@router.get("/people/{user_id}", response_model=Relationship)
async def relationship(user_id: UUID, request_id: Optional[UUID] = None,
                       current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """Whether I can connect with or message someone (about a Request, if given), for the buttons."""
    return await service.relationship(conn, current_user, str(user_id), str(request_id) if request_id else None)
