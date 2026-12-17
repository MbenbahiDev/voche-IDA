"""
The verifications table: requests reviewed by Security.

health_worker   a licence (the doctor flow in doctor_model.py uses the same rows)
organisation    an organisation's registration, sent by one of its admins
corporate_rep   a company employee, and the organisation they represent
"""
from typing import Any, Dict, List, Optional

from app.models.base_model import DBModel

TARGET_TYPES = ("health_worker", "organisation", "corporate_rep")

_LIST = """
    SELECT v.*,
           u.display_name, u.email, u.user_type,
           o.org_name AS organisation_name, o.org_type AS organisation_type,
           o.verification_status AS organisation_status, o.is_ida_member
    FROM verifications v
    JOIN users u ON u.id = v.user_id
    LEFT JOIN organizations o ON o.org_id = v.organisation_id
"""


class VerificationModel(DBModel):
    async def create(self, target_type: str, user_id: str, details: Dict[str, Any]) -> Dict[str, Any]:
        row = await self.conn.fetchrow(
            """
            INSERT INTO verifications (
                target_type, user_id, organisation_id, license_number, issuing_authority,
                role_title, conflicts_of_interest, document_url, status, created_at
            )
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, 'pending', NOW())
            RETURNING *
            """,
            target_type, user_id, details.get("organisation_id"), details["license_number"],
            details.get("issuing_authority"), details.get("role_title"),
            details.get("conflicts_of_interest"), details.get("document_url"),
        )
        return dict(row)

    async def get(self, verification_id: str, for_update: bool = False) -> Optional[Dict[str, Any]]:
        row = await self.conn.fetchrow(
            _LIST + " WHERE v.verification_id = $1" + (" FOR UPDATE OF v" if for_update else ""),
            verification_id,
        )
        return dict(row) if row else None

    async def latest(self, target_type: str, user_id: Optional[str] = None,
                     organisation_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """The newest request of this kind from this user, or about this organisation."""
        column, value = ("v.organisation_id", organisation_id) if organisation_id else ("v.user_id", user_id)
        row = await self.conn.fetchrow(
            _LIST + f" WHERE v.target_type = $1 AND {column} = $2 ORDER BY v.created_at DESC LIMIT 1",
            target_type, value,
        )
        return dict(row) if row else None

    async def list(self, status: Optional[str] = "pending", target_type: Optional[str] = None) -> List[Dict[str, Any]]:
        conditions, params = [], []
        if status:
            params.append(status)
            conditions.append(f"v.status = ${len(params)}")
        if target_type:
            params.append(target_type)
            conditions.append(f"v.target_type = ${len(params)}")
        where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
        order = " ORDER BY v.created_at ASC" if status == "pending" else " ORDER BY COALESCE(v.reviewed_at, v.created_at) DESC"
        rows = await self.conn.fetch(_LIST + where + order + " LIMIT 200", *params)
        return [dict(r) for r in rows]

    async def set_status(self, verification_id: str, status: str, reviewer_id: str, notes: Optional[str]) -> None:
        await self.conn.execute(
            """
            UPDATE verifications
            SET status = $2::varchar, reviewed_by = $3, reviewed_at = NOW(), review_notes = $4::text,
                rejection_reason = CASE WHEN $2::varchar = 'rejected' THEN $4::text ELSE rejection_reason END
            WHERE verification_id = $1
            """,
            verification_id, status, reviewer_id, notes,
        )

    async def organisations_run_by(self, user_id: str) -> List[Dict[str, Any]]:
        """Organisations this user is an approved admin or moderator of, with their trust details."""
        rows = await self.conn.fetch(
            """
            SELECT o.org_id, o.org_name, o.org_type, o.verification_status,
                   o.conflicts_of_interest, o.is_ida_member
            FROM organization_members m JOIN organizations o ON o.org_id = m.org_id
            WHERE m.user_id = $1 AND m.status = 'approved' AND m.role IN ('admin', 'moderator')
            ORDER BY o.org_name
            """,
            user_id,
        )
        return [dict(r) for r in rows]
