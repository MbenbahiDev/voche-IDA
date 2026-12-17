"""
Connections and blocks (milestone 2.3). Who may ask whom: services/messaging_rules.py.
"""
from typing import List
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status

from app.api.dependencies.connections import get_connection
from app.api.middleware.auth_middleware import auth_middleware
from app.schemas.connections import BlockedPerson, ConnectionOut, ConnectionRequests, PersonRef
from app.services import connection_service as service

router = APIRouter(prefix="/connections", tags=["Connections"])


@router.get("", response_model=List[ConnectionOut])
async def my_connections(current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """People I'm connected with."""
    return await service.connections(conn, current_user)


@router.get("/requests", response_model=ConnectionRequests)
async def connection_requests(current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """Requests waiting for my answer (incoming), and mine waiting for theirs (outgoing)."""
    return await service.pending(conn, current_user)


@router.post("", response_model=ConnectionOut, status_code=status.HTTP_201_CREATED)
async def ask_to_connect(body: PersonRef, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """Ask someone to connect. If they already asked me, this accepts their request."""
    return await service.ask(conn, current_user, str(body.user_id))


@router.post("/{connection_id}/accept", response_model=ConnectionOut)
async def accept(connection_id: UUID, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    return await service.answer(conn, current_user, str(connection_id), accept=True)


@router.post("/{connection_id}/decline", response_model=ConnectionOut)
async def decline(connection_id: UUID, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """They aren't told, and they can't ask again."""
    return await service.answer(conn, current_user, str(connection_id), accept=False)


@router.delete("/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(connection_id: UUID, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """End a connection, or take back my request."""
    await service.remove(conn, current_user, str(connection_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ----------------------------------------------------------------------
# Blocks
# ----------------------------------------------------------------------
@router.get("/blocks", response_model=List[BlockedPerson])
async def my_blocks(current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    return await service.blocked(conn, current_user)


@router.post("/blocks", status_code=status.HTTP_204_NO_CONTENT)
async def block(body: PersonRef, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    """Stop someone contacting me. Any connection between us ends; they aren't told."""
    await service.block(conn, current_user, str(body.user_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/blocks/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def unblock(user_id: UUID, current_user: dict = Depends(auth_middleware), conn=Depends(get_connection)):
    await service.unblock(conn, current_user, str(user_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
