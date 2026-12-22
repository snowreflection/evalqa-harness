# EvalQA Harness — 完整工程规格书（给 DeepSeek Coding Agent 执行）

> **执行环境**：Windows + PowerShell 5.1 + Python 3.11（已安装）+ Git 2.54  
> **工作目录**：`D:\Projects\evalqa-harness`  
> **配套规则**：先读取同目录 `AGENTS.md`，全程遵守其中的零伪造、`.venv` 隔离、密钥安全与确定性验证闭环要求。

---

## 一、项目总览与核心架构

构建一个端到端可运行、结构专业、可直接开源至 GitHub 的项目 **EvalQA Harness**，包含五大联动模块：

```text
evalqa-harness/
├── AGENTS.md                         # 已就绪：Agent-First 顶层护栏与门禁规则
├── SPEC.md                           # 本文件：完整规格与验收标准
├── README.md                         # 最终生成：基于真实运行数据的开源展示页
├── .gitignore                        # 忽略 .venv/、.env、__pycache__/、*.db、.pytest_cache/
├── .env.example                      # DEEPSEEK_API_KEY / DEEPSEEK_BASE_URL / DEEPSEEK_MODEL
├── pyproject.toml                    # 项目元数据与依赖清单
├── skills/                           # 3 个自建领域 Skill（体现 Harness 上下文工程）
│   ├── qa-test-design/SKILL.md
│   ├── data-qc-annotation/SKILL.md
│   └── eval-badcase-triage/SKILL.md
├── app/                              # 模块 1：中英双语智能客服与知识库后端 + 演示前端
│   ├── __init__.py
│   ├── main.py                       # FastAPI 应用入口
│   ├── config.py                     # 配置读取（环境变量 + BUG_INJECT_MODE 缺陷开关）
│   ├── db.py                         # SQLite 初始化、表结构、参数化 CRUD 与事务管理
│   ├── schemas.py                    # Pydantic v2 请求/响应模型与校验规则
│   ├── services/
│   │   ├── catalog.py                # 商品与 FAQ 检索（大小写不敏感、中英检索、防注入/转义）
│   │   ├── orders.py                 # 订单查询与状态机流转校验
│   │   ├── tickets.py                # 售后工单创建（幂等键防重）、状态更新、事务保护
│   │   └── qa_engine.py              # 双语智能客服问答（v1/v2 Prompt，支持 DeepSeek Live + 本地确定性模式）
│   └── static/
│       └── index.html                # 简洁现代的双语客服测试工作台（支持检索、提工单、评分、问答调试）
├── data_pipeline/                    # 模块 3：5,000+ 双语脏数据治理、标注 SOP 与 Kappa 质检
│   ├── __init__.py
│   ├── generate_raw_data.py          # 确定性随机种子生成 5,200 条含真实噪声的中英双语原始工单/问答数据
│   ├── clean_and_validate.py         # Pandas + 正则 + Schema 清洗、去重、PII 脱敏、隔离区与入库
│   ├── annotation_sop.md             # 完整的中英双语标注规范与质检 Rubric（含正反例）
│   └── kappa_qc.py                   # 500 条抽检双盲交叉复核（Exact Agreement / Macro-F1 / Cohen's Kappa + 仲裁队列）
├── evals/                            # 模块 4：DeepSeek API 真实消融评测 + LLM-as-a-Judge + Bad Case 归因
│   ├── __init__.py
│   ├── prompts/
│   │   ├── v1_baseline.txt           # 朴素基线 Prompt
│   │   └── v2_structured.txt         # 结构化策略 + 知识库约束 + 双语格式护栏 Prompt
│   ├── gold_benchmark.jsonl          # 120 条高覆盖中英双语评测基准集（含退换货、政策陷阱、边界拒答、中英混排）
│   ├── badcase_taxonomy.py           # 6 类标准化错因归因与统计汇总
│   └── run_eval.py                   # 支持 --mode live（真调 DeepSeek API）与 --mode dry-run（离线自检）
├── tests/                            # 模块 2：全链路 QA 自动化测试套件（>=120 用例 + SQL + Playwright）
│   ├── conftest.py                   # 临时隔离数据库 Fixture、TestClient 与实测接口延迟收集器
│   ├── test_cases_catalog.csv        # >=120 条标准化人工/自动化测试用例台账
│   ├── test_api_functional.py        # 功能、等价类、边界值、异常输入、鉴权、分页与参数化测试
│   ├── test_sql_integrity.py         # 直接查询 SQLite 验证落库字段、幂等性、外键与事务回滚
│   ├── test_defects_regression.py    # 10 个典型企业缺陷：开启 BUG_INJECT_MODE 必复现失败，生产模式全部通过
│   └── test_ui_playwright.py         # Playwright 无头浏览器端到端验证 + 自动截取关键界面 PNG
├── docs/
│   ├── test_plan.md                  # 规范测试计划与测试策略文档
│   └── bug_reports.md                # 10 份标准企业级 Bug 缺陷单（含复现步骤、请求/日志、根因与回归结论）
├── scripts/
│   ├── verify_harness.py             # 核心：单命令确定性验证门禁，统一汇总实跑结果到 artifacts/run_summary.json
│   └── build_dashboard.py            # 核心：基于真实运行产物生成交互式可视化报告 artifacts/dashboard.html + 截图
└── artifacts/                        # 运行自动生成的验收产物（供后续制作简历与作品集直接核验）
    ├── run_summary.json              # 全量真实指标汇总（必须包含时间戳、环境与每一项实跑数据）
    ├── pytest_report.html            # pytest-html 生成的真实测试报告
    ├── dashboard.html                # 自包含单文件可视化看板（QA + 数据清洗 + Kappa 质检 + DeepSeek Evals）
    ├── data_qc_report.json           # 清洗前后明细统计
    ├── kappa_qc_report.json          # 双盲质检与分歧仲裁统计
    ├── eval_live_report.json         # DeepSeek API 真实消融评测结果（v1 vs v2）
    ├── badcases.csv                  # 归因后的 Bad Case 清单
    └── screenshots/                  # Playwright 截取的高清 1280x800 演示截图（至少 4 张）
        ├── 01_app_ui.png             # 客服演示工作台界面
        ├── 02_dashboard_qa.png       # 看板：QA 自动化与缺陷闭环视图
        ├── 03_dashboard_data_qc.png  # 看板：5,200 条数据清洗与 Kappa 质检视图
        └── 04_dashboard_evals.png    # 看板：DeepSeek Prompt v1 vs v2 消融评测与 Bad Case 视图
```

---

## 二、分模块详细要求

### 模块 0：环境初始化与 3 个领域 Skill
- 创建 `.venv` 并安装精简稳定依赖：`fastapi`、`uvicorn`、`pydantic`、`httpx`、`pandas`、`scikit-learn`（或手写精确 Cohen's Kappa 公式并单测验算）、`pytest`、`pytest-html`、`playwright`、`openai`、`python-dotenv`。
- 确认 Playwright 浏览器可用（若本机已有 Chrome/Edge，优先支持 `channel="chrome"` 或 `channel="msedge"` 避免重复下载大体积 Chromium；若无再执行 `playwright install chromium`）。
- 编写 3 个简洁、高质量、非空洞的 `SKILL.md`：
  1. `skills/qa-test-design/SKILL.md`
  2. `skills/data-qc-annotation/SKILL.md`
  3. `skills/eval-badcase-triage/SKILL.md`

### 模块 1：被测业务系统（FastAPI + SQLite）
- **数据库表（至少 6 张）**：`users`、`products`、`orders`、`tickets`、`ratings`、`kb_articles`，使用外键与唯一约束；所有 SQL 均用 `?` 参数化查询。
- **REST API（至少 10 个核心端点）**：
  1. `GET /health`：服务与数据库连通健康检查。
  2. `POST /api/auth/token`：签发测试用 Bearer Token（区分普通用户与客服管理员角色）。
  3. `GET /api/products`：支持关键词 `q`（中英大小写不敏感、正确转义 `%`/`_` 等 LIKE 通配符）、`category`、`page`、`page_size`（严格限制 `page >= 1`、`1 <= page_size <= 50`）。
  4. `GET /api/products/{product_id}`：详情查询，不存在返回 `404`。
  5. `GET /api/orders/{order_id}`：查询订单与物流/退款资格状态。
  6. `PATCH /api/orders/{order_id}/status`：订单状态机流转（`pending -> paid -> shipped -> delivered -> refunded`；`pending/paid -> cancelled`；非法逆向流转如 `cancelled -> shipped` 必须返回 `409 Conflict`）。
  7. `POST /api/tickets`：创建售后工单，强制支持 `Idempotency-Key` 请求头防重复提交；同幂等键重复提交返回原工单且数据库不新增重复行。
  8. `GET /api/tickets` & `PATCH /api/tickets/{ticket_id}`：查询与更新工单状态（需鉴权）。
  9. `POST /api/ratings`：提交服务/商品评分（`score` 严格 `1..5` 整数，同一用户同目标重复评分执行幂等更新并校验数据库总行数不变）。
  10. `POST /api/qa/ask`：中英双语智能客服问答，支持 `prompt_version`（`v1` / `v2`）与 `mode`（`live` 调 DeepSeek API / `mock` 本地基于 `kb_articles` 的确定性规则回复），返回答案、引用知识条目 ID、延迟毫秒数与 Token 用量。
- **演示前端 `app/static/index.html`**：清爽专业，无外部 CDN 依赖（防离线白屏），支持交互测试商品搜索、创建工单、评分提交、双语客服问答调试，全部采用安全 DOM 渲染（无 XSS 风险）。

### 模块 2：全链路 QA 自动化测试与 10 个缺陷闭环
- **`tests/test_cases_catalog.csv`**：编写 **≥ 120 条** 结构化测试用例，字段含：`case_id, module, technique, title, input_summary, expected_http, expected_db_state, priority, automated`。覆盖等价类划分、边界值、状态机流转、异常输入、幂等性、鉴权、双语编码、SQL 一致性与 UI 交互。
- **Pytest 自动化套件（实跑收集并执行 ≥ 120 条测试项）**：
  - `test_api_functional.py`：用 `@pytest.mark.parametrize` 覆盖全部 10+ 接口的正常流、边界值、非法参数、鉴权缺失/越权、特殊字符/中英混排搜索。记录每个接口的真实响应耗时并计算 P50 / P95。
  - `test_sql_integrity.py`：接口调用后直接查 SQLite 断言行数变化、字段值、幂等更新与异常事务回滚（证明越界请求绝不会污染数据库）。
  - `test_defects_regression.py` + `docs/bug_reports.md`：实现并验证 **10 个典型企业缺陷**（通过受控环境变量 `BUG_INJECT_MODE=<bug_id>` 仅在回归验证测试中复现，默认关闭）：
    - `BUG-01`：工单重复提交未校验幂等键导致重复入库
    - `BUG-02`：搜索接口未转义 `%` / `_` 导致通配符误匹配全表
    - `BUG-03`：分页参数 `page=0` 或超大 `page_size=9999` 未做边界拦截
    - `BUG-04`：评分接口未限制 `score=6` / `score=0` 越界写入
    - `BUG-05`：订单状态机允许已取消订单逆向改为已发货
    - `BUG-06`：批量更新异常时未回滚事务导致脏数据残留
    - `BUG-07`：中英混排/大小写检索过滤丢失英文匹配项
    - `BUG-08`：管理员更新工单接口缺失角色权限校验（水平/垂直越权）
    - `BUG-09`：空关键词搜索未做默认分页上限限制导致全量拖库
    - `BUG-10`：上游 LLM 请求超时未捕获异常导致直接返回未处理 `500`
    - 在 `test_defects_regression.py` 中，每个 Bug 都有两个断言：注入缺陷时能准确复现失败，关闭注入（生产代码）时回归通过！并在 `docs/bug_reports.md` 中按标准企业格式完整记录全部 10 份缺陷单。
  - `test_ui_playwright.py`：拉起本地临时 Uvicorn 服务，用 Playwright 完成主流程 UI 回归（搜索商品、提交工单、提交评分、调试双语问答、验证异常提示），并截图保存 `artifacts/screenshots/01_app_ui.png`。
- 使用 `pytest --html=artifacts/pytest_report.html --self-contained-html` 生成真实可视化测试报告。

### 模块 3：5,200+ 中英双语脏数据清洗与标注质检（SOP + Kappa）
- **`data_pipeline/generate_raw_data.py`**：
  - 使用固定随机种子（如 `seed=20261222`）生成 **5,200 条** 中英双语电商客服对话与工单原始数据（覆盖 6 大高频意图：`order_tracking`、`refund_return`、`product_inquiry`、`payment_billing`、`account_security`、`complaint_escalation`，中文约 60%、英文约 30%、中英混排约 10%）。
  - 真实注入多类脏数据缺陷（目标原始异常率约 16%–22%）：完全重复/近重复记录、缺失必填字段、损坏时间戳、非法意图标签、未脱敏手机号/邮箱/身份证或订单敏感串、不可见控制字符与前后空白污染、语言标签与文本不匹配。
- **`data_pipeline/clean_and_validate.py`**：
  - 使用 `Pandas` + 正则 + Schema 校验实现自动化清洗管线：空白与编码规整、按业务主键去重、PII 正则脱敏（手机号 `138****1234`、邮箱掩码等）、日期标准化、可修复字段补齐与不可修复坏行隔离至 `artifacts/quarantine.csv`、清洗后高质量数据写入 `artifacts/cleaned_dataset.csv` 与 SQLite。
  - 输出真实统计 `artifacts/data_qc_report.json`（原始条数、重复条数、各类缺陷检出数、PII 脱敏数、隔离条数、清洗后有效条数、异常率对比、处理耗时与吞吐量 rows/s）。
- **`data_pipeline/annotation_sop.md`**：
  - 编写专业、可执行的中英双语标注与质检规范（意图定义边界、易混意图判定规则、中英翻译忠实度标准、大模型幻觉判定标准、5 维回复评分 Rubric 1–5 分细则）。
- **`data_pipeline/kappa_qc.py`**：
  - 从清洗后数据中分层抽样 **500 条** 双语样本，构建双标注员（Annotator A / Annotator B）+ 黄金参考标签的交叉复核流水线（真实模拟易混边界如 `refund_return` vs `complaint_escalation` 的分歧）。
  - 精确计算并输出 `artifacts/kappa_qc_report.json`：**总体一致率（Exact Agreement）、Cohen's Kappa、各类别 Precision/Recall/Macro-F1、混淆矩阵**，并将全部不一致样本自动导出至 `artifacts/adjudication_queue.csv` 供仲裁复核。

### 模块 4：DeepSeek API 真实消融评测（Prompt v1 vs v2）+ Bad Case 归因
- **`evals/gold_benchmark.jsonl`**：构建 **120 条** 高区分度中英双语客服评测样本（覆盖：中文标准查询、英文标准查询、中英混排技术/售后问题、超期退款政策陷阱、缺失订单号追问、超范围/防幻觉拒答测试），每条包含 `id, lang, category, query, kb_context, expected_facts, forbidden_claims, should_refuse`。
- **双版本 Prompt 消融**：
  - `evals/prompts/v1_baseline.txt`：简洁无约束的基线 Prompt（容易出现编造政策、语言飘移、格式不统一或漏答关键条件）。
  - `evals/prompts/v2_structured.txt`：结构化约束 Prompt（严格依据 `kb_context` 回答、禁止臆造政策、要求与用户提问语言一致、缺失订单号时显式追问、明确 JSON/结构化输出字段）。
- **`evals/run_eval.py`**：
  - 使用标准 OpenAI SDK 兼容接口接入 DeepSeek（读取 `.env` 中的 `DEEPSEEK_API_KEY`、`DEEPSEEK_BASE_URL=https://api.deepseek.com`、`DEEPSEEK_MODEL=deepseek-chat`）。
  - 支持并发限流（如 `ThreadPoolExecutor(max_workers=5)` + 指数退避重试，既快又不触发限频）与断点续跑（缓存单条结果，中断重跑不浪费额度）。
  - **两层评测（Deterministic Rules + LLM-as-a-Judge）**：
    1. **确定性规则校验**：输出格式合规、语言一致性检查、禁用臆造词命中（幻觉初筛）、必含关键事实命中、拒答准确率。
    2. **DeepSeek LLM-as-a-Judge 打分**：按 5 维 Rubric（准确性、完整性、合规防幻觉、双语流畅度、指令遵循，各 1–5 分）自动评分并输出结构化错因类别。
  - **Bad Case 归因（`evals/badcase_taxonomy.py`）**：将不达标样本归类为 6 类（`hallucination`、`omission`、`format_error`、`bilingual_drift`、`false_refusal`、`policy_violation`），导出 `artifacts/badcases.csv` 和 `artifacts/eval_live_report.json`（含 v1 vs v2 的总通过率、幻觉率、5 维均分、P50/P95 延迟、总 Token 消耗与估算成本）。
  - **重要**：开发调试时可先用 `--mode live --limit 10` 小样本验证跑通，确认无误后再跑满 **100–120 条完整 Live 消融评测**（预计消耗极低，仅数毛到几元人民币额度，却能换来极具含金量的真实实测数据）。

### 模块 5：Harness 单命令门禁 + 交互式看板 + 开源 README
- **`scripts/verify_harness.py`**：
  - 按顺序执行并验证：
    1. 仓库结构与 3 个 `SKILL.md` 完整性检查；
    2. `data_pipeline/generate_raw_data.py`、`clean_and_validate.py`、`kappa_qc.py`；
    3. `pytest` 全量套件（API + SQL + 10 缺陷回归 + Playwright UI）并生成 `artifacts/pytest_report.html`；
    4. 检查 `eval_live_report.json`（验证其 `eval_mode == "live"` 且有效样本数 >= 100；若尚未跑 live 则给出明确提示并返回非零退出码）；
    5. 运行 `scripts/build_dashboard.py` 并用 Playwright 对看板的 3 个核心视图截取高清 PNG（1280×800）；
    6. 安全扫描：检查仓库中不存在硬编码的 `sk-` 密钥或未忽略的 `.env`；
    7. 汇总全部真实指标写入 `artifacts/run_summary.json`，所有门禁通过退出码 `0`。
- **`scripts/build_dashboard.py`**：
  - 读取 `artifacts/*.json` 生成美观、现代、无外链 CDN 依赖的单文件 `artifacts/dashboard.html`（使用原生内联 SVG 图表 + 清晰卡片与表格），包含 3 个可切换标签页：
    - Tab 1：QA 自动化测试、接口耗时分布与 10 个缺陷闭环
    - Tab 2：5,200 条双语数据清洗前后对比与 500 条 Kappa 一致性抽检
    - Tab 3：DeepSeek API Prompt v1 vs v2 消融评测、5 维雷达/柱状对比与 Bad Case 错因归因
- **`README.md`**：
  - 面向招聘面试官与技术负责人撰写，结构清晰：项目定位（Agent-First Harness 架构图）→ 核心实跑指标表（全部与 `artifacts/run_summary.json` 严格一致）→ 三大模块亮点 → 一键本地运行与 `verify_harness.py` 验证命令 → 产物截图预览。

---

## 三、分阶段执行建议（请按顺序推进）

1. **阶段 1（骨架与安全底线）**：建 `.venv`、`.gitignore`、`.env.example`、`pyproject.toml` 和 3 个 `skills/*/SKILL.md`。
2. **阶段 2（被测系统 + QA 套件）**：实现 `app/`、`tests/`（≥120 用例 + SQL + 10 缺陷注入回归 + Playwright UI）与 `docs/test_plan.md`、`docs/bug_reports.md`，先跑通全绿 pytest。
3. **阶段 3（数据清洗 + 标注 SOP + Kappa 质检）**：实现并运行 `data_pipeline/`，产生成套 JSON/CSV 质检报告。
4. **阶段 4（DeepSeek 真实 Evals 消融）**：读取 `.env` 中的 `DEEPSEEK_API_KEY`，先 `--limit 10` 冒烟验证，再跑满 100–120 条 `v1` vs `v2` 真实消融评测与 Bad Case 归因。
5. **阶段 5（看板、截图、门禁与 README）**：实现 `build_dashboard.py` 与 `verify_harness.py`，跑通零报错，生成全部截图和 `artifacts/run_summary.json`，更新 `README.md` 并完成本地 `git init` 与分阶段提交。

---

## 四、最终验收标准（`verify_harness.py` 必须全部 PASS）

| 验收项 | 硬性通过标准 |
|---|---|
| 测试用例台账与实跑数 | `tests/test_cases_catalog.csv` ≥ 120 条；`pytest` 实跑 ≥ 120 项且 **100% PASS** |
| 缺陷闭环实证 | 10 个 `BUG-01..BUG-10` 均经注入复现 + 修复回归验证，`docs/bug_reports.md` 完整记录 10 份 |
| 数据清洗规模与效果 | 原始数据 ≥ 5,000 条（中英双语），清洗后有效数据异常率显著下降，PII 脱敏数与隔离区可追溯 |
| 标注质检指标 | 500 条抽检完成，产出真实 `Exact Agreement`、`Cohen's Kappa`、`Macro-F1` 与 `adjudication_queue.csv` |
| DeepSeek Live Evals | `eval_live_report.json` 中 `eval_mode == "live"`，实测样本 ≥ 100 条，真实记录 `v1` vs `v2` 通过率、幻觉率、5 维评分、P50/P95 延迟与 Token 用量 |
| Harness 规范与安全 | `AGENTS.md` + 3 个 `SKILL.md` 就绪；`verify_harness.py` 退出码 `0`；无硬编码 `sk-` 密钥，`.env` 已被 `.gitignore` 忽略 |
| 交付产物完备 | `artifacts/run_summary.json`、`pytest_report.html`、`dashboard.html` 及 4 张非空 PNG 截图全部存在 |
