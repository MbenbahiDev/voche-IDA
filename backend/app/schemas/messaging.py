"""
Chats and messages (milestone 2.3, step 5b). Messages are text only and never edited.
"""
from datetime import datetime
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from app.schemas.connections import Person
from app.schemas.request import RequestStatus

MAX_MESSAGE = 4000
MAX_GROUP = 50


class ChatRequest(BaseModel):
    """The Request a chat is about."""
    id: UUID
    title: str
    status: RequestStatus


class ChatMember(BaseModel):
    person: Person
    role: Literal["owner", "member"]
    joined_at: datetime


class LastMessage(BaseModel):
    body: Optional[str] = None      # empty when the sender deleted it
    is_deleted: bool
    is_mine: bool
    created_at: datetime


class ChatOut(BaseModel):
    id: UUID
    channel_type: Literal["direct", "group_chat", "community_chat"]
    title: Optional[str] = None     # group chats; a direct chat is named after the other person
    request: Optional[ChatRequest] = None
    members: List[ChatMember]
    member_count: int
    my_role: Literal["owner", "member"]
    unread: int
    last_message: Optional[LastMessage] = None
    created_at: datetime
    last_message_at: Optional[datetime] = None
    # On a single chat: whether I can write in it now, and why not
    can_send: Optional[bool] = None
    send_refusal: Optional[str] = None


class MessageOut(BaseModel):
    id: UUID
    channel_id: UUID
    sender: Optional[Person] = None
    body: Optional[str] = None      # empty when the sender deleted it
    is_deleted: bool
    is_mine: bool
    created_at: datetime


class MessagePage(BaseModel):
    """Messages oldest first. has_more: there are older ones (ask again with before=<first id>)."""
    data: List[MessageOut]
    has_more: bool


class Unread(BaseModel):
    unread: int     # messages I haven't read
    chats: int      # chats with something unread


def _clean(value: str) -> str:
    value = (value or "").strip()
    if not value:
        raise ValueError("Write something first")
    return value


class MessageIn(BaseModel):
    body: str = Field(..., max_length=MAX_MESSAGE)

    @field_validator("body")
    @classmethod
    def not_empty(cls, value: str) -> str:
        return _clean(value)


class DirectChatIn(BaseModel):
    user_id: UUID
    request_id: Optional[UUID] = None   # a chat about this Request: one of you posted it, the other answered


class GroupChatIn(BaseModel):
    """A group chat for a Request: its author and people who answered it."""
    request_id: UUID
    title: Optional[str] = Field(None, max_length=150)
    member_ids: List[UUID] = Field(..., min_length=1, max_length=MAX_GROUP - 1)

    @field_validator("title")
    @classmethod
    def strip_title(cls, value: Optional[str]) -> Optional[str]:
        return (value or "").strip() or None


class MembersIn(BaseModel):
    user_ids: List[UUID] = Field(..., min_length=1, max_length=MAX_GROUP - 1)
