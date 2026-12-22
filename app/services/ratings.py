"""Rating upsert and summary helpers (idempotent per user/target)."""
from __future__ import annotations

import sqlite3
from typing import Any

from ..config import is_bug_active


def rating_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "target_type": row["target_type"],
        "target_id": row["target_id"],
        "score": row["score"],
        "comment": row["comment"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def validate_score(score: int) -> None:
    if is_bug_active("BUG-04"):
        return
    if not isinstance(score, int) or isinstance(score, bool) or score < 1 or score > 5:
        raise ValueError("score must be an integer between 1 and 5")


def upsert_rating(conn: sqlite3.Connection, user_id: int, target_type: str, target_id: int, score: int, comment: str) -> tuple[dict[str, Any], bool]:
    """Insert or idempotently update one (user,target) rating. Returns (row, created)."""
    validate_score(score)
    row = conn.execute(
        "SELECT * FROM ratings WHERE user_id = ? AND target_type = ? AND target_id = ?",
        (user_id, target_type, target_id),
    ).fetchone()
    if row is not None:
        conn.execute(
            "UPDATE ratings SET score = ?, comment = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (score, comment, row["id"]),
        )
        conn.commit()
        fresh = conn.execute("SELECT * FROM ratings WHERE id = ?", (row["id"],)).fetchone()
        return rating_to_dict(fresh), False
    cur = conn.execute(
        "INSERT INTO ratings (user_id, target_type, target_id, score, comment) VALUES (?, ?, ?, ?, ?)",
        (user_id, target_type, target_id, score, comment),
    )
    conn.commit()
    fresh = conn.execute("SELECT * FROM ratings WHERE id = ?", (cur.lastrowid,)).fetchone()
    return rating_to_dict(fresh), True


def rating_summary(conn: sqlite3.Connection, target_type: str, target_id: int) -> dict[str, Any]:
    row = conn.execute(
        "SELECT COUNT(*) AS c, AVG(score) AS avg, MAX(score) AS mx, MIN(score) AS mn FROM ratings WHERE target_type = ? AND target_id = ?",
        (target_type, target_id),
    ).fetchone()
    return {
        "target_type": target_type,
        "target_id": target_id,
        "count": row["c"],
        "average_score": round(row["avg"], 2) if row["avg"] is not None else None,
        "max_score": row["mx"],
        "min_score": row["mn"],
    }


def list_ratings(conn: sqlite3.Connection, target_type: str | None = None, target_id: int | None = None) -> list[dict[str, Any]]:
    clauses = []
    params: list[Any] = []
    if target_type:
        clauses.append("target_type = ?")
        params.append(target_type)
    if target_id is not None:
        clauses.append("target_id = ?")
        params.append(target_id)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    rows = conn.execute(f"SELECT * FROM ratings{where} ORDER BY id", params).fetchall()
    return [rating_to_dict(r) for r in rows]
