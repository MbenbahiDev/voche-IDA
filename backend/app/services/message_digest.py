"""
Emails about unread messages (milestone 2.3, step 5d).

Messages don't send an email each: the unread badge and live events cover people who are on VOCHE.
Someone who leaves messages unread for a while gets one short email, how often depending on their
notification frequency: at most every hour ("instant"), once a day, or once a week. The email says how
many messages and from whom, never what they say. People who turned email alerts off get none.
"""
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from app.core.config import settings
from app.services.email import EmailService

logger = logging.getLogger(__name__)

# Leave people this long to read a message on VOCHE before emailing them about it
WAIT_MINUTES = 15
GAP = {"instant": timedelta(hours=1), "daily": timedelta(days=1), "weekly": timedelta(days=7)}

_UNREAD = """
    WITH unread AS (
        SELECT m.user_id, dm.sender_id, dm.created_at
        FROM chat_members m
        JOIN direct_messages dm ON dm.channel_id = m.channel_id
        WHERE NOT dm.is_deleted AND dm.sender_id IS DISTINCT FROM m.user_id
          AND dm.created_at > COALESCE(m.last_read_at, m.joined_at)
          AND dm.created_at <= NOW() - make_interval(mins => $1)
    )
    SELECT u.id, u.email, u.display_name, u.notification_preferences, u.message_digest_sent_at,
           COUNT(*) AS unread,
           COUNT(DISTINCT un.sender_id) AS sender_count,
           (ARRAY_AGG(DISTINCT COALESCE(s.display_name, 'a member')))[1:3] AS senders
    FROM unread un
    JOIN users u ON u.id = un.user_id
    LEFT JOIN users s ON s.id = un.sender_id
    WHERE u.status = 'active' AND u.email IS NOT NULL
    GROUP BY u.id
    -- Only when something arrived since the last email
    HAVING MAX(un.created_at) > COALESCE(u.message_digest_sent_at, '-infinity'::timestamptz)
"""


def _preferences(raw: Any) -> Dict[str, Any]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    return raw if isinstance(raw, dict) else {}


def _due(preferences: Dict[str, Any], last_sent: Optional[datetime], now: datetime) -> bool:
    if preferences.get("emailAlerts") is False:
        return False
    gap = GAP.get(preferences.get("frequency") or "instant", GAP["instant"])
    return last_sent is None or now - last_sent >= gap


def _from(senders: list, count: int) -> str:
    names = [s for s in senders if s]
    if count > len(names):
        return f"{', '.join(names)} and {count - len(names)} more" if names else f"{count} people"
    if len(names) > 1:
        return f"{', '.join(names[:-1])} and {names[-1]}"
    return names[0] if names else "a member"


async def send_message_digests(conn) -> int:
    """Email everyone who is due one. Returns how many emails went out."""
    now = datetime.now(timezone.utc)
    sent = 0
    for row in await conn.fetch(_UNREAD, WAIT_MINUTES):
        if not _due(_preferences(row["notification_preferences"]), row["message_digest_sent_at"], now):
            continue
        count = row["unread"]
        plural = "s" if count != 1 else ""
        text = (
            f"Hello {row['display_name'] or 'there'},\n\n"
            f"You have {count} unread message{plural} on VOCHE from {_from(list(row['senders'] or []), row['sender_count'])}.\n\n"
            "Messages stay on VOCHE: open it to read and answer them."
        )
        await EmailService.send_message(row["email"], f"You have {count} unread message{plural} on VOCHE", text,
                                        link=f"{settings.frontend_url}/messages")
        await conn.execute("UPDATE users SET message_digest_sent_at = NOW() WHERE id = $1", row["id"])
        sent += 1
    return sent
