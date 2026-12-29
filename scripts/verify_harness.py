#!/usr/bin/env python
r"""EvalQA Harness single-command deterministic verification gate.

Run:  .\.venv\Scripts\python.exe scripts\verify_harness.py
Exit code 0 only when all gates PASS.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import platform
import re
import struct
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts"
sys.path.insert(0, str(ROOT))


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _load(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    return struct.unpack(">II", data[16:24])


def _junit_stats(path: Path) -> dict:
    import xml.etree.ElementTree as ET
    root = ET.parse(path).getroot()
    tcs = root.findall(".//testcase")
    total = len(tcs)
    failed = sum(1 for t in tcs if t.find("failure") is not None)
    errors = sum(1 for t in tcs if t.find("error") is not None)
    skipped = sum(1 for t in tcs if t.find("skipped") is not None)
    suite = root.find(".//testsuite")
    return {"total": total, "passed": total - failed - errors - skipped, "failed": failed, "errors": errors, "skipped": skipped,
            "duration_seconds": float(suite.get("time", 0)) if suite is not None else 0.0}


def _run_py(script: str, args: list[str] | None = None, timeout: int = 900) -> dict:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env.pop("BUG_INJECT_MODE", None)
    t0 = time.perf_counter()
    cp = subprocess.run([sys.executable, str(ROOT / script), *(args or [])], cwd=str(ROOT), env=env,
                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return {"returncode": cp.returncode, "seconds": round(time.perf_counter() - t0, 2), "tail": (cp.stdout or "")[-800:] + (cp.stderr or "")[-800:]}


def gate_structure() -> tuple[bool, dict]:
    required = [
        "AGENTS.md", "SPEC.md", ".gitignore", ".env.example", "pyproject.toml", "README.md",
        "skills/qa-test-design/SKILL.md", "skills/data-qc-annotation/SKILL.md", "skills/eval-badcase-triage/SKILL.md",
        "app/__init__.py", "app/main.py", "app/config.py", "app/db.py", "app/schemas.py",
        "app/services/catalog.py", "app/services/orders.py", "app/services/tickets.py", "app/services/qa_engine.py",
        "app/static/index.html", "data_pipeline/generate_raw_data.py", "data_pipeline/clean_and_validate.py",
        "data_pipeline/annotation_sop.md", "data_pipeline/kappa_qc.py",
        "evals/__init__.py", "evals/prompts/v1_baseline.txt", "evals/prompts/v2_structured.txt",
        "evals/gold_benchmark.jsonl", "evals/badcase_taxonomy.py", "evals/run_eval.py",
        "tests/conftest.py", "tests/test_cases_catalog.csv", "tests/test_api_functional.py", "tests/test_sql_integrity.py",
        "tests/test_defects_regression.py", "tests/test_ui_playwright.py",
        "docs/test_plan.md", "docs/bug_reports.md", "scripts/build_dashboard.py", "scripts/verify_harness.py",
    ]
    missing = [r for r in required if not (ROOT / r).exists() or (ROOT / r).stat().st_size == 0]
    skills_ok = all((ROOT / s).read_text(encoding="utf-8").strip().count("\n") >= 20 for s in [
        "skills/qa-test-design/SKILL.md", "skills/data-qc-annotation/SKILL.md", "skills/eval-badcase-triage/SKILL.md"])
    try:
        with (ROOT / "tests/test_cases_catalog.csv").open("r", encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        cols = list(rows[0].keys()) if rows else []
        expected_cols = ["case_id", "module", "technique", "title", "input_summary", "expected_http", "expected_db_state", "priority", "automated"]
        catalog_ok = len(rows) >= 120 and cols == expected_cols and len({r["case_id"] for r in rows}) == len(rows)
    except Exception:
        rows, catalog_ok = [], False
    bugtext = (ROOT / "docs/bug_reports.md").read_text(encoding="utf-8") if (ROOT / "docs/bug_reports.md").exists() else ""
    bugs_ok = all(f"BUG-{i:02d}" in bugtext for i in range(1, 11))
    ok = not missing and skills_ok and catalog_ok and bugs_ok
    return ok, {"required_files": len(required), "missing": missing, "skills_ok": skills_ok, "catalog_rows": len(rows), "catalog_ok": catalog_ok, "bug_reports_10": bugs_ok}


def gate_data_pipeline() -> tuple[bool, dict]:
    steps = {}
    for script in ["data_pipeline/generate_raw_data.py", "data_pipeline/clean_and_validate.py", "data_pipeline/kappa_qc.py"]:
        r = _run_py(script, timeout=300)
        steps[script] = r
    qc = _load(ARTIFACTS / "data_qc_report.json", {}) or {}
    kp = _load(ARTIFACTS / "kappa_qc_report.json", {}) or {}
    files = ["artifacts/raw_dataset.csv", "artifacts/cleaned_dataset.csv", "artifacts/quarantine.csv",
             "artifacts/data_qc_report.json", "artifacts/kappa_qc_report.json", "artifacts/adjudication_queue.csv"]
    files_ok = all((ROOT / f).exists() and (ROOT / f).stat().st_size > 0 for f in files)
    ok = (all(v["returncode"] == 0 for v in steps.values()) and files_ok
          and qc.get("raw_total", 0) >= 5000 and qc.get("cleaned_count", 0) > 0
          and 16 <= qc.get("anomaly_rate_before", 0) <= 22 and qc.get("anomaly_rate_after", 1) <= 0.01
          and qc.get("quarantined_count", 0) > 0 and qc.get("pii_masked_count", 0) > 0
          and kp.get("sample_size", 0) == 500 and 0 < kp.get("cohen_kappa", 0) < 1 and kp.get("macro_f1", 0) > 0)
    return ok, {"steps": steps, "raw_total": qc.get("raw_total"), "cleaned_count": qc.get("cleaned_count"),
                "anomaly_rate_before": qc.get("anomaly_rate_before"), "anomaly_rate_after": qc.get("anomaly_rate_after"),
                "quarantined_count": qc.get("quarantined_count"), "pii_masked_count": qc.get("pii_masked_count"),
                "kappa": kp.get("cohen_kappa"), "macro_f1": kp.get("macro_f1"), "sample_size": kp.get("sample_size")}


def gate_pytest() -> tuple[bool, dict]:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    env.pop("BUG_INJECT_MODE", None)
    t0 = time.perf_counter()
    cp = subprocess.run([sys.executable, "-m", "pytest", "tests", "-q", "--html=artifacts/pytest_report.html",
                         "--self-contained-html", "--junitxml=artifacts/pytest_junit.xml"],
                        cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    secs = round(time.perf_counter() - t0, 2)
    stats = _junit_stats(ARTIFACTS / "pytest_junit.xml") if (ARTIFACTS / "pytest_junit.xml").exists() else {}
    lat = _load(ARTIFACTS / "api_latency_report.json", {}) or {}
    shot_ok = False
    if (ARTIFACTS / "screenshots" / "01_app_ui.png").exists():
        shot_ok = _png_size(ARTIFACTS / "screenshots" / "01_app_ui.png") == (1280, 800)
    ok = (cp.returncode == 0 and stats.get("total", 0) >= 120 and stats.get("failed", 1) == 0
          and stats.get("errors", 1) == 0 and stats.get("skipped", 1) == 0 and stats.get("passed", 0) == stats.get("total", -1)
          and (ARTIFACTS / "pytest_report.html").stat().st_size > 1000 and lat.get("p50_ms", 0) > 0 and shot_ok)
    return ok, {"returncode": cp.returncode, "seconds": secs, "stats": stats,
                "api_latency_p50_ms": lat.get("p50_ms"), "api_latency_p95_ms": lat.get("p95_ms"),
                "api_latency_count": lat.get("total_requests"), "screenshot_01": shot_ok}


def gate_eval() -> tuple[bool, dict]:
    path = ARTIFACTS / "eval_live_report.json"
    ev = _load(path)
    if not ev:
        return False, {"error": "缺少 artifacts/eval_live_report.json — 请先在 .env 配置 DEEPSEEK_API_KEY 并运行 evals/run_eval.py --mode live", "missing_live_report": True}
    vs = ev.get("versions", {})
    ok = (ev.get("eval_mode") == "live" and ev.get("valid_samples", 0) >= 100 and ev.get("sample_size", 0) >= 100
          and all(v in vs for v in ("v1", "v2")) and (ARTIFACTS / "badcases.csv").exists()
          and ev.get("valid_samples") == ev.get("sample_size") and ev.get("errors") == []
          and all(vs[v].get("total_tokens") == vs[v].get("tokens", {}).get("prompt_tokens", -1)
                  + vs[v].get("tokens", {}).get("completion_tokens", -1) for v in ("v1", "v2")))
    return bool(ok), {"eval_mode": ev.get("eval_mode"), "valid_samples": ev.get("valid_samples"),
                      "evaluated_with": ev.get("evaluated_with"), "report_revision": ev.get("report_revision"),
                      "model": ev.get("model"),
                      "v1_pass_rate": vs.get("v1", {}).get("pass_rate"), "v2_pass_rate": vs.get("v2", {}).get("pass_rate"),
                      "v1_hallucination_rate": vs.get("v1", {}).get("hallucination_rate"), "v2_hallucination_rate": vs.get("v2", {}).get("hallucination_rate")}


def gate_dashboard() -> tuple[bool, dict]:
    r = _run_py("scripts/build_dashboard.py", timeout=300)
    names = ["01_app_ui.png", "02_dashboard_qa.png", "03_dashboard_data_qc.png", "04_dashboard_evals.png"]
    shots = {}
    for n in names:
        p = ARTIFACTS / "screenshots" / n
        shots[n] = {"exists": p.exists(), "bytes": p.stat().st_size if p.exists() else 0,
                    "size": list(_png_size(p)) if p.exists() else None}
    shots_ok = all(v["exists"] and v["bytes"] > 10000 and v["size"] == [1280, 800] for v in shots.values())
    html = (ARTIFACTS / "dashboard.html").read_text(encoding="utf-8") if (ARTIFACTS / "dashboard.html").exists() else ""
    html_ok = len(html) > 5000 and html.count('data-tab') >= 3 and "panel-qa" in html and "panel-data" in html and "panel-evals" in html
    ok = r["returncode"] == 0 and shots_ok and html_ok
    return ok, {"returncode": r["returncode"], "screenshots": shots, "dashboard_bytes": len(html), "tabs_ok": html_ok}


def gate_security() -> tuple[bool, dict]:
    secret_re = re.compile(r"(?<![A-Za-z0-9_-])s" + r"k-[A-Za-z0-9_-]{16,}")
    hits = []
    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        parts = set(p.parts)
        if any(x in parts for x in (".venv", ".git", ".dsh-pyenv", "__pycache__", ".pytest_cache")):
            continue
        if p.suffix.lower() not in {".py", ".md", ".txt", ".json", ".jsonl", ".csv", ".toml", ".html", ".yml", ".yaml"}:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if secret_re.search(line):
                hits.append({"file": str(p.relative_to(ROOT)), "line": i})
    gi = (ROOT / ".gitignore").read_text(encoding="utf-8") if (ROOT / ".gitignore").exists() else ""
    env_ignored = any(x.strip() == ".env" for x in gi.splitlines())
    gn = subprocess.run(["git", "check-ignore", "-q", ".env"], cwd=str(ROOT), capture_output=True).returncode == 0
    ls = subprocess.run(["git", "ls-files", "--", ".env"], cwd=str(ROOT), capture_output=True, text=True)
    env_tracked = bool(ls.stdout.strip())
    env_exists = (ROOT / ".env").exists()
    key_configured = False
    if env_exists:
        envtxt = (ROOT / ".env").read_text(encoding="utf-8", errors="ignore")
        m = re.search(r"^DEEPSEEK_API_KEY=(.*)$", envtxt, re.M)
        key_configured = bool(m and m.group(1).strip())
    ok = (len(hits) == 0 and env_ignored and gn and not env_tracked and env_exists)
    return ok, {"hardcoded_secret_hits": hits, "env_in_gitignore": env_ignored, "git_check_ignore_env": gn,
                "env_tracked": env_tracked, "env_exists": env_exists, "deepseek_key_configured": key_configured}


def _defect_verified_count() -> int:
    import xml.etree.ElementTree as ET
    p = ARTIFACTS / "pytest_junit.xml"
    if not p.exists():
        return 0
    tcs = ET.parse(p).getroot().findall(".//testcase")
    def ok(sub: str) -> bool:
        ms = [t for t in tcs if sub in (t.get("name") or "")]
        return bool(ms) and all(not any(t.find(tag) is not None for tag in ("failure", "error", "skipped")) for t in ms)
    return sum(1 for i in range(1, 11) if ok(f"test_bug_is_reproducible_under_injection[BUG-{i:02d}]") and ok(f"test_bug_is_fixed_in_production[BUG-{i:02d}]"))


def build_run_summary(gates: list[dict]) -> dict:
    qc = _load(ARTIFACTS / "data_qc_report.json", {}) or {}
    kp = _load(ARTIFACTS / "kappa_qc_report.json", {}) or {}
    ev = _load(ARTIFACTS / "eval_live_report.json")
    stats = _junit_stats(ARTIFACTS / "pytest_junit.xml") if (ARTIFACTS / "pytest_junit.xml").exists() else {}
    lat = _load(ARTIFACTS / "api_latency_report.json", {}) or {}
    all_pass = all(g["status"] == "PASS" for g in gates)
    summary = {
        "generated_at": _now(), "project": "EvalQA Harness", "version": "1.0.0",
        "overall_status": "PASS" if all_pass else "FAIL",
        "environment": {"os": platform.platform(), "python": platform.python_version(), "python_executable": sys.executable,
                        "machine": platform.machine(), "processor": platform.processor()},
        "gate_results": [{"id": g["id"], "name": g["name"], "status": g["status"]} for g in gates],
        "qa": {
            "catalog_cases": gate_structure_catalog_count(),
            "tests_collected": stats.get("total", 0), "tests_total": stats.get("total", 0),
            "tests_passed": stats.get("passed", 0), "tests_failed": stats.get("failed", 0),
            "tests_errors": stats.get("errors", 0), "tests_skipped": stats.get("skipped", 0),
            "pass_rate": round(stats.get("passed", 0) / stats.get("total", 1) * 100, 2) if stats.get("total") else 0,
            "duration_seconds": stats.get("duration_seconds", 0),
            "api_latency_p50_ms": lat.get("p50_ms"), "api_latency_p95_ms": lat.get("p95_ms"),
            "api_latency_mean_ms": lat.get("mean_ms"), "api_latency_samples": lat.get("total_requests"),
            "defects_total": 10, "defects_verified": _defect_verified_count(),
        },
        "data_qc": qc, "kappa_qc": kp,
        "evals": None if not ev else {
            "eval_mode": ev.get("eval_mode"), "valid_samples": ev.get("valid_samples"), "sample_size": ev.get("sample_size"),
            "model": ev.get("model"), "v1": ev.get("versions", {}).get("v1"), "v2": ev.get("versions", {}).get("v2"),
            "comparison": ev.get("comparison"), "badcase_summary": ev.get("badcase_summary"),
            "evaluated_with": ev.get("evaluated_with"), "report_revision": ev.get("report_revision"),
        },
        "screenshots": ["artifacts/screenshots/01_app_ui.png", "artifacts/screenshots/02_dashboard_qa.png",
                        "artifacts/screenshots/03_dashboard_data_qc.png", "artifacts/screenshots/04_dashboard_evals.png"],
    }
    if ev:
        summary["evals_summary"] = {"eval_mode": ev.get("eval_mode"), "valid_samples": ev.get("valid_samples")}
    return summary


def gate_structure_catalog_count() -> int:
    with (ROOT / "tests/test_cases_catalog.csv").open("r", encoding="utf-8") as fh:
        return max(0, sum(1 for _ in fh) - 1)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-live", action="store_true", help="dev only: mark eval gate SKIPPED and exit 1")
    args = ap.parse_args()
    t0 = time.time()
    gates: list[dict] = []

    def add(gid: str, name: str, res: tuple[bool, dict]):
        ok, details = res
        status = "PASS" if ok else "FAIL"
        gates.append({"id": gid, "name": name, "status": status, "details": details})
        print(f"[{status}] {gid} {name}" + ("" if ok else " -- " + json.dumps(details, ensure_ascii=False)[:600]))

    print("=" * 70)
    print("EvalQA Harness deterministic verification gate")
    print("=" * 70)
    for gid, name, fn in [
        ("G1", "仓库结构与 3 个 SKILL.md 完整性", gate_structure),
        ("G2", "数据清洗 + Kappa 质检实跑", gate_data_pipeline),
        ("G3", "pytest 全量套件 (API + SQL + 缺陷回归 + UI)", gate_pytest),
    ]:
        try:
            add(gid, name, fn())
        except Exception as exc:
            add(gid, name, (False, {"exception": repr(exc)}))

    if args.skip_live:
        gates.append({"id": "G4", "name": "DeepSeek Live Evals", "status": "SKIPPED", "details": {"reason": "--skip-live dev"}})
        print("[SKIPPED] G4 DeepSeek Live Evals (dev only)")
    else:
        try:
            add("G4", "DeepSeek Live Evals (eval_mode==live, valid_samples>=100)", gate_eval())
        except Exception as exc:
            add("G4", "DeepSeek Live Evals", (False, {"exception": repr(exc)}))

    for gid, name, fn in [
        ("G5", "dashboard.html + 4 张 1280x800 截图", gate_dashboard),
        ("G6", "安全扫描 (无硬编码密钥 / .env 被忽略)", gate_security),
    ]:
        try:
            add(gid, name, fn())
        except Exception as exc:
            add(gid, name, (False, {"exception": repr(exc)}))

    # Summary gate (aggregation step): write the single source of truth.
    try:
        summary = build_run_summary(gates)
        summary["verify_duration_seconds"] = round(time.time() - t0, 2)
        summary["gates_passed"] = sum(1 for g in gates if g["status"] == "PASS")
        summary["gates_total"] = len(gates)
        gates.append({"id": "G7", "name": "汇总 run_summary.json", "status": "PASS"})
        summary["gate_results"] = [{"id": g["id"], "name": g["name"], "status": g["status"]} for g in gates]
        summary["gates_passed"] = sum(1 for g in gates if g["status"] == "PASS")
        summary["gates_total"] = len(gates)
        (ARTIFACTS / "run_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            subprocess.run([sys.executable, str(ROOT / "scripts/build_readme.py")], cwd=str(ROOT), capture_output=True, timeout=60)
        except Exception:
            pass
        (ARTIFACTS / "verify_report.json").write_text(json.dumps({"generated_at": _now(), "overall_status": summary["overall_status"], "gates": gates}, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as exc:
        gates.append({"id": "G7", "name": "汇总 run_summary.json", "status": "FAIL", "details": {"exception": repr(exc)}})
        print("[FAIL] G7 run_summary", exc)

    all_pass = all(g["status"] == "PASS" for g in gates)
    print("-" * 70)
    print(f"OVERALL: {'PASS' if all_pass else 'FAIL'}  gates_passed={sum(1 for g in gates if g['status']=='PASS')}/{len(gates)}  elapsed={time.time()-t0:.1f}s")
    print("run_summary:", str(ARTIFACTS / "run_summary.json"))
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())