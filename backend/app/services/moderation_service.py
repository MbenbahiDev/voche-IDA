"""
Content moderation: the automatic filter and moderator decisions.

The filter scores text with the editable rules in app/core/moderation_rules.py.
Possible side effects and medical advice are only flagged, never held: they reach the queue
with a pharmacovigilance or legal escalation tag, and flag_text() lets any block use the filter.
Moderator decisions change the content's status, can warn, suspend or ban its author,
close every open report on that content, and are recorded in moderation_actions,
the audit log and a notification to the author.
"""
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from app.core import moderation_rules as rules
from app.core.roles import is_admin, is_security
from app.models.moderation_model import ModerationModel, OPEN_REPORT_STATUSES, REPORTABLE
from app.schemas.notification import NotificationType
from app.services.audit_service import AuditService
from app.services.notification_service import NotificationService

logger = logging.getLogger(__name__)


# ======================================================================
# AUTOMATIC FILTER
# ======================================================================

_COMPILED = {
    category: [(re.compile(rule.pattern, re.IGNORECASE), rule) for rule in category_rules]
    for category, category_rules in rules.RULES.items()
}
_LINK = re.compile(r"(https?://|www\.)\S+", re.IGNORECASE)
# The same character many times in a row, ignoring Markdown lines like "----------" and "......"
_REPEATED = re.compile(r"([^\s\-=_*#~.])\1{%d,}" % (rules.REPEATED_CHARACTERS - 1))


@dataclass(frozen=True)
class FilterMatch:
    category: str
    label: str
    weight: float


@dataclass
class FilterResult:
    score: float = 0.0
    matches: List[FilterMatch] = field(default_factory=list)
    # The score without the flag-only categories (side effects, medical advice): only it can hold content
    hold_score: float = 0.0

    @property
    def held(self) -> bool:
        """Kept out of public view until a moderator approves it."""
        return self.hold_score >= rules.HOLD_THRESHOLD

    @property
    def needs_review(self) -> bool:
        """Sent to the moderation queue (held content always is)."""
        return self.score >= rules.FLAG_THRESHOLD

    @property
    def category(self) -> Optional[str]:
        """The report reason: self-harm first, otherwise the category with the most weight."""
        if not self.matches:
            return None
        if any(m.category == "self_harm" for m in self.matches):
            return "self_harm"
        totals: Dict[str, float] = {}
        for m in self.matches:
            totals[m.category] = totals.get(m.category, 0) + m.weight
        return max(totals, key=totals.get)

    @property
    def priority(self) -> str:
        if any(m.category == "self_harm" for m in self.matches):
            return "critical"
        if self.held or any(m.category == "side_effect" for m in self.matches):
            return "high"
        return "normal"

    @property
    def escalation(self) -> Optional[str]:
        """pharmacovigilance for a possible side effect (first), legal for possible medical advice."""
        found = {m.category for m in self.matches}
        for category in ("side_effect", "medical_advice"):
            if category in found:
                return rules.ESCALATION[category]
        return None

    @property
    def reason(self) -> Optional[str]:
        if not self.matches:
            return None
        labels = sorted({m.label for m in self.matches})
        return ("Automatic filter: " + "; ".join(labels))[:255]


def score_content(*texts: Optional[str]) -> FilterResult:
    """Score a post's title and content (or a comment) with the moderation rules."""
    text = "\n".join(t for t in texts if t)
    if not text.strip():
        return FilterResult()

    matches: List[FilterMatch] = []
    for category, compiled in _COMPILED.items():
        for regex, rule in compiled:
            if regex.search(text):
                matches.append(FilterMatch(category, rule.label, rule.weight))

    links = len(_LINK.findall(text))
    if links >= rules.LINKS_TO_HOLD:
        matches.append(FilterMatch("spam", f"{links} links", rules.LINKS_HOLD_WEIGHT))
    elif links >= rules.LINKS_TO_FLAG:
        matches.append(FilterMatch("spam", f"{links} links", rules.LINKS_FLAG_WEIGHT))

    letters = [c for c in text if c.isalpha()]
    if len(letters) >= rules.SHOUTING_MIN_LETTERS:
        if sum(c.isupper() for c in letters) / len(letters) >= rules.SHOUTING_RATIO:
            matches.append(FilterMatch("spam", "written in capitals", rules.SHOUTING_WEIGHT))

    if _REPEATED.search(text):
        matches.append(FilterMatch("spam", "repeated characters", rules.REPEATED_WEIGHT))

    totals: Dict[str, float] = {}
    for m in matches:
        totals[m.category] = totals.get(m.category, 0) + m.weight
    capped = {
        category: min(total, rules.CATEGORY_MAX_WEIGHT.get(category, 1.0))
        for category, total in totals.items()
    }
    score = sum(capped.values())
    hold_score = sum(v for category, v in capped.items() if category not in rules.FLAG_ONLY)
    return FilterResult(
        score=round(min(score, 1.0), 2), matches=matches, hold_score=round(min(hold_score, 1.0), 2)
    )


async def flag_for_review(conn, target_type: str, target_id: str, content: Optional[str], check: FilterResult) -> None:
    """Send content the filter flagged to the VOCHE Team's queue (one open automatic report per item:
    a later edit refreshes it), and alert the team when it can't wait."""
    if not check.needs_review:
        return
    report = await ModerationModel(conn).save_auto_report(
        target_type=target_type,
        target_id=target_id,
        content=content,
        reason=check.category or "other",
        description=check.reason,
        priority=check.priority,
        escalation=check.escalation,
    )
    if not report["was_critical"]:
        await alert_admins_if_urgent(conn, report)
    if not report["was_escalated"]:
        await alert_team_if_escalated(conn, report)


async def flag_text(conn, target_type: str, target_id: str, *texts: Optional[str]) -> FilterResult:
    """Check any block's text (a Request, a story, a review...) and flag it for the VOCHE Team if needed.
    Never hides or changes the content: the caller decides what to do with the result."""
    check = score_content(*texts)
    await flag_for_review(conn, target_type, str(target_id), "\n\n".join(t for t in texts if t), check)
    return check


# ======================================================================
# MODERATOR DECISIONS
# ======================================================================

USER_ACTIONS = {"warn_user", "suspend_user", "ban_user"}
CONTENT_STATUS_FOR_ACTION = {
    "approve_content": "approved",
    "hide_content": "hidden",
    "delete_content": "removed",
}
VISIBLE = "approved"

# Reports that can't wait their turn in the queue
REPORT_PRIORITY = {"self_harm": "critical", "side_effect": "high"}

ESCALATIONS = ("pharmacovigilance", "legal")


class ModerationError(Exception):
    """A report or decision that can't be applied. status_code is the HTTP status to return."""

    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class ModerationService:
    def __init__(self, conn):
        self.conn = conn
        self.model = ModerationModel(conn)

    async def report(
        self,
        reporter_id: str,
        target_type: str,
        target_id: str,
        reason: str,
        description: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Send any content to the moderation queue."""
        content_target = target_type in ("post", "comment")
        if not content_target and target_type not in REPORTABLE:
            raise ModerationError(
                400, "NOT_REPORTABLE", f"This type of content can't be reported yet: {target_type}"
            )

        target = await self.model.get_target(target_type, target_id)
        if content_target:
            found = target and not target["is_deleted"]
        else:
            found = target and target["visible"]
        if not found:
            raise ModerationError(404, "NOT_FOUND", f"{target_type.replace('_', ' ').capitalize()} not found")
        if target_type == "user" and str(target_id) == str(reporter_id):
            raise ModerationError(400, "OWN_ACCOUNT", "You can't report your own account")
        if target_type == "message":
            # Only someone in the chat sees the message; nobody reports their own
            in_chat = await self.conn.fetchval(
                "SELECT 1 FROM chat_members WHERE channel_id = $1 AND user_id = $2", target["channel_id"], reporter_id,
            )
            if not in_chat:
                raise ModerationError(404, "NOT_FOUND", "Message not found")
            if str(target["author_id"]) == str(reporter_id):
                raise ModerationError(400, "OWN_MESSAGE", "You can't report your own message")

        async with self.conn.transaction():
            if await self.model.has_reported(reporter_id, target_type, target_id):
                raise ModerationError(409, "CONFLICT", "You have already reported this content")
            report = await self.model.save_user_report(
                reporter_id=reporter_id,
                target_type=target_type,
                target_id=target_id,
                content=target["content"] or target["title"],
                reason=reason,
                description=description,
                priority=REPORT_PRIORITY.get(reason, "normal"),
                escalation=rules.ESCALATION.get(reason),
            )
            # Reports from 3 different users hide a post or comment until a moderator reviews it
            await self.model.flag_if_reported_enough(target_type, target_id)

        await alert_admins_if_urgent(self.conn, report)
        await alert_team_if_escalated(self.conn, report)
        return report

    # ------------------------------------------------------------------
    # Escalations: possible side effects and medical advice
    # ------------------------------------------------------------------
    async def set_escalation(
        self, report_id: str, staff: Dict[str, Any], escalation: Optional[str], note: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Add, change or remove a report's escalation tag (not once it was passed on)."""
        if escalation is not None and escalation not in ESCALATIONS:
            raise ModerationError(400, "INVALID_ESCALATION", "Choose pharmacovigilance or legal")
        async with self.conn.transaction():
            report = await self.model.get_report_for_update(report_id)
            if not report:
                raise ModerationError(404, "NOT_FOUND", "Report not found")
            if report["escalation_sent_at"]:
                raise ModerationError(409, "ALREADY_SENT", "This report was already passed on")
            if report["escalation"] == escalation:
                return await self.model.get_escalation(report_id)
            await self.model.set_escalation(report_id, escalation)
            await AuditService(self.conn).log_action(
                user_id=str(staff["id"]),
                action="moderation.escalation_removed" if escalation is None else "moderation.escalation_set",
                target_type=report["target_type"],
                target_id=str(report["target_id"]),
                metadata={
                    "report_id": str(report["report_id"]),
                    "escalation": {"before": report["escalation"], "after": escalation},
                    "note": note,
                },
            )
        updated = await self.model.get_escalation(report_id)
        if escalation == "pharmacovigilance":
            await alert_team_if_escalated(self.conn, {**report, "escalation": escalation, "was_escalated": False})
        return updated

    async def mark_escalation_sent(self, report_id: str, staff: Dict[str, Any], note: str) -> Dict[str, Any]:
        """Record that the VOCHE Team passed a tagged report on: to whom, or a reference number."""
        note = (note or "").strip()
        if not note:
            raise ModerationError(422, "NOTE_REQUIRED", "Say who it was sent to, or give a reference")
        async with self.conn.transaction():
            report = await self.model.get_report_for_update(report_id)
            if not report:
                raise ModerationError(404, "NOT_FOUND", "Report not found")
            if not report["escalation"]:
                raise ModerationError(400, "NOT_ESCALATED", "Tag the report for pharmacovigilance or legal first")
            if report["escalation_sent_at"]:
                raise ModerationError(409, "ALREADY_SENT", "This report was already passed on")
            await self.model.mark_escalation_sent(report_id, str(staff["id"]), note)
            await AuditService(self.conn).log_action(
                user_id=str(staff["id"]),
                action="moderation.escalation_sent",
                target_type=report["target_type"],
                target_id=str(report["target_id"]),
                metadata={"report_id": str(report["report_id"]), "escalation": report["escalation"], "note": note},
            )
        return await self.model.get_escalation(report_id)

    async def queue(self, **filters) -> Dict[str, Any]:
        return await self.model.list_queue(**filters)

    async def decide(
        self,
        report_id: str,
        moderator: Dict[str, Any],
        action: str,
        reason: Optional[str] = None,
        duration_hours: Optional[int] = None,
        remove_content: bool = False,
    ) -> Dict[str, Any]:
        moderator_id = str(moderator["id"])
        if action == "ban_user" and not is_admin(moderator):
            raise ModerationError(403, "ADMIN_ONLY", "Only admins can ban an account. Suspend it instead")

        async with self.conn.transaction():
            report = await self.model.get_report_for_update(report_id)
            if not report:
                raise ModerationError(404, "NOT_FOUND", "Report not found")
            if report["status"] not in OPEN_REPORT_STATUSES:
                raise ModerationError(409, "ALREADY_DECIDED", "This report has already been decided")

            target = await self.model.get_target(report["target_type"], str(report["target_id"]))
            content_target = target is not None and report["target_type"] in ("post", "comment")
            if report["target_type"] == "user":
                author_id = str(report["target_id"])
            else:
                author_id = str(target["author_id"]) if target and target.get("author_id") else None

            if action in CONTENT_STATUS_FOR_ACTION and action != "approve_content" and not content_target:
                raise ModerationError(400, "NO_CONTENT", "This report has no post or comment to act on")
            if action == "resolve_report" and content_target:
                raise ModerationError(400, "NOT_ALLOWED", "Approve, hide or delete a post or comment instead")
            if remove_content and not content_target:
                raise ModerationError(400, "NO_CONTENT", "This report has no post or comment to remove")

            author = await self.model.get_user(author_id) if author_id else None
            if action in USER_ACTIONS:
                if not author or author.get("status") == "deleted":
                    raise ModerationError(400, "NO_AUTHOR", "The author's account no longer exists")
                if author_id == moderator_id:
                    raise ModerationError(400, "OWN_ACCOUNT", "You can't take action against your own account")
                if is_admin(author):
                    raise ModerationError(400, "ADMIN_ACCOUNT", "Admin accounts can't be warned, suspended or banned")
                if is_security(author) and not is_admin(moderator):
                    raise ModerationError(400, "TEAM_ACCOUNT", "Only admins can act on a VOCHE Team account")

            # 1. The content
            old_status = target["moderation_status"] if content_target else None
            new_status = old_status
            if content_target:
                if action in CONTENT_STATUS_FOR_ACTION:
                    new_status = CONTENT_STATUS_FOR_ACTION[action]
                elif remove_content:
                    new_status = "removed"
                if new_status != old_status:
                    await self.model.set_content_status(
                        report["target_type"], str(report["target_id"]), new_status,
                        clear_flag=(new_status == VISIBLE),
                    )
                    if report["target_type"] == "comment":
                        await self.model.recount_replies(str(target["post_id"]))

            # 2. The author
            suspended_until = None
            if action == "suspend_user":
                suspended_until = datetime.now(timezone.utc) + timedelta(hours=duration_hours)
                await self.model.suspend_user(author_id, suspended_until, reason)
            elif action == "ban_user":
                await self.model.suspend_user(author_id, None, reason)

            # 3. The reports: this one and every other open report on the same content
            report_status = "dismissed" if action == "approve_content" else "actioned"
            closed = await self.model.close_reports(
                report, report_status, moderator_id, action, reason,
                whole_target=target is not None or report["target_type"] == "user",
            )

            # 4. The record
            await self.model.record_action(
                moderator_id=moderator_id,
                target_user_id=author_id,
                report_id=str(report["report_id"]),
                target_type=report["target_type"],
                target_id=str(report["target_id"]),
                action_type=action,
                reason=reason,
                duration_hours=duration_hours if action == "suspend_user" else None,
            )
            if remove_content and action in USER_ACTIONS and new_status != old_status:
                await self.model.record_action(
                    moderator_id=moderator_id,
                    target_user_id=author_id,
                    report_id=str(report["report_id"]),
                    target_type=report["target_type"],
                    target_id=str(report["target_id"]),
                    action_type="delete_content",
                    reason=reason,
                )

            await AuditService(self.conn).log_action(
                user_id=moderator_id,
                action=f"moderation.{action}",
                target_type=report["target_type"],
                target_id=str(report["target_id"]),
                metadata={
                    "report_id": str(report["report_id"]),
                    "author_id": author_id,
                    "reason": reason,
                    "duration_hours": duration_hours if action == "suspend_user" else None,
                    "content_status": {"before": old_status, "after": new_status},
                    "reports_closed": closed,
                },
            )

        # 5. Tell the author (after the decision is saved; a failed notification doesn't undo it)
        if author_id and author and author.get("status") != "deleted":
            message = self._author_message(
                action, report["target_type"], reason, old_status, new_status, suspended_until
            )
            if message:
                link = None
                if content_target and new_status == VISIBLE:
                    link = f"/community/{target['community_id']}/posts/{target['post_id']}"
                try:
                    await NotificationService(self.conn).notify_user(
                        user_id=author_id,
                        notif_type=NotificationType.MODERATION_ACTION,
                        data={**message, "link": link},
                    )
                except Exception as e:  # noqa: BLE001
                    logger.warning(f"Could not notify user {author_id} about moderation: {e}")

        return {
            "report_id": str(report["report_id"]),
            "action": action,
            "report_status": report_status,
            "reports_closed": closed,
            "content_status": new_status,
            "author_status": "suspended" if action in ("suspend_user", "ban_user") else (author or {}).get("status"),
            "suspended_until": suspended_until,
        }

    @staticmethod
    def _author_message(
        action: str,
        target_type: str,
        reason: Optional[str],
        old_status: Optional[str],
        new_status: Optional[str],
        suspended_until: Optional[datetime],
    ) -> Optional[Dict[str, str]]:
        """What the author is told. Nothing when a report about visible content is dismissed."""
        thing = "comment" if target_type == "comment" else "post"
        because = f" Reason: {reason}" if reason else ""

        if action == "approve_content":
            if old_status and old_status != VISIBLE and new_status == VISIBLE:
                return {
                    "title": f"Your {thing} is now visible",
                    "message": f"A moderator reviewed your {thing} and it is now visible to everyone.",
                }
            return None
        if action == "hide_content":
            return {
                "title": f"Your {thing} was hidden",
                "message": f"A moderator hid your {thing} from the community.{because}",
            }
        if action == "delete_content":
            return {
                "title": f"Your {thing} was removed",
                "message": f"A moderator removed your {thing} for breaking the community guidelines.{because}",
            }

        removed = f" Your {thing} was also removed." if new_status != old_status and new_status == "removed" else ""
        if action == "warn_user":
            return {
                "title": "Warning from the moderators",
                "message": f"Please follow the community guidelines.{because}{removed}",
            }
        if action == "suspend_user":
            until = suspended_until.strftime("%d %b %Y, %H:%M UTC") if suspended_until else ""
            return {
                "title": "Your account was suspended",
                "message": f"Your account is suspended until {until}.{because}{removed}",
            }
        if action == "ban_user":
            return {
                "title": "Your account was banned",
                "message": f"Your account was permanently suspended.{because}{removed}",
            }
        return None


async def alert_admins_if_urgent(conn, report: Optional[Dict[str, Any]]) -> None:
    """A report that may concern self-harm can't wait until someone opens the queue:
    every admin is notified, once per reported content while its reports are open."""
    if not report or report.get("priority") != "critical":
        return
    try:
        open_critical = await conn.fetchval(
            """
            SELECT COUNT(*) FROM content_reports
            WHERE target_type = $1 AND target_id = $2 AND priority = 'critical'
              AND status = ANY($3::text[])
            """,
            report["target_type"], report["target_id"], list(OPEN_REPORT_STATUSES),
        )
        if open_critical and open_critical > 1:
            return  # admins were already told about this content
        await NotificationService(conn).notify_admins(NotificationType.MODERATION_ACTION, {
            "title": "Urgent report: possible self-harm",
            "message": "Reported content may mention self-harm. Please review it in the moderation queue.",
            "link": "/admin?tab=moderation",
        }, include_security=True)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Could not alert admins about an urgent report: {e}")


async def alert_team_if_escalated(conn, report: Optional[Dict[str, Any]]) -> None:
    """A possible side effect may have to be passed on within a deadline: Security and admins are
    told once per content while it has a pharmacovigilance report that wasn't passed on yet."""
    if not report or report.get("escalation") != "pharmacovigilance" or report.get("was_escalated"):
        return
    try:
        waiting = await conn.fetchval(
            """
            SELECT COUNT(*) FROM content_reports
            WHERE target_type = $1 AND target_id = $2
              AND escalation = 'pharmacovigilance' AND escalation_sent_at IS NULL
            """,
            report["target_type"], report["target_id"],
        )
        if waiting and waiting > 1:
            return  # the team was already told about this content
        await NotificationService(conn).notify_admins(NotificationType.MODERATION_ACTION, {
            "title": "Possible side effect to pass on",
            "message": "Content may describe a side effect. Please review it and pass it on for pharmacovigilance.",
            "link": "/admin?tab=reports&view=escalations",
        }, include_security=True)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Could not alert the team about a pharmacovigilance report: {e}")
