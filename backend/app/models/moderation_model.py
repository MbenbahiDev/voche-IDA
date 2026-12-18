from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional

from app.models.base_model import DBModel

OPEN_REPORT_STATUSES = ("pending", "under_review")
CLOSED_REPORT_STATUSES = ("actioned", "dismissed", "reviewed", "resolved")
VISIBLE_STATUSES_FOR_AUTHOR = ("pending", "flagged")

# Reports from this many different users hide the content until a moderator reviews it
USER_REPORTS_TO_FLAG = 3

_TABLES = {
    "post": ("forum_posts", "post_id"),
    "comment": ("comments", "comment_id"),
}


@dataclass(frozen=True)
class Reportable:
    """How to find one type of content that can be reported.

    sql takes a list of ids ($1) and returns: target_id, author_id, title, content and
    visible (can members see it? only visible content can be reported).
    link is its page in the app, with {id} in it."""
    sql: str
    link: Optional[str] = None


# Posts and comments are handled separately: moderators can hide and delete them.
# To make a new type reportable, add it here (its name is already in ReportTargetType).
REPORTABLE: Dict[str, Reportable] = {
    "user": Reportable(
        """
        SELECT u.id AS target_id, u.id AS author_id, u.display_name AS title, up.bio AS content,
               u.status = 'active' AS visible
        FROM users u LEFT JOIN user_profiles up ON up.user_id = u.id
        WHERE u.id = ANY($1::uuid[])
        """
    ),
    "organisation": Reportable(
        """
        SELECT org_id AS target_id, NULL::uuid AS author_id, org_name AS title,
               description AS content, TRUE AS visible
        FROM organizations WHERE org_id = ANY($1::uuid[])
        """
    ),
    "trial": Reportable(
        """
        SELECT trial_id AS target_id, NULL::uuid AS author_id, title, summary AS content,
               status <> 'Draft' AS visible
        FROM clinical_trials WHERE trial_id = ANY($1::uuid[])
        """,
        link="/trials/{id}",
    ),
    "event": Reportable(
        """
        SELECT event_id AS target_id, created_by AS author_id, title, description AS content,
               approval_status = 'approved' AS visible
        FROM events WHERE event_id = ANY($1::uuid[])
        """,
        link="/events/{id}",
    ),
    "resource": Reportable(
        """
        SELECT resource_id AS target_id, submitted_by AS author_id, title, description AS content,
               approval_status = 'approved' AS visible
        FROM resources WHERE resource_id = ANY($1::uuid[])
        """,
        link="/resources/{id}",
    ),
    "request": Reportable(
        """
        SELECT id AS target_id, posted_by_user_id AS author_id, title, description AS content,
               status NOT IN ('draft', 'pending_security_check', 'changes_requested', 'rejected') AS visible
        FROM requests WHERE id = ANY($1::uuid[])
        """,
        link="/requests/{id}",
    ),
    # Messages are private: no link. Only people in the chat can report one (moderation_service checks it),
    # and the report keeps a copy of the text, so it stays for Security even if the sender deletes it.
    "message": Reportable(
        """
        SELECT dm.id AS target_id, dm.sender_id AS author_id, dm.channel_id,
               CASE WHEN c.channel_type = 'group_chat' THEN 'Message in a group chat' ELSE 'Message in a chat' END AS title,
               dm.body AS content, NOT dm.is_deleted AS visible
        FROM direct_messages dm JOIN chat_channels c ON c.id = dm.channel_id
        WHERE dm.id = ANY($1::uuid[])
        """
    ),
}


class ModerationModel(DBModel):
    """Database access for content reports, content states and moderator actions."""

    # ------------------------------------------------------------------
    # Reports raised by the automatic filter
    # ------------------------------------------------------------------
    async def save_auto_report(
        self,
        target_type: str,
        target_id: str,
        content: str,
        reason: str,
        description: str,
        priority: str,
        escalation: Optional[str] = None,
    ) -> Dict[str, Any]:
        """One open automatic report per item: a later edit refreshes it. An edit never removes an
        escalation tag. "was_critical" and "was_escalated" say what the report already was before."""
        existing = await self.conn.fetchrow(
            """
            SELECT report_id, priority, escalation FROM content_reports
            WHERE target_type = $1 AND target_id = $2
              AND source = 'auto_filter' AND status = ANY($3::text[])
            """,
            target_type, target_id, list(OPEN_REPORT_STATUSES),
        )
        if existing:
            row = await self.conn.fetchrow(
                """
                UPDATE content_reports
                SET reason = $2, description = $3, priority = $4, target_content = $5,
                    escalation = CASE WHEN escalation_sent_at IS NOT NULL THEN escalation
                                      ELSE COALESCE($6, escalation) END
                WHERE report_id = $1
                RETURNING *
                """,
                existing["report_id"], reason, description, priority, content, escalation,
            )
        else:
            row = await self.conn.fetchrow(
                """
                INSERT INTO content_reports (
                    reporter_id, target_type, target_id, target_content,
                    reason, description, status, source, priority, escalation, created_at
                )
                VALUES (NULL, $1, $2, $3, $4, $5, 'pending', 'auto_filter', $6, $7, NOW())
                RETURNING *
                """,
                target_type, target_id, content, reason, description, priority, escalation,
            )
        return {
            **self._record_to_dict(row),
            "was_critical": bool(existing and existing["priority"] == "critical"),
            "was_escalated": bool(existing and existing["escalation"] == "pharmacovigilance"),
        }

    # ------------------------------------------------------------------
    # Reports sent by users
    # ------------------------------------------------------------------
    async def has_reported(self, reporter_id: str, target_type: str, target_id: str) -> bool:
        return await self.conn.fetchval(
            """
            SELECT EXISTS (
                SELECT 1 FROM content_reports
                WHERE reporter_id = $1 AND target_type = $2 AND target_id = $3
            )
            """,
            reporter_id, target_type, target_id,
        )

    async def save_user_report(
        self,
        reporter_id: str,
        target_type: str,
        target_id: str,
        content: Optional[str],
        reason: str,
        description: Optional[str],
        priority: str,
        escalation: Optional[str] = None,
    ) -> Dict[str, Any]:
        row = await self.conn.fetchrow(
            """
            INSERT INTO content_reports (
                reporter_id, target_type, target_id, target_content,
                reason, description, status, source, priority, escalation, created_at
            )
            VALUES ($1, $2, $3, $4, $5, $6, 'pending', 'user', $7, $8, NOW())
            RETURNING report_id, reporter_id, target_type, target_id,
                      reason, status, priority, escalation, created_at
            """,
            reporter_id, target_type, target_id, content, reason, description, priority, escalation,
        )
        return self._record_to_dict(row)

    # ------------------------------------------------------------------
    # Escalation tags (pharmacovigilance, legal)
    # ------------------------------------------------------------------
    async def set_escalation(self, report_id: str, escalation: Optional[str]) -> None:
        await self.conn.execute(
            "UPDATE content_reports SET escalation = $2 WHERE report_id = $1", report_id, escalation,
        )

    async def mark_escalation_sent(self, report_id: str, staff_id: str, note: str) -> None:
        await self.conn.execute(
            """
            UPDATE content_reports
            SET escalation_sent_at = NOW(), escalation_sent_by = $2, escalation_note = $3
            WHERE report_id = $1
            """,
            report_id, staff_id, note,
        )

    async def get_escalation(self, report_id: str) -> Dict[str, Any]:
        row = await self.conn.fetchrow(
            """
            SELECT cr.report_id, cr.escalation, cr.escalation_sent_at, cr.escalation_sent_by,
                   su.display_name AS escalation_sent_by_name, cr.escalation_note
            FROM content_reports cr
            LEFT JOIN users su ON su.id = cr.escalation_sent_by
            WHERE cr.report_id = $1
            """,
            report_id,
        )
        return self._record_to_dict(row)

    # ------------------------------------------------------------------
    # User reports: flag content once enough different users report it
    # ------------------------------------------------------------------
    async def flag_if_reported_enough(self, target_type: str, target_id: str) -> bool:
        if target_type not in _TABLES:
            return False
        reporters = await self.conn.fetchval(
            """
            SELECT COUNT(DISTINCT reporter_id) FROM content_reports
            WHERE target_type = $1 AND target_id = $2
              AND source = 'user' AND status = ANY($3::text[])
            """,
            target_type, target_id, list(OPEN_REPORT_STATUSES),
        )
        if reporters < USER_REPORTS_TO_FLAG:
            return False
        table, key = _TABLES[target_type]
        flagged = await self.conn.fetchval(
            f"""
            UPDATE {table}
            SET moderation_status = 'flagged',
                flagged_reason = $2
            WHERE {key} = $1 AND moderation_status = 'approved'
            RETURNING {key}
            """,
            target_id, f"Reported by {reporters} users",
        )
        if flagged:
            await self.conn.execute(
                """
                UPDATE content_reports SET priority = 'high'
                WHERE target_type = $1 AND target_id = $2
                  AND status = ANY($3::text[]) AND priority = 'normal'
                """,
                target_type, target_id, list(OPEN_REPORT_STATUSES),
            )
            if target_type == "comment":
                post_id = await self.conn.fetchval("SELECT post_id FROM comments WHERE comment_id = $1", target_id)
                await self.recount_replies(str(post_id))
        return bool(flagged)

    # ------------------------------------------------------------------
    # Decisions
    # ------------------------------------------------------------------
    async def get_report_for_update(self, report_id: str) -> Optional[Dict[str, Any]]:
        row = await self.conn.fetchrow(
            "SELECT * FROM content_reports WHERE report_id = $1 FOR UPDATE", report_id
        )
        return self._record_to_dict(row) if row else None

    async def get_target(self, target_type: str, target_id: str) -> Optional[Dict[str, Any]]:
        """The reported content with its author (and, for a post or comment, where it lives)."""
        if target_type == "post":
            row = await self.conn.fetchrow(
                """
                SELECT post_id, community_id, user_id AS author_id, title, content,
                       moderation_status, is_deleted
                FROM forum_posts WHERE post_id = $1
                """,
                target_id,
            )
        elif target_type == "comment":
            row = await self.conn.fetchrow(
                """
                SELECT c.comment_id, c.post_id, p.community_id, c.user_id AS author_id,
                       p.title, c.content, c.moderation_status, c.is_deleted
                FROM comments c JOIN forum_posts p ON p.post_id = c.post_id
                WHERE c.comment_id = $1
                """,
                target_id,
            )
        else:
            return (await self._find_targets(target_type, [target_id])).get(str(target_id))
        return self._record_to_dict(row) if row else None

    async def _find_targets(self, target_type: str, ids: List[Any]) -> Dict[str, Dict[str, Any]]:
        """Reported content of one REPORTABLE type, by id."""
        kind = REPORTABLE.get(target_type)
        if not kind:
            return {}
        rows = await self.conn.fetch(kind.sql, [str(i) for i in ids])
        return {str(row["target_id"]): self._record_to_dict(row) for row in rows}

    async def get_user(self, user_id: str) -> Optional[Dict[str, Any]]:
        row = await self.conn.fetchrow(
            "SELECT id, user_type, platform_role, status, display_name, suspended_until FROM users WHERE id = $1",
            user_id,
        )
        return self._record_to_dict(row) if row else None

    async def set_content_status(
        self, target_type: str, target_id: str, status: str, clear_flag: bool = False
    ) -> None:
        table, key = _TABLES[target_type]
        await self.conn.execute(
            f"""
            UPDATE {table}
            SET moderation_status = $2,
                flagged_reason = CASE WHEN $3 THEN NULL ELSE flagged_reason END,
                updated_at = NOW()
            WHERE {key} = $1
            """,
            target_id, status, clear_flag,
        )

    async def recount_replies(self, post_id: str) -> None:
        """replies_count counts only the comments everyone can see."""
        await self.conn.execute(
            """
            UPDATE forum_posts SET replies_count = (
                SELECT COUNT(*) FROM comments
                WHERE post_id = $1 AND is_deleted = FALSE AND moderation_status = 'approved'
            )
            WHERE post_id = $1
            """,
            post_id,
        )

    async def suspend_user(self, user_id: str, until: Optional[datetime], reason: Optional[str]) -> None:
        """A suspension with no end date is a ban. The auth middleware refuses suspended users' tokens."""
        await self.conn.execute(
            """
            UPDATE users
            SET status = 'suspended', suspended_until = $2, suspended_reason = $3, updated_at = NOW()
            WHERE id = $1
            """,
            user_id, until, reason,
        )

    async def close_reports(
        self,
        report: Dict[str, Any],
        status: str,
        moderator_id: str,
        action: str,
        notes: Optional[str],
        whole_target: bool,
    ) -> int:
        """Close this report and, when the decision is about the content, every other open report on it."""
        if whole_target:
            result = await self.conn.execute(
                """
                UPDATE content_reports
                SET status = $3, moderator_id = $4, action_taken = $5,
                    resolution_notes = $6, resolved_at = NOW()
                WHERE target_type = $1 AND target_id = $2 AND status = ANY($7::text[])
                """,
                report["target_type"], report["target_id"], status, moderator_id, action, notes,
                list(OPEN_REPORT_STATUSES),
            )
        else:
            result = await self.conn.execute(
                """
                UPDATE content_reports
                SET status = $2, moderator_id = $3, action_taken = $4,
                    resolution_notes = $5, resolved_at = NOW()
                WHERE report_id = $1
                """,
                report["report_id"], status, moderator_id, action, notes,
            )
        return int(result.split()[-1])

    async def record_action(
        self,
        moderator_id: str,
        target_user_id: Optional[str],
        report_id: Optional[str],
        target_type: Optional[str],
        target_id: Optional[str],
        action_type: str,
        reason: Optional[str] = None,
        duration_hours: Optional[int] = None,
    ) -> Dict[str, Any]:
        row = await self.conn.fetchrow(
            """
            INSERT INTO moderation_actions (
                moderator_id, target_user_id, report_id, target_type, target_id,
                action_type, reason, duration_hours
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
            RETURNING *
            """,
            moderator_id, target_user_id, report_id, target_type, target_id,
            action_type, reason, duration_hours,
        )
        return self._record_to_dict(row)

    # ------------------------------------------------------------------
    # Queue
    # ------------------------------------------------------------------
    async def list_queue(
        self,
        status: str = "open",
        target_type: Optional[str] = None,
        priority: Optional[str] = None,
        page: int = 1,
        limit: int = 20,
        escalation: Optional[str] = None,
        source: Optional[str] = None,
    ) -> Dict[str, Any]:
        """escalation: pharmacovigilance or legal; any (either tag); waiting (tagged, not passed on yet)."""
        if status == "open":
            statuses = list(OPEN_REPORT_STATUSES)
        elif status == "closed":
            statuses = list(CLOSED_REPORT_STATUSES)
        elif status == "all":
            statuses = list(OPEN_REPORT_STATUSES) + list(CLOSED_REPORT_STATUSES)
        else:
            statuses = [status]

        params: List[Any] = [statuses]
        conditions = ["cr.status = ANY($1::text[])"]
        if target_type:
            params.append(target_type)
            conditions.append(f"cr.target_type = ${len(params)}")
        if priority:
            params.append(priority)
            conditions.append(f"cr.priority = ${len(params)}")
        if escalation == "any":
            conditions.append("cr.escalation IS NOT NULL")
        elif escalation == "waiting":
            conditions.append("cr.escalation IS NOT NULL AND cr.escalation_sent_at IS NULL")
        elif escalation:
            params.append(escalation)
            conditions.append(f"cr.escalation = ${len(params)}")
        if source:
            params.append(source)
            conditions.append(f"cr.source = ${len(params)}")
        where = " AND ".join(conditions)

        total = await self.conn.fetchval(f"SELECT COUNT(*) FROM content_reports cr WHERE {where}", *params)

        # Open reports: most urgent first, then oldest first. Closed reports: latest decision first.
        order = (
            "CASE cr.priority WHEN 'critical' THEN 0 WHEN 'high' THEN 1 ELSE 2 END, cr.created_at ASC"
            if status in ("open", "all")
            else "cr.resolved_at DESC NULLS LAST, cr.created_at DESC"
        )
        params.extend([limit, (page - 1) * limit])
        rows = await self.conn.fetch(
            f"""
            SELECT
                cr.report_id, cr.target_type, cr.target_id, cr.reason, cr.description,
                cr.source, cr.priority, cr.status, cr.created_at, cr.resolved_at,
                cr.action_taken, cr.resolution_notes, cr.target_content AS reported_content,
                cr.escalation, cr.escalation_sent_at, cr.escalation_note,
                cr.escalation_sent_by, su.display_name AS escalation_sent_by_name,
                cr.reporter_id, ru.display_name AS reporter_name,
                cr.moderator_id, mu.display_name AS moderator_name,
                COALESCE(p.post_id, c.post_id) AS post_id,
                COALESCE(p.community_id, cp.community_id) AS community_id,
                COALESCE(p.title, cp.title) AS post_title,
                COALESCE(p.content, c.content) AS current_content,
                COALESCE(p.moderation_status, c.moderation_status) AS content_status,
                COALESCE(p.moderation_score, c.moderation_score) AS moderation_score,
                COALESCE(p.flagged_reason, c.flagged_reason) AS flagged_reason,
                COALESCE(p.is_deleted, c.is_deleted) AS content_deleted,
                au.id AS author_id, au.display_name AS author_name, au.user_type AS author_type,
                au.platform_role AS author_role,
                au.status AS author_status, au.suspended_until AS author_suspended_until,
                (
                    SELECT COUNT(*) FROM content_reports o
                    WHERE o.target_type = cr.target_type AND o.target_id = cr.target_id
                      AND o.status IN ('pending', 'under_review')
                ) AS open_reports_on_target
            FROM content_reports cr
            LEFT JOIN users ru ON ru.id = cr.reporter_id
            LEFT JOIN users mu ON mu.id = cr.moderator_id
            LEFT JOIN users su ON su.id = cr.escalation_sent_by
            LEFT JOIN forum_posts p ON cr.target_type = 'post' AND p.post_id = cr.target_id
            LEFT JOIN comments c ON cr.target_type = 'comment' AND c.comment_id = cr.target_id
            LEFT JOIN forum_posts cp ON cp.post_id = c.post_id
            LEFT JOIN users au ON au.id = CASE
                WHEN cr.target_type = 'user' THEN cr.target_id
                ELSE COALESCE(p.user_id, c.user_id)
            END
            WHERE {where}
            ORDER BY {order}
            LIMIT ${len(params) - 1} OFFSET ${len(params)}
            """,
            *params,
        )
        items = self._records_to_list(rows)
        await self._add_target_details(items)

        history = await self.author_history([i["author_id"] for i in items if i["author_id"]])
        for item in items:
            item["author_history"] = history.get(item["author_id"], _empty_history()) if item["author_id"] else None

        return {
            "data": items,
            "meta": {
                "total": total,
                "page": page,
                "limit": limit,
                "pages": (total + limit - 1) // limit if limit else 0,
            },
        }

    async def _add_target_details(self, items: List[Dict[str, Any]]) -> None:
        """Title, link, content and author of reported content that isn't a post or comment."""
        by_type: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for item in items:
            if item["target_type"] in REPORTABLE:
                by_type[item["target_type"]].append(item)

        for target_type, group in by_type.items():
            targets = await self._find_targets(target_type, [i["target_id"] for i in group])
            link = REPORTABLE[target_type].link
            for item in group:
                target = targets.get(str(item["target_id"]))
                if not target:
                    continue
                item["target_title"] = target["title"]
                item["target_link"] = link.format(id=item["target_id"]) if link else None
                item["current_content"] = target["content"]
                item["author_id"] = target["author_id"]

        unknown = {i["author_id"] for i in items if i["author_id"] and not i["author_name"]}
        if not unknown:
            return
        users = await self.conn.fetch(
            "SELECT id, display_name, user_type, platform_role, status, suspended_until FROM users WHERE id = ANY($1::uuid[])",
            list(unknown),
        )
        authors = {u["id"]: u for u in users}
        for item in items:
            author = authors.get(item["author_id"])
            if author:
                item["author_name"] = author["display_name"]
                item["author_type"] = author["user_type"]
                item["author_role"] = author["platform_role"]
                item["author_status"] = author["status"]
                item["author_suspended_until"] = author["suspended_until"]

    async def author_history(self, author_ids: List[Any]) -> Dict[Any, Dict[str, Any]]:
        """Past moderator actions against each author, and reports about their posts, replies and profile."""
        ids = list({str(a) for a in author_ids})
        if not ids:
            return {}
        actions = await self.conn.fetch(
            """
            SELECT target_user_id,
                   COUNT(*) FILTER (WHERE action_type = 'warn_user') AS warnings,
                   COUNT(*) FILTER (WHERE action_type = 'suspend_user') AS suspensions,
                   COUNT(*) FILTER (WHERE action_type = 'ban_user') AS bans,
                   COUNT(*) FILTER (WHERE action_type IN ('hide_content', 'delete_content')) AS content_removed,
                   MAX(created_at) AS last_action_at
            FROM moderation_actions
            WHERE target_user_id = ANY($1::uuid[])
            GROUP BY target_user_id
            """,
            ids,
        )
        reports = await self.conn.fetch(
            """
            SELECT COALESCE(p.user_id, c.user_id, u.id) AS author_id,
                   COUNT(*) AS reports_received,
                   COUNT(*) FILTER (WHERE cr.status = 'actioned') AS reports_upheld
            FROM content_reports cr
            LEFT JOIN forum_posts p ON cr.target_type = 'post' AND p.post_id = cr.target_id
            LEFT JOIN comments c ON cr.target_type = 'comment' AND c.comment_id = cr.target_id
            LEFT JOIN users u ON cr.target_type = 'user' AND u.id = cr.target_id
            WHERE COALESCE(p.user_id, c.user_id, u.id) = ANY($1::uuid[])
            GROUP BY 1
            """,
            ids,
        )
        history: Dict[Any, Dict[str, Any]] = {}
        for row in actions:
            entry = history.setdefault(row["target_user_id"], _empty_history())
            entry.update({k: row[k] for k in ("warnings", "suspensions", "bans", "content_removed", "last_action_at")})
        for row in reports:
            entry = history.setdefault(row["author_id"], _empty_history())
            entry.update({"reports_received": row["reports_received"], "reports_upheld": row["reports_upheld"]})
        return history


def _empty_history() -> Dict[str, Any]:
    return {
        "warnings": 0,
        "suspensions": 0,
        "bans": 0,
        "content_removed": 0,
        "reports_received": 0,
        "reports_upheld": 0,
        "last_action_at": None,
    }
