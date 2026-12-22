"""Direct SQLite integrity assertions: rows, fields, constraints and transaction rollback."""
from __future__ import annotations

import sqlite3

import pytest

from app.db import connect, hash_password
from conftest import login


def _one(db_path, sql, params=()):
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(sql, params).fetchone()
    return row[0] if row else None


def _all(db_path, sql, params=()):
    with sqlite3.connect(db_path) as conn:
        return conn.execute(sql, params).fetchall()


def test_required_tables_exist(db_path):
    names = {r[0] for r in _all(db_path, "SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"users", "products", "orders", "tickets", "ratings", "kb_articles"} <= names


def test_seed_counts_are_stable(db_path):
    assert _one(db_path, "SELECT COUNT(*) FROM users") == 4
    assert _one(db_path, "SELECT COUNT(*) FROM products") == 60
    assert _one(db_path, "SELECT COUNT(*) FROM orders") == 12
    assert _one(db_path, "SELECT COUNT(*) FROM tickets") == 8
    assert _one(db_path, "SELECT COUNT(*) FROM kb_articles") == 12


def test_foreign_keys_pragma_on(db_path):
    conn = connect(db_path)
    try:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    finally:
        conn.close()


def test_ticket_create_inserts_exact_row(client, db_path):
    before = _one(db_path, "SELECT COUNT(*) FROM tickets")
    h = {**login(client), "Idempotency-Key": "sql-ticket-1"}
    r = client.post("/api/tickets", json={"subject": "SQL检查", "description": "直接查库验证", "category": "other"}, headers=h)
    assert r.status_code == 201
    after = _one(db_path, "SELECT COUNT(*) FROM tickets")
    assert after == before + 1
    row = _all(db_path, "SELECT subject, description, category, status, idempotency_key, user_id FROM tickets WHERE id = ?", (r.json()["id"],))[0]
    assert tuple(row) == ("SQL检查", "直接查库验证", "other", "open", "sql-ticket-1", 1)


def test_ticket_replay_does_not_add_row(client, db_path):
    h = {**login(client), "Idempotency-Key": "sql-ticket-replay"}
    a = client.post("/api/tickets", json={"subject": "S", "description": "D", "category": "other"}, headers=h)
    count1 = _one(db_path, "SELECT COUNT(*) FROM tickets")
    b = client.post("/api/tickets", json={"subject": "S2", "description": "D2", "category": "other"}, headers=h)
    count2 = _one(db_path, "SELECT COUNT(*) FROM tickets")
    assert a.status_code == 201 and b.status_code == 200
    assert count1 == count2
    assert a.json()["id"] == b.json()["id"]


def test_ticket_replay_keeps_original_fields(client, db_path):
    h = {**login(client), "Idempotency-Key": "sql-ticket-preserve"}
    first = client.post("/api/tickets", json={"subject": "原始标题", "description": "原始描述", "category": "other"}, headers=h)
    client.post("/api/tickets", json={"subject": "被篡改", "description": "被篡改", "category": "other"}, headers=h)
    subject = _one(db_path, "SELECT subject FROM tickets WHERE id = ?", (first.json()["id"],))
    assert subject == "原始标题"


def test_ticket_no_unique_constraint(db_path):
    conn = connect(db_path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO tickets (ticket_no, user_id, subject, description, category) VALUES ('TK-1001', 1, 'x', 'y', 'other')")
    finally:
        conn.close()


def test_ticket_fk_requires_existing_user(db_path):
    conn = connect(db_path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO tickets (ticket_no, user_id, subject, description, category) VALUES ('TK-9001', 9999, 'x', 'y', 'other')")
    finally:
        conn.close()


def test_product_sku_unique_constraint(db_path):
    conn = connect(db_path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO products (sku, name_zh, name_en, category, price_cents) VALUES ('SKU-1001', 'x', 'x', 'home', 1)")
    finally:
        conn.close()


def test_username_unique_constraint(db_path):
    conn = connect(db_path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO users (username, password_hash, role, display_name) VALUES ('customer1', 'x', 'customer', 'x')")
    finally:
        conn.close()


def test_rating_upsert_count_unchanged(client, db_path):
    h = login(client)
    before = _one(db_path, "SELECT COUNT(*) FROM ratings")
    a = client.post("/api/ratings", json={"target_type": "product", "target_id": 4, "score": 3}, headers=h)
    after_first = _one(db_path, "SELECT COUNT(*) FROM ratings")
    b = client.post("/api/ratings", json={"target_type": "product", "target_id": 4, "score": 5}, headers=h)
    after_second = _one(db_path, "SELECT COUNT(*) FROM ratings")
    assert after_first == before + 1 and after_second == after_first
    assert a.json()["id"] == b.json()["id"]
    score = _one(db_path, "SELECT score FROM ratings WHERE id = ?", (a.json()["id"],))
    assert score == 5


def test_rating_out_of_range_leaves_db_unchanged(client, db_path):
    h = login(client)
    before = _one(db_path, "SELECT COUNT(*) FROM ratings")
    assert client.post("/api/ratings", json={"target_type": "product", "target_id": 4, "score": 6}, headers=h).status_code == 422
    assert _one(db_path, "SELECT COUNT(*) FROM ratings") == before


def test_invalid_order_transition_leaves_db_unchanged(client, db_path):
    before = _all(db_path, "SELECT status, updated_at FROM orders WHERE id = 1")[0]
    r = client.patch("/api/orders/1/status", json={"status": "pending"}, headers=login(client, "admin1"))
    assert r.status_code == 409
    assert tuple(_all(db_path, "SELECT status, updated_at FROM orders WHERE id = 1")[0]) == tuple(before)


def test_order_transition_persists_status(client, db_path):
    r = client.patch("/api/orders/2/status", json={"status": "shipped"}, headers=login(client, "admin1"))
    assert r.status_code == 200
    assert _one(db_path, "SELECT status FROM orders WHERE id = 2") == "shipped"


def test_order_transition_writes_audit_log(client, db_path):
    before = _one(db_path, "SELECT COUNT(*) FROM audit_logs WHERE entity='order' AND entity_id=2")
    client.patch("/api/orders/2/status", json={"status": "shipped"}, headers=login(client, "admin1"))
    after = _one(db_path, "SELECT COUNT(*) FROM audit_logs WHERE entity='order' AND entity_id=2")
    assert after == before + 1


def test_bulk_update_all_or_nothing_rollback(client, db_path):
    before = _all(db_path, "SELECT status FROM tickets WHERE id IN (1, 5) ORDER BY id")
    r = client.post("/api/admin/tickets/bulk-status", json={"ticket_ids": [1, 99999], "status": "resolved"}, headers=login(client, "admin1"))
    assert r.status_code == 404
    after = _all(db_path, "SELECT status FROM tickets WHERE id IN (1, 5) ORDER BY id")
    assert [x[0] for x in after] == [x[0] for x in before]


def test_bulk_update_success_changes_all(client, db_path):
    r = client.post("/api/admin/tickets/bulk-status", json={"ticket_ids": [1, 5], "status": "resolved"}, headers=login(client, "admin1"))
    assert r.status_code == 200
    assert _one(db_path, "SELECT COUNT(*) FROM tickets WHERE id IN (1,5) AND status='resolved'") == 2


def test_search_sql_injection_attempt_safe(client, db_path):
    r = client.get("/api/products", params={"q": "' OR 1=1 --"})
    assert r.status_code == 200 and r.json()["total"] == 0
    assert _one(db_path, "SELECT COUNT(*) FROM products") == 60


def test_search_quote_escape_safe(client, db_path):
    r = client.get("/api/products", params={"q": "%' OR '1'='1"})
    assert r.status_code == 200 and r.json()["total"] == 0


def test_search_semicolon_drop_attempt_safe(client, db_path):
    r = client.get("/api/products", params={"q": "'; DROP TABLE products; --"})
    assert r.status_code == 200
    assert _one(db_path, "SELECT COUNT(*) FROM products") == 60


def test_validation_fail_does_not_write_ticket(client, db_path):
    before = _one(db_path, "SELECT COUNT(*) FROM tickets")
    r = client.post("/api/tickets", json={"subject": "", "description": "d", "category": "other"}, headers={**login(client), "Idempotency-Key": "sql-invalid"})
    assert r.status_code == 422
    assert _one(db_path, "SELECT COUNT(*) FROM tickets") == before


def test_unknown_order_ticket_does_not_write(client, db_path):
    before = _one(db_path, "SELECT COUNT(*) FROM tickets")
    r = client.post("/api/tickets", json={"subject": "s", "description": "d", "category": "other", "order_id": 99999}, headers={**login(client), "Idempotency-Key": "sql-bad-order"})
    assert r.status_code == 404
    assert _one(db_path, "SELECT COUNT(*) FROM tickets") == before


def test_ticket_status_update_persisted(client, db_path):
    r = client.patch("/api/tickets/1", json={"status": "in_progress"}, headers=login(client, "agent1"))
    assert r.status_code == 200
    assert _one(db_path, "SELECT status FROM tickets WHERE id = 1") == "in_progress"


def test_rating_created_at_populated(client, db_path):
    r = client.post("/api/ratings", json={"target_type": "product", "target_id": 5, "score": 4}, headers=login(client))
    row = _all(db_path, "SELECT created_at, updated_at FROM ratings WHERE id = ?", (r.json()["id"],))[0]
    assert row[0] and row[1]


def test_order_item_foreign_key_valid(db_path):
    bad = _one(db_path, "SELECT COUNT(*) FROM order_items oi LEFT JOIN orders o ON o.id = oi.order_id WHERE o.id IS NULL")
    assert bad == 0


def test_no_orphan_ratings(db_path):
    assert _one(db_path, "SELECT COUNT(*) FROM ratings r LEFT JOIN users u ON u.id = r.user_id WHERE u.id IS NULL") == 0


def test_password_hash_never_plaintext(db_path):
    stored = _one(db_path, "SELECT password_hash FROM users WHERE username = 'customer1'")
    assert stored != "customer123" and stored == hash_password("customer123")
