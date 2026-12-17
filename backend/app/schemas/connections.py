"""
Connections, blocks and who can message me (milestone 2.3).
"""
from datetime import datetime
from enum import Enum
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel

from app.schemas.blocks import TrustLabel


class MessagePermission(str, Enum):
    """Who can start a chat with me. People who answered my Requests can always write about them."""
    everyone = "everyone"
    same_community = "same_community"   # connections, and people in my organisations or working groups
    connections = "connections"
    nobody = "nobody"


class Person(BaseModel):
    id: UUID
    display_name: str
    user_type: Optional[str] = None
    trust_label: Optional[TrustLabel] = None


class PersonRef(BaseModel):
    user_id: UUID


class ConnectionOut(BaseModel):
    id: UUID
    person: Person
    status: Literal["pending", "accepted", "declined"]
    direction: Literal["incoming", "outgoing"]   # who asked: the other person, or me
    created_at: datetime
    responded_at: Optional[datetime] = None


class ConnectionRequests(BaseModel):
    incoming: List[ConnectionOut]
    outgoing: List[ConnectionOut]


class BlockedPerson(BaseModel):
    person: Person
    blocked_at: datetime


class MessagingSettings(BaseModel):
    message_permission: MessagePermission


class Relationship(BaseModel):
    """Where I stand with someone, for the Connect and Message buttons. Refusals never say who blocked whom."""
    person: Person
    connection: Literal["none", "pending_outgoing", "pending_incoming", "accepted"]
    connection_id: Optional[UUID] = None
    blocked_by_me: bool = False
    can_connect: bool = False
    connect_refusal: Optional[str] = None
    can_message: bool = False
    message_refusal: Optional[str] = None
