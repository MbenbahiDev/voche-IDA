"""
SQL for Requests, their answers and ratings. The rules (who may do what, and when) are in
services/request_service.py and services/request_response_service.py.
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
        """One anonymous row for the demand numbers: no people, only what kind of Request it is.
        clock_timestamp(), not NOW(): several changes in one transaction keep their order."""
        await self.conn.execute(
            """
            INSERT INTO marketplace_demand_logs (
                request_id, event_type, from_status, to_status, request_type, audience, language,
                topic_ids, place_codes, has_compensation, is_sponsored, created_at
            ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, clock_timestamp())
            """,
            request["id"], event_type, from_status, to_status, request["request_type"],
            request["target_audience"], request["language"], list(request["topic_ids"] or []),
            list(request["place_codes"] or []), has_compensation(request), bool(request["is_sponsored"]),
        )


def has_compensation(request: Dict[str, Any]) -> bool:
    """Any payment field filled in: an amount, or a description of the payment."""
    return request.get("compensation_amount") is not None or bool((request.get("compensation_details") or "").strip())


# ----------------------------------------------------------------------
# Answers (request_responses) and their files
# ----------------------------------------------------------------------
_RESPONSE_SELECT = """
    SELECT rr.*,
           u.display_name AS responder_name, u.user_type AS responder_type, u.is_verified AS responder_verified
    FROM request_responses rr
    LEFT JOIN users u ON u.id = rr.responder_user_id
"""

# Still in the running: not withdrawn, not declined, not yet matched
WAITING = ("submitted", "shortlisted")


class ResponseModel:
    def __init__(self, conn):
        self.conn = conn

    async def create(self, request_id: str, responder_id: str, pitch_text: str, availability: Optional[str]) -> str:
        response_id = await self.conn.fetchval(
            """
            INSERT INTO request_responses (request_id, responder_user_id, pitch_text, availability)
            VALUES ($1, $2, $3, $4) RETURNING id
            """,
            request_id, responder_id, pitch_text, availability,
        )
        return str(response_id)

    async def add_file(self, response_id: str, key: str, file_name: str, content_type: str, file_size: int) -> None:
        await self.conn.execute(
            """
            INSERT INTO request_response_files (response_id, file_key, file_name, content_type, file_size, created_at)
            VALUES ($1, $2, $3, $4, $5, clock_timestamp())  -- files of one answer keep the order they were sent in
            """,
            response_id, key, file_name, content_type, file_size,
        )

    async def get(self, response_id: str) -> Optional[Dict[str, Any]]:
        row = await self.conn.fetchrow(f"{_RESPONSE_SELECT} WHERE rr.id = $1", response_id)
        return dict(row) if row else None

    async def lock(self, response_id: str) -> Optional[Dict[str, Any]]:
        row = await self.conn.fetchrow("SELECT * FROM request_responses WHERE id = $1 FOR UPDATE", response_id)
        return dict(row) if row else None

    async def mine_for(self, request_id: Any, user_id: Any) -> Optional[Dict[str, Any]]:
        row = await self.conn.fetchrow(
            "SELECT id, status FROM request_responses WHERE request_id = $1 AND responder_user_id = $2",
            request_id, user_id,
        )
        return dict(row) if row else None

    async def set_status(self, response_id: str, status: str) -> None:
        await self.conn.execute(
            "UPDATE request_responses SET status = $2, updated_at = NOW() WHERE id = $1", response_id, status,
        )

    async def set_suggested(self, response_id: str, enabler_id: Any) -> None:
        await self.conn.execute(
            "UPDATE request_responses SET suggested_by_enabler_id = $2, updated_at = NOW() WHERE id = $1",
            response_id, enabler_id,
        )

    async def for_request(self, request_id: str, include_withdrawn: bool) -> List[Dict[str, Any]]:
        condition = "" if include_withdrawn else "AND rr.status <> 'withdrawn'"
        rows = await self.conn.fetch(
            f"""{_RESPONSE_SELECT}
            WHERE rr.request_id = $1 {condition}
            ORDER BY (rr.status = 'matched') DESC, (rr.suggested_by_enabler_id IS NOT NULL) DESC, rr.created_at
            """,
            request_id,
        )
        return [dict(row) for row in rows]

    async def by_responder(self, user_id: str) -> List[Dict[str, Any]]:
        rows = await self.conn.fetch(
            f"""
            SELECT rr.*, NULL::text AS responder_name, NULL::text AS responder_type,
                   NULL::boolean AS responder_verified,
                   r.title AS request_title, r.request_type, r.status AS request_status,
                   r.deadline_at AS request_deadline_at
            FROM request_responses rr
            JOIN requests r ON r.id = rr.request_id
            WHERE rr.responder_user_id = $1
            ORDER BY rr.updated_at DESC
            """,
            user_id,
        )
        return [dict(row) for row in rows]

    async def files_for(self, response_ids: Sequence[Any]) -> Dict[str, List[Dict[str, Any]]]:
        """Attachments per answer, oldest first. Storage keys stay on the server."""
        files: Dict[str, List[Dict[str, Any]]] = {str(rid): [] for rid in response_ids}
        if not response_ids:
            return files
        rows = await self.conn.fetch(
            """
            SELECT id, response_id, file_name, content_type, file_size
            FROM request_response_files WHERE response_id = ANY($1::uuid[]) ORDER BY created_at, id
            """,
            list(response_ids),
        )
        for row in rows:
            item = dict(row)
            files[str(item.pop("response_id"))].append(item)
        return files

    async def file(self, response_id: str, file_id: str) -> Optional[Dict[str, Any]]:
        row = await self.conn.fetchrow(
            "SELECT * FROM request_response_files WHERE id = $1 AND response_id = $2", file_id, response_id,
        )
        return dict(row) if row else None

    async def counts(self, request_id: Any) -> Dict[str, int]:
        """How many answers a Request has: matched, and not withdrawn."""
        row = await self.conn.fetchrow(
            """
            SELECT COUNT(*) FILTER (WHERE status = 'matched') AS matched,
                   COUNT(*) FILTER (WHERE status <> 'withdrawn') AS active
            FROM request_responses WHERE request_id = $1
            """,
            request_id,
        )
        return {"matched": row["matched"], "active": row["active"]}

    async def decline_waiting(self, request_id: Any) -> List[str]:
        """Answers still waiting when a Request ends are not chosen. Returns who answered them."""
        rows = await self.conn.fetch(
            """
            UPDATE request_responses SET status = 'declined', updated_at = NOW()
            WHERE request_id = $1 AND status = ANY($2::varchar[])
            RETURNING responder_user_id
            """,
            request_id, list(WAITING),
        )
        return [str(row["responder_user_id"]) for row in rows if row["responder_user_id"]]

    async def matched_people(self, request_id: Any) -> List[Dict[str, Any]]:
        rows = await self.conn.fetch(
            """
            SELECT u.id, u.display_name, u.user_type, u.is_verified
            FROM request_responses rr JOIN users u ON u.id = rr.responder_user_id
            WHERE rr.request_id = $1 AND rr.status = 'matched'
            ORDER BY rr.updated_at
            """,
            request_id,
        )
        return [dict(row) for row in rows]


# ----------------------------------------------------------------------
# Ratings (request_feedback)
# ----------------------------------------------------------------------
class FeedbackModel:
    def __init__(self, conn):
        self.conn = conn

    async def add(self, request_id: str, from_user_id: Any, to_user_id: Any, rating: int,
                  comment: Optional[str]) -> Optional[str]:
        """Returns the new rating's id, or None if this person already rated that one."""
        feedback_id = await self.conn.fetchval(
            """
            INSERT INTO request_feedback (request_id, from_user_id, to_user_id, rating, comment)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT ON CONSTRAINT unique_request_feedback DO NOTHING
            RETURNING id
            """,
            request_id, from_user_id, to_user_id, rating, comment,
        )
        return str(feedback_id) if feedback_id else None

    async def for_request(self, request_id: str) -> List[Dict[str, Any]]:
        rows = await self.conn.fetch(
            """
            SELECT f.*,
                   fu.display_name AS from_name, fu.user_type AS from_type, fu.is_verified AS from_verified,
                   tu.display_name AS to_name, tu.user_type AS to_type, tu.is_verified AS to_verified
            FROM request_feedback f
            LEFT JOIN users fu ON fu.id = f.from_user_id
            LEFT JOIN users tu ON tu.id = f.to_user_id
            WHERE f.request_id = $1
            ORDER BY f.created_at, f.id
            """,
            request_id,
        )
        return [dict(row) for row in rows]

    async def pairs(self, request_id: Any) -> set:
        rows = await self.conn.fetch(
            "SELECT from_user_id, to_user_id FROM request_feedback WHERE request_id = $1", request_id,
        )
        return {(str(row["from_user_id"]), str(row["to_user_id"])) for row in rows}


# ----------------------------------------------------------------------
# Demand numbers: counts from the anonymous demand log
# ----------------------------------------------------------------------
# A Request reached the marketplace: sent straight there, or approved by Security
_OPENED = "to_status = 'open' AND event_type IN ('submitted', 'security_approved')"
# A Request is counted once even if it was sent again after changes
_COUNTS = f"""
    COUNT(DISTINCT request_id) FILTER (WHERE event_type = 'submitted') AS posted,
    COUNT(DISTINCT request_id) FILTER (WHERE {_OPENED}) AS opened,
    COUNT(*) FILTER (WHERE event_type = 'response_submitted') AS answers,
    COUNT(DISTINCT request_id) FILTER (WHERE event_type IN ('matched', 'all_matched')) AS with_a_match
"""


class DemandModel:
    def __init__(self, conn):
        self.conn = conn

    async def numbers(self, days: int) -> Dict[str, Any]:
        since = "created_at >= NOW() - make_interval(days => $1)"
        totals = await self.conn.fetchrow(
            f"""
            SELECT {_COUNTS},
                   COUNT(*) FILTER (WHERE to_status = 'closed') AS closed,
                   COUNT(*) FILTER (WHERE event_type = 'feedback_completed') AS feedback_completed,
                   COUNT(*) FILTER (WHERE event_type = 'cancelled') AS cancelled,
                   COUNT(*) FILTER (WHERE event_type = 'security_rejected') AS rejected,
                   COUNT(*) FILTER (WHERE event_type = 'security_changes_requested') AS changes_requested,
                   COUNT(DISTINCT request_id) FILTER (WHERE event_type = 'submitted' AND has_compensation) AS posted_paid,
                   COUNT(DISTINCT request_id) FILTER (WHERE event_type = 'submitted' AND is_sponsored) AS posted_sponsored
            FROM marketplace_demand_logs WHERE {since}
            """,
            days,
        )
        by_type = await self.conn.fetch(
            f"SELECT request_type, {_COUNTS} FROM marketplace_demand_logs WHERE {since} GROUP BY request_type", days,
        )
        by_audience = await self.conn.fetch(
            f"""
            SELECT audience AS key, COUNT(DISTINCT request_id) AS posted
            FROM marketplace_demand_logs WHERE {since} AND event_type = 'submitted'
            GROUP BY audience ORDER BY posted DESC, key
            """,
            days,
        )
        places = await self.conn.fetch(
            f"""
            SELECT place AS key, COUNT(DISTINCT request_id) AS posted
            FROM marketplace_demand_logs,
                 unnest(CASE WHEN place_codes = '{{}}' THEN ARRAY['ANYWHERE'] ELSE place_codes END) AS place
            WHERE {since} AND event_type = 'submitted'
            GROUP BY place ORDER BY posted DESC, key LIMIT 10
            """,
            days,
        )
        median = await self.conn.fetchval(
            f"""
            SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (first_answer - opened)) / 3600)
            FROM (
                SELECT MIN(created_at) FILTER (WHERE {_OPENED}) AS opened,
                       MIN(created_at) FILTER (WHERE event_type = 'first_response') AS first_answer
                FROM marketplace_demand_logs WHERE request_id IS NOT NULL
                GROUP BY request_id
            ) per_request
            WHERE opened >= NOW() - make_interval(days => $1) AND first_answer >= opened
            """,
            days,
        )
        now = await self.conn.fetchrow(
            """
            SELECT COUNT(*) FILTER (WHERE status = ANY($1::varchar[])
                                      AND (deadline_at IS NULL OR deadline_at > NOW())) AS open_now,
                   COUNT(*) FILTER (WHERE status = 'pending_security_check') AS waiting_for_review
            FROM requests
            """,
            list(LISTED),
        )
        return {
            "totals": dict(totals),
            "by_type": [dict(row) for row in by_type],
            "by_audience": [dict(row) for row in by_audience],
            "top_places": [dict(row) for row in places],
            "median_hours": float(median) if median is not None else None,
            "open_now": now["open_now"],
            "waiting_for_review": now["waiting_for_review"],
        }
