"""Functional API tests: equivalence classes, boundary values, auth and bilingual search."""
from __future__ import annotations

import sqlite3

import pytest

from conftest import login


def _token(client, username="customer1"):
    return login(client, username)


# =====================================================================
# health
# =====================================================================
def test_health_ok(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["service"] == "evalqa-harness"


def test_health_has_version(client):
    r = client.get("/health")
    assert r.json()["version"] == "1.0.0"


# =====================================================================
# auth
# =====================================================================
@pytest.mark.parametrize(
    "username,password,role",
    [
        ("customer1", "customer123", "customer"),
        ("customer2", "customer123", "customer"),
        ("agent1", "agent123", "agent"),
        ("admin1", "admin123", "admin"),
    ],
)
def test_auth_token_valid_users(client, username, password, role):
    r = client.post("/api/auth/token", json={"username": username, "password": password})
    assert r.status_code == 200
    body = r.json()
    assert body["role"] == role
    assert body["token_type"] == "bearer"
    assert len(body["access_token"]) >= 20


def test_auth_token_response_has_user_id(client):
    r = client.post("/api/auth/token", json={"username": "customer1", "password": "customer123"})
    assert r.json()["user_id"] == 1


def test_auth_token_wrong_password_401(client):
    r = client.post("/api/auth/token", json={"username": "customer1", "password": "wrong"})
    assert r.status_code == 401


def test_auth_token_unknown_user_401(client):
    r = client.post("/api/auth/token", json={"username": "nobody", "password": "x"})
    assert r.status_code == 401


def test_auth_token_missing_password_422(client):
    assert client.post("/api/auth/token", json={"username": "customer1"}).status_code == 422


def test_auth_token_empty_username_422(client):
    assert client.post("/api/auth/token", json={"username": "", "password": "x"}).status_code == 422


def test_auth_token_extra_field_422(client):
    r = client.post("/api/auth/token", json={"username": "customer1", "password": "customer123", "is_admin": True})
    assert r.status_code == 422


def test_auth_token_tokens_are_unique(client):
    a = client.post("/api/auth/token", json={"username": "customer1", "password": "customer123"}).json()["access_token"]
    b = client.post("/api/auth/token", json={"username": "customer1", "password": "customer123"}).json()["access_token"]
    assert a != b


@pytest.mark.parametrize("path", ["/api/tickets", "/api/orders/1"])
def test_protected_endpoint_without_token_401(client, path):
    assert client.get(path).status_code == 401


def test_protected_endpoint_invalid_token_401(client):
    assert client.get("/api/tickets", headers={"Authorization": "Bearer not-a-real-token"}).status_code == 401


def test_protected_endpoint_bad_scheme_401(client):
    assert client.get("/api/tickets", headers={"Authorization": "Basic abc"}).status_code == 401


# =====================================================================
# products
# =====================================================================
def test_products_default_page_shape(client):
    r = client.get("/api/products")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 60
    assert body["page"] == 1
    assert body["page_size"] == 20
    assert body["total_pages"] == 3
    assert len(body["items"]) == 20


def test_products_page_two(client):
    r = client.get("/api/products", params={"page": 2})
    assert r.status_code == 200
    assert len(r.json()["items"]) == 20
    assert r.json()["page"] == 2


def test_products_page_three_last_page(client):
    r = client.get("/api/products", params={"page": 3})
    assert r.status_code == 200
    assert len(r.json()["items"]) == 20


def test_products_page_beyond_end_returns_empty(client):
    r = client.get("/api/products", params={"page": 99})
    assert r.status_code == 200
    assert r.json()["items"] == []


@pytest.mark.parametrize("q", ["蓝牙", "蓝牙耳机", "无线"])
def test_products_search_chinese_positive(client, q):
    r = client.get("/api/products", params={"q": q})
    assert r.status_code == 200
    assert r.json()["total"] > 0
    assert any("蓝牙" in (i["name_zh"] + i["name_en"] + i["description_zh"]) or q in i["name_zh"] for i in r.json()["items"])


@pytest.mark.parametrize("q", ["wireless", "WIRELESS", "Wireless"])
def test_products_search_english_case_insensitive(client, q):
    r = client.get("/api/products", params={"q": q})
    assert r.status_code == 200
    assert r.json()["total"] >= 2
    assert any("Wireless" in i["name_en"] for i in r.json()["items"])


def test_products_search_mixed_chinese_english(client):
    r = client.get("/api/products", params={"q": "蓝牙 wireless"})
    assert r.status_code == 200
    assert r.json()["total"] >= 1


def test_products_search_no_hit(client):
    r = client.get("/api/products", params={"q": "绝对不存在的词zzzz"})
    assert r.status_code == 200
    assert r.json()["total"] == 0


def test_products_search_literal_underscore_not_wildcard(client):
    # A literal '_' must not act as a single-character wildcard.
    r = client.get("/api/products", params={"q": "_"})
    assert r.status_code == 200
    assert r.json()["total"] == 0


def test_products_search_literal_percent_not_full_table(client):
    r = client.get("/api/products", params={"q": "%"})
    assert r.status_code == 200
    assert r.json()["total"] < 60


@pytest.mark.parametrize("category", ["electronics", "home", "apparel", "books", "beauty", "sports"])
def test_products_category_filter(client, category):
    r = client.get("/api/products", params={"category": category})
    assert r.status_code == 200
    assert r.json()["total"] > 0
    assert all(i["category"] == category for i in r.json()["items"])


def test_products_category_case_insensitive(client):
    a = client.get("/api/products", params={"category": "Electronics"}).json()["total"]
    b = client.get("/api/products", params={"category": "electronics"}).json()["total"]
    assert a == b and a > 0


def test_products_category_plus_query(client):
    r = client.get("/api/products", params={"category": "electronics", "q": "wireless"})
    assert r.status_code == 200
    assert r.json()["total"] >= 1
    assert all(i["category"] == "electronics" for i in r.json()["items"])


def test_products_unknown_category_zero(client):
    assert client.get("/api/products", params={"category": "does-not-exist"}).json()["total"] == 0


@pytest.mark.parametrize("page,page_size", [(0, 20), (-1, 20), (1, 0), (1, 51), (1, -5)])
def test_products_invalid_paging_422(client, page, page_size):
    r = client.get("/api/products", params={"page": page, "page_size": page_size})
    assert r.status_code == 422


@pytest.mark.parametrize("page_size", [1, 50])
def test_products_page_size_boundaries_ok(client, page_size):
    r = client.get("/api/products", params={"page_size": page_size})
    assert r.status_code == 200
    assert r.json()["page_size"] == page_size
    assert len(r.json()["items"]) == page_size


def test_products_page_not_integer_422(client):
    assert client.get("/api/products", params={"page": "abc"}).status_code == 422


def test_products_query_too_long_422(client):
    assert client.get("/api/products", params={"q": "x" * 101}).status_code == 422


def test_product_detail_ok(client):
    r = client.get("/api/products/1")
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == 1
    assert body["name_zh"] == "无线蓝牙耳机"
    assert body["price_cents"] == 29900


@pytest.mark.parametrize("pid", [99999, 0, -1])
def test_product_detail_missing_404(client, pid):
    assert client.get(f"/api/products/{pid}").status_code == 404


def test_product_detail_non_integer_422(client):
    assert client.get("/api/products/abc").status_code == 422


def test_categories_endpoint(client):
    r = client.get("/api/categories")
    assert r.status_code == 200
    names = [c["name"] for c in r.json()["categories"]]
    assert "electronics" in names and len(names) == 6


# =====================================================================
# orders
# =====================================================================
def test_order_requires_auth(client):
    assert client.get("/api/orders/1").status_code == 401


def test_order_owner_gets_detail(client):
    r = client.get("/api/orders/1", headers=_token(client))
    assert r.status_code == 200
    body = r.json()
    assert body["order_no"] == "ORD-1001"
    assert body["status"] == "delivered"
    assert len(body["items"]) == 1
    assert "refund_eligible" in body


def test_order_other_customer_forbidden(client):
    headers = _token(client, "customer2")
    assert client.get("/api/orders/1", headers=headers).status_code == 403


def test_order_admin_can_view_any(client):
    headers = _token(client, "admin1")
    assert client.get("/api/orders/1", headers=headers).status_code == 200


def test_order_missing_404(client):
    assert client.get("/api/orders/99999", headers=_token(client)).status_code == 404


@pytest.mark.parametrize(
    "start,new",
    [
        ("pending", "paid"),
        ("pending", "cancelled"),
        ("paid", "shipped"),
        ("paid", "cancelled"),
        ("shipped", "delivered"),
        ("delivered", "refunded"),
    ],
)
def test_order_status_valid_transition(client, db_path, start, new):
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE orders SET status = ? WHERE id = 1", (start,))
    r = client.patch("/api/orders/1/status", json={"status": new}, headers=_token(client, "admin1"))
    assert r.status_code == 200
    assert r.json()["status"] == new


@pytest.mark.parametrize(
    "start,new",
    [
        ("pending", "delivered"),
        ("cancelled", "shipped"),
        ("delivered", "pending"),
        ("refunded", "paid"),
        ("delivered", "delivered"),
        ("shipped", "paid"),
    ],
)
def test_order_status_invalid_transition_409(client, db_path, start, new):
    with sqlite3.connect(db_path) as conn:
        conn.execute("UPDATE orders SET status = ? WHERE id = 1", (start,))
    before = client.get("/api/orders/1", headers=_token(client, "admin1")).json()["status"]
    r = client.patch("/api/orders/1/status", json={"status": new}, headers=_token(client, "admin1"))
    assert r.status_code == 409
    after = client.get("/api/orders/1", headers=_token(client, "admin1")).json()["status"]
    assert after == before == start


def test_order_status_unknown_value_422(client):
    r = client.patch("/api/orders/1/status", json={"status": "teleported"}, headers=_token(client, "admin1"))
    assert r.status_code == 422


def test_order_status_missing_body_422(client):
    assert client.patch("/api/orders/1/status", headers=_token(client, "admin1")).status_code == 422


def test_order_status_requires_auth(client):
    assert client.patch("/api/orders/1/status", json={"status": "paid"}).status_code == 401


def test_order_status_other_customer_403(client):
    assert client.patch("/api/orders/1/status", json={"status": "paid"}, headers=_token(client, "customer2")).status_code == 403


def test_order_status_missing_order_404(client):
    assert client.patch("/api/orders/99999/status", json={"status": "paid"}, headers=_token(client, "admin1")).status_code == 404


# =====================================================================
# tickets
# =====================================================================
def _ticket_payload(**overrides):
    body = {"subject": "测试工单", "description": "测试描述内容", "category": "product"}
    body.update(overrides)
    return body


def test_ticket_create_requires_auth(client):
    r = client.post("/api/tickets", json=_ticket_payload(), headers={"Idempotency-Key": "k1"})
    assert r.status_code == 401


def test_ticket_create_requires_idempotency_key(client):
    r = client.post("/api/tickets", json=_ticket_payload(), headers=_token(client))
    assert r.status_code == 422


def test_ticket_create_success(client):
    r = client.post("/api/tickets", json=_ticket_payload(), headers={**_token(client), "Idempotency-Key": "idem-success-1"})
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "open"
    assert body["ticket_no"].startswith("TK-")
    assert body["subject"] == "测试工单"
    assert body["user_id"] == 1


def test_ticket_create_replay_same_id_200(client):
    headers = {**_token(client), "Idempotency-Key": "idem-replay-1"}
    a = client.post("/api/tickets", json=_ticket_payload(), headers=headers)
    b = client.post("/api/tickets", json=_ticket_payload(), headers=headers)
    assert a.status_code == 201 and b.status_code == 200
    assert b.json()["id"] == a.json()["id"]
    assert b.headers.get("x-idempotent-replay") == "true"


def test_ticket_create_different_key_creates_new(client):
    h = _token(client)
    a = client.post("/api/tickets", json=_ticket_payload(), headers={**h, "Idempotency-Key": "idem-a"})
    b = client.post("/api/tickets", json=_ticket_payload(), headers={**h, "Idempotency-Key": "idem-b"})
    assert a.json()["id"] != b.json()["id"]


def test_ticket_create_same_key_other_user_409(client):
    h1 = {**_token(client, "customer1"), "Idempotency-Key": "cross-user-key"}
    h2 = {**_token(client, "customer2"), "Idempotency-Key": "cross-user-key"}
    assert client.post("/api/tickets", json=_ticket_payload(), headers=h1).status_code == 201
    assert client.post("/api/tickets", json=_ticket_payload(), headers=h2).status_code == 409


@pytest.mark.parametrize(
    "patch,expected",
    [
        ({"subject": ""}, 422),
        ({"subject": "x" * 121}, 422),
        ({"description": ""}, 422),
        ({"category": "unknown"}, 422),
        ({"nonexistent": 1}, 422),
    ],
)
def test_ticket_create_validation_422(client, patch, expected):
    r = client.post("/api/tickets", json=_ticket_payload(**patch), headers={**_token(client), "Idempotency-Key": "idem-val"})
    assert r.status_code == expected


def test_ticket_create_missing_subject_422(client):
    r = client.post("/api/tickets", json={"description": "d", "category": "product"}, headers={**_token(client), "Idempotency-Key": "idem-nosub"})
    assert r.status_code == 422


def test_ticket_create_unknown_order_404(client):
    r = client.post("/api/tickets", json=_ticket_payload(order_id=99999), headers={**_token(client), "Idempotency-Key": "idem-noorder"})
    assert r.status_code == 404


def test_ticket_list_requires_auth(client):
    assert client.get("/api/tickets").status_code == 401


def test_ticket_list_customer_sees_only_own(client):
    r = client.get("/api/tickets", headers=_token(client, "customer1"))
    assert r.status_code == 200
    assert r.json()["total"] == 5
    assert all(t["user_id"] == 1 for t in r.json()["items"])


def test_ticket_list_admin_sees_all(client):
    r = client.get("/api/tickets", headers=_token(client, "admin1"))
    assert r.json()["total"] == 8


def test_ticket_list_status_filter(client):
    r = client.get("/api/tickets", params={"status": "open"}, headers=_token(client, "admin1"))
    assert r.status_code == 200
    assert all(t["status"] == "open" for t in r.json()["items"])
    assert r.json()["total"] > 0


def test_ticket_list_invalid_status_filter_422(client):
    assert client.get("/api/tickets", params={"status": "bogus"}, headers=_token(client, "admin1")).status_code == 422


@pytest.mark.parametrize("page,page_size", [(0, 20), (1, 51), (1, 0)])
def test_ticket_list_bad_paging_422(client, page, page_size):
    assert client.get("/api/tickets", params={"page": page, "page_size": page_size}, headers=_token(client, "admin1")).status_code == 422


def test_ticket_get_detail(client):
    r = client.get("/api/tickets/1", headers=_token(client, "customer1"))
    assert r.status_code == 200 and r.json()["id"] == 1


def test_ticket_get_detail_other_user_403(client):
    assert client.get("/api/tickets/1", headers=_token(client, "customer2")).status_code == 403


def test_ticket_get_detail_missing_404(client):
    assert client.get("/api/tickets/99999", headers=_token(client, "customer1")).status_code == 404


def test_ticket_patch_by_agent_ok(client):
    r = client.patch("/api/tickets/1", json={"status": "in_progress"}, headers=_token(client, "agent1"))
    assert r.status_code == 200 and r.json()["status"] == "in_progress"


def test_ticket_patch_by_admin_ok(client):
    r = client.patch("/api/tickets/1", json={"status": "in_progress"}, headers=_token(client, "admin1"))
    assert r.status_code == 200


def test_ticket_patch_by_customer_403(client):
    r = client.patch("/api/tickets/1", json={"status": "in_progress"}, headers=_token(client, "customer1"))
    assert r.status_code == 403


def test_ticket_patch_requires_auth(client):
    assert client.patch("/api/tickets/1", json={"status": "in_progress"}).status_code == 401


def test_ticket_patch_invalid_transition_409(client):
    assert client.patch("/api/tickets/3", json={"status": "open"}, headers=_token(client, "agent1")).status_code == 409


def test_ticket_patch_invalid_status_422(client):
    assert client.patch("/api/tickets/1", json={"status": "teleported"}, headers=_token(client, "agent1")).status_code == 422


def test_ticket_patch_missing_404(client):
    assert client.patch("/api/tickets/99999", json={"status": "in_progress"}, headers=_token(client, "agent1")).status_code == 404


def test_bulk_status_requires_admin(client):
    r = client.post("/api/admin/tickets/bulk-status", json={"ticket_ids": [1], "status": "resolved"}, headers=_token(client, "agent1"))
    assert r.status_code == 403


def test_bulk_status_admin_ok(client):
    r = client.post("/api/admin/tickets/bulk-status", json={"ticket_ids": [1, 5], "status": "resolved"}, headers=_token(client, "admin1"))
    assert r.status_code == 200 and r.json()["updated"] == 2


def test_bulk_status_missing_ticket_404(client):
    r = client.post("/api/admin/tickets/bulk-status", json={"ticket_ids": [1, 99999], "status": "resolved"}, headers=_token(client, "admin1"))
    assert r.status_code == 404


def test_bulk_status_empty_list_422(client):
    r = client.post("/api/admin/tickets/bulk-status", json={"ticket_ids": [], "status": "resolved"}, headers=_token(client, "admin1"))
    assert r.status_code == 422


# =====================================================================
# ratings
# =====================================================================
@pytest.mark.parametrize("score", [1, 2, 3, 4, 5])
def test_rating_valid_scores_accepted(client, score):
    r = client.post("/api/ratings", json={"target_type": "product", "target_id": 3, "score": score, "comment": "ok"}, headers=_token(client))
    assert r.status_code in (200, 201)
    assert r.json()["score"] == score


@pytest.mark.parametrize("score", [0, 6, -1, 99])
def test_rating_out_of_range_422(client, score):
    r = client.post("/api/ratings", json={"target_type": "product", "target_id": 3, "score": score}, headers=_token(client))
    assert r.status_code == 422


def test_rating_requires_auth(client):
    assert client.post("/api/ratings", json={"target_type": "product", "target_id": 3, "score": 5}).status_code == 401


def test_rating_invalid_target_type_422(client):
    assert client.post("/api/ratings", json={"target_type": "banana", "target_id": 3, "score": 5}, headers=_token(client)).status_code == 422


def test_rating_missing_product_404(client):
    assert client.post("/api/ratings", json={"target_type": "product", "target_id": 99999, "score": 5}, headers=_token(client)).status_code == 404


def test_rating_comment_too_long_422(client):
    body = {"target_type": "product", "target_id": 3, "score": 5, "comment": "x" * 501}
    assert client.post("/api/ratings", json=body, headers=_token(client)).status_code == 422


def test_rating_target_id_ge_1_422(client):
    assert client.post("/api/ratings", json={"target_type": "product", "target_id": 0, "score": 5}, headers=_token(client)).status_code == 422


def test_rating_repeat_updates_same_row(client, db_path):
    headers = _token(client)
    a = client.post("/api/ratings", json={"target_type": "product", "target_id": 3, "score": 4, "comment": "a"}, headers=headers)
    b = client.post("/api/ratings", json={"target_type": "product", "target_id": 3, "score": 5, "comment": "b"}, headers=headers)
    assert a.status_code == 201 and b.status_code == 200
    assert a.json()["id"] == b.json()["id"] and b.json()["score"] == 5
    with sqlite3.connect(db_path) as conn:
        n = conn.execute("SELECT COUNT(*) FROM ratings WHERE user_id=1 AND target_type='product' AND target_id=3").fetchone()[0]
    assert n == 1


def test_rating_summary_endpoint(client):
    client.post("/api/ratings", json={"target_type": "product", "target_id": 3, "score": 5}, headers=_token(client))
    r = client.get("/api/ratings/summary", params={"target_type": "product", "target_id": 3})
    assert r.status_code == 200 and r.json()["count"] >= 1


def test_ratings_list_endpoint(client):
    r = client.get("/api/ratings")
    assert r.status_code == 200 and len(r.json()["items"]) >= 2


# =====================================================================
# QA ask (mock mode only in CI)
# =====================================================================
@pytest.mark.parametrize("version", ["v1", "v2"])
def test_qa_mock_chinese_returns_citation(client, version):
    r = client.post("/api/qa/ask", json={"question": "退货期限是几天？", "prompt_version": version, "mode": "mock"})
    assert r.status_code == 200
    body = r.json()
    assert body["citations"] and 1 in body["citations"]
    assert "7" in body["answer"]
    assert body["prompt_version"] == version and body["mode"] == "mock"


def test_qa_mock_english_returns_english_answer(client):
    r = client.post("/api/qa/ask", json={"question": "What is the return policy?", "prompt_version": "v2", "mode": "mock"})
    assert r.status_code == 200
    assert "7 days" in r.json()["answer"]


def test_qa_v1_and_v2_answers_differ(client):
    a = client.post("/api/qa/ask", json={"question": "退货期限是几天？", "prompt_version": "v1", "mode": "mock"}).json()
    b = client.post("/api/qa/ask", json={"question": "退货期限是几天？", "prompt_version": "v2", "mode": "mock"}).json()
    assert a["answer"] != b["answer"] and "根据知识库" in b["answer"]


def test_qa_unknown_question_refuses(client):
    r = client.post("/api/qa/ask", json={"question": "今天天气怎么样？", "prompt_version": "v2", "mode": "mock"})
    assert r.status_code == 200
    assert r.json()["citations"] == [] and r.json()["refused"] is True


def test_qa_response_has_metrics(client):
    body = client.post("/api/qa/ask", json={"question": "怎么重置密码？", "prompt_version": "v2", "mode": "mock"}).json()
    assert isinstance(body["latency_ms"], (int, float)) and body["latency_ms"] >= 0
    assert body["token_usage"]["total_tokens"] > 0


@pytest.mark.parametrize("patch,code", [
    ({"question": ""}, 422),
    ({"question": "x" * 1001}, 422),
    ({"prompt_version": "v3"}, 422),
    ({"mode": "magic"}, 422),
    ({"extra": 1}, 422),
])
def test_qa_request_validation_422(client, patch, code):
    payload = {"question": "退货期限是几天？", "prompt_version": "v2", "mode": "mock"}
    payload.update(patch)
    assert client.post("/api/qa/ask", json=payload).status_code == code


def test_qa_live_without_key_returns_503(client, monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    r = client.post("/api/qa/ask", json={"question": "退货期限是几天？", "prompt_version": "v2", "mode": "live"})
    assert r.status_code == 503


def test_qa_live_timeout_returns_504_in_production(client, monkeypatch):
    monkeypatch.setenv("EVALQA_FORCE_LLM_TIMEOUT", "1")
    r = client.post("/api/qa/ask", json={"question": "退货期限是几天？", "prompt_version": "v2", "mode": "live"})
    assert r.status_code == 504


# =====================================================================
# misc contract
# =====================================================================
def test_unknown_route_404(client):
    assert client.get("/api/does-not-exist").status_code == 404


def test_method_not_allowed_405(client):
    assert client.post("/health").status_code == 405


def test_openapi_available(client):
    r = client.get("/openapi.json")
    assert r.status_code == 200 and "/api/qa/ask" in r.json()["paths"]


def test_request_extra_field_is_forbidden(client):
    r = client.post("/api/auth/token", json={"username": "customer1", "password": "customer123", "extra": "x"})
    assert r.status_code == 422
