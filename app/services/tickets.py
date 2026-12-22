"""After-sales ticket service: idempotent create, list and status transitions."""
from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from ..config import is_bug_active

TICKET_STATUSES = ("open", "in_progress", "resolved", "closed")
TICKET_TRANSITIONS: dict[str, set[str]] = {
    "open": {"in_progress", "closed"},
    "in_progress": {"resolved", "closed"},
    "resolved": {"closed"},
    "closed": set(),
}


def ticket_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "ticket_no": row["ticket_no"],
        "user_id": row["user_id"],
        "order_id": row["order_id"],
        "subject": row["subject"],
        "description": row["description"],
        "category": row["category"],
        "status": row["status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _next_ticket_no(conn: sqlite3.Connection) -> str:
    row = conn.execute("SELECT COALESCE(MAX(id), 0) AS m FROM tickets").fetchone()
    return f"TK-{1000 + int(row['m']) + 1}"


def create_ticket(
    conn: sqlite3.Connection,
    user_id: int,
    subject: str,
    description: str,
    category: str,
    order_id: int | None,
    idempotency_key: str,
) -> tuple[dict[str, Any], bool]:
    """Create a ticket idempotently. Returns (ticket dict, replayed flag)."""
    if not is_bug_active("BUG-01"):
        existing = conn.execute("SELECT * FROM tickets WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
        if existing is not None:
            if existing["user_id"] != user_id:
                raise PermissionError("idempotency key belongs to another user")
            return ticket_to_dict(existing), True

    stored_key = idempotency_key
    if is_bug_active("BUG-01"):
        # BUG-01: skip idempotency lookup and append a random suffix so the UNIQUE
        # column does not stop the duplicate insert.
        stored_key = f"{idempotency_key}#{uuid.uuid4().hex[:8]}"

    ticket_no = _next_ticket_no(conn)
    cur = conn.execute(
        """INSERT INTO tickets (ticket_no, user_id, order_id, subject, description, category, status, idempotency_key)
           VALUES (?, ?, ?, ?, ?, ?, 'open', ?)""",
        (ticket_no, user_id, order_id, subject, description, category, stored_key),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM tickets WHERE id = ?", (cur.lastrowid,)).fetchone()
    return ticket_to_dict(row), False


def list_tickets(
    conn: sqlite3.Connection,
    user_id: int,
    role: str,
    status: str | None = None,
    category: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    clauses: list[str] = []
    params: list[Any] = []
    if role == "customer":
        clauses.append("user_id = ?")
        params.append(user_id)
    if status:
        clauses.append("status = ?")
        params.append(status)
    if category:
        clauses.append("category = ?")
        params.append(category)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    total = conn.execute(f"SELECT COUNT(*) AS c FROM tickets{where}", params).fetchone()["c"]
    rows = conn.execute(
        f"SELECT * FROM tickets{where} ORDER BY id LIMIT ? OFFSET ?",
        [*params, page_size, (page - 1) * page_size],
    ).fetchall()
    return {"items": [ticket_to_dict(r) for r in rows], "total": total, "page": page, "page_size": page_size}


def get_ticket(conn: sqlite3.Connection, ticket_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    return ticket_to_dict(row) if row else None


def is_ticket_transition_allowed(current: str, new: str) -> bool:
    return new in TICKET_TRANSITIONS.get(current, set())


def update_ticket_status(conn: sqlite3.Connection, ticket_id: int, new_status: str) -> tuple[bool, str]:
    row = conn.execute("SELECT status FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    if row is None:
        return False, "not_found"
    if not is_ticket_transition_allowed(row["status"], new_status):
        return False, f"invalid_transition:{row['status']}->{new_status}"
    conn.execute("UPDATE tickets SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (new_status, ticket_id))
    conn.commit()
    return True, "ok"


def bulk_update_status(conn: sqlite3.Connection, ticket_ids: list[int], new_status: str) -> int:
    """Bulk update with all-or-nothing transaction semantics (BUG-06 breaks it)."""
    if is_bug_active("BUG-06"):
        # BUG-06: commit after each row; a later missing id leaves earlier rows dirty.
        updated = 0
        for tid in ticket_ids:
            cur = conn.execute("UPDATE tickets SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (new_status, tid))
            if cur.rowcount == 0:
                conn.commit()
                raise LookupError(f"ticket {tid} not found")
            conn.commit()
            updated += cur.rowcount
        return updated

    conn.execute("BEGIN IMMEDIATE")
    updated = 0
    try:
        for tid in ticket_ids:
            cur = conn.execute("UPDATE tickets SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (new_status, tid))
            if cur.rowcount == 0:
                raise LookupError(f"ticket {tid} not found")
            updated += cur.rowcount
        conn.commit()
        return updated
    except Exception:
        conn.rollback()
        raise
