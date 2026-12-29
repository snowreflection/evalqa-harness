"""Render README.md from artifacts/run_summary.json with accurate experimental disclosures."""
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
    dim_table = "\n".join(
        f"| {d} | {d1.get(d, 0):.2f} | {d2.get(d, 0):.2f} | {d2.get(d, 0)-d1.get(d, 0):+.2f} |"
        for d in dims
    )

    revision = ev.get("report_revision") or {}
    historical = revision.get("live_rerun") is False
    note = (
        "2026-12-22 历史运行；2026-12-29 仅重算可追溯 Token 汇总，未重新调用 API。"
        " 通过率、疑似幻觉比例、Bad Case 和评分仍为旧规则口径，非修复后重新评估的结果。"
        if historical else "指标来自报告记录的评测版本，不等于生产准确率。"
    )

    return f"""# EvalQA Harness

**中英双语客服系统测试实践：接口/SQL/UI 自动化回归 + 模拟数据清洗与一致性分析 + DeepSeek 问答方案对比**

[![CI](https://github.com/snowreflection/evalqa-harness/actions/workflows/ci.yml/badge.svg)](https://github.com/snowreflection/evalqa-harness/actions/workflows/ci.yml)
![Python 3.11](https://img.shields.io/badge/Python-3.11-2563EB)
![Historical-tests](https://img.shields.io/badge/Historical_tests-{qa.get('tests_total', 0)}-blue)
![License: MIT](https://img.shields.io/badge/License-MIT-lightgrey)

> **开源与数据口径说明**：本项目为 2026 年 12 月完成的个人软件测试与 AI 评测练习项目。开发过程中使用 Codex 与 DeepSeek 辅助编写代码，本人负责需求拆解、测试用例与数据规则设计、运行验收及代码审查。
> - **数据来源**：`5,200` 条中英双语客服脏数据由 `data_pipeline/generate_raw_data.py`（`seed=20261222`）本地生成，用于演练清洗、脱敏与隔离规则，非真实生产数据。
> - **标注一致性**：`500` 条一致性分析由 `data_pipeline/kappa_qc.py` 按设定准确率模拟两名标注员的标注分歧，用于演练 Cohen's Kappa、Macro-F1 计算及仲裁队列导出，并非真实人工双盲标注。
> - **耗时统计**：`{qa.get('api_latency_samples', 0)}` 次接口耗时采集自 `FastAPI TestClient` 单进程回归测试，**非并发压力测试**。
> - **评测变量**：120 题 DeepSeek 评测对比的是「直接回答（v1）」与「知识库上下文增强 + 结构化约束（v2）」两套完整回答方案，而非单变量 Prompt 消融。V2 获得基准集直接提供的知识片段，非真实检索测试。生成与裁判使用同一模型；指标为规则与模型判断代理，不代表经人工验证的质量。

## 1. 项目结构

~~~text
app/                  FastAPI + SQLite 中英双语客服演示系统（6 张表 / 16 个接口）
tests/                用例台账 + Pytest（API、SQL 校验、10 类受控缺陷回归、Playwright UI）
data_pipeline/        模拟脏数据生成 -> Pandas/正则清洗脱敏 -> 标注 SOP -> 模拟双标 Kappa 分析
evals/                120 条双语基准集 -> 两套回答方案对比（规则校验 + LLM-as-a-Judge + Bad Case 归因）
scripts/              一键校验脚本 (verify_harness.py) 与结果看板生成 (build_dashboard.py)
docs/                 测试计划 (test_plan.md) 与 10 份缺陷报告示例 (bug_reports.md)
~~~

## 2. 已归档运行结果（来自 `artifacts/run_summary.json`）

下表中的测试数量是对应历史测试报告记录，最新回归结果以当前 CI 为准。

### QA 自动化与受控缺陷回归

| 指标 | 结果 | 说明 |
|---|---:|---|
| 用例台账 (`tests/test_cases_catalog.csv`) | **{qa.get('catalog_cases', 0)} 条** | 等价类、边界值、状态机、权限与异常场景 |
| Pytest 自动化用例 | **{qa.get('tests_passed', 0)} / {qa.get('tests_total', 0)} 通过** | API + SQLite 落库校验 + 缺陷回归 + Playwright UI |
| 本地测试请求耗时 P50 / P95 | {qa.get('api_latency_p50_ms', 0):.1f} ms / {qa.get('api_latency_p95_ms', 0):.1f} ms | `TestClient` 回归过程采集（{qa.get('api_latency_samples', 0)} 次请求，非并发压测） |
| 受控缺陷注入与回归验证 | **{qa.get('defects_verified', 0)} / {qa.get('defects_total', 0)}** | `BUG_INJECT_MODE` 复现失败 -> 关闭后回归通过 |

### 模拟数据清洗与模拟双标一致性分析

| 指标 | 结果 | 说明 |
|---|---:|---|
| 模拟原始数据 (`generate_raw_data.py`) | **{dq.get('raw_total', 0):,} 条** | 中文/英文/中英混排，含重复、缺失、乱码、PII 等噪声 |
| 清洗后符合规则数据 | **{dq.get('cleaned_count', 0):,} 条** | 去重 {dq.get('duplicate_count', 0)} 条、隔离异常 {dq.get('quarantined_count', 0)} 条 |
| PII 脱敏 | {dq.get('pii_masked_count', 0)} 条（{dq.get('pii_masked_field_count', 0)} 字段） | 手机号、邮箱、证件号掩码处理 |
| 模拟双人标注抽样 (`kappa_qc.py`) | **{kp.get('sample_size', 0)} 条** | 程序模拟两路标注分歧，验证统计与仲裁流程 |
| 一致率 / Cohen's Kappa / Macro-F1 | **{kp.get('exact_agreement_pct', 0):.1f}% / {kp.get('cohen_kappa', 0):.3f} / {kp.get('macro_f1', 0):.3f}** | Macro-F1 为模拟标注员 A 对比参考标签；分歧 {kp.get('disagreement_count', 0)} 条写入仲裁队列 |

### DeepSeek 120 题两套客服回答方案对比

| 指标 | v1 直接回答 | v2 知识库增强 + 结构化约束 |
|---|---:|---:|
| 综合通过率 | **{v1.get('pass_rate', 0):.1f}%** | **{v2.get('pass_rate', 0):.1f}%** |
| 疑似幻觉比例（规则或裁判） | {v1.get('hallucination_rate', 0):.1f}% | {v2.get('hallucination_rate', 0):.1f}% |
| 5 维均分 | {v1.get('overall_score_avg', 0):.2f} / 5 | {v2.get('overall_score_avg', 0):.2f} / 5 |
| 单请求延迟 P50 / P95 (ms) | {v1.get('latency_p50_ms', 0):.1f} / {v1.get('latency_p95_ms', 0):.1f} | {v2.get('latency_p50_ms', 0):.1f} / {v2.get('latency_p95_ms', 0):.1f} |
| 总 Token / 估算费用 | {v1.get('total_tokens', 0):,} / ¥{v1.get('estimated_cost_cny', 0):.2f} | {v2.get('total_tokens', 0):,} / ¥{v2.get('estimated_cost_cny', 0):.2f} |

- **实验口径**：{note}
- **报告记录的有效样本**：{ev.get('valid_samples', 0)} 条（中文/英文/混合技术/政策陷阱/缺订单号/越界拒答各 20 条）｜ **模型**：`{ev.get('model', 'n/a')}`
- **缓存与拒答规则**：生成缓存按实际请求与知识上下文计算；裁判缓存独立包含实际答复和评分标准。结构化拒答由严格布尔字段与语义裁判配合判断；历史记录及已知误判、修复边界详见 [评测说明](docs/evaluation_notes.md)。

| 5 维评分 | v1 | v2 | 差值 |
|---|---:|---:|---:|
{dim_table}

## 3. 本地运行（Windows PowerShell，仓库根目录）

**只想看演示，不需要 API Key。** 已克隆仓库可先执行 `Start-Process .\\artifacts\\dashboard.html`，离线查阅存档看板。要操作客服页面，运行：

~~~powershell
python -m venv .venv
.\\.venv\\Scripts\\python.exe -m pip install -e .
.\\.venv\\Scripts\\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
~~~

浏览器打开 http://127.0.0.1:8000/ ，搜索“蓝牙”，再在问答区保留 `mock` 模式，输入“退货期限是几天？”。这走本地规则，不调用模型；完成后按 Ctrl+C 停服。

**重跑测试与数据流水线**（可选，先完成上面的依赖安装）：

~~~powershell
# 1) 安装 UI 测试所用浏览器
.\\.venv\\Scripts\\python.exe -m playwright install chromium

# 2) 运行模拟数据清洗与一致性分析
.\\.venv\\Scripts\\python.exe data_pipeline\\generate_raw_data.py
.\\.venv\\Scripts\\python.exe data_pipeline\\clean_and_validate.py
.\\.venv\\Scripts\\python.exe data_pipeline\\kappa_qc.py

# 3) 运行离线自动化测试（API + SQL + 10 类受控缺陷回归 + Playwright UI）
.\\.venv\\Scripts\\python.exe -m pytest tests -q --html=artifacts\\pytest_report.html --self-contained-html

# 4) 如需重跑 DeepSeek 评测（可选，需在 .env 配置 DEEPSEEK_API_KEY）
Copy-Item .env.example .env
.\\.venv\\Scripts\\python.exe evals\\run_eval.py --mode live --limit 10 --output artifacts\\eval_smoke_report.json  # 10 题冒烟，独立报告
.\\.venv\\Scripts\\python.exe scripts\\build_dashboard.py
.\\.venv\\Scripts\\python.exe scripts\\verify_harness.py
~~~

## 4. 界面与报告预览

01 是历史运行的客服页面；02 至 04 用原有报告重新渲染，仅修正说明与显示，不是新一轮实测。可在本地浏览器打开 [HTML 看板](artifacts/dashboard.html) 切换查看。

| 画面 | 说明 |
|---|---|
| ![01_app_ui](artifacts/screenshots/01_app_ui.png) | 01 · 双语客服测试页面（检索 / 工单 / 评分 / 问答调试） |
| ![02_dashboard_qa](artifacts/screenshots/02_dashboard_qa.png) | 02 · 测试结果看板（204 项用例与 10 类受控缺陷回归） |
| ![03_dashboard_data_qc](artifacts/screenshots/03_dashboard_data_qc.png) | 03 · 模拟数据清洗与模拟双标 Kappa 分析看板 |
| ![04_dashboard_evals](artifacts/screenshots/04_dashboard_evals.png) | 04 · 历史 120 题回答方案对比与 Bad Case 归因 |

## 5. 主要产出文件

~~~text
artifacts/run_summary.json        汇总实跑指标（含时间戳与环境）
artifacts/pytest_report.html      Pytest HTML 测试报告
artifacts/dashboard.html          本地单文件交互看板
artifacts/data_qc_report.json     模拟数据清洗统计
artifacts/kappa_qc_report.json    模拟双标 Kappa 与分歧仲裁统计
artifacts/eval_live_report.json   120 题 DeepSeek 方案对比报告
artifacts/badcases.csv            Bad Case 归因明细
docs/test_plan.md                 测试计划
docs/bug_reports.md               10 份受控缺陷报告示例
~~~

## 6. 安全与许可

- `DEEPSEEK_API_KEY` 仅从 `.env` 或环境变量读取，`.env` 已在 `.gitignore` 中忽略，仓库仅保留 `.env.example`。
- 所有 SQL 使用参数化查询，动态文本使用 `textContent` 渲染；项目采用 MIT License（见 `LICENSE`）。
"""


def main() -> int:
    text = build()
    README.write_text(text + "\n", encoding="utf-8")
    print(f"README written {len(text)} chars from {SUMMARY}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
