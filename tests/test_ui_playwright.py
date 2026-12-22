"""Playwright headless UI end-to-end regression, with 1280x800 app screenshot."""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SCREENSHOT = ROOT / "artifacts" / "screenshots" / "01_app_ui.png"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def live_server(tmp_path_factory):
    """Launch a real local uvicorn process against a temporary SQLite DB."""
    tmp = tmp_path_factory.mktemp("ui_server")
    db = tmp / "ui.db"
    port = _free_port()
    env = os.environ.copy()
    env["EVALQA_DB_PATH"] = str(db)
    env["PYTHONPATH"] = str(ROOT)
    env.pop("BUG_INJECT_MODE", None)
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 40
    while time.time() < deadline:
        try:
            if httpx.get(base + "/health", timeout=2).status_code == 200:
                break
        except Exception:
            time.sleep(0.25)
    else:
        proc.terminate()
        raise RuntimeError("uvicorn UI test server did not become ready")
    yield base
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        last_error = None
        browser = None
        for channel in ("msedge", "chrome"):
            try:
                browser = p.chromium.launch(channel=channel, headless=True)
                break
            except Exception as exc:  # try next installed channel
                last_error = exc
        if browser is None:
            browser = p.chromium.launch(headless=True)
        yield browser
        browser.close()


@pytest.fixture()
def page(browser):
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    page = context.new_page()
    yield page
    context.close()


def _open(base: str, page):
    page.goto(base + "/", wait_until="domcontentloaded")
    page.wait_for_selector("#api-status")
    expect(page.locator("#api-status")).to_contain_text("API 在线", timeout=10000)


def _login(page, username="customer1", password="customer123"):
    page.fill("#login-username", username)
    page.fill("#login-password", password)
    page.click("#login-btn")
    expect(page.locator("#login-status")).to_contain_text("登录成功", timeout=5000)


@pytest.mark.playwright
def test_ui_homepage_loads_and_screenshot(live_server, page):
    _open(live_server, page)
    assert "EvalQA Harness" in page.title()
    assert page.locator("#login-card").is_visible()
    assert page.locator("#search-card").is_visible()
    assert page.locator("#ticket-card").is_visible()
    assert page.locator("#rating-card").is_visible()
    assert page.locator("#qa-card").is_visible()
    SCREENSHOT.parent.mkdir(parents=True, exist_ok=True)
    # Fit the whole workbench (5 cards + footer) into the required 1280x800 frame.
    page.evaluate("document.body.style.zoom = '0.84'")
    page.screenshot(path=str(SCREENSHOT))
    assert SCREENSHOT.exists() and SCREENSHOT.stat().st_size > 10000
    import struct
    data = SCREENSHOT.read_bytes()
    width, height = struct.unpack(">II", data[16:24])
    assert (width, height) == (1280, 800)


@pytest.mark.playwright
def test_ui_product_search_chinese(live_server, page):
    _open(live_server, page)
    page.fill("#search-query", "蓝牙")
    page.click("#search-btn")
    expect(page.locator("#search-results")).to_contain_text("无线蓝牙耳机", timeout=5000)
    expect(page.locator("#search-message")).to_contain_text("共", timeout=5000)


@pytest.mark.playwright
def test_ui_product_search_english_case_insensitive(live_server, page):
    _open(live_server, page)
    page.fill("#search-query", "WIRELESS")
    page.click("#search-btn")
    expect(page.locator("#search-results")).to_contain_text("Wireless Bluetooth Headset", timeout=5000)


@pytest.mark.playwright
def test_ui_login_success(live_server, page):
    _open(live_server, page)
    _login(page)
    expect(page.locator("#login-status")).to_contain_text("customer1")


@pytest.mark.playwright
def test_ui_create_ticket_success(live_server, page):
    _open(live_server, page)
    _login(page)
    page.fill("#ticket-subject", "UI 回归工单")
    page.fill("#ticket-description", "Playwright 端到端创建")
    page.select_option("#ticket-category", "product")
    page.click("#ticket-submit")
    expect(page.locator("#ticket-message")).to_contain_text("工单创建成功", timeout=5000)
    expect(page.locator("#ticket-message")).to_contain_text("TK-", timeout=5000)


@pytest.mark.playwright
def test_ui_submit_rating_success(live_server, page):
    _open(live_server, page)
    _login(page)
    page.fill("#rating-target-id", "1")
    page.fill("#rating-score", "5")
    page.fill("#rating-comment", "Playwright 评分")
    page.click("#rating-submit")
    expect(page.locator("#rating-message")).to_contain_text("评分成功", timeout=5000)


@pytest.mark.playwright
def test_ui_qa_mock_answer(live_server, page):
    _open(live_server, page)
    page.fill("#qa-question", "退货期限是几天？")
    page.select_option("#qa-version", "v2")
    page.select_option("#qa-mode", "mock")
    page.click("#qa-submit")
    expect(page.locator("#qa-answer")).to_contain_text("7 天", timeout=5000)
    expect(page.locator("#qa-meta")).to_contain_text("citations", timeout=5000)


@pytest.mark.playwright
def test_ui_invalid_rating_shows_error(live_server, page):
    _open(live_server, page)
    _login(page)
    page.fill("#rating-score", "6")
    page.click("#rating-submit")
    expect(page.locator("#rating-message")).to_contain_text("评分失败", timeout=5000)


@pytest.mark.playwright
def test_ui_missing_ticket_subject_shows_error(live_server, page):
    _open(live_server, page)
    _login(page)
    page.fill("#ticket-subject", "")
    page.click("#ticket-submit")
    expect(page.locator("#ticket-message")).to_contain_text("提交失败", timeout=5000)


@pytest.mark.playwright
def test_ui_search_text_is_not_executed_as_html(live_server, page):
    _open(live_server, page)
    page.fill("#search-query", "<img src=x onerror=window.__xss=1>")
    page.click("#search-btn")
    page.wait_for_timeout(500)
    assert page.evaluate("window.__xss") is None
    assert page.locator("#search-results img").count() == 0
    expect(page.locator("#search-results")).to_contain_text("无匹配结果", timeout=5000)