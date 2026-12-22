# EvalQA Harness 测试计划（Test Plan）

版本：1.0.0 ｜ 适用对象：evalqa-harness 中英双语智能客服与知识库问答系统

## 1. 测试目标与范围

验证 FastAPI + SQLite 演示业务系统的功能正确性、边界/异常处理、状态机约束、鉴权与越权防护、
SQL 落库一致性与事务完整性，以及演示前端的端到端可用性。覆盖 10 个受控企业级缺陷的
「注入必现 -> 关闭必过」回归链路。

不在范围内：真实生产支付、第三方物流回调、真实用户数据。

## 2. 测试策略

| 层级 | 文件 | 关注点 |
|---|---|---|
| 接口功能 | tests/test_api_functional.py | 10+ 端点正常流、等价类、边界值、参数化、鉴权、分页 |
| SQL 一致性 | tests/test_sql_integrity.py | 直接查 SQLite 的行数/字段/约束/事务回滚 |
| 缺陷回归 | tests/test_defects_regression.py | BUG-01..BUG-10 注入复现 + 生产回归，共 21 条 |
| UI E2E | tests/test_ui_playwright.py | 本地 Uvicorn + Playwright 无头浏览器主流程与截图 |
| 静态门禁 | scripts/verify_harness.py | 结构、安全扫描、产物完整性与阈值 |

## 3. 测试设计技术
- **等价类划分**：合法/非法类别、用户角色、target_type。
- **边界值**：page>=1，1<=page_size<=50，score 1..5，subject<=120。
- **状态机**：pending->paid->shipped->delivered->refunded；pending/paid->cancelled。
- **异常注入**：BUG_INJECT_MODE 环境变量只影响对应缺陷分支。
- **幂等性**：Idempotency-Key 重复请求返回原单；评分同用户同目标更新不新增。
- **安全**：LIKE 通配符转义、参数化 SQL、越权、XSS-safe textContent。

## 4. 测试环境
Windows 11 · PowerShell 5.1 · Python 3.11.2 · 项目独立 .venv
测试数据库：每个用例独立的 tmp_path SQLite（fixture init_db）。
运行：`.venv\Scripts\python.exe -m pytest tests -q --html=artifacts/pytest_report.html --self-contained-html`

## 5. 准入 / 准出标准
准入：代码可导入，数据库 seed 可初始化。
准出：pytest 收集并执行 >=120 条且 100% PASS；10 个缺陷双向验证通过；
数据清洗/ Kappa / DeepSeek Live Eval 报告达到 SPEC 阈值；verify_harness.py 退出码 0。

## 6. 风险与缓释
- 测试互相污染 -> tmp_path 独立 DB + 每用例重新 fixture。
- 真实 API 成本 -> mock 模式做 CI，live 仅评测脚本使用并可断点续跑。
- 缺陷开关泄漏 -> monkeypatch 自动回滚；生产默认 BUG_INJECT_MODE 未设置。
- Playwright 本机无浏览器 -> 优先 channel msedge/chrome，无需下载 Chromium。
- 延迟数据 -> conftest.TimedClient 对每次 HTTP 请求用 perf_counter 实测并写入 artifacts/api_latency_report.json。

## 7. 追踪矩阵
tests/test_cases_catalog.csv 共 182 条，字段：case_id,module,technique,title,input_summary,expected_http,expected_db_state,priority,automated。
每条自动化测试与台账覆盖功能、边界、状态、SQL、UI、安全各维度。
