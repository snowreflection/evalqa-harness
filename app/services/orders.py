"""Order query and status-machine transition validation."""
from __future__ import annotations

import sqlite3
from typing import Any

from ..config import is_bug_active

# Canonical state machine from SPEC.md.
ORDER_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"paid", "cancelled"},
    "paid": {"shipped", "cancelled"},
    "shipped": {"delivered"},
    "delivered": {"refunded"},
    "cancelled": set(),
    "refunded": set(),
}

STATUSES = ("pending", "paid", "shipped", "delivered", "cancelled", "refunded")


def order_to_dict(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    items = conn.execute(
        """SELECT oi.id, oi.product_id, p.name_zh AS product_name_zh, p.name_en AS product_name_en,
                  oi.quantity, oi.unit_price_cents
           FROM order_items oi JOIN products p ON p.id = oi.product_id
           WHERE oi.order_id = ? ORDER BY oi.id""",
        (row["id"],),
    ).fetchall()
    data = dict(row)
    data["items"] = [dict(i) for i in items]
    return data


def get_order(conn: sqlite3.Connection, order_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    return order_to_dict(conn, row) if row else None


def is_transition_allowed(current: str, new: str) -> bool:
    if is_bug_active("BUG-05") and current == "cancelled" and new == "shipped":
        # BUG-05: cancelled order can be moved back to shipped.
        return True
    return new in ORDER_TRANSITIONS.get(current, set())


def update_order_status(conn: sqlite3.Connection, order_id: int, new_status: str) -> tuple[bool, str]:
    """Return (ok, detail). Caller commits."""
    row = conn.execute("SELECT status FROM orders WHERE id = ?", (order_id,)).fetchone()
    if row is None:
        return False, "not_found"
    current = row["status"]
    if not is_transition_allowed(current, new_status):
        return False, f"invalid_transition:{current}->{new_status}"
    conn.execute("UPDATE orders SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?", (new_status, order_id))
    conn.execute(
        "INSERT INTO audit_logs (action, entity, entity_id, detail) VALUES (?, ?, ?, ?)",
        ("order_status_change", "order", order_id, f"{current}->{new_status}"),
    )
    return True, "ok"
