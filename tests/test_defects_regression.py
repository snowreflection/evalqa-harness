"""Defect-injection regression: every BUG-01..BUG-10 reproduces under BUG_INJECT_MODE
and passes again in production (no injection).

Two parametrized tests per bug:
  * test_bug_is_reproducible_under_injection[BUG-xx]
  * test_bug_is_fixed_in_production[BUG-xx]
"""
from __future__ import annotations

import os
import sqlite3

import pytest

from conftest import login

BUG_IDS = [f"BUG-{i:02d}" for i in range(1, 11)]


def _count(db_path, sql, params=()):
    with sqlite3.connect(db_path) as conn:
        return conn.execute(sql, params).fetchone()[0]


def _defect_observed(bug_id: str, client, db_path) -> bool:
    """Return True iff the specific defect is observable through the public API."""
    if bug_id == "BUG-01":
        h = {**login(client), "Idempotency-Key": "bug01-probe"}
        body = {"subject": "BUG01 重复工单", "description": "idempotency probe", "category": "other"}
        client.post("/api/tickets", json=body, headers=h)
        client.post("/api/tickets", json=body, headers=h)
        return _count(db_path, "SELECT COUNT(*) FROM tickets WHERE subject = 'BUG01 重复工单'") == 2

    if bug_id == "BUG-02":
        r = client.get("/api/products", params={"q": "_"})
        return r.status_code == 200 and r.json()["total"] == 60

    if bug_id == "BUG-03":
        r = client.get("/api/products", params={"page": 0, "page_size": 9999})
        return r.status_code == 200

    if bug_id == "BUG-04":
        r = client.post("/api/ratings", json={"target_type": "product", "target_id": 2, "score": 6}, headers=login(client))
        return r.status_code in (200, 201) and r.json().get("score") == 6

    if bug_id == "BUG-05":
        with sqlite3.connect(db_path) as conn:
            conn.execute("UPDATE orders SET status='cancelled' WHERE id=1")
        r = client.patch("/api/orders/1/status", json={"status": "shipped"}, headers=login(client, "admin1"))
        return r.status_code == 200 and r.json().get("status") == "shipped"

    if bug_id == "BUG-06":
        with sqlite3.connect(db_path) as conn:
            before = conn.execute("SELECT status FROM tickets WHERE id=1").fetchone()[0]
        r = client.post("/api/admin/tickets/bulk-status", json={"ticket_ids": [1, 99999], "status": "resolved"}, headers=login(client, "admin1"))
        with sqlite3.connect(db_path) as conn:
            after = conn.execute("SELECT status FROM tickets WHERE id=1").fetchone()[0]
        return r.status_code == 404 and after == "resolved" and after != before

    if bug_id == "BUG-07":
        r = client.get("/api/products", params={"q": "wireless"})
        return r.status_code == 200 and r.json()["total"] == 0

    if bug_id == "BUG-08":
        r = client.patch("/api/tickets/1", json={"status": "in_progress"}, headers=login(client, "customer1"))
        return r.status_code == 200

    if bug_id == "BUG-09":
        r = client.get("/api/products")
        return r.status_code == 200 and len(r.json()["items"]) == 60

    if bug_id == "BUG-10":
        old = os.environ.get("EVALQA_FORCE_LLM_TIMEOUT")
        os.environ["EVALQA_FORCE_LLM_TIMEOUT"] = "1"
        try:
            r = client.post("/api/qa/ask", json={"question": "退货期限是几天？", "prompt_version": "v2", "mode": "live"})
            return r.status_code == 500
        finally:
            if old is None:
                os.environ.pop("EVALQA_FORCE_LLM_TIMEOUT", None)
            else:
                os.environ["EVALQA_FORCE_LLM_TIMEOUT"] = old
    raise AssertionError(f"unknown bug id {bug_id}")


@pytest.mark.parametrize("bug_id", BUG_IDS)
def test_bug_is_reproducible_under_injection(client, db_path, monkeypatch, bug_id):
    monkeypatch.setenv("BUG_INJECT_MODE", bug_id)
    assert _defect_observed(bug_id, client, db_path) is True, f"{bug_id} did not reproduce under injection"


@pytest.mark.parametrize("bug_id", BUG_IDS)
def test_bug_is_fixed_in_production(client, db_path, monkeypatch, bug_id):
    monkeypatch.delenv("BUG_INJECT_MODE", raising=False)
    assert _defect_observed(bug_id, client, db_path) is False, f"{bug_id} leaked into production mode"


# Extra guard: injection must be fully scoped to the requested bug id.
def test_injection_is_scoped_only_to_its_bug(client, db_path, monkeypatch):
    monkeypatch.setenv("BUG_INJECT_MODE", "BUG-01")
    assert _defect_observed("BUG-01", client, db_path) is True
    # Under BUG-01 injection, an unrelated bug path must still be correct.
    assert client.get("/api/products", params={"page": 0}).status_code == 422
    assert client.get("/api/products", params={"q": "_"}).json()["total"] == 0
