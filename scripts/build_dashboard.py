r"""Build the self-contained, interactive EvalQA Harness dashboard and its 3 Playwright screenshots.

Reads only REAL artifacts produced by the pipeline:
  artifacts/pytest_junit.xml, artifacts/api_latency_report.json,
  artifacts/data_qc_report.json, artifacts/kappa_qc_report.json,
  artifacts/eval_live_report.json (if present), artifacts/badcases.csv

Usage: .\.venv\Scripts\python.exe scripts\build_dashboard.py
"""
from __future__ import annotations

import argparse
import html
import json
import math
import struct
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts"
SCREENSHOTS = ARTIFACTS / "screenshots"

BUG_NAMES = {
    "BUG-01": "工单重复提交未校验幂等键",
    "BUG-02": "搜索未转义 LIKE 通配符",
    "BUG-03": "分页边界未拦截",
    "BUG-04": "评分越界写入",
    "BUG-05": "已取消订单逆向改已发货",
    "BUG-06": "批量更新异常未回滚",
    "BUG-07": "中英大小写检索丢英文",
    "BUG-08": "工单更新缺角色校验",
    "BUG-09": "空关键词全量拖库",
    "BUG-10": "LLM 超时未捕获致 500",
}


def _load(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _esc(v: Any) -> str:
    return html.escape(str(v), quote=True)


def _parse_junit() -> dict[str, Any]:
    tree = ET.parse(ARTIFACTS / "pytest_junit.xml")
    root = tree.getroot()
    tcs = root.findall(".//testcase")
    total = len(tcs)
    failed = sum(1 for t in tcs if t.find("failure") is not None)
    errors = sum(1 for t in tcs if t.find("error") is not None)
    skipped = sum(1 for t in tcs if t.find("skipped") is not None)
    passed = total - failed - errors - skipped

    def _ok(test_name_substr: str) -> bool:
        matches = [t for t in tcs if test_name_substr in (t.get("name") or "")]
        return len(matches) > 0 and all(not any(m.find(tag) is not None for tag in ("failure", "error", "skipped")) for m in matches)

    defect_ok = []
    for i in range(1, 11):
        bid = f"BUG-{i:02d}"
        repro = _ok(f"test_bug_is_reproducible_under_injection[{bid}]")
        fixed = _ok(f"test_bug_is_fixed_in_production[{bid}]")
        defect_ok.append({"id": bid, "name": BUG_NAMES[bid], "repro": repro, "fixed": fixed, "closed": repro and fixed})
    suite = root.find(".//testsuite")
    return {"total": total, "passed": passed, "failed": failed, "errors": errors, "skipped": skipped,
            "pass_rate": round(passed / total * 100, 2) if total else 0, "duration_seconds": float(suite.get("time", 0)) if suite is not None else 0.0,
            "defects": defect_ok, "defects_closed": sum(1 for d in defect_ok if d["closed"])}


def _catalog_count() -> int:
    p = ROOT / "tests" / "test_cases_catalog.csv"
    return max(0, sum(1 for _ in p.open("r", encoding="utf-8")) - 1)


def _svg_hbar(rows: list[tuple[str, float, str]], width: int = 590, row_h: int = 25, color: str = "#3b82f6", max_value: float | None = None) -> str:
    """Simple native inline-SVG horizontal bar chart; rows = (label, value, value_label)."""
    max_value = max_value or max([v for _, v, _ in rows] + [1])
    height = 8 + row_h * len(rows)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" style="width:100%;height:auto">']
    label_w = 188
    val_w = 72
    bar_w = width - label_w - val_w - 14
    for i, (label, value, vlabel) in enumerate(rows):
        y = i * row_h + 4
        parts.append(f'<text x="0" y="{y + 16}" font-size="12" fill="#334155">{_esc(label)}</text>')
        parts.append(f'<rect x="{label_w}" y="{y + 4}" width="{bar_w}" height="14" rx="4" fill="#e2e8f0"></rect>')
        w = max(2, bar_w * value / max_value)
        parts.append(f'<rect x="{label_w}" y="{y + 4}" width="{w:.1f}" height="14" rx="4" fill="{color}"></rect>')
        parts.append(f'<text x="{label_w + bar_w + 6}" y="{y + 16}" font-size="12" fill="#0f172a" font-weight="600">{_esc(vlabel)}</text>')
    parts.append("</svg>")
    return "".join(parts)


def _svg_radar(names: list[str], series: list[tuple[str, list[float], str]], size: int = 300) -> str:
    cx = cy = size / 2
    r = size / 2 - 44
    n = len(names)
    pts = []
    for i in range(n):
        a = -math.pi / 2 + i * 2 * math.pi / n
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" role="img" style="width:300px;max-width:100%;height:auto;display:block;margin:0 auto">']
    for frac in (0.2, 0.4, 0.6, 0.8, 1.0):
        poly = " ".join(f"{cx + (px-cx)*frac:.1f},{cy + (py-cy)*frac:.1f}" for px, py in pts)
        out.append(f'<polygon points="{poly}" fill="none" stroke="#cbd5e1" stroke-width="1"/>')
    for i, (px, py) in enumerate(pts):
        out.append(f'<line x1="{cx}" y1="{cy}" x2="{px:.1f}" y2="{py:.1f}" stroke="#cbd5e1" stroke-width="1"/>')
        lx = cx + (px - cx) * 1.14
        ly = cy + (py - cy) * 1.14
        anchor = "middle"
        out.append(f'<text x="{lx:.1f}" y="{ly:.1f}" font-size="10" text-anchor="{anchor}" fill="#475569">{_esc(names[i])}</text>')
    for label, vals, color in series:
        points = []
        for i, v in enumerate(vals):
            f = max(0, min(5, v)) / 5
            px, py = pts[i]
            points.append(f"{cx + (px-cx)*f:.1f},{cy + (py-cy)*f:.1f}")
        out.append(f'<polygon points="{" ".join(points)}" fill="{color}33" stroke="{color}" stroke-width="2"/>')
    # legend
    out.append(f'<text x="6" y="{size-6}" font-size="11" fill="#475569">{"  vs  ".join(label for label,_,_ in series)}（满分5）</text>')
    out.append("</svg>")
    return "".join(out)


def collect_data() -> dict[str, Any]:
    qa = _parse_junit()
    lat = _load(ARTIFACTS / "api_latency_report.json", {})
    data = _load(ARTIFACTS / "data_qc_report.json", {})
    kappa = _load(ARTIFACTS / "kappa_qc_report.json", {})
    ev = _load(ARTIFACTS / "eval_live_report.json")
    return {"qa": qa, "latency": lat or {}, "data_qc": data or {}, "kappa": kappa or {}, "eval": ev, "catalog": _catalog_count()}


def render_html(d: dict[str, Any]) -> str:
    qa, lat, qc, kp, ev = d["qa"], d["latency"], d["data_qc"], d["kappa"], d["eval"]
    ts = (ev or {}).get("versions", {})
    v1 = ts.get("v1", {})
    v2 = ts.get("v2", {})
    dims = ["accuracy", "completeness", "groundedness", "fluency", "instruction_following"]
    dimnames = {"accuracy": "准确性", "completeness": "完整性", "groundedness": "合规防幻觉", "fluency": "双语流畅度", "instruction_following": "指令遵循"}
    dim_cn = [dimnames[x] for x in dims]

    top_eps = sorted((lat.get("by_endpoint") or []), key=lambda x: -x.get("count", 0))[:8]
    ep_rows = [(e["endpoint"].replace(" /api", " ").replace("{id}", ""), float(e.get("p95_ms", 0)), f'{float(e.get("p95_ms", 0)):.1f} ms') for e in top_eps]

    dcounts = qc.get("defect_detection_counts", {})
    defect_labels = {"duplicate": "重复记录", "missing_required": "必填缺失", "invalid_timestamp": "时间戳损坏", "invalid_intent": "非法意图", "pii_unmasked": "未脱敏 PII", "control_or_whitespace": "控制字符/空白", "language_mismatch": "语言标签不符"}
    dq_rows = [(defect_labels.get(k, k), float(v), str(v)) for k, v in dcounts.items()]
    maxd = max([r[1] for r in dq_rows] + [1])

    per_class = kp.get("per_class", {})
    pc_rows = "".join(
        f"<tr><td>{_esc(c)}</td><td>{v.get('precision',0):.3f}</td><td>{v.get('recall',0):.3f}</td><td>{v.get('f1',0):.3f}</td><td>{v.get('support',0)}</td></tr>"
        for c, v in per_class.items()
    )

    defect_cards = "".join(
        f'<div class="defect {"ok" if x["closed"] else "bad"}"><div class="did">{x["id"]}</div><div class="dname">{_esc(x["name"])}</div><div class="dstat">注入复现 <b>{"PASS" if x["repro"] else "FAIL"}</b> · 修复回归 <b>{"PASS" if x["fixed"] else "FAIL"}</b></div></div>'
        for x in qa["defects"]
    )

    if ev:
        pass_bar = _svg_hbar([("v1 直接回答", v1.get("pass_rate", 0), f'{v1.get("pass_rate",0):.1f}%'), ("v2 上下文 + 结构约束", v2.get("pass_rate", 0), f'{v2.get("pass_rate",0):.1f}%')], width=560, max_value=100, color="#2563eb")
        hall_bar = _svg_hbar([("v1 直接回答", v1.get("hallucination_rate", 0), f'{v1.get("hallucination_rate",0):.1f}%'), ("v2 上下文 + 结构约束", v2.get("hallucination_rate", 0), f'{v2.get("hallucination_rate",0):.1f}%')], width=560, max_value=max(v1.get("hallucination_rate",0), v2.get("hallucination_rate",0),1), color="#ef4444")
        radar = _svg_radar(dim_cn, [("v1", [v1.get("dimension_avg",{}).get(k,0) for k in dims], "#94a3b8"), ("v2", [v2.get("dimension_avg",{}).get(k,0) for k in dims], "#2563eb")], size=310)
        bc = (ev.get("badcase_summary") or {}).get("by_category", {})
        bc_rows = [(k, float(v), str(v)) for k, v in bc.items() if v]
        bc_svg = _svg_hbar(bc_rows, width=560, color="#f59e0b")
        e_kpis = f'''<div class="kpi"><div class="kv">{_esc(ev.get("eval_mode","").upper())}</div><div class="kl">评测模式</div><div class="ks">DeepSeek Live</div></div>
<div class="kpi"><div class="kv">{ev.get("valid_samples",0)}</div><div class="kl">有效样本数</div><div class="ks">gold_benchmark 120</div></div>
<div class="kpi"><div class="kv">{v1.get("pass_rate",0):.1f}% → {v2.get("pass_rate",0):.1f}%</div><div class="kl">通过率 v1 → v2</div><div class="ks">Δ {ev.get("comparison",{}).get("pass_rate_delta_pp",0):+.1f}pp</div></div>
<div class="kpi"><div class="kv">{v1.get("hallucination_rate",0):.1f}% → {v2.get("hallucination_rate",0):.1f}%</div><div class="kl">疑似幻觉比例（规则或裁判）</div><div class="ks">Δ {ev.get("comparison",{}).get("hallucination_rate_delta_pp",0):+.1f}pp</div></div>
<div class="kpi"><div class="kv">{v1.get("overall_score_avg",0):.2f} → {v2.get("overall_score_avg",0):.2f}</div><div class="kl">5 维平均分</div><div class="ks">满分 5</div></div>
<div class="kpi"><div class="kv">{(v1.get("total_tokens",0)+v2.get("total_tokens",0)):,}</div><div class="kl">总 Token（双版本）</div><div class="ks">估算 ¥{v1.get("estimated_cost_cny",0)+v2.get("estimated_cost_cny",0):.2f}</div></div>'''
        e_lat = f'{v1.get("latency_p50_ms",0):.0f} / {v1.get("latency_p95_ms",0):.0f} ms · v2 {v2.get("latency_p50_ms",0):.0f} / {v2.get("latency_p95_ms",0):.0f} ms'
        e_extra = f'<div class="footnote">{_esc("历史评测：Token 已重算，其他指标为旧规则，不代表修复后重新评估" if (ev.get("report_revision") or {}).get("live_rerun") is False else "评测指标为规则与同模型裁判判断代理")}</div><div class="footnote">v1 总分 {v1.get("overall_score_avg",0):.2f} → v2 总分 {v2.get("overall_score_avg",0):.2f} · 延迟 P50/P95：{e_lat} · Token v1 {v1.get("total_tokens",0):,} / v2 {v2.get("total_tokens",0):,} · 估算成本 ¥{v1.get("estimated_cost_cny",0)+v2.get("estimated_cost_cny",0):.2f}</div>'
    else:
        pass_bar = hall_bar = radar = bc_svg = '<div class="pending">尚未运行 DeepSeek Live 评测（需在 .env 配置 DEEPSEEK_API_KEY）</div>'
        e_kpis = '<div class="pending">尚未运行 DeepSeek Live 评测（需在 .env 配置 DEEPSEEK_API_KEY）</div>'
        e_extra = ""

    css = """
*{box-sizing:border-box}body{margin:0;background:#f1f5f9;color:#0f172a;font:13px/1.4 "Segoe UI","Microsoft YaHei UI",sans-serif}
.top{background:linear-gradient(108deg,#0f1f45,#2546b8 55%,#0e7c6b);color:#fff;padding:12px 26px;display:flex;justify-content:space-between;align-items:center}
.eyebrow{font-size:10px;letter-spacing:1.6px;opacity:.75}.top h1{font-size:21px;margin:1px 0 0}.stamp{font-size:11px;opacity:.82;text-align:right;line-height:1.35}
.tabs{display:flex;gap:8px;padding:9px 26px 0;background:#e8eef8;border-bottom:1px solid #cbd5e1}
.tab{border:1px solid #b8c6dd;border-bottom:0;border-radius:8px 8px 0 0;background:#dbe5f4;padding:8px 16px;font:600 13px inherit;color:#334155;cursor:pointer}
.tab.active{background:#fff;color:#1d4ed8;box-shadow:0 -2px 0 #2563eb inset}
main{padding:12px 26px 14px}.panel{display:none}.panel.active{display:block}
.kpis{display:grid;grid-template-columns:repeat(6,1fr);gap:8px;margin-bottom:9px}
.kpi{background:#fff;border:1px solid #dbe3ef;border-radius:9px;padding:7px 11px;box-shadow:0 2px 8px #1e3a8a0b}
.kv{font-size:21px;font-weight:800;color:#172554;line-height:1.15}.kl{font-size:11px;color:#475569;font-weight:600}.ks{font-size:10px;color:#94a3b8}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:9px}.grid3{display:grid;grid-template-columns:1.2fr .8fr;gap:9px}
.card{background:#fff;border:1px solid #dbe3ef;border-radius:9px;padding:9px 12px;box-shadow:0 2px 8px #1e3a8a0b;margin-bottom:8px}
.card h3{font-size:12px;letter-spacing:.2px;margin:0 0 5px;color:#1e3a8a}.card h3 span{font-weight:400;color:#94a3b8;margin-left:5px}.num{color:#2563eb}
.defects{display:grid;grid-template-columns:repeat(5,1fr);gap:5px}.defect{border:1px solid #bbf7d0;background:#f0fdf4;border-radius:7px;padding:4px 6px}.defect.bad{border-color:#fecaca;background:#fef2f2}
.did{display:inline-block;background:#1d4ed8;color:#fff;font-size:10px;font-weight:700;border-radius:4px;padding:0 4px}.dname{font-size:11px;font-weight:700;line-height:1.25;margin:1px 0}.dstat{font-size:9px;color:#475569}.dstat b{color:#15803d}
table{border-collapse:collapse;width:100%;font-size:11px}th{background:#eef2ff;text-align:left;color:#334155}th,td{padding:2.5px 5px;border-bottom:1px solid #e2e8f0}
.footnote{font-size:11px;color:#475569;margin:2px 0 0}.pending{padding:20px;color:#b45309;font-weight:600}
.bigval{font-size:32px;font-weight:800;color:#1d4ed8}.midval{font-size:19px;font-weight:800;color:#172554}.pill{display:inline-block;background:#e0e7ff;border-radius:99px;padding:1px 8px;font-size:10px}
.guage{display:flex;gap:16px;align-items:center}.minus{color:#dc2626}.plus{color:#15803d}
"""
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>EvalQA Harness · 实跑验收看板</title><style>{css}</style></head>
<body>
<header class="top"><div><div class="eyebrow">EVALQA HARNESS · ACCEPTANCE DASHBOARD</div><h1>EvalQA Harness 实跑验收看板</h1></div><div class="stamp">来源：本地测试、模拟数据与存档评测<br>无外链 · 单文件 · 纯原生 SVG</div></header>
<nav class="tabs" role="tablist">
<button class="tab active" data-tab="qa" id="tab-qa">01 · QA 自动化与缺陷闭环</button>
<button class="tab" data-tab="data" id="tab-data">02 · 模拟数据与标注一致性</button>
<button class="tab" data-tab="evals" id="tab-evals">03 · DeepSeek 两套回答方案</button>
</nav>
<main>
<section class="panel active" id="panel-qa">
<div class="kpis">
<div class="kpi"><div class="kv">{qa['total']}</div><div class="kl">实跑 pytest 用例</div><div class="ks">失败 {qa['failed']} · 错误 {qa['errors']} · 跳过 {qa['skipped']}</div></div>
<div class="kpi"><div class="kv">{qa['pass_rate']:.1f}%</div><div class="kl">测试通过率</div><div class="ks">{qa['passed']} / {qa['total']}</div></div>
<div class="kpi"><div class="kv">{d['catalog']}</div><div class="kl">测试用例台账</div><div class="ks">test_cases_catalog.csv</div></div>
<div class="kpi"><div class="kv">{lat.get('p50_ms',0):.1f} ms</div><div class="kl">接口延迟 P50</div><div class="ks">本地 TestClient · n={lat.get('total_requests',0)}</div></div>
<div class="kpi"><div class="kv">{lat.get('p95_ms',0):.1f} ms</div><div class="kl">接口延迟 P95</div><div class="ks">单进程回归，非并发压测</div></div>
<div class="kpi"><div class="kv">{qa['defects_closed']} / 10</div><div class="kl">缺陷闭环</div><div class="ks">注入复现 + 修复回归</div></div>
</div>
<div class="grid2"><div class="card"><h3>接口 P95 延迟 · Top 8 端点 <span>n={lat.get('total_requests',0)} · P50 {lat.get('p50_ms',0):.1f}ms / P95 {lat.get('p95_ms',0):.1f}ms</span></h3>{_svg_hbar(ep_rows, width=570)}</div>
<div class="card"><h3>通过率与执行概览 <span>pytest junit 实跑</span></h3>
<div class="guage"><div class="bigval">{qa['pass_rate']:.1f}%</div><div><div class="midval">{qa['passed']} / {qa['total']} passed</div><div class="footnote">失败 {qa['failed']} · 错误 {qa['errors']} · 跳过 {qa['skipped']}</div><div class="footnote">套件耗时 {qa['duration_seconds']:.1f}s · 台账 {d['catalog']} 条</div><div class="footnote">P50 {lat.get('p50_ms',0):.1f}ms · P95 {lat.get('p95_ms',0):.1f}ms · mean {lat.get('mean_ms',0):.1f}ms</div></div></div>
<div class="footnote" style="margin-top:8px">覆盖率：API 功能 · SQL 一致性 · 10 缺陷注入回归 · Playwright UI</div></div></div>
<div class="card"><h3>10 类受控缺陷 · 注入与回归 <span>BUG_INJECT_MODE 受控开关</span></h3><div class="defects">{defect_cards}</div></div>
</section>
<section class="panel" id="panel-data">
<div class="kpis">
<div class="kpi"><div class="kv">{qc.get('raw_total',0):,}</div><div class="kl">原始条数</div><div class="ks">本地生成的中英双语数据</div></div>
<div class="kpi"><div class="kv">{qc.get('cleaned_count',0):,}</div><div class="kl">清洗后有效</div><div class="ks">raw − 去重 − 隔离</div></div>
<div class="kpi"><div class="kv">{qc.get('anomaly_rate_before',0):.2f}% → {qc.get('anomaly_rate_after',0):.2f}%</div><div class="kl">异常率</div><div class="ks">清洗前后对比</div></div>
<div class="kpi"><div class="kv">{qc.get('duplicate_count',0)}</div><div class="kl">重复条数</div><div class="ks">完全+近重复</div></div>
<div class="kpi"><div class="kv">{qc.get('quarantined_count',0)}</div><div class="kl">隔离条数</div><div class="ks">quarantine.csv</div></div>
<div class="kpi"><div class="kv">{qc.get('pii_masked_count',0)}</div><div class="kl">PII 脱敏</div><div class="ks">{qc.get('pii_masked_field_count',0)} 字段</div></div>
</div>
<div class="grid3"><div class="card"><h3>清洗前缺陷检出 <span>共 {qc.get('defect_detection_total',0)} 缺陷 · {qc.get('anomaly_rate_before',0):.2f}% 异常</span></h3>{_svg_hbar(dq_rows, width=570, max_value=maxd, color='#0f766e')}</div>
<div class="card"><h3>模拟双标一致性 · Cohen's Kappa</h3><div class="bigval">{kp.get('cohen_kappa',0):.3f}</div><div class="footnote">模拟两名标注员 · {kp.get('sample_size',0)} 条，非人工双盲</div><div class="midval">Exact {kp.get('exact_agreement_pct',0):.1f}%</div><div class="footnote">Macro-F1 {kp.get('macro_f1',0):.3f} · 分歧 {kp.get('disagreement_count',0)} 条</div></div></div>
<div class="card"><h3>分层抽检各类别指标 <span>模拟标注 A vs 参考标签 · Macro-F1 {kp.get('macro_f1',0):.3f}</span></h3><table><thead><tr><th>类别</th><th>Precision</th><th>Recall</th><th>F1</th><th>support</th></tr></thead><tbody>{pc_rows}</tbody></table></div>
</section>
<section class="panel" id="panel-evals">
<p class="footnote">v1 直接回答；v2 额外获得基准集给定的知识片段，并按结构化格式回答。这是方案对比，不能把差异单独归因于 Prompt；生成与评分使用同一模型。</p>
<div class="kpis">{e_kpis}</div>
<div class="grid2"><div class="card"><h3>两套回答方案 · 通过率对比</h3>{pass_bar}</div><div class="card"><h3>疑似幻觉比例（规则或裁判）对比 · 越低越好</h3>{hall_bar}</div></div>
<div class="grid3"><div class="card"><h3>五维评分雷达 · v1 vs v2（满分 5）</h3>{radar}</div><div class="card"><h3>Bad Case 错因归因 <span>6 类 · 总 {sum((ev or {}).get('badcase_summary',{}).get('by_category',{}).values())}</span></h3>{bc_svg}<div class="footnote">hallucination / omission / format_error / bilingual_drift / false_refusal / policy_violation</div></div></div>
<div class="card"><h3>DeepSeek Live 评测明细</h3><div class="footnote">{e_extra}</div></div>
</section>
</main>
<script>
(function(){{var tabs=document.querySelectorAll('.tab');for(var i=0;i<tabs.length;i++){{tabs[i].addEventListener('click',(function(b){{return function(){{document.querySelectorAll('.tab').forEach(function(x){{x.classList.toggle('active',x===b);}});document.querySelectorAll('.panel').forEach(function(p){{p.classList.toggle('active',p.id==='panel-'+b.getAttribute('data-tab'));}});}};}})(tabs[i]));}}document.body.setAttribute('data-ready','1');}})();
</script>
</body></html>"""


def _launch_browser(p):
    for ch in ("msedge", "chrome"):
        try:
            return p.chromium.launch(channel=ch, headless=True)
        except Exception:
            continue
    return p.chromium.launch(headless=True)


def screenshot_dashboard(html_path: Path) -> list[str]:
    from playwright.sync_api import sync_playwright

    SCREENSHOTS.mkdir(parents=True, exist_ok=True)
    targets = [("qa", "02_dashboard_qa.png"), ("data", "03_dashboard_data_qc.png"), ("evals", "04_dashboard_evals.png")]
    made = []
    with sync_playwright() as p:
        b = _launch_browser(p)
        page = b.new_page(viewport={"width": 1280, "height": 800})
        page.goto(html_path.resolve().as_uri(), wait_until="load")
        page.wait_for_selector("body[data-ready='1']")
        for tab, fn in targets:
            page.click(f"#tab-{tab}")
            page.wait_for_timeout(120)
            out = SCREENSHOTS / fn
            page.screenshot(path=str(out), full_page=False)
            data = out.read_bytes()
            w, h = struct.unpack(">II", data[16:24])
            if (w, h) != (1280, 800):
                raise AssertionError(f"screenshot size {w}x{h} != 1280x800")
            made.append(str(out))
        b.close()
    return made


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", default=str(ARTIFACTS / "dashboard.html"))
    ap.add_argument("--no-screenshots", action="store_true")
    args = ap.parse_args()
    d = collect_data()
    html_text = render_html(d)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(html_text.encode("utf-8"))  # stable byte count on Windows and POSIX
    screens = [] if args.no_screenshots else screenshot_dashboard(out)
    def display_path(path: str | Path) -> str:
        path = Path(path).resolve()
        return path.relative_to(ROOT).as_posix() if path.is_relative_to(ROOT) else path.name

    evaluation = d["eval"] or {}
    manifest = {
        "generated_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
        "dashboard": display_path(out), "bytes": out.stat().st_size,
        "tabs": ["qa", "data", "evals"], "screenshots": [display_path(path) for path in screens],
        "data": {"qa_total": d["qa"]["total"], "raw_total": d["data_qc"].get("raw_total"),
                 "eval_mode": evaluation.get("eval_mode"), "eval_generated_at": evaluation.get("generated_at")},
        "evaluation_revision": evaluation.get("report_revision"),
    }
    (ARTIFACTS / "dashboard_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())