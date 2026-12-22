---
name: data-qc-annotation
description: 数据清洗、标注 SOP 与一致性抽检（EvalQA Harness 领域 Skill）
---

# Data QC & Annotation — 清洗 · 脱敏 · 标注规范 · Kappa 抽检

## 1. 数据画像
5,200 条中英双语电商客服对话/工单，6 大意图：order_tracking、refund_return、product_inquiry、payment_billing、account_security、complaint_escalation。
语言：中文约 60% / 英文约 30% / 中英混排约 10%。固定随机种子 20261222 可复现。

## 2. 脏数据缺陷清单与处理
| 缺陷 | 检出规则 | 处理 |
|---|---|---|
| 完全/近重复 | 业务指纹 order_id+customer_message+agent_reply（规整后）重复 | 保留首条，其余去重 |
| 缺失必填 | customer_message/agent_reply/intent/created_at/language 为空 | 隔离 quarantine |
| 损坏时间戳 | pd.to_datetime(errors=coerce) 为空或越界 | 隔离 quarantine |
| 非法意图 | intent 不在 6 类枚举 | 隔离 quarantine |
| 未脱敏 PII | 手机号 1[3-9]\d{9}；邮箱；18 位身份证号 | 掩码：138****1234、a***@example.com |
| 不可见字符/空白 | 控制字符、零宽字符、前后空白 | 规整后保留 |
| 语言标签不匹配 | 文本 CJK 占比 vs language | 重新判定并修复标签 |

## 3. 清洗流程（clean_and_validate.py）
原始 artifacts/raw_dataset.csv → 规整 → 去重 → PII 脱敏 → 时间标准化 → 校验 → 隔离/入 cleaned → artifacts/cleaned_dataset.csv + SQLite → artifacts/data_qc_report.json。
必须真实统计：raw_total、duplicate_count、defect_detection_counts（各类）、pii_masked_count、quarantined_count、cleaned_count、anomaly_rate_before、anomaly_rate_after、elapsed_seconds、throughput_rows_per_sec。
异常率 = 至少含 1 个缺陷的原始行数 / 原始总行数（目标 16%–22%）；清洗后异常率应为 0。

## 4. 标注 SOP（annotation_sop.md 的精简版）
- 单标签意图；边界题看用户主要诉求（诉诸退款流程→refund_return；升级投诉/要求主管→complaint_escalation）。
- 易混：refund_return vs complaint_escalation：前者主体是"想退货退款"，后者主体是"表达不满/要求升级"。
- 翻译忠实度：Meaning preserved / Minor omission / Major distortion / Wrong language（4 级）。
- 幻觉判定：答案含 kb_context 未支持的具体政策数字、承诺、补偿 → hallucination。
- 5 维回复评分 Rubric（1–5 分）：准确性、完整性、合规防幻觉、双语流畅度、指令遵循。每维给 1 行动作化锚点（1=严重错误，3=基本合格，5=完全正确）。

## 5. 双盲抽检与 Kappa
- 从 cleaned 分层抽 500 条（按 intent×language），Annotator A / B 独立标，gold 作为仲裁参照。
- Exact Agreement = 两人同标条数 / 500。
- Cohen's Kappa: po = agreement；pe = Σ_k (countA_k/n)*(countB_k/n)；kappa=(po-pe)/(1-pe)。
  Landis-Koch 解释：<0 差，0–0.2 slight，0.2–0.4 fair，0.4–0.6 moderate，0.6–0.8 substantial，>0.8 almost perfect。
- 每类 Precision=TP/(TP+FP)、Recall=TP/(TP+FN)、F1=2PR/(P+R)，Macro-F1 为各类算术平均。
- 所有不一致样本写入 artifacts/adjudication_queue.csv（必须可追溯，含 sample_id/record_id/gold/A/B/disagreement_type）。
- 报告 artifacts/kappa_qc_report.json 必须包含 exact_agreement、cohen_kappa、per_class、macro_f1、confusion_matrix、disagreement_count、sample_size。

## 6. 质控红线
PII 原始值不得出现在 cleaned_dataset.csv。所有输出 UTF-8，路径用 pathlib；统计必须由代码从数据现算，不得手填数字。
