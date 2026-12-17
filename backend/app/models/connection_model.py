"""
SQL for connections and blocks. The rules (who may ask whom) are in services/messaging_rules.py
and services/connection_service.py.
"""
from typing import Any, Dict, List, Optional

# A connection with the other person, as seen by $1 (the signed-in member)
_WITH_OTHER = """
    SELECT c.*,
           CASE WHEN c.requester_id = $1 THEN 'outgoing' ELSE 'incoming' END AS direction,
           u.id AS other_id, u.display_name AS other_name, u.user_type AS other_type,
           u.is_verified AS other_verified
    FROM user_connections c
    JOIN users u ON u.id = CASE WHEN c.requester_id = $1 THEN c.addressee_id ELSE c.requester_id END
    WHERE (c.requester_id = $1 OR c.addressee_id = $1)
      AND u.status NOT IN ('deleted', 'suspended', 'pending_deletion')
"""


class ConnectionModel:
    def __init__(self, conn):
        self.conn = conn

    async def between(self, a_id: Any, b_id: Any, lock: bool = False) -> Optional[Dict[str, Any]]:
        row = await self.conn.fetchrow(
            f"""
            SELECT * FROM user_connections
            WHERE LEAST(requester_id, addressee_id) = LEAST($1::uuid, $2::uuid)
              AND GREATEST(requester_id, addressee_id) = GREATEST($1::uuid, $2::uuid)
            {'FOR UPDATE' if lock else ''}
            """,
            a_id, b_id,
        )
        return dict(row) if row else None

    async def get(self, connection_id: str, lock: bool = False) -> Optional[Dict[str, Any]]:
        row = await self.conn.fetchrow(
            f"SELECT * FROM user_connections WHERE id = $1 {'FOR UPDATE' if lock else ''}", connection_id,
        )
        return dict(row) if row else None

    async def ask(self, requester_id: Any, addressee_id: Any) -> str:
        """A new pending request, or an old row of this pair asked again (who asks changes)."""
        connection_id = await self.conn.fetchval(
            """
            INSERT INTO user_connections (requester_id, addressee_id) VALUES ($1, $2)
            ON CONFLICT ((LEAST(requester_id, addressee_id)), (GREATEST(requester_id, addressee_id)))
            DO UPDATE SET requester_id = EXCLUDED.requester_id, addressee_id = EXCLUDED.addressee_id,
                          status = 'pending', responded_at = NULL, updated_at = NOW()
            RETURNING id
            """,
            requester_id, addressee_id,
        )
        return str(connection_id)

    async def set_status(self, connection_id: str, status: str) -> None:
        await self.conn.execute(
            "UPDATE user_connections SET status = $2, responded_at = NOW(), updated_at = NOW() WHERE id = $1",
            connection_id, status,
        )

    async def delete(self, connection_id: str) -> None:
        await self.conn.execute("DELETE FROM user_connections WHERE id = $1", connection_id)

    async def delete_between(self, a_id: Any, b_id: Any) -> None:
        await self.conn.execute(
            """
            DELETE FROM user_connections
            WHERE LEAST(requester_id, addressee_id) = LEAST($1::uuid, $2::uuid)
              AND GREATEST(requester_id, addressee_id) = GREATEST($1::uuid, $2::uuid)
            """,
            a_id, b_id,
        )

    async def for_user(self, user_id: str, statuses: List[str]) -> List[Dict[str, Any]]:
        """Connections of these statuses with people still on the platform (not blocked either way)."""
        rows = await self.conn.fetch(
            f"""{_WITH_OTHER}
              AND c.status = ANY($2::varchar[])
              AND NOT EXISTS (
                  SELECT 1 FROM user_blocks b
                  WHERE (b.blocker_id = $1 AND b.blocked_id = u.id) OR (b.blocker_id = u.id AND b.blocked_id = $1))
            ORDER BY COALESCE(c.responded_at, c.created_at) DESC
            """,
            user_id, statuses,
        )
        return [dict(row) for row in rows]

    async def one_for_user(self, user_id: str, connection_id: str) -> Optional[Dict[str, Any]]:
        row = await self.conn.fetchrow(f"{_WITH_OTHER} AND c.id = $2", user_id, connection_id)
        return dict(row) if row else None

    # ------------------------------------------------------------------
    # Blocks
    # ------------------------------------------------------------------
    async def block(self, blocker_id: Any, blocked_id: Any) -> None:
        await self.conn.execute(
            "INSERT INTO user_blocks (blocker_id, blocked_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            blocker_id, blocked_id,
        )

    async def unblock(self, blocker_id: Any, blocked_id: Any) -> bool:
        result = await self.conn.execute(
            "DELETE FROM user_blocks WHERE blocker_id = $1 AND blocked_id = $2", blocker_id, blocked_id,
        )
        return result.endswith(" 1")

    async def has_blocked(self, blocker_id: Any, blocked_id: Any) -> bool:
        return bool(await self.conn.fetchval(
            "SELECT 1 FROM user_blocks WHERE blocker_id = $1 AND blocked_id = $2", blocker_id, blocked_id,
        ))

    async def blocked_by(self, blocker_id: str) -> List[Dict[str, Any]]:
        rows = await self.conn.fetch(
            """
            SELECT u.id, u.display_name, u.user_type, u.is_verified, b.created_at AS blocked_at
            FROM user_blocks b JOIN users u ON u.id = b.blocked_id
            WHERE b.blocker_id = $1
            ORDER BY b.created_at DESC
            """,
            blocker_id,
        )
        return [dict(row) for row in rows]
