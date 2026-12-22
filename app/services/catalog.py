"""Product catalog search: bilingual, case-insensitive, LIKE-wildcard safe."""
from __future__ import annotations

import sqlite3
from typing import Any

from ..config import is_bug_active


def escape_like(value: str) -> str:
    """Escape a user value for use inside LIKE ... ESCAPE '\\'."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _term_condition_normal() -> str:
    return (
        "(LOWER(name_zh) LIKE LOWER(?) ESCAPE '\\' OR LOWER(name_en) LIKE LOWER(?) ESCAPE '\\' "
        "OR LOWER(description_zh) LIKE LOWER(?) ESCAPE '\\' OR LOWER(description_en) LIKE LOWER(?) ESCAPE '\\' "
        "OR LOWER(sku) LIKE LOWER(?) ESCAPE '\\')"
    )


def build_where(q: str | None, category: str | None) -> tuple[str, list[Any]]:
    """Build a parameterized WHERE clause and parameter list."""
    clauses: list[str] = []
    params: list[Any] = []
    if category:
        clauses.append("LOWER(category) = LOWER(?)")
        params.append(category.strip())

    terms = [t for t in (q or "").replace("\u3000", " ").split() if t]
    if terms:
        bug07 = is_bug_active("BUG-07")
        for term in terms:
            if bug07:
                # BUG-07: only Chinese columns are searched, so English queries lose hits.
                clauses.append("(name_zh LIKE ? ESCAPE '\\' OR description_zh LIKE ? ESCAPE '\\')")
                params.extend([f"%{term}%", f"%{term}%"])
            else:
                clauses.append(_term_condition_normal())
                # BUG-02: no LIKE wildcard escaping -> '%' or '_' matches the whole table.
                pat = f"%{term}%" if is_bug_active("BUG-02") else f"%{escape_like(term)}%"
                params.extend([pat, pat, pat, pat, pat])
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    return where, params


def search_products(
    conn: sqlite3.Connection,
    q: str | None = None,
    category: str | None = None,
    page: int = 1,
    page_size: int = 20,
    page_size_given: bool = True,
) -> dict[str, Any]:
    """Return a paginated product search result.

    Callers (routes) still validate page/page_size in production; this function
    duplicates the guard so service-level calls are safe too (BUG-03 relaxes it).
    """
    if not is_bug_active("BUG-03"):
        if page < 1:
            raise ValueError("page must be >= 1")
        if page_size < 1 or page_size > 50:
            raise ValueError("page_size must be between 1 and 50")

    # BUG-09: empty keyword + no explicit page_size returns the whole table.
    if is_bug_active("BUG-09") and not (q or "").strip() and not page_size_given:
        page_size = 10**6

    where, params = build_where(q, category)
    total = conn.execute(f"SELECT COUNT(*) AS c FROM products{where}", params).fetchone()["c"]
    offset = max(0, (page - 1) * page_size) if is_bug_active("BUG-03") else (page - 1) * page_size
    rows = conn.execute(
        f"SELECT * FROM products{where} ORDER BY id LIMIT ? OFFSET ?",
        [*params, page_size, offset],
    ).fetchall()
    total_pages = (total + page_size - 1) // page_size if page_size > 0 else 0
    return {
        "items": [dict(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
    }


def get_product(conn: sqlite3.Connection, product_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    return dict(row) if row else None
