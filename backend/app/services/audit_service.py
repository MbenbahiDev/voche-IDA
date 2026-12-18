"""
Audit Service — Cross-cutting audit log service for admin/security actions.

Used across:
  - Admin actions (suspend, verify, moderate)
  - HCP verification decisions
  - Content moderation
  - Trial management
  - Resource approval

This service wraps AuditLogModel and provides a clean, reusable API.
"""
import logging
from typing import Optional, Dict, Any

from app.core.roles import is_security
from app.models.system_model import AuditLogModel

logger = logging.getLogger(__name__)


class AuditService:
    """
    Cross-cutting audit logging service.
    Instantiate with an asyncpg connection.
    """

    def __init__(self, conn):
        self.conn = conn
        self.model = AuditLogModel(conn)

    async def log_action(
        self,
        user_id: Optional[str],
        action: str,
        target_type: Optional[str] = None,
        target_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        ip_address: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Log an auditable action. Gracefully handles missing audit_logs table.

        Args:
            user_id:     The actor performing the action (None for system actions)
            action:      Action name (e.g., 'hcp_verified', 'user_suspended')
            target_type: Entity type acted upon ('user', 'trial', 'report', etc.)
            target_id:   ID of the entity acted upon
            metadata:    Additional JSONB context (old values, new values, reason)
            ip_address:  Actor's IP address
        """
        try:
            return await self.model.log_action(
                user_id=user_id,
                action=action,
                target_type=target_type,
                target_id=target_id,
                metadata=metadata,
                ip_address=ip_address,
            )
        except Exception as e:
            # Audit logging should never break the main operation
            logger.error(f"Audit log failed (non-blocking): {e}")
            return None

    async def get_logs(
        self,
        *,
        user_id: Optional[str] = None,
        action: Optional[str] = None,
        target_type: Optional[str] = None,
        page: int = 1,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """Query audit logs with optional filters."""
        return await self.model.get_logs(
            user_id=user_id,
            action=action,
            target_type=target_type,
            page=page,
            limit=limit,
        )

    async def log_if_team(
        self,
        user: Dict[str, Any],
        action: str,
        target_type: Optional[str] = None,
        target_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """For routes that members and the VOCHE Team share: record it only when the team does it."""
        if is_security(user):
            await self.log_action(
                user_id=str(user["id"]), action=action, target_type=target_type,
                target_id=str(target_id) if target_id else None, metadata=metadata,
            )

    async def log_team_file_access(
        self,
        user: Dict[str, Any],
        file: str,
        target_type: str,
        target_id: str,
        owner_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Record when Security staff or an admin opens someone else's private file
        (a licence, a verification document, a file attached to an answer...)."""
        if not is_security(user) or (owner_id and str(owner_id) == str(user["id"])):
            return
        await self.log_action(
            user_id=str(user["id"]),
            action="file.opened",
            target_type=target_type,
            target_id=str(target_id),
            metadata={"file": file, "owner_id": str(owner_id) if owner_id else None, **(details or {})},
        )

    # ── CONVENIENCE METHODS ─────────────────────────────────────────────

    async def log_admin_action(
        self,
        admin_id: str,
        action: str,
        target_type: str,
        target_id: str,
        details: Optional[Dict[str, Any]] = None,
        ip_address: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Shorthand for logging admin-performed actions."""
        meta = {"performed_by": "admin", **(details or {})}
        return await self.log_action(
            user_id=admin_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            metadata=meta,
            ip_address=ip_address,
        )

    async def log_moderation(
        self,
        moderator_id: str,
        report_id: str,
        action_taken: str,
        target_type: str,
        target_id: str,
        notes: Optional[str] = None,
        ip_address: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Shorthand for logging moderation decisions."""
        return await self.log_action(
            user_id=moderator_id,
            action="report_resolved",
            target_type=target_type,
            target_id=target_id,
            metadata={
                "report_id": report_id,
                "action_taken": action_taken,
                "notes": notes,
            },
            ip_address=ip_address,
        )

    async def log_verification_decision(
        self,
        admin_id: str,
        user_id: str,
        decision: str,
        notes: Optional[str] = None,
        ip_address: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Shorthand for logging HCP verification decisions."""
        action = "hcp_verified" if decision == "approved" else "hcp_rejected"
        return await self.log_action(
            user_id=admin_id,
            action=action,
            target_type="user",
            target_id=user_id,
            metadata={"decision": decision, "notes": notes},
            ip_address=ip_address,
        )
