"""
Data for the VOCHE Team / Security portal: platform health, what waits for review in each tab,
a few platform figures, and the audit log (filters for the team, a CSV export for admins).
"""
import csv
import io
import json
import logging
import time
from datetime import date, datetime, time as day_time, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.db.redis import get_redis_client
from app.models.moderation_model import OPEN_REPORT_STATUSES
from app.services.connection_manager import manager as live_notifications
from app.services.system_service import _app_start_time

logger = logging.getLogger(__name__)

# Audit log categories shown as filters in the portal, by action name prefix
AUDIT_CATEGORIES = {
    "moderation": "moderation.%",
    "verification": "verification.%",
    "request": "request.%",
    "resource": "resource.%",
    "event": "event.%",
    "trial": "trial%",
    "organisation": "organisation.%",
    "survey": "survey.%",
    "account": "account.%",
    "file": "file.%",
    "system": "system.%",
    "audit": "audit.%",
}

# How long entries are kept is not decided yet: shown with the log until it is
AUDIT_RETENTION = (
    "Entries are kept and can't be changed or deleted. How long they are kept is waiting for "
    "legal sign-off (FADP / GDPR)."
)

EXPORT_MAX_ROWS = 10000
EXPORT_COLUMNS = ["time", "person", "role", "action", "target_type", "target_id", "details"]


async def admin_overview(conn) -> Dict[str, Any]:
    database = "connected"
    try:
        await conn.fetchval("SELECT 1")
    except Exception:  # noqa: BLE001
        database = "disconnected"

    redis = "connected"
    try:
        client = await get_redis_client()
        await client.ping()
    except Exception:  # noqa: BLE001
        redis = "unavailable"

    queues = await conn.fetchrow(
        """
        SELECT
            (SELECT COUNT(*) FROM content_reports WHERE status = ANY($1::text[])) AS open_reports,
            (SELECT COUNT(*) FROM content_reports
              WHERE status = ANY($1::text[]) AND priority = 'critical') AS critical_reports,
            (SELECT COUNT(*) FROM content_reports
              WHERE status = ANY($1::text[]) AND source = 'auto_filter') AS open_flags,
            (SELECT COUNT(*) FROM content_reports
              WHERE status = ANY($1::text[]) AND source = 'auto_filter' AND priority = 'critical') AS critical_flags,
            (SELECT COUNT(*) FROM content_reports
              WHERE status = ANY($1::text[]) AND source = 'user') AS open_member_reports,
            (SELECT COUNT(*) FROM content_reports
              WHERE status = ANY($1::text[]) AND source = 'user' AND priority = 'critical') AS critical_member_reports,
            (SELECT COUNT(*) FROM content_reports
              WHERE escalation IS NOT NULL AND escalation_sent_at IS NULL) AS escalations_waiting,
            (SELECT COUNT(*) FROM verifications
              WHERE status = 'pending' AND target_type = 'health_worker') AS pending_licences,
            (SELECT COUNT(*) FROM verifications WHERE status = 'pending') AS pending_verifications,
            (SELECT COUNT(*) FROM resources WHERE approval_status = 'pending') AS pending_resources,
            (SELECT COUNT(*) FROM events WHERE approval_status = 'pending') AS pending_events,
            (SELECT COUNT(*) FROM requests WHERE status = 'pending_security_check') AS pending_requests
        """,
        list(OPEN_REPORT_STATUSES),
    )
    by_type = await conn.fetch(
        "SELECT COALESCE(user_type, 'no_role') AS user_type, COUNT(*) AS total "
        "FROM users WHERE status <> 'deleted' GROUP BY 1 ORDER BY 2 DESC"
    )
    team = await conn.fetch(
        "SELECT platform_role, COUNT(*) AS total FROM users "
        "WHERE status <> 'deleted' AND platform_role <> 'user' GROUP BY 1"
    )
    activity = await conn.fetchrow(
        """
        SELECT
            (SELECT COUNT(*) FROM users
              WHERE status <> 'deleted' AND created_at > NOW() - INTERVAL '7 days') AS new_users,
            (SELECT COUNT(*) FROM users WHERE status = 'suspended') AS suspended,
            (SELECT COUNT(*) FROM forum_posts
              WHERE NOT COALESCE(is_deleted, FALSE) AND created_at > NOW() - INTERVAL '7 days') AS posts,
            (SELECT COUNT(*) FROM moderation_actions
              WHERE created_at > NOW() - INTERVAL '7 days') AS moderation_actions
        """
    )

    return {
        "health": {
            "status": "operational" if database == "connected" else "degraded",
            "database": database,
            "redis": redis,
            "uptime_seconds": round(time.time() - _app_start_time),
            # Counted on the backend instance that answered this request
            "live_connections": live_notifications.connection_count(),
            "live_via_redis": live_notifications.is_listening(),
        },
        "queues": dict(queues),
        "users": {
            "total": sum(r["total"] for r in by_type),
            "by_type": {r["user_type"]: r["total"] for r in by_type},
            # The VOCHE Team, also counted in by_type under their own type
            "by_role": {"security": 0, "admin": 0, **{r["platform_role"]: r["total"] for r in team}},
            "new_last_7_days": activity["new_users"],
            "suspended": activity["suspended"],
        },
        "activity": {
            "posts_last_7_days": activity["posts"],
            "moderation_actions_last_7_days": activity["moderation_actions"],
        },
    }


def _audit_where(
    category: Optional[str] = None,
    actor_id: Optional[str] = None,
    team_only: bool = False,
    target_type: Optional[str] = None,
    target_id: Optional[str] = None,
    search: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
) -> Tuple[str, List[Any]]:
    """The WHERE clause for the audit log filters. Dates are whole days in UTC, both included."""
    params: List[Any] = []
    conditions: List[str] = []

    def add(sql: str, value: Any) -> None:
        params.append(value)
        conditions.append(sql.format(f"${len(params)}"))

    if category:
        add("a.action LIKE {}", AUDIT_CATEGORIES[category])
    if actor_id:
        add("a.user_id = {}::uuid", actor_id)
    if team_only:
        conditions.append("u.platform_role IN ('security', 'admin')")
    if target_type:
        add("a.target_type = {}", target_type)
    if target_id:
        add("a.target_id = {}::uuid", target_id)
    if search:
        like = "%" + search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        add("(a.action ILIKE {0} OR a.metadata::text ILIKE {0} "
            "OR COALESCE(u.display_name, '') ILIKE {0} OR COALESCE(u.email, '') ILIKE {0})", like)
    if date_from:
        add("a.created_at >= {}", datetime.combine(date_from, day_time.min, tzinfo=timezone.utc))
    if date_to:
        add("a.created_at < {}", datetime.combine(date_to + timedelta(days=1), day_time.min, tzinfo=timezone.utc))
    return (" AND ".join(conditions) or "TRUE"), params


_AUDIT_SELECT = """
    SELECT a.log_id, a.user_id, a.action, a.target_type, a.target_id, a.metadata, a.created_at,
           COALESCE(NULLIF(TRIM(u.display_name), ''), u.email) AS actor_name,
           u.platform_role AS actor_role
    FROM audit_logs a
    LEFT JOIN users u ON u.id = a.user_id
"""


def _with_metadata(row) -> Dict[str, Any]:
    item = dict(row)
    if isinstance(item.get("metadata"), str):
        try:
            item["metadata"] = json.loads(item["metadata"])
        except ValueError:
            item["metadata"] = {}
    return item


async def list_audit_logs(conn, page: int = 1, limit: int = 25, **filters) -> Dict[str, Any]:
    """Most recent first, with the name and VOCHE Team role of whoever acted (none for system actions)."""
    where, params = _audit_where(**filters)
    total = await conn.fetchval(
        f"SELECT COUNT(*) FROM audit_logs a LEFT JOIN users u ON u.id = a.user_id WHERE {where}", *params
    )
    rows = await conn.fetch(
        f"{_AUDIT_SELECT} WHERE {where} ORDER BY a.created_at DESC "
        f"LIMIT ${len(params) + 1} OFFSET ${len(params) + 2}",
        *params, limit, (page - 1) * limit,
    )
    return {
        "data": [_with_metadata(r) for r in rows],
        "meta": {
            "total": total, "page": page, "limit": limit, "total_pages": max(1, -(-total // limit)),
            "retention": AUDIT_RETENTION,
        },
    }


def _cell(value: Any) -> str:
    """A CSV cell a spreadsheet won't run as a formula (text from members can start with = + - @)."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


async def export_audit_logs(conn, admin: Dict[str, Any], **filters) -> Tuple[str, int]:
    """The filtered log as CSV, most recent first, at most EXPORT_MAX_ROWS rows. The export itself is
    recorded in the log. Returns the CSV text and the number of rows."""
    from app.services.audit_service import AuditService

    where, params = _audit_where(**filters)
    rows = await conn.fetch(
        f"{_AUDIT_SELECT} WHERE {where} ORDER BY a.created_at DESC LIMIT ${len(params) + 1}",
        *params, EXPORT_MAX_ROWS,
    )
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(EXPORT_COLUMNS)
    for row in rows:
        item = _with_metadata(row)
        writer.writerow([_cell(v) for v in (
            item["created_at"].isoformat() if item["created_at"] else "",
            item["actor_name"] or ("System" if not item["user_id"] else "Deleted account"),
            item["actor_role"] or "",
            item["action"],
            item["target_type"] or "",
            item["target_id"] or "",
            json.dumps(item["metadata"] or {}, default=str, ensure_ascii=False),
        )])

    await AuditService(conn).log_action(
        user_id=str(admin["id"]),
        action="audit.exported",
        metadata={
            "rows": len(rows),
            "filters": {k: (str(v) if v is not None else None) for k, v in filters.items() if v not in (None, False)},
        },
    )
    return out.getvalue(), len(rows)
