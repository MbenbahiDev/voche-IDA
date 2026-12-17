"""
SQL for chats and their messages. The rules (who may start, join and write in a chat) are in
services/chat_service.py and services/messaging_rules.py.
"""
from typing import Any, Dict, List, Optional, Sequence


def direct_key(a_id: Any, b_id: Any) -> str:
    """The two people of a direct chat, in order: one chat per pair (and per Request)."""
    first, second = sorted((str(a_id), str(b_id)))
    return f"{first}:{second}"


# A chat as one member sees it: their role and unread count, the Request it's about, and the last message
_CHAT_FOR_MEMBER = """
    SELECT c.*, m.role AS my_role, m.joined_at, m.last_read_at,
           r.title AS request_title, r.status AS request_status, r.posted_by_user_id AS request_author_id,
           (SELECT COUNT(*) FROM chat_members x WHERE x.channel_id = c.id) AS member_count,
           (SELECT COUNT(*) FROM direct_messages dm
             WHERE dm.channel_id = c.id AND NOT dm.is_deleted AND dm.sender_id IS DISTINCT FROM $1
               AND dm.created_at > COALESCE(m.last_read_at, m.joined_at)) AS unread,
           lm.id AS last_id, lm.body AS last_body, lm.is_deleted AS last_deleted,
           lm.sender_id AS last_sender_id, lm.created_at AS last_created_at
    FROM chat_members m
    JOIN chat_channels c ON c.id = m.channel_id
    LEFT JOIN requests r ON r.id = c.request_id
    LEFT JOIN LATERAL (
        SELECT id, body, is_deleted, sender_id, created_at FROM direct_messages
        WHERE channel_id = c.id ORDER BY created_at DESC, id DESC LIMIT 1
    ) lm ON TRUE
    WHERE m.user_id = $1
"""

_MESSAGE = """
    SELECT dm.*, u.display_name AS sender_name, u.user_type AS sender_type, u.is_verified AS sender_verified
    FROM direct_messages dm
    LEFT JOIN users u ON u.id = dm.sender_id
"""


class ChatModel:
    def __init__(self, conn):
        self.conn = conn

    # ------------------------------------------------------------------
    # Chats and members
    # ------------------------------------------------------------------
    async def find_direct(self, a_id: Any, b_id: Any, request_id: Optional[str]) -> Optional[str]:
        channel_id = await self.conn.fetchval(
            """
            SELECT id FROM chat_channels
            WHERE channel_type = 'direct' AND direct_key = $1 AND request_id IS NOT DISTINCT FROM $2::uuid
            """,
            direct_key(a_id, b_id), request_id,
        )
        return str(channel_id) if channel_id else None

    async def create_direct(self, creator_id: Any, other_id: Any, request_id: Optional[str]) -> str:
        """Create the chat with both people in it, or return the one another request just created."""
        channel_id = await self.conn.fetchval(
            """
            INSERT INTO chat_channels (channel_type, request_id, direct_key, created_by)
            VALUES ('direct', $1, $2, $3)
            ON CONFLICT (direct_key, (COALESCE(request_id, '00000000-0000-0000-0000-000000000000'::uuid)))
                WHERE channel_type = 'direct'
            DO NOTHING
            RETURNING id
            """,
            request_id, direct_key(creator_id, other_id), creator_id,
        )
        if not channel_id:
            return await self.find_direct(creator_id, other_id, request_id)
        await self.add_members(str(channel_id), [creator_id, other_id])
        return str(channel_id)

    async def create_group(self, owner_id: Any, request_id: str, title: Optional[str]) -> str:
        channel_id = await self.conn.fetchval(
            """
            INSERT INTO chat_channels (channel_type, request_id, title, created_by)
            VALUES ('group_chat', $1, $2, $3) RETURNING id
            """,
            request_id, title, owner_id,
        )
        await self.conn.execute(
            "INSERT INTO chat_members (channel_id, user_id, role) VALUES ($1, $2, 'owner')", channel_id, owner_id,
        )
        return str(channel_id)

    async def add_members(self, channel_id: str, user_ids: Sequence[Any]) -> None:
        await self.conn.executemany(
            "INSERT INTO chat_members (channel_id, user_id) VALUES ($1, $2) ON CONFLICT DO NOTHING",
            [(channel_id, user_id) for user_id in user_ids],
        )

    async def remove_member(self, channel_id: str, user_id: Any) -> bool:
        result = await self.conn.execute(
            "DELETE FROM chat_members WHERE channel_id = $1 AND user_id = $2", channel_id, user_id,
        )
        return result.endswith(" 1")

    async def lock(self, channel_id: str) -> Optional[Dict[str, Any]]:
        row = await self.conn.fetchrow("SELECT * FROM chat_channels WHERE id = $1 FOR UPDATE", channel_id)
        return dict(row) if row else None

    async def for_member(self, user_id: str, channel_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """The member's chats, most recent first; or one chat, if they are in it."""
        if channel_id:
            rows = await self.conn.fetch(f"{_CHAT_FOR_MEMBER} AND c.id = $2", user_id, channel_id)
        else:
            rows = await self.conn.fetch(
                f"{_CHAT_FOR_MEMBER} ORDER BY COALESCE(c.last_message_at, c.created_at) DESC, c.id", user_id,
            )
        return [dict(row) for row in rows]

    async def members(self, channel_ids: Sequence[Any]) -> Dict[str, List[Dict[str, Any]]]:
        """Members of each chat: the owner first, then by when they joined."""
        found: Dict[str, List[Dict[str, Any]]] = {str(cid): [] for cid in channel_ids}
        if not channel_ids:
            return found
        rows = await self.conn.fetch(
            """
            SELECT cm.channel_id, cm.role, cm.joined_at, u.id, u.display_name, u.user_type, u.is_verified,
                   u.audience, u.status
            FROM chat_members cm JOIN users u ON u.id = cm.user_id
            WHERE cm.channel_id = ANY($1::uuid[])
            ORDER BY (cm.role = 'owner') DESC, cm.joined_at, u.id
            """,
            list(channel_ids),
        )
        for row in rows:
            item = dict(row)
            found[str(item.pop("channel_id"))].append(item)
        return found

    async def is_member(self, channel_id: str, user_id: Any) -> bool:
        return bool(await self.conn.fetchval(
            "SELECT 1 FROM chat_members WHERE channel_id = $1 AND user_id = $2", channel_id, user_id,
        ))

    async def mark_read(self, channel_id: str, user_id: Any) -> None:
        await self.conn.execute(
            "UPDATE chat_members SET last_read_at = clock_timestamp() WHERE channel_id = $1 AND user_id = $2",
            channel_id, user_id,
        )

    async def unread_total(self, user_id: str) -> Dict[str, int]:
        row = await self.conn.fetchrow(
            """
            SELECT COALESCE(SUM(unread), 0)::int AS unread, COUNT(*) FILTER (WHERE unread > 0)::int AS chats
            FROM (
                SELECT (SELECT COUNT(*) FROM direct_messages dm
                         WHERE dm.channel_id = m.channel_id AND NOT dm.is_deleted
                           AND dm.sender_id IS DISTINCT FROM $1
                           AND dm.created_at > COALESCE(m.last_read_at, m.joined_at)) AS unread
                FROM chat_members m WHERE m.user_id = $1
            ) per_chat
            """,
            user_id,
        )
        return {"unread": row["unread"], "chats": row["chats"]}

    async def chats_started_today(self, user_id: Any) -> int:
        return await self.conn.fetchval(
            "SELECT COUNT(*) FROM chat_channels WHERE created_by = $1 AND created_at > NOW() - INTERVAL '1 day'",
            user_id,
        )

    # ------------------------------------------------------------------
    # Messages
    # ------------------------------------------------------------------
    async def add_message(self, channel_id: str, sender_id: Any, body: str) -> Dict[str, Any]:
        message_id = await self.conn.fetchval(
            """
            INSERT INTO direct_messages (channel_id, sender_id, body, created_at)
            VALUES ($1, $2, $3, clock_timestamp()) RETURNING id
            """,
            channel_id, sender_id, body,
        )
        await self.conn.execute(
            "UPDATE chat_channels SET last_message_at = clock_timestamp() WHERE id = $1", channel_id,
        )
        return await self.message(str(message_id))

    async def message(self, message_id: str) -> Optional[Dict[str, Any]]:
        row = await self.conn.fetchrow(f"{_MESSAGE} WHERE dm.id = $1", message_id)
        return dict(row) if row else None

    async def messages(self, channel_id: str, before: Optional[str], limit: int) -> List[Dict[str, Any]]:
        """Up to `limit` messages before the given one (or the latest), oldest first."""
        rows = await self.conn.fetch(
            f"""
            SELECT * FROM (
                {_MESSAGE}
                WHERE dm.channel_id = $1
                  AND ($2::uuid IS NULL OR (dm.created_at, dm.id) <
                       (SELECT created_at, id FROM direct_messages WHERE id = $2::uuid))
                ORDER BY dm.created_at DESC, dm.id DESC
                LIMIT {int(limit)}
            ) page ORDER BY created_at, id
            """,
            channel_id, before,
        )
        return [dict(row) for row in rows]

    async def delete_message(self, message_id: str) -> None:
        """The sender takes it back: the text is removed, a 'message deleted' line stays."""
        await self.conn.execute(
            "UPDATE direct_messages SET is_deleted = TRUE, body = '', deleted_at = NOW() WHERE id = $1", message_id,
        )

    async def sent_recently(self, sender_id: Any, seconds: int) -> int:
        return await self.conn.fetchval(
            "SELECT COUNT(*) FROM direct_messages WHERE sender_id = $1 AND created_at > NOW() - make_interval(secs => $2)",
            sender_id, seconds,
        )
