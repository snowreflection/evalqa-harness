# EvalQA Harness 缺陷报告（Bug Reports）

本文件记录 10 个典型企业缺陷的标准缺陷单。所有缺陷仅通过受控环境变量
`BUG_INJECT_MODE=<bug_id>` 在回归测试中复现；生产默认关闭（`BUG_INJECT_MODE` 未设置）。
每条缺陷均有双向断言：`test_bug_is_reproducible_under_injection[BUG-xx]`（注入时准确复现）
与 `test_bug_is_fixed_in_production[BUG-xx]`（关闭注入时回归通过）。

| 编号 | 标题 | 严重级别 | 状态 |
|---|---|---|---|
| BUG-01 | 工单重复提交未校验幂等键导致重复入库 | 高 | 已关闭（回归通过） |
| BUG-02 | 搜索接口未转义 % / _ 导致通配符误匹配全表 | 高 | 已关闭（回归通过） |
| BUG-03 | 分页参数 page=0 或超大 page_size=9999 未做边界拦截 | 中 | 已关闭（回归通过） |
| BUG-04 | 评分接口未限制 score=6 / score=0 越界写入 | 高 | 已关闭（回归通过） |
| BUG-05 | 订单状态机允许已取消订单逆向改为已发货 | 高 | 已关闭（回归通过） |
| BUG-06 | 批量更新异常时未回滚事务导致脏数据残留 | 高 | 已关闭（回归通过） |
| BUG-07 | 中英混排/大小写检索过滤丢失英文匹配项 | 中 | 已关闭（回归通过） |
| BUG-08 | 管理员更新工单接口缺失角色权限校验（水平/垂直越权） | 严重 | 已关闭（回归通过） |
| BUG-09 | 空关键词搜索未做默认分页上限限制导致全量拖库 | 高 | 已关闭（回归通过） |
| BUG-10 | 上游 LLM 请求超时未捕获异常导致直接返回未处理 500 | 高 | 已关闭（回归通过） |

---

## BUG-01 — 工单重复提交未校验幂等键导致重复入库

- **编号**：BUG-01
- **严重级别**：高
- **模块**：POST
- **环境**：Windows 11 · Python 3.11.2 · 项目 .venv · FastAPI TestClient + SQLite（tmp_path 隔离）
- **前置条件**：`BUG_INJECT_MODE=BUG-01`（仅注入复现时设置），新初始化数据库 seed。

**复现步骤**
1. 以 customer1/admin1 等种子账号登录获取 Bearer Token（按接口所需）。
2. 执行：POST /api/tickets
3. 关键输入：同 Idempotency-Key 连续提交两次同一工单

**预期结果**：请求被正确校验，不产生越权/越界写入，返回 SPEC 规定的 4xx/2xx 语义。
**实际结果（注入时）**：tickets 表出现 2 条相同 subject 的工单（实际 201 两次）

**根因分析**：tickets.create_ticket 在新建前未按 idempotency_key 查询既有工单，且直接 INSERT 未做冲突处理。
**修复方案**：在写库前 SELECT * FROM tickets WHERE idempotency_key=?；存在则返回原工单（200 + X-Idempotent-Replay: true），并保留 UNIQUE 约束。

**回归验证**
- `BUG_INJECT_MODE=BUG-01`：`pytest -q tests/test_defects_regression.py -k "BUG-01"` → 注入用例 PASS（缺陷稳定复现）
- 关闭注入（生产默认）：同一路径 → 生产回归用例 PASS（行为正确）
- 结论：已修复并关闭。

---

## BUG-02 — 搜索接口未转义 % / _ 导致通配符误匹配全表

- **编号**：BUG-02
- **严重级别**：高
- **模块**：GET
- **环境**：Windows 11 · Python 3.11.2 · 项目 .venv · FastAPI TestClient + SQLite（tmp_path 隔离）
- **前置条件**：`BUG_INJECT_MODE=BUG-02`（仅注入复现时设置），新初始化数据库 seed。

**复现步骤**
1. 以 customer1/admin1 等种子账号登录获取 Bearer Token（按接口所需）。
2. 执行：GET /api/products?q=_
3. 关键输入：q=_ 返回 total=60

**预期结果**：请求被正确校验，不产生越权/越界写入，返回 SPEC 规定的 4xx/2xx 语义。
**实际结果（注入时）**：通配符未转义：_ 匹配任意单字符，全表命中

**根因分析**：catalog.build_where 将用户 q 原样拼进 LIKE 模式串，未对 %、_、\ 做 escape，ESCAPE 子句缺失。
**修复方案**：新增 escape_like() 对 \\、%、_ 转义，SQL 使用 LIKE ... ESCAPE '\\' 且参数化绑定。

**回归验证**
- `BUG_INJECT_MODE=BUG-02`：`pytest -q tests/test_defects_regression.py -k "BUG-02"` → 注入用例 PASS（缺陷稳定复现）
- 关闭注入（生产默认）：同一路径 → 生产回归用例 PASS（行为正确）
- 结论：已修复并关闭。

---

## BUG-03 — 分页参数 page=0 或超大 page_size=9999 未做边界拦截

- **编号**：BUG-03
- **严重级别**：中
- **模块**：GET
- **环境**：Windows 11 · Python 3.11.2 · 项目 .venv · FastAPI TestClient + SQLite（tmp_path 隔离）
- **前置条件**：`BUG_INJECT_MODE=BUG-03`（仅注入复现时设置），新初始化数据库 seed。

**复现步骤**
1. 以 customer1/admin1 等种子账号登录获取 Bearer Token（按接口所需）。
2. 执行：GET /api/products?page=0&page_size=9999
3. 关键输入：返回 200 且 page_size=9999

**预期结果**：请求被正确校验，不产生越权/越界写入，返回 SPEC 规定的 4xx/2xx 语义。
**实际结果（注入时）**：缺少 1<=page_size<=50 / page>=1 的边界校验

**根因分析**：products 路由对 page/page_size 未用 ge/le 约束校验；边界值直达 SQL LIMIT/OFFSET。
**修复方案**：恢复 page>=1 与 1<=page_size<=50 的边界校验，越界返回 422；合法上限 50 可正常查询。

**回归验证**
- `BUG_INJECT_MODE=BUG-03`：`pytest -q tests/test_defects_regression.py -k "BUG-03"` → 注入用例 PASS（缺陷稳定复现）
- 关闭注入（生产默认）：同一路径 → 生产回归用例 PASS（行为正确）
- 结论：已修复并关闭。

---

## BUG-04 — 评分接口未限制 score=6 / score=0 越界写入

- **编号**：BUG-04
- **严重级别**：高
- **模块**：POST
- **环境**：Windows 11 · Python 3.11.2 · 项目 .venv · FastAPI TestClient + SQLite（tmp_path 隔离）
- **前置条件**：`BUG_INJECT_MODE=BUG-04`（仅注入复现时设置），新初始化数据库 seed。

**复现步骤**
1. 以 customer1/admin1 等种子账号登录获取 Bearer Token（按接口所需）。
2. 执行：POST /api/ratings score=6
3. 关键输入：HTTP 200/201 且写入 score=6 评分行

**预期结果**：请求被正确校验，不产生越权/越界写入，返回 SPEC 规定的 4xx/2xx 语义。
**实际结果（注入时）**：评分范围 1..5 校验仅在路由层被跳过

**根因分析**：RatingCreate.score 只用 int，默认未做 1..5 的 Field(ge=1,le=5) 校验，服务层未阻断。
**修复方案**：服务层 validate_score 强校验 1..5 的整数，非法返回 422，不写入 ratings。

**回归验证**
- `BUG_INJECT_MODE=BUG-04`：`pytest -q tests/test_defects_regression.py -k "BUG-04"` → 注入用例 PASS（缺陷稳定复现）
- 关闭注入（生产默认）：同一路径 → 生产回归用例 PASS（行为正确）
- 结论：已修复并关闭。

---

## BUG-05 — 订单状态机允许已取消订单逆向改为已发货

- **编号**：BUG-05
- **严重级别**：高
- **模块**：PATCH
- **环境**：Windows 11 · Python 3.11.2 · 项目 .venv · FastAPI TestClient + SQLite（tmp_path 隔离）
- **前置条件**：`BUG_INJECT_MODE=BUG-05`（仅注入复现时设置），新初始化数据库 seed。

**复现步骤**
1. 以 customer1/admin1 等种子账号登录获取 Bearer Token（按接口所需）。
2. 执行：PATCH /api/orders/1/status status=shipped (原状态 cancelled)
3. 关键输入：返回 200 且 status=shipped

**预期结果**：请求被正确校验，不产生越权/越界写入，返回 SPEC 规定的 4xx/2xx 语义。
**实际结果（注入时）**：state transition map 缺少 cancelled->shipped 的禁止分支

**根因分析**：orders.is_transition_allowed 对 cancelled 状态分支判断遗漏，cancelled 状态仍可流转到 shipped。
**修复方案**：恢复 ORDER_TRANSITIONS 全量映射：pending->{paid,cancelled}, paid->{shipped,cancelled}, shipped->{delivered}, delivered->{refunded}, cancelled->{}。

**回归验证**
- `BUG_INJECT_MODE=BUG-05`：`pytest -q tests/test_defects_regression.py -k "BUG-05"` → 注入用例 PASS（缺陷稳定复现）
- 关闭注入（生产默认）：同一路径 → 生产回归用例 PASS（行为正确）
- 结论：已修复并关闭。

---

## BUG-06 — 批量更新异常时未回滚事务导致脏数据残留

- **编号**：BUG-06
- **严重级别**：高
- **模块**：POST
- **环境**：Windows 11 · Python 3.11.2 · 项目 .venv · FastAPI TestClient + SQLite（tmp_path 隔离）
- **前置条件**：`BUG_INJECT_MODE=BUG-06`（仅注入复现时设置），新初始化数据库 seed。

**复现步骤**
1. 以 customer1/admin1 等种子账号登录获取 Bearer Token（按接口所需）。
2. 执行：POST /api/admin/tickets/bulk-status ticket_ids=[1,99999]
3. 关键输入：404 但 ticket 1 已变为 resolved

**预期结果**：请求被正确校验，不产生越权/越界写入，返回 SPEC 规定的 4xx/2xx 语义。
**实际结果（注入时）**：逐条 commit，后续失败不回滚

**根因分析**：tickets.bulk_update_status 逐条 conn.commit 并在发现不存在 id 时提前退出，没有 BEGIN/ROLLBACK。
**修复方案**：用 BEGIN IMMEDIATE 包裹整个批量更新，任一 id 缺失即 raise LookupError 并 conn.rollback()，不留脏数据。

**回归验证**
- `BUG_INJECT_MODE=BUG-06`：`pytest -q tests/test_defects_regression.py -k "BUG-06"` → 注入用例 PASS（缺陷稳定复现）
- 关闭注入（生产默认）：同一路径 → 生产回归用例 PASS（行为正确）
- 结论：已修复并关闭。

---

## BUG-07 — 中英混排/大小写检索过滤丢失英文匹配项

- **编号**：BUG-07
- **严重级别**：中
- **模块**：GET
- **环境**：Windows 11 · Python 3.11.2 · 项目 .venv · FastAPI TestClient + SQLite（tmp_path 隔离）
- **前置条件**：`BUG_INJECT_MODE=BUG-07`（仅注入复现时设置），新初始化数据库 seed。

**复现步骤**
1. 以 customer1/admin1 等种子账号登录获取 Bearer Token（按接口所需）。
2. 执行：GET /api/products?q=wireless
3. 关键输入：total=0（应 >=2）

**预期结果**：请求被正确校验，不产生越权/越界写入，返回 SPEC 规定的 4xx/2xx 语义。
**实际结果（注入时）**：搜索只查中文列，未做大小写不敏感命中英文列

**根因分析**：catalog.build_where 的术语条件只匹配 name_zh/description_zh，漏掉 name_en/description_en 且大小写敏感。
**修复方案**：normal 分支以 LOWER(...) LIKE LOWER(?) 同时匹配 name_zh/name_en/description_zh/description_en/sku，并支持多词 AND。

**回归验证**
- `BUG_INJECT_MODE=BUG-07`：`pytest -q tests/test_defects_regression.py -k "BUG-07"` → 注入用例 PASS（缺陷稳定复现）
- 关闭注入（生产默认）：同一路径 → 生产回归用例 PASS（行为正确）
- 结论：已修复并关闭。

---

## BUG-08 — 管理员更新工单接口缺失角色权限校验（水平/垂直越权）

- **编号**：BUG-08
- **严重级别**：严重
- **模块**：customer1
- **环境**：Windows 11 · Python 3.11.2 · 项目 .venv · FastAPI TestClient + SQLite（tmp_path 隔离）
- **前置条件**：`BUG_INJECT_MODE=BUG-08`（仅注入复现时设置），新初始化数据库 seed。

**复现步骤**
1. 以 customer1/admin1 等种子账号登录获取 Bearer Token（按接口所需）。
2. 执行：customer1 PATCH /api/tickets/1 status=in_progress
3. 关键输入：返回 200 并成功修改他人（customer1）工单

**预期结果**：请求被正确校验，不产生越权/越界写入，返回 SPEC 规定的 4xx/2xx 语义。
**实际结果（注入时）**：PATCH /api/tickets/{id} 未校验 role in (agent,admin)

**根因分析**：PATCH /api/tickets/{ticket_id} 路由仅校验登录，未校验 user.role 是否属于 (agent, admin)。
**修复方案**：路由强制 user.role in ('agent','admin')，否则 403；customer 仅能 GET 自己的工单。

**回归验证**
- `BUG_INJECT_MODE=BUG-08`：`pytest -q tests/test_defects_regression.py -k "BUG-08"` → 注入用例 PASS（缺陷稳定复现）
- 关闭注入（生产默认）：同一路径 → 生产回归用例 PASS（行为正确）
- 结论：已修复并关闭。

---

## BUG-09 — 空关键词搜索未做默认分页上限限制导致全量拖库

- **编号**：BUG-09
- **严重级别**：高
- **模块**：GET
- **环境**：Windows 11 · Python 3.11.2 · 项目 .venv · FastAPI TestClient + SQLite（tmp_path 隔离）
- **前置条件**：`BUG_INJECT_MODE=BUG-09`（仅注入复现时设置），新初始化数据库 seed。

**复现步骤**
1. 以 customer1/admin1 等种子账号登录获取 Bearer Token（按接口所需）。
2. 执行：GET /api/products 无任何参数
3. 关键输入：一次返回 60 条（应默认 20 条）

**预期结果**：请求被正确校验，不产生越权/越界写入，返回 SPEC 规定的 4xx/2xx 语义。
**实际结果（注入时）**：空 q 且未显式 page_size 时默认分页上限失效

**根因分析**：catalog.search_products 未把未显式 page_size 的默认值限制为 20，空 q 时把 page_size 置为 10**6。
**修复方案**：默认 page_size=20 且限制 page_size<=50；空 q 不再无条件返回全表。

**回归验证**
- `BUG_INJECT_MODE=BUG-09`：`pytest -q tests/test_defects_regression.py -k "BUG-09"` → 注入用例 PASS（缺陷稳定复现）
- 关闭注入（生产默认）：同一路径 → 生产回归用例 PASS（行为正确）
- 结论：已修复并关闭。

---

## BUG-10 — 上游 LLM 请求超时未捕获异常导致直接返回未处理 500

- **编号**：BUG-10
- **严重级别**：高
- **模块**：POST
- **环境**：Windows 11 · Python 3.11.2 · 项目 .venv · FastAPI TestClient + SQLite（tmp_path 隔离）
- **前置条件**：`BUG_INJECT_MODE=BUG-10`（仅注入复现时设置），新初始化数据库 seed。

**复现步骤**
1. 以 customer1/admin1 等种子账号登录获取 Bearer Token（按接口所需）。
2. 执行：POST /api/qa/ask mode=live（EVALQA_FORCE_LLM_TIMEOUT=1）
3. 关键输入：HTTP 500 Internal Server Error

**预期结果**：请求被正确校验，不产生越权/越界写入，返回 SPEC 规定的 4xx/2xx 语义。
**实际结果（注入时）**：LLMTimeoutError 未被 except 捕获并转为 504

**根因分析**：qa_engine._call_deepseek 抛出的 LLMTimeoutError 只在上层 except 中未转 HTTPException，Bug 模式下直接 re-raise。
**修复方案**：qa_ask 路由 except LLMTimeoutError 返回 504 友好 JSON；LLMUpstreamError 502；不静默抛 500。

**回归验证**
- `BUG_INJECT_MODE=BUG-10`：`pytest -q tests/test_defects_regression.py -k "BUG-10"` → 注入用例 PASS（缺陷稳定复现）
- 关闭注入（生产默认）：同一路径 → 生产回归用例 PASS（行为正确）
- 结论：已修复并关闭。

---

> 复现命令示例（PowerShell）：
> `$env:BUG_INJECT_MODE='BUG-01'; .\.venv\Scripts\python.exe -m pytest tests/test_defects_regression.py -k BUG-01`
> 复现完请清除：`Remove-Item Env:Bug_INJECT_MODE -ErrorAction SilentlyContinue`
