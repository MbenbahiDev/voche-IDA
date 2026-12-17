"""
Messaging (milestone 2.3): who can message me, where I stand with someone, chats and messages.
Who may contact whom: services/messaging_rules.py.
"""
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status

from app.api.dependencies.connections import get_connection
from app.api.middleware.auth_middleware import auth_middleware
from app.schemas.connections import MessagingSettings, Relationship
from app.schemas.messaging import (
    ChatOut, DirectChatIn, GroupChatIn, MembersIn, MessageIn, MessageOut, MessagePage, Unread,
)
from app.services import chat_service as chats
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


# ----------------------------------------------------------------------
# Chats
# ----------------------------------------------------------------------
@router.get("/chats", response_model=List[ChatOut])
async def my_chats(current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """My chats, most recent first, with unread counts and the last message."""
    return await chats.list_chats(conn, current_user)


@router.get("/unread", response_model=Unread)
async def unread(current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    return await chats.unread(conn, current_user)


@router.post("/chats/direct", response_model=ChatOut)
async def open_direct_chat(body: DirectChatIn, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """The chat with someone, about a Request if given. Created the first time, if they take my messages."""
    return await chats.start_direct(conn, current_user, str(body.user_id), str(body.request_id) if body.request_id else None)


@router.post("/chats/group", response_model=ChatOut, status_code=status.HTTP_201_CREATED)
async def create_group_chat(body: GroupChatIn, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """A Request's author starts a group chat with people who answered it (at most 50 people)."""
    return await chats.create_group(conn, current_user, str(body.request_id), body.title, body.member_ids)


@router.get("/chats/{channel_id}", response_model=ChatOut)
async def get_chat(channel_id: UUID, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """A chat I'm in, and whether I can write in it now."""
    return await chats.get_chat(conn, current_user, str(channel_id))


@router.post("/chats/{channel_id}/members", response_model=ChatOut)
async def add_members(channel_id: UUID, body: MembersIn, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """The owner of a group chat adds more people who answered the Request."""
    return await chats.add_members(conn, current_user, str(channel_id), body.user_ids)


@router.delete("/chats/{channel_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_member(channel_id: UUID, user_id: UUID, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """Leave a group chat (my own id), or as its owner take someone out."""
    await chats.remove_member(conn, current_user, str(channel_id), str(user_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/chats/{channel_id}/read", response_model=Unread)
async def mark_read(channel_id: UUID, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """I've seen everything in this chat. Returns my unread counts."""
    return await chats.mark_read(conn, current_user, str(channel_id))


# ----------------------------------------------------------------------
# Messages
# ----------------------------------------------------------------------
@router.get("/chats/{channel_id}/messages", response_model=MessagePage)
async def chat_messages(channel_id: UUID, before: Optional[UUID] = None, limit: int = Query(50, ge=1, le=100),
                        current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """The latest messages, oldest first. For older ones, ask again with before=<the first id>."""
    return await chats.messages(conn, current_user, str(channel_id), str(before) if before else None, limit)


@router.post("/chats/{channel_id}/messages", response_model=MessageOut, status_code=status.HTTP_201_CREATED)
async def send_message(channel_id: UUID, body: MessageIn, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """Text only, up to 4000 characters. Blocks, the company gate and the firewall are checked each time."""
    return await chats.send(conn, current_user, str(channel_id), body.body)


@router.delete("/chats/{channel_id}/messages/{message_id}", response_model=MessageOut)
async def delete_message(channel_id: UUID, message_id: UUID, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """Take back one of my messages. Its text is removed; nobody can edit a message."""
    return await chats.delete_message(conn, current_user, str(channel_id), str(message_id))
