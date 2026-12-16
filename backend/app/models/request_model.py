"""
SQL for Requests. The rules (who may do what, and when) are in services/request_service.py.
"""
from typing import Any, Dict, List, Optional, Sequence, Tuple

# A Request with what the pages need about its author, organisation and responses
_SELECT = """
    SELECT r.*,
           u.display_name AS poster_name, u.user_type AS poster_type, u.is_verified AS poster_verified,
           u.audience AS poster_audience,
           o.org_name, o.org_type, o.verification_status AS org_verification_status,
           o.conflicts_of_interest AS org_conflicts_of_interest,
           (SELECT COUNT(*) FROM request_responses rr
             WHERE rr.request_id = r.id AND rr.status <> 'withdrawn') AS response_count,
           (SELECT COUNT(*) FROM request_responses rr
             WHERE rr.request_id = r.id AND rr.status = 'matched') AS matched_count
    FROM requests r
    LEFT JOIN users u ON u.id = r.posted_by_user_id
    LEFT JOIN organizations o ON o.org_id = r.organisation_id
"""

# The fields the author writes, in the order of the INSERT and UPDATE below
FIELDS = (
    "request_type", "title", "description", "target_audience", "offer_summary",
    "compensation_amount", "compensation_currency", "compensation_details", "participants_needed",
    "deadline_at", "language", "place_codes", "topic_ids", "organisation_id",
)

LISTED = ("open", "responses_received", "matched")


class RequestModel:
    def __init__(self, conn):
        self.conn = conn

    async def create(self, author_id: str, fields: Dict[str, Any]) -> Dict[str, Any]:
        placeholders = ", ".join(f"${i}" for i in range(2, len(FIELDS) + 2))
        request_id = await self.conn.fetchval(
            f"INSERT INTO requests (posted_by_user_id, {', '.join(FIELDS)}) VALUES ($1, {placeholders}) RETURNING id",
            author_id, *[fields[name] for name in FIELDS],
        )
        return await self.get(str(request_id))

    async def update_fields(self, request_id: str, fields: Dict[str, Any]) -> Dict[str, Any]:
        assignments = ", ".join(f"{name} = ${i}" for i, name in enumerate(FIELDS, start=2))
        await self.conn.execute(
            f"UPDATE requests SET {assignments}, updated_at = NOW() WHERE id = $1",
            request_id, *[fields[name] for name in FIELDS],
        )
        return await self.get(request_id)

    async def get(self, request_id: str) -> Optional[Dict[str, Any]]:
        row = await self.conn.fetchrow(f"{_SELECT} WHERE r.id = $1", request_id)
        return dict(row) if row else None

    async def lock(self, request_id: str) -> Optional[Dict[str, Any]]:
        """The Request, locked until the end of the transaction: two changes can't cross."""
        row = await self.conn.fetchrow("SELECT * FROM requests WHERE id = $1 FOR UPDATE", request_id)
        return dict(row) if row else None

    async def set_status(self, request_id: str, status: str, **columns: Any) -> None:
        """Change the status, and any of submitted_at, opened_at, closed_at, trust_label, is_sponsored,
        security_reviewed_by, security_reviewed_at and security_note."""
        allowed = {"submitted_at", "opened_at", "closed_at", "trust_label", "is_sponsored",
                   "security_reviewed_by", "security_reviewed_at", "security_note"}
        assert set(columns) <= allowed, set(columns) - allowed
        names = list(columns)
        assignments = "".join(f", {name} = ${i}" for i, name in enumerate(names, start=3))
        await self.conn.execute(
            f"UPDATE requests SET status = $2{assignments}, updated_at = NOW() WHERE id = $1",
            request_id, status, *[columns[name] for name in names],
        )

    async def delete(self, request_id: str) -> None:
        await self.conn.execute("DELETE FROM requests WHERE id = $1", request_id)

    async def listed(
        self, *, audiences: Optional[Sequence[str]], request_type: Optional[str] = None,
        language: Optional[str] = None, place: Optional[str] = None, topic_id: Optional[str] = None,
        search: Optional[str] = None, sort: str = "newest", page: int = 1, page_size: int = 20,
    ) -> Tuple[List[Dict[str, Any]], int]:
        """Requests members can answer. audiences=None means every audience (the VOCHE Team)."""
        where = ["r.status = ANY($1::varchar[])", "(r.deadline_at IS NULL OR r.deadline_at > NOW())"]
        args: List[Any] = [list(LISTED)]

        def add(condition: str, value: Any) -> None:
            args.append(value)
            where.append(condition.replace("$?", f"${len(args)}"))

        if audiences is not None:
            add("r.target_audience = ANY($?::varchar[])", list(audiences))
        if request_type:
            add("r.request_type = $?", request_type)
        if language:
            add("r.language = $?", language)
        if place:
            # Requests for that place, and those open to anywhere
            add("(r.place_codes = '{}' OR $? = ANY(r.place_codes))", place)
        if topic_id:
            add("$?::uuid = ANY(r.topic_ids)", topic_id)
        if search:
            escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            add("(r.title ILIKE $? OR r.description ILIKE $?)", f"%{escaped}%")

        order = "r.deadline_at ASC NULLS LAST, r.opened_at DESC" if sort == "deadline" else "r.opened_at DESC NULLS LAST"
        condition = " AND ".join(where)
        total = await self.conn.fetchval(f"SELECT COUNT(*) FROM requests r WHERE {condition}", *args)
        rows = await self.conn.fetch(
            f"{_SELECT} WHERE {condition} ORDER BY {order} LIMIT {int(page_size)} OFFSET {int((page - 1) * page_size)}",
            *args,
        )
        return [dict(row) for row in rows], total

    async def by_author(self, author_id: str) -> List[Dict[str, Any]]:
        rows = await self.conn.fetch(
            f"{_SELECT} WHERE r.posted_by_user_id = $1 ORDER BY r.updated_at DESC", author_id,
        )
        return [dict(row) for row in rows]

    async def waiting_for_review(self) -> List[Dict[str, Any]]:
        rows = await self.conn.fetch(
            f"{_SELECT} WHERE r.status = 'pending_security_check' ORDER BY r.submitted_at ASC NULLS LAST",
        )
        return [dict(row) for row in rows]

    async def past_deadline(self) -> List[str]:
        rows = await self.conn.fetch(
            "SELECT id FROM requests WHERE status = ANY($1::varchar[]) AND deadline_at <= NOW()", list(LISTED),
        )
        return [str(row["id"]) for row in rows]

    async def log_demand(self, request: Dict[str, Any], event_type: str,
                         from_status: Optional[str], to_status: Optional[str]) -> None:
        """One anonymous row for the demand numbers: no people, only what kind of Request it is."""
        await self.conn.execute(
            """
            INSERT INTO marketplace_demand_logs (
                request_id, event_type, from_status, to_status, request_type, audience, language,
                topic_ids, place_codes, has_compensation, is_sponsored
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
            """,
            request["id"], event_type, from_status, to_status, request["request_type"],
            request["target_audience"], request["language"], list(request["topic_ids"] or []),
            list(request["place_codes"] or []), has_compensation(request), bool(request["is_sponsored"]),
        )


def has_compensation(request: Dict[str, Any]) -> bool:
    """Any payment field filled in: an amount, or a description of the payment."""
    return request.get("compensation_amount") is not None or bool((request.get("compensation_details") or "").strip())
