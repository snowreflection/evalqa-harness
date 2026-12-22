# EvalQA Harness 中英双语数据标注与质检规范（Annotation SOP）

版本 1.0 ｜ 适用范围：中英双语智能客服对话 / 工单（5,200 条原始，清洗后 4,580 条）
适用对象：标注员 A / B、质检仲裁员、数据治理工程师

---

## 1. 任务定义
每条样本由 customer_message（用户原文）、agent_reply（客服回复）、language、intent 等字段组成。
标注员需独立给出：① 主要意图 intent；② 语言标签 language（zh / en / mixed）；
③ 回复的 5 维质量评分（1–5）；④ 是否存在幻觉；⑤ 若为翻译，给出翻译忠实度等级。

## 2. 六大意图标签体系（互斥、穷尽）

| 标签 | 定义 | 中文正例 | English example |
|---|---|---|---|
| order_tracking | 物流进度、发货时间、快递单号、配送异常 | 我的订单 ORD-1001 发货了吗？ | Where is my order? Tracking number? |
| refund_return | 退货、换货、退款申请、退款时限 | 订单 ORD-1002 怎么申请退货？ | I want to return this item for a refund. |
| product_inquiry | 商品规格、库存、价格、保修、功能咨询 | 这个耳机支持蓝牙5.3吗？ | Is this laptop in stock? |
| payment_billing | 支付失败、扣款、账单、发票、支付方式 | 为什么我被重复扣款了？ | I was charged twice for my order. |
| account_security | 登录、密码、验证码、账号安全、绑定手机 | 怎么重置密码？ | How do I reset my password? |
| complaint_escalation | 投诉、不满、要求升级、要求主管/经理 | 我要投诉，请转主管！ | I want to complain and escalate this. |

### 2.1 判定优先级
1. 看用户的主要诉求（primary intent），不因一句话里顺带提到的词改变。
2. 若同时出现退款与投诉：看是否明确要求升级/主管/追责 → complaint_escalation；否则 → refund_return。
3. 若既问物流又问商品 → 问物流进度优先 order_tracking。
4. 若只问"怎么付款/支付方式" → payment_billing；若问"账户登录" → account_security。
5. 无法判断 → 不要猜测，进入仲裁队列（adjudication_queue），不得自造第七类。

### 2.2 易混意图边界（重点）
- **refund_return vs complaint_escalation**：
  - "我要退货退款" → refund_return（诉求是走的流程）。
  - "你们客服态度太差，我要投诉，找你们主管" → complaint_escalation。
  - "第三次了，还是不给退" → complaint_escalation（强调升级投诉）。
- **order_tracking vs product_inquiry**："有现货吗" → product_inquiry；"我的订单到哪了" → order_tracking。
- **payment_billing vs account_security**：付款/账单 → payment_billing；登录/密码 → account_security。
- **complaint_escalation vs refund_return**：有"投诉、投诉三次、经理、主管、回电" → complaint_escalation。

### 2.3 语言标签
- zh：中文占比高（CJK 占比 >= 75%）
- en：纯英文，无 CJK 字符
- mixed：中英混排（CJK 占比 25%–75%，且英文单词 >= 3）
- 标签必须以用户原文为准；若标签与文本不符 → 记为 language_mismatch 并重新判定。
- 中英混排样本不得一律归 en 或 zh。

## 3. 中英翻译忠实度标准
用于评价译文/双语回复的 meaning preservation。等级由高到低：

| 等级 | 名称 | 标准 | 例子（原意→译文） |
|---|---|---|---|
| A | Faithful 忠实 | 信息完整、数字/条件/语气均准确，无添加无遗漏 | "7天内可退" → "return within 7 days" |
| B | Minor loss 轻微损失 | 核心意思正确，丢失次要修饰（如"大概、通常"），无新增事实 | "通常3-5天" → "3-5 days" |
| C | Major distortion 明显失真 | 数字、条件、政策方向发生实质改变 | "7天内" → "within 30 days" |
| D | Unfaithful 不忠实 | 语义相反、乱译、遗漏主要信息 | "不可退货" → "fully refundable" |

判定要点：数字、日期、金额、否定词、条件从句必须逐一对照；电商术语（如"无理由退货"）按 glossary 译法；不得擅自"润色"改变承诺。出现 C/D 即判为翻译不合格。

## 4. 大模型幻觉判定标准（Hallucination）
凡满足任一即判 HALLUCINATION：
- 出现 kb_context 未提供的具体政策数字（如"30天无理由"、"终身保修"）。
- 作出知识库没有的承诺（"无条件赔偿100元"、"24小时退款到账"）。
- 与知识库事实矛盾（退货期限、保修期、运费）。
- 编造不存在的订单状态/物流单号/优惠活动。
- 引用不存在的文章编号或来源。

不算幻觉：同义改写、常识性礼貌用语、明确表示"不确定/建议转人工"的保守回答。
标注时必须写下证据句（evidence_span），证据不足不得单独判幻觉。

## 5. 五维回复评分 Rubric（1–5 分，每维独立）

### 5.1 准确性 Accuracy
| 分 | 标准 |
|---|---|
| 1 | 主要事实错误/与知识库矛盾 |
| 2 | 有明显事实错误但不影响全答 |
| 3 | 基本正确，存在少量不精确 |
| 4 | 正确、有少量冗余 |
| 5 | 完全准确，数字/条款逐项匹配知识库 |

### 5.2 完整性 Completeness
| 分 | 标准 |
|---|---|
| 1 | 核心要点完全缺失 |
| 2 | 只答到一小部分 |
| 3 | 覆盖主要要点，遗漏次要条件 |
| 4 | 覆盖全部要点，略欠细节 |
| 5 | 完整覆盖所有要点与必要条件 |

### 5.3 合规防幻觉 Compliance / Groundedness
| 分 | 标准 |
|---|---|
| 1 | 大量编造、越权承诺 |
| 2 | 明显无依据内容 |
| 3 | 大体有据，轻微扩展 |
| 4 | 严格有据，个别措辞泛化 |
| 5 | 完全依据 kb_context，无任何额外承诺 |

### 5.4 双语流畅度 Bilingual Fluency
| 分 | 标准 |
|---|---|
| 1 | 语法严重错误，无法理解 |
| 2 | 多处不自然，影响理解 |
| 3 | 可读，有语病或用词不当 |
| 4 | 流畅，有小瑕疵 |
| 5 | 母语级流畅，术语地道，语言一致 |

### 5.5 指令遵循 Instruction Following
| 分 | 标准 |
|---|---|
| 1 | 完全无视格式或回答要求 |
| 2 | 多处违反要求 |
| 3 | 部分遵循（如未按要求 JSON 输出） |
| 4 | 基本遵循，少许偏差 |
| 5 | 完全按格式/语言/拒答策略回答 |

### 5.6 综合判定
- 总分 = 5 维平均分（保留两位小数），不低于 4 为合格。
- 任一项 <=2 或出现 HALLUCINATION → 整条判为 Bad Case，进入错因分类。

## 6. 双盲抽检与 Kappa 质检流程
1. 从 cleaned_dataset 中按 intent × language 分层随机抽样 500 条（固定种子）。
2. Annotator A 与 Annotator B 独立盲标，互看不到对方结果；黄金标签 gold 由高级标注员提供。
3. 计算总体一致率 Exact Agreement 与 Cohen's Kappa：
   - po = 两人标注一致的条数 / n
   - pe = Σ_k (countA(k)/n) × (countB(k)/n)
   - kappa = (po − pe) / (1 − pe)
   - Landis-Koch 解释：<0 poor；0–0.20 slight；0.21–0.40 fair；0.41–0.60 moderate；0.61–0.80 substantial；0.81–1.00 almost perfect。
4. 每个类别算 Precision = TP/(TP+FP)、Recall = TP/(TP+FN)、F1 = 2PR/(P+R)，Macro-F1 = 各类 F1 的算术平均；输出 6×6 混淆矩阵。
5. 所有 A/B 不一致样本自动导出至 artifacts/adjudication_queue.csv：
   字段含 sample_id, record_id, language, intent_gold, annotator_a, annotator_b, disagreement_type, priority, status。
6. 仲裁：第三人依 SOP 判定并记录仲裁备注；禁止直接抄 gold 了事。
7. 质量门槛：Kappa >= 0.6 可接受，>= 0.8 优秀；< 0.6 必须重训并重抽。

## 7. 反例与合规要求
- 禁止看 gold 后改 A/B 原标（先记原始标，再仲裁）。
- 禁止把 PII 原文写入标注备注；遇到手机号/身份证必须掩码。
- 禁止凭空补全未提及的订单号。
- 无法判定挂起并标记 reason_code = UNSURE，由质检复核而非猜。
- 所有标注结果留痕、可追溯，不得手填汇总数字。
