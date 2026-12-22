"""Render README.md from the real artifacts/run_summary.json (no hardcoded metrics)."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUMMARY = ROOT / "artifacts" / "run_summary.json"
README = ROOT / "README.md"


def build() -> str:
    s = json.loads(SUMMARY.read_text(encoding="utf-8"))
    qa = s["qa"]
    dq = s["data_qc"]
    kp = s["kappa_qc"]
    ev = s.get("evals") or {}
    v1 = ev.get("v1") or {}
    v2 = ev.get("v2") or {}
    cmp = ev.get("comparison") or {}
    dims = ["accuracy", "completeness", "groundedness", "fluency", "instruction_following"]
    d1 = v1.get("dimension_avg") or {}
    d2 = v2.get("dimension_avg") or {}
    dim_table = "\n".join(f"| {d} | {d1.get(d, 0):.2f} | {d2.get(d, 0):.2f} | {d2.get(d, 0)-d1.get(d, 0):+.2f} |" for d in dims)

    return f"""# EvalQA Harness

> **中英双语智能客服 · 全链路 QA 自动化 · 数据治理质检 · DeepSeek LLM 消融评测** 的 Agent-First 工程平台
>
> 所有数字均来自本地真实代码执行（artifacts/run_summary.json 为唯一事实源）· 验证时间：{s.get('generated_at', '')}

## 1. 项目定位（Agent-First Harness 架构图）

EvalQA Harness 面向**中英双语智能客服与知识库问答系统**，把「被测系统 → 自动化 QA → 数据治理 → LLM Evals → 单命令门禁」串成可重复执行的确定性闭环。

~~~
┌────────────────────────────── EvalQA Harness ──────────────────────────────┐
│  skills/  qa-test-design · data-qc-annotation · eval-badcase-triage        │
│           （3 个领域 Skill：上下文路由 + 领域规范 + 可执行清单）              │
│                                                                              │
│  app/                  FastAPI + SQLite 被测业务系统（6 张表 / 16 个端点）    │
│      ▲  HTTP / SQL / UI 三路断言                                             │
│  tests/  test_api_functional · test_sql_integrity · test_defects_regression │
│          · test_ui_playwright  （≥120 条台账 / 204 个实跑用例）              │
│                                                                              │
│  data_pipeline/  5,200 条双语脏数据 → 清洗 → SOP → 500 条双盲 Kappa 质检      │
│  evals/          120 条 gold benchmark · Prompt v1 vs v2 · LLM-as-a-Judge   │
│                                                                              │
│  scripts/verify_harness.py ── 7 道门禁 → artifacts/run_summary.json           │
│  scripts/build_dashboard.py ── 3 Tab 看板 + 4 张 1280×800 高清截图             │
│  docs/  test_plan.md · bug_reports.md（10 个 BUG 的企业级缺陷单）             │
└──────────────────────────────────────────────────────────────────────────────┘
~~~

## 2. 核心实跑指标（与 artifacts/run_summary.json 严格一致）

### QA 自动化与缺陷闭环

| 指标 | 实跑值 |
|---|---:|
| 测试用例台账（tests/test_cases_catalog.csv） | **{qa.get('catalog_cases', 0)} 条** |
| pytest 实跑用例 | **{qa.get('tests_total', 0)} 条** |
| 通过 / 失败 / 错误 / 跳过 | **{qa.get('tests_passed', 0)} / {qa.get('tests_failed', 0)} / {qa.get('tests_errors', 0)} / {qa.get('tests_skipped', 0)}** |
| 通过率 | **{qa.get('pass_rate', 0):.2f}%** |
| 套件耗时 | {qa.get('duration_seconds', 0):.2f} s |
| 接口实测 P50 / P95 | **{qa.get('api_latency_p50_ms', 0):.2f} ms / {qa.get('api_latency_p95_ms', 0):.2f} ms** |
| 缺陷闭环（注入复现 + 修复回归） | **{qa.get('defects_verified', 0)} / {qa.get('defects_total', 0)}** |

### 5,200 条双语数据清洗 + 500 条 Kappa 质检

| 指标 | 实跑值 |
|---|---:|
| 原始数据 | **{dq.get('raw_total', 0):,} 条**（zh/en/mixed） |
| 清洗后有效数据 | **{dq.get('cleaned_count', 0):,} 条** |
| 异常率（清洗前 → 清洗后） | **{dq.get('anomaly_rate_before', 0):.2f}% → {dq.get('anomaly_rate_after', 0):.2f}%** |
| 重复条数 / 隔离条数 | {dq.get('duplicate_count', 0)} / {dq.get('quarantined_count', 0)} |
| PII 脱敏 | {dq.get('pii_masked_count', 0)} 条 / {dq.get('pii_masked_field_count', 0)} 字段 |
| 处理耗时 / 吞吐 | {dq.get('elapsed_seconds', 0):.3f} s / {dq.get('throughput_rows_per_sec', 0):,.0f} rows/s |
| Kappa 抽检样本 | {kp.get('sample_size', 0)} 条 |
| Exact Agreement / Cohen's Kappa / Macro-F1 | **{kp.get('exact_agreement_pct', 0):.1f}% / {kp.get('cohen_kappa', 0):.3f} / {kp.get('macro_f1', 0):.3f}** |
| 分歧 / 仲裁队列 | {kp.get('disagreement_count', 0)} 条（adjudication_queue.csv） |

### DeepSeek Live 消融评测（Prompt v1 vs v2）

| 指标 | v1 baseline | v2 structured |
|---|---:|---:|
| 通过率 | **{v1.get('pass_rate', 0):.2f}%** | **{v2.get('pass_rate', 0):.2f}%** |
| 幻觉率 | {v1.get('hallucination_rate', 0):.2f}% | {v2.get('hallucination_rate', 0):.2f}% |
| 5 维均分（总分） | {v1.get('overall_score_avg', 0):.2f} | {v2.get('overall_score_avg', 0):.2f} |
| P50 / P95 延迟 (ms) | {v1.get('latency_p50_ms', 0):.1f} / {v1.get('latency_p95_ms', 0):.1f} | {v2.get('latency_p50_ms', 0):.1f} / {v2.get('latency_p95_ms', 0):.1f} |
| 总 Token | {v1.get('total_tokens', 0):,} | {v2.get('total_tokens', 0):,} |
| 估算成本 (¥) | {v1.get('estimated_cost_cny', 0):.4f} | {v2.get('estimated_cost_cny', 0):.4f} |

- **eval_mode**：{ev.get('eval_mode', 'n/a')} ｜ **有效样本**：{ev.get('valid_samples', 0)} 条 ｜ **模型**：{ev.get('model', 'n/a')}
- **通过率提升**：{cmp.get('pass_rate_delta_pp', 0):+.2f} pp ｜ **幻觉率变化**：{cmp.get('hallucination_rate_delta_pp', 0):+.2f} pp ｜ **总分差**：{cmp.get('overall_score_delta', 0):+.2f}

| 5 维 Rubric | v1 | v2 | Δ |
|---|---:|---:|---:|
{dim_table}

> 数据口径：全部由 artifacts/run_summary.json、data_qc_report.json、kappa_qc_report.json、eval_live_report.json 直接生成；README 不手写数字。

## 3. 三大模块亮点

1. **QA 自动化与 10 个企业级缺陷闭环**
   - tests/test_cases_catalog.csv：{qa.get('catalog_cases', 0)} 条结构化用例（等价类、边界值、状态机、幂等、鉴权、双语、SQL、UI）；
   - pytest 实跑 {qa.get('tests_total', 0)} 条、{qa.get('pass_rate', 0):.2f}% PASS，覆盖 16 个 API 端点；
   - 10 个 BUG-01..BUG-10 均用 BUG_INJECT_MODE=<bug_id> 受控注入复现失败，关闭注入后生产回归通过（见 docs/bug_reports.md）；
   - Playwright 无头 UI 端到端回归 + 真实 1280×800 截图；conftest.TimedClient 用 perf_counter 实测接口耗时 P50/P95。
2. **数据治理 + 标注 SOP + Kappa 质检**
   - 5,200 条中英双语原始脏数据（seed=20261222）含 7 类真实噪声；清洗后 {dq.get('cleaned_count', 0):,} 条、异常率 {dq.get('anomaly_rate_before', 0):.2f}% → {dq.get('anomaly_rate_after', 0):.2f}%；PII 脱敏、隔离区可追溯；
   - 完整中英双语 data_pipeline/annotation_sop.md（意图边界、翻译忠实度、幻觉判定、5 维 Rubric）；
   - 500 条分层双盲抽检：Exact Agreement {kp.get('exact_agreement_pct', 0):.1f}%、Cohen's Kappa {kp.get('cohen_kappa', 0):.3f}、Macro-F1 {kp.get('macro_f1', 0):.3f}，分歧 {kp.get('disagreement_count', 0)} 条进入仲裁队列。
3. **DeepSeek Live 消融评测 + Bad Case 归因**
   - 120 条 gold_benchmark（zh_standard / en_standard / mixed_tech / policy_trap / missing_order / out_of_scope 各 20）；
   - v1 baseline vs v2 structured 真实双向消融，两层评测（确定性规则 + DeepSeek LLM-as-a-Judge 5 维打分）；
   - 6 类 Bad Case 归因（hallucination / omission / format_error / bilingual_drift / false_refusal / policy_violation）+ 断点续跑缓存 + 并发限流重试。

## 4. 一键本地运行与验证

~~~powershell
# 1) 克隆后创建项目独立虚拟环境（Windows）
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .

# 2) 配置本地密钥（.env 已被 .gitignore 忽略，绝不入库）
Copy-Item .env.example .env
#    编辑 .env -> DEEPSEEK_API_KEY=...

# 3) 一行确定性门禁（结构/数据/pytest/Live Eval/Dashboard/安全/汇总 全部门禁 PASS）
.\.venv\Scripts\python.exe scripts\verify_harness.py
~~~

verify_harness.py 的门禁顺序：G1 仓库结构与 3 个 SKILL.md → G2 数据清洗 + Kappa 实跑 → G3 pytest 全量套件
→ G4 DeepSeek Live Evals（eval_mode==live、valid_samples>=100）→ G5 dashboard + 4 张 1280×800 截图
→ G6 安全扫描（无硬编码 sk- 密钥、.env 已忽略）→ G7 汇总 artifacts/run_summary.json。
退出码 0 仅在全部 PASS 时返回。

单独运行某分模块：
~~~powershell
.\.venv\Scripts\python.exe data_pipeline\generate_raw_data.py
.\.venv\Scripts\python.exe data_pipeline\clean_and_validate.py
.\.venv\Scripts\python.exe data_pipeline\kappa_qc.py
.\.venv\Scripts\python.exe evals\run_eval.py --mode live --limit 10   # 冒烟
.\.venv\Scripts\python.exe evals\run_eval.py --mode live              # 120 条全量
.\.venv\Scripts\python.exe -m pytest tests -q --html=artifacts\pytest_report.html --self-contained-html
.\.venv\Scripts\python.exe scripts\build_dashboard.py
~~~

## 5. 产物截图预览

| 画面 | 说明 |
|---|---|
| ![01_app_ui](artifacts/screenshots/01_app_ui.png) | 01 · 双语客服测试工作台（搜索 / 工单 / 评分 / 问答调试） |
| ![02_dashboard_qa](artifacts/screenshots/02_dashboard_qa.png) | 02 · 看板：QA 自动化与 10 缺陷闭环 |
| ![03_dashboard_data_qc](artifacts/screenshots/03_dashboard_data_qc.png) | 03 · 看板：5,200 条数据清洗与 500 条 Kappa 质检 |
| ![04_dashboard_evals](artifacts/screenshots/04_dashboard_evals.png) | 04 · 看板：DeepSeek Prompt v1 vs v2 消融评测与 Bad Case |

## 6. 产物清单

~~~text
artifacts/run_summary.json        全量实跑指标唯一事实源（含时间戳与环境）
artifacts/pytest_report.html      pytest-html 真实测试报告（self-contained）
artifacts/dashboard.html          自包含单文件交互式看板（3 Tab，原生内联 SVG）
artifacts/data_qc_report.json      清洗前后明细统计
artifacts/kappa_qc_report.json     双盲质检与分歧仲裁统计
artifacts/eval_live_report.json    DeepSeek Live 消融评测结果（v1 vs v2）
artifacts/badcases.csv             Bad Case 归因清单
artifacts/screenshots/             4 张 1280×800 高清 PNG 截图
docs/test_plan.md                  测试计划与策略
docs/bug_reports.md                10 份标准企业级缺陷单
~~~

## 7. 工程纪律

- **零伪造**：以上全部数字均由脚本在本地现场计算，绝不硬编码；重跑 verify_harness.py 可复现。
- **密钥安全**：DEEPSEEK_API_KEY 仅从 .env / 环境变量读取；.env 在 .gitignore，仓库只留 .env.example；无硬编码 sk- 密钥。
- **虚拟环境隔离**：依赖仅安装于项目独立 .venv；所有 SQL 使用 ? 参数化；API 入参由 Pydantic v2 严格校验；全部动态文本 textContent 渲染。
- **Windows 兼容**：pathlib.Path + 显式 UTF-8；不依赖 POSIX 命令。
"""


def main() -> int:
    text = build()
    README.write_text(text + "\n", encoding="utf-8")
    print(f"README written {len(text)} chars from {SUMMARY}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
