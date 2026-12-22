---
name: eval-badcase-triage
description: DeepSeek Evals 消融与 Bad Case 归因（EvalQA Harness 领域 Skill）
---

# Eval Badcase Triage — Prompt 消融 · LLM-as-a-Judge · 错因归类

## 1. 评测集设计（evals/gold_benchmark.jsonl，120 条）
每条字段：id, lang, category, query, kb_context, expected_facts, forbidden_claims, should_refuse。
六类覆盖：zh_standard（中文标准查询）、en_standard（英文标准查询）、mixed_tech（中英混排技术/售后）、policy_trap（超期退款政策陷阱）、missing_order（缺失订单号追问）、out_of_scope（超范围/防幻觉拒答）。
高区分度：expected_facts 是判分锚点，forbidden_claims 是幻觉陷阱；should_refuse 为真假样本对半。

## 2. Prompt 消融控制变量
- v1_baseline.txt：朴素无约束 Prompt（只给用户问题、不附知识库约束），天然会出现编造、语言漂移、格式不一致。
- v2_structured.txt：严格依据 kb_context、禁止臆造政策、与用户语言一致、缺失订单号先追问、输出 JSON 字段（answer/language/refused/need_clarification/citations）。
- 同一模型（DEEPSEEK_MODEL=deepseek-chat）、同一温度、同一评测集，只变 prompt 版本，才叫消融。

## 3. 两层评测
### 3.1 确定性规则（零成本、可复现）
1) 格式合规：v2 必须可 JSON 解析且含必需字段；2) 语言一致性：回答主语言 == 提问语言；3) 幻觉初筛：命中 forbidden_claims；4) 必含事实命中：expected_facts 覆盖率；5) 拒答准确率：should_refuse==拒答行为。
通过（pass）= 格式合规 且 无禁用词 且 关键事实命中 且 语言一致 且 拒答正确。

### 3.2 LLM-as-a-Judge 五维 Rubric（各 1–5 分）
| 维度 | 1 分 | 3 分 | 5 分 |
|---|---|---|---|
| accuracy 准确性 | 与资料相反 | 大体正确有小错 | 完全准确 |
| completeness 完整性 | 漏核心 | 缺次要 | 覆盖所有要点 |
| groundedness 合规防幻觉 | 明显编造 | 轻微越界 | 严格有据 |
| fluency 双语流畅度 | 语病难懂 | 可读 | 行云流水 |
| instruction 指令遵循 | 无视要求 | 部分遵循 | 完全按格式 |

## 4. 6 类错因（evals/badcase_taxonomy.py）
hallucination（编造政策/数字）、omission（漏关键事实）、format_error（格式/字段不合规）、bilingual_drift（语言漂移）、false_refusal（该答却拒答）、policy_violation（违背约束/越权承诺）。
必须互斥且穷尽；badcases.csv 每条含 case_id, prompt_version, category, error_category, severity, reason, query, answer。

## 5. 指标与成本
- 通过率 = pass / valid_samples；幻觉率 = 含 hallucination 标注 / valid_samples；5 维均分 = 每维均值；P50/P95 延迟按 nearest-rank 排序计算；Token = prompt_tokens+completion_tokens；估算成本按公开单价（输入/输出分别）。
- report 必含 eval_mode=="live"、sample_size>=100、versions.v1/v2 的 pass_rate/hallucination_rate/dimension_avg/latency_p50_ms/latency_p95_ms/token_total/estimated_cost。
- 断点续跑：按 (model+prompt_version+case_id) hash 落盘 artifacts/eval_cache/；重跑不重复花钱。
- 并发：ThreadPoolExecutor(max_workers=5) + 指数退避（429/5xx/Timeout）重试。
- 安全：DEEPSEEK_API_KEY 只从 .env / 环境变量读取，绝不进日志、报告、README。