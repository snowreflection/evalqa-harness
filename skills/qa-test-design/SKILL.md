---
name: qa-test-design
description: 测试用例设计、缺陷构造与接口/UI 回归（EvalQA Harness 领域 Skill）
---

# QA Test Design — 等价类 · 边界值 · 状态机 · 异常注入

## 1. 何时使用
设计或评审 EvalQA Harness 的接口测试、SQL 落库一致性断言、Playwright UI 回归和缺陷回归时，先读本 Skill。

## 2. 核心原则
- 一条用例只断言一个可观察结果：HTTP 状态码 + 响应字段 + SQLite 行状态三者至少覆盖其二。
- 测试数据必须隔离：每个用例独立临时 SQLite（tmp_path），不得依赖执行顺序。
- 所有 API 断言走 FastAPI TestClient；SQL 断言用独立连接直接查库（参数化查询，禁止拼接）。
- 期望值必须能从规格推导，不允许"照抄实现"。

## 3. 设计技术速查
| 技术 | 在本项目的落点 | 示例 |
|---|---|---|
| 等价类划分 | 商品搜索 q/category；评分 target_type | 合法类别 electronics；非法类别 toys |
| 边界值 | page>=1；1<=page_size<=50；score 1..5 | page=0 -> 422；page_size=50 -> 200；page_size=51 -> 422；score=0/6 -> 422 |
| 状态机 | 订单状态流转 | pending->paid->shipped->delivered->refunded；pending/paid->cancelled；cancelled->shipped -> 409 |
| 幂等性 | POST /api/tickets 的 Idempotency-Key；POST /api/ratings 同用户同目标 | 同键重复提交返回原工单，tickets 行数不变 |
| 鉴权/越权 | Bearer Token；角色 customer/agent/admin | 无 token -> 401；customer 调 PATCH /api/tickets -> 403 |
| 特殊字符 | LIKE 通配符转义 | q=% 不得返回全表；q=_ 不得匹配任意单字 |
| 双语编码 | 中英混排、大小写不敏感 | q=无线 wireless 能命中 name_zh 与 name_en；Unicode 正常 |
| SQL 一致性 | 落库字段、约束、事务 | 非法请求后 COUNT(*) 不变；外键约束生效 |
| UI 端到端 | Playwright 无头浏览器 | 搜索->结果、提交工单、评分、问答调试、错误提示 |

## 4. 标准用例字段（tests/test_cases_catalog.csv）
case_id, module, technique, title, input_summary, expected_http, expected_db_state, priority, automated
- case_id 全局唯一（TC-001 ...），>=120 条；
- priority 取 P0/P1/P2；
- automated 取 yes/no，自动化套件中 P0/P1 必须都为 yes。

## 5. 缺陷回归两段式（BUG_INJECT_MODE）
1. **注入复现**：monkeypatch.setenv("BUG_INJECT_MODE","BUG-xx")，调用被测路径，断言缺陷特征出现（错误状态码/多一行/错误数据）。
2. **修复回归**：保持生产默认（不设 BUG_INJECT_MODE），同一路径断言正确行为。
两条断言必须写在同一参数化的双分支中，禁止只验证其中一边。

| ID | 缺陷 | 复现断言（注入时成立） |
|---|---|---|
| BUG-01 | 工单幂等失效重复入库 | 同 Idempotency-Key 两次 -> tickets 多 1 行 |
| BUG-02 | LIKE 通配符未转义 | q=% -> total>0（应 0） |
| BUG-03 | 分页边界未拦截 | page=0 或 page_size=9999 -> 200 |
| BUG-04 | 评分越界写入 | score=6 或 0 -> 201/200（应 422） |
| BUG-05 | 已取消订单逆向已发货 | cancelled -> shipped -> 200 |
| BUG-06 | 批量更新异常不回滚 | 含不存在 id 的批量更新 -> 前序行残留 |
| BUG-07 | 中英/大小写检索丢英文 | q=wireless -> 0（应 >0） |
| BUG-08 | 工单更新缺角色校验 | customer PATCH -> 200（应 403） |
| BUG-09 | 空关键词无分页上限 | GET /api/products 无参 -> 返回全量 >20 |
| BUG-10 | LLM 超时未捕获 | live 超时 -> 500（应 504 友好错误） |

## 6. Bug 报告标准模板（docs/bug_reports.md）
编号、标题、严重级别、环境、前置条件、复现步骤（含请求与响应/日志）、预期结果、实际结果、根因分析、修复方案、回归验证（注入=FAIL / 关闭= PASS）、状态。
未复现不写结论；回归结论必须引用真实 pytest 结果。

## 7. 反模式
- 断言过宽（只 assert response.ok）→ 必须校验关键字段与 DB。
- 一个测试把多个无关行为捆在一起 → 拆开便于定位。
- 依赖全局 db 文件 → 用 tmp_path 独立库。
- 用 sleep 等异步 → Playwright 用 wait_for_selector / expect。
- 把用户文本拼进 innerHTML → 用 textContent。
