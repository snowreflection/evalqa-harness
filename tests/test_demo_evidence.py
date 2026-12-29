"""Keep the public demo's claims tied to its inputs, including failed/skipped tests."""
from scripts import build_dashboard as dashboard
from scripts import verify_harness as verify


def test_dashboard_describes_historical_experiment_as_run():
    data = dashboard.collect_data()
    page = dashboard.render_html(data)
    assert "本地 TestClient" in page and "非并发压测" in page
    assert "非人工双盲" in page and "模拟双标一致性" in page
    assert "基准集给定的知识片段" in page and "生成与评分使用同一模型" in page
    assert "消融评测" not in page and "双盲抽检" not in page


def test_dashboard_does_not_report_pass_for_failed_or_skipped_cases(tmp_path, monkeypatch):
    # A skipped defect reproduction and a failed ordinary assertion are not passes.
    xml = """<testsuites><testsuite time="0.1">
    <testcase name="test_bug_is_reproducible_under_injection[BUG-01]"><skipped/></testcase>
    <testcase name="test_bug_is_fixed_in_production[BUG-01]"/>
    <testcase name="ordinary"><failure/></testcase>
    </testsuite></testsuites>"""
    (tmp_path / "pytest_junit.xml").write_text(xml, encoding="utf-8")
    monkeypatch.setattr(dashboard, "ARTIFACTS", tmp_path)
    monkeypatch.setattr(verify, "ARTIFACTS", tmp_path)
    data = dashboard.collect_data()
    assert data["qa"]["passed"] == 1 and data["qa"]["pass_rate"] == 33.33
    assert not data["qa"]["defects"][0]["closed"]
    assert verify._defect_verified_count() == 0
    page = dashboard.render_html(data)
    assert "失败 1 · 错误 0 · 跳过 1" in page
    assert "100% PASS" not in page
