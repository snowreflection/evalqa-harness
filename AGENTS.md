# AGENTS.md — EvalQA Harness 工程与验收规则

本文件是 `evalqa-harness` 仓库的 Agent-First 顶层入口规则。任何编码 Agent（DeepSeek / Codex / Claude Code 等）在本仓库执行任务时，必须遵守以下边界、工作流与确定性验证门禁。

## 1. 工程目标与核心定位

本项目是一个面向 **中英双语智能客服与知识库问答系统** 的 **Agent-First 自动化测试、数据清洗质检与 LLM 评测平台（EvalQA Harness）**，用于同时支撑三类真实工程能力：
1. **软件测试与 QA 自动化**：接口测试、SQL 落库一致性校验、Playwright UI 端到端回归、典型缺陷复现与闭环记录。
2. **AI 数据治理与标注质检**：5,000+ 条中英双语原始脏数据清洗、PII 脱敏、中英标注规范（SOP）与模拟双标一致性（Cohen's Kappa）分析；没有人工双盲标注。
3. **LLM Evals 与 Harness 工程闭环**：使用 DeepSeek API 的历史输出对比两套回答方案（v2 同时引入知识片段及结构化约束，不是单变量 Prompt 实验）、LLM-as-a-Judge 多维评分、Bad Case 错因归因，并通过单命令确定性门禁验证全部产物。

## 2. 强制红线（必须严格执行）

1. **严禁伪造任何运行数据**：`artifacts/run_summary.json`、`artifacts/dashboard.html`、`README.md` 与 `docs/bug_reports.md` 中的全部数字（用例数、通过率、耗时 P50/P95、清洗前后异常率、Kappa 值、DeepSeek 规则及裁判通过率/疑似幻觉比例/Token 消耗）必须由本地真实代码执行计算得出，禁止手写硬编码假数字。
2. **严禁泄露密钥**：`DEEPSEEK_API_KEY` 只能从 `.env` 或环境变量读取，禁止硬编码进任何代码、测试、日志、报告或 README；`.env` 必须在 `.gitignore` 中，且仓库中只能保留不含真实密钥的 `.env.example`。
3. **虚拟环境隔离**：所有 Python 依赖必须安装在本项目独立虚拟环境 `.venv` 中（`python -m venv .venv`），禁止使用全局 `pip install`。
4. **基础安全卫生**：
   - 所有 SQL 查询必须使用参数化查询（`?` 占位符），禁止拼接用户输入字符串。
   - 所有 API 入参使用 Pydantic 严格校验并明确返回 `400/401/404/409/422` 等状态码。
   - Web 前端与静态 HTML 看板渲染用户输入、日志或模型文本时必须做 HTML 转义或使用 `textContent`，禁止将未转义文本直接拼入 `innerHTML`。
5. **Windows 兼容规范**：本机为 Windows 11 + PowerShell 5.1 + Python 3.11。所有文件读写显式指定 `encoding="utf-8"`；Python 脚本内不得假设 POSIX 专属命令（如 `rm -rf`、`grep`、`sed`）；路径统一使用 `pathlib.Path`。

## 3. 按需 Skill 路由（渐进式上下文披露）

执行对应领域任务前，先读取或维护对应 `SKILL.md`，不要一次把所有领域规范硬塞进上下文：

| 任务领域 | 对应 Skill 路径 | 职责边界 |
|---|---|---|
| 测试用例设计、缺陷构造与接口/UI 回归 | `skills/qa-test-design/SKILL.md` | 等价类/边界值/状态机/异常注入用例规范、SQL 断言、Bug 报告格式 |
| 数据清洗、标注 SOP 与一致性抽检 | `skills/data-qc-annotation/SKILL.md` | 脏数据治理规则、PII 脱敏规范、模拟双标与 Kappa 仲裁流程 |
| DeepSeek 回答方案对比与 Bad Case 归因 | `skills/eval-badcase-triage/SKILL.md` | 知识上下文与结构化约束组合对比、5 维评分 Rubric、错因分类与成本延迟观测 |

## 4. 确定性验证闭环（Verification Loop）

禁止“写完代码直接宣称完成”。每次完成一个阶段或修复问题后，必须运行确定性校验脚本：

```powershell
.\.venv\Scripts\python.exe scripts\verify_harness.py
```

若任一门禁失败：
1. 读取结构化失败日志（测试报错、SQL 断言差异、Schema 校验失败、截图缺失等）；
2. 定位根因并修改代码或数据管线；
3. 重新运行 `verify_harness.py` 直到全部门禁返回 `PASS`（退出码 `0`）。

## 5. Git 与提交规范

- 可在项目根目录初始化独立 Git 仓库（`git init`），按阶段清晰提交（建议分模块提交，便于体现工程迭代轨迹）。
- 提交前务必检查 `git status`，确保 `.venv/`、`.env`、`__pycache__/`、临时缓存和任何敏感信息未被纳入暂存区。
- 未经用户明确指令，不自动执行 `git push`。
