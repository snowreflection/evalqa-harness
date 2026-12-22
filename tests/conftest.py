"""Shared pytest fixtures: isolated SQLite database, TestClient and real latency collector."""
from __future__ import annotations

import json
import math
import re
import statistics
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.db import init_db  # noqa: E402
from app.main import create_app  # noqa: E402

LATENCY_SAMPLES: list[dict] = []
ARTIFACTS = ROOT / "artifacts"


class TimedClient:
    """Thin wrapper around TestClient that records every real request latency."""

    def __init__(self, client: TestClient):
        self._client = client

    @property
    def app(self):
        return self._client.app

    def request(self, method: str, url: str, **kwargs):
        start = time.perf_counter()
        response = self._client.request(method, url, **kwargs)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        path = re.sub(r"/\d+(?=/|$)", "/{id}", str(url).split("?")[0])
        LATENCY_SAMPLES.append({
            "method": method.upper(),
            "path": path,
            "endpoint": f"{method.upper()} {path}",
            "status": response.status_code,
            "ms": round(elapsed_ms, 3),
        })
        return response

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self.request("POST", url, **kwargs)

    def patch(self, url, **kwargs):
        return self.request("PATCH", url, **kwargs)


@pytest.fixture()
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "evalqa_test.db"
    init_db(path)
    return path


@pytest.fixture()
def client(db_path: Path):
    app = create_app(db_path)
    with TestClient(app, raise_server_exceptions=False) as raw_client:
        yield TimedClient(raw_client)


_SEED_PASSWORDS = {"customer1": "customer123", "customer2": "customer123", "agent1": "agent123", "admin1": "admin123"}


def login(client, username: str = "customer1", password: str | None = None) -> dict:
    """Return a bearer auth header dict for the given seeded user."""
    if password is None:
        password = _SEED_PASSWORDS.get(username, "customer123")
    response = client.post("/api/auth/token", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["access_token"]}


def _percentile(values: list[float], p: int) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    k = max(1, math.ceil(p / 100.0 * len(ordered)))
    return round(ordered[k - 1], 3)


def pytest_sessionfinish(session, exitstatus):
    """Persist the session-wide real API latency report after all tests finish."""
    if not LATENCY_SAMPLES:
        return
    values = [s["ms"] for s in LATENCY_SAMPLES]
    by: dict[str, list[float]] = {}
    for sample in LATENCY_SAMPLES:
        by.setdefault(sample["endpoint"], []).append(sample["ms"])
    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "total_requests": len(values),
        "p50_ms": _percentile(values, 50),
        "p95_ms": _percentile(values, 95),
        "min_ms": round(min(values), 3),
        "max_ms": round(max(values), 3),
        "mean_ms": round(statistics.mean(values), 3),
        "by_endpoint": [
            {
                "endpoint": endpoint,
                "count": len(vals),
                "p50_ms": _percentile(vals, 50),
                "p95_ms": _percentile(vals, 95),
            }
            for endpoint, vals in sorted(by.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        ],
    }
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    (ARTIFACTS / "api_latency_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
