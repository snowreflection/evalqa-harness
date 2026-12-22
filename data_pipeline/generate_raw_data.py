"""Deterministically generate 5,200 bilingual dirty customer-service records (seed=20261222).

Usage: .\.venv\Scripts\python.exe data_pipeline\generate_raw_data.py
Output: artifacts/raw_dataset.csv (+ artifacts/raw_generation_manifest.json)
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts"
SEED = 20261222
TOTAL = 5200

INTENTS = [
    "order_tracking",
    "refund_return",
    "product_inquiry",
    "payment_billing",
    "account_security",
    "complaint_escalation",
]

PRODUCTS = [
    ("无线蓝牙耳机", "Wireless Bluetooth Headset"), ("智能手表 Pro", "Smart Watch Pro"),
    ("USB-C 快充数据线", "USB-C Fast Charging Cable"), ("机械键盘 K87", "Mechanical Keyboard K87"),
    ("便携充电宝 10000mAh", "Portable Power Bank 10000mAh"), ("4K 显示器 27英寸", "4K Monitor 27-inch"),
    ("无线鼠标", "Wireless Mouse"), ("蓝牙音箱", "Bluetooth Speaker"),
    ("降噪头戴耳机", "Noise Cancelling Over-Ear Headphones"), ("保温杯 500ml", "Insulated Bottle 500ml"),
    ("空气炸锅 5L", "Air Fryer 5L"), ("电动牙刷", "Electric Toothbrush"),
]

TEMPLATES = {
    "order_tracking": {
        "zh": [
            "我的订单 {order} 发货了吗？物流单号是多少？",
            "订单 {order} 怎么还没到？请帮我查一下物流状态。",
            "查一下订单 {order} 的配送进度。",
        ],
        "en": [
            "Has my order {order} shipped yet? What is the tracking number?",
            "Where is my order {order}? Please check the delivery status.",
            "Could you check the shipping progress for order {order}?",
        ],
        "mixed": [
            "我的 order {order} 什么时候能到？麻烦 check 一下 tracking status。",
            "订单 {order} 的 logistics status 更新了吗？",
        ],
        "reply_zh": "您好，订单 {order} 已发货，物流单号 SF{num}，预计 3-5 个工作日送达。",
        "reply_en": "Hello, order {order} has shipped. Tracking number: SF{num}. Delivery usually takes 3-5 business days.",
        "reply_mixed": "您好，your order {order} 已 ship，tracking number 是 SF{num}，预计 3-5 个工作日到。",
    },
    "refund_return": {
        "zh": [
            "我要退货，订单 {order} 的商品不合适，怎么申请退款？",
            "订单 {order} 能申请七天无理由退货吗？",
            "收到货不满意，怎么申请退货退款？",
        ],
        "en": [
            "I want to return the item in order {order}. How do I apply for a refund?",
            "Can I request a seven-day no-reason return for order {order}?",
            "The item I received is not suitable. How can I get a refund?",
        ],
        "mixed": [
            "订单 {order} 想 refund，怎么申请 return？",
            "这个 item 不合适，可以无条件 return 吗？",
        ],
        "reply_zh": "您好，签收后 7 天内可申请无理由退货，商品需保持完好，退款 3-5 个工作日原路退回。",
        "reply_en": "You can request a no-reason return within 7 days of delivery if the item is in good condition. Refunds take 3-5 business days.",
        "reply_mixed": "您好，签收后 7 天内可以 no-reason return，refund 会在 3-5 个工作日到账。",
    },
    "product_inquiry": {
        "zh": [
            "请问 {product} 还有货吗？保修多久？",
            "{product} 的尺寸和规格是什么？",
            "这个 {product} 支持蓝牙吗？",
        ],
        "en": [
            "Is the {product} in stock? How long is the warranty?",
            "What are the specifications of the {product}?",
            "Does the {product} support Bluetooth?",
        ],
        "mixed": [
            "这个 {product} 有 stock 吗？warranty 多久？",
            "{product} 的 spec 是什么？有没有货？",
        ],
        "reply_zh": "您好，{product} 有现货，电子类商品享受 1 年保修。",
        "reply_en": "Hello, the {product} is in stock. Electronics come with a 1-year warranty.",
        "reply_mixed": "您好，{product} 有 stock，electronic 商品有 1 year warranty。",
    },
    "payment_billing": {
        "zh": [
            "订单 {order} 付款失败，为什么被重复扣款了？",
            "付款时提示支付失败，钱会不会退回来？",
            "订单 {order} 的账单金额怎么和我看到的不一样？",
        ],
        "en": [
            "My payment for order {order} failed. Why was I charged twice?",
            "The payment page said it failed. Will the money be returned?",
            "Why is the billing amount for order {order} different from what I saw?",
        ],
        "mixed": [
            "订单 {order} payment 失败了，为什么 double charge？",
            "我的 billing amount 好像不对，help check 一下。",
        ],
        "reply_zh": "您好，付款失败请勿重复支付，可等待 30 分钟后重试或联系客服；重复扣款将原路退回。",
        "reply_en": "If a payment fails, please do not pay twice. Wait 30 minutes and retry, or contact support. Duplicate charges are refunded.",
        "reply_mixed": "您好，payment 失败请不要重复支付，等 30 分钟后 retry 一下；double charge 会原路退回。",
    },
    "account_security": {
        "zh": [
            "我的账号登录不了，怎么重置密码？",
            "账号被锁定了怎么办？我收不到验证码。",
            "怎么修改绑定的手机号？",
        ],
        "en": [
            "I cannot log into my account. How do I reset my password?",
            "My account is locked and I cannot receive the verification code.",
            "How can I change the phone number linked to my account?",
        ],
        "mixed": [
            "我的 account 登录不了，怎么 reset password？",
            "account security 提醒是怎么回事？怎么改绑 mobile？",
        ],
        "reply_zh": "您好，忘记密码可在登录页点击忘记密码，通过绑定手机号验证后重置。客服不会索要短信验证码。",
        "reply_en": "Click Forgot Password on the login page and verify via your bound phone number. Support will never ask for your SMS code.",
        "reply_mixed": "您好，请在 login 页面点 forgot password，通过 binding phone 验证后 reset。客服不会要验证码。",
    },
    "complaint_escalation": {
        "zh": [
            "我要投诉你们的客服，已经第三次了，请转主管！",
            "客服态度太差，我要求经理给我回电！",
            "这个问题拖了一周都没解决，我要升级投诉。",
        ],
        "en": [
            "I want to complain about your support agent. This is the third time. Please transfer me to a supervisor!",
            "The agent was rude. I want a manager to call me back!",
            "This issue has been unresolved for a week. I want to escalate my complaint.",
        ],
        "mixed": [
            "我要 complaint，已经第三次了，please transfer 主管！",
            "你们的 service 太差了，I want to escalate 投诉。",
        ],
        "reply_zh": "非常抱歉给您带来不好的体验。我们已将您的情况升级至主管，将在 24 小时内与您联系。",
        "reply_en": "We are sorry for the experience. Your case has been escalated to a supervisor who will contact you within 24 hours.",
        "reply_mixed": "非常抱歉，我们已把 case escalate 给 supervisor，会在 24 小时内联系您。",
    },
}

CHANNELS = ["app", "web", "phone", "email"]


def _fmt_templates(template: str, order_id: str, product: str, num: int) -> str:
    return template.format(order=order_id, product=product, num=num)


def _base_record(i: int, rng: random.Random, language: str, intent: str) -> dict:
    order_id = f"ORD-{1001 + rng.randrange(12)}"
    product_zh, product_en = rng.choice(PRODUCTS)
    product = product_zh if language == "zh" else (product_en if language == "en" else product_zh + " " + product_en)
    group = TEMPLATES[intent]
    msg_tpl = rng.choice(group[language])
    reply_tpl = group["reply_" + language]
    num = rng.randrange(100000, 999999)
    message = _fmt_templates(msg_tpl, order_id, product, num)
    reply = _fmt_templates(reply_tpl, order_id, product, num)
    start = datetime(2026, 1, 1, 0, 0, 0)
    ts = start + timedelta(minutes=rng.randrange(0, 180 * 24 * 60))
    phone_last = f"{rng.randrange(0, 10000):04d}"
    email_letter = chr(97 + rng.randrange(26))
    return {
        "record_id": f"RAW-{i + 1:05d}",
        "conversation_id": f"CV-{i + 1:06d}",
        "created_at": ts.strftime("%Y-%m-%d %H:%M:%S"),
        "language": language,
        "intent": intent,
        "customer_message": message,
        "agent_reply": reply,
        "order_id": order_id,
        "product_name": product,
        "phone": f"138****{phone_last}",
        "email": f"{email_letter}***@example.com",
        "id_number": "110***********1234",
        "rating": str(rng.randint(1, 5)),
        "channel": rng.choice(CHANNELS),
    }


def generate(seed: int = SEED, total: int = TOTAL) -> tuple[list[dict], dict]:
    """Return (records, manifest) with deterministic injected defects."""
    rng = random.Random(seed)

    # Exact language mix: zh 60% / en 30% / mixed 10%.
    languages = ["zh"] * int(total * 0.60) + ["en"] * int(total * 0.30) + ["mixed"] * (total - int(total * 0.60) - int(total * 0.30))
    rng.shuffle(languages)
    intents = [INTENTS[i % len(INTENTS)] for i in range(total)]
    rng.shuffle(intents)

    records = [_base_record(i, rng, languages[i], intents[i]) for i in range(total)]

    # Disjoint defect blocks => anomaly rate = 1130/5200 = 21.73% (target 16%-22%).
    positions = list(range(total))
    rng.shuffle(positions)
    cursor = 0

    def take(n: int) -> list[int]:
        nonlocal cursor
        part = positions[cursor:cursor + n]
        cursor += n
        return part

    dup_exact = take(180)
    dup_near = take(60)
    missing = take(150)
    bad_ts = take(120)
    bad_intent = take(110)
    pii = take(250)
    ctrl = take(160)
    lang_mismatch = take(100)

    all_defect_idx = set(dup_exact + dup_near + missing + bad_ts + bad_intent + pii + ctrl + lang_mismatch)
    clean_sources = [i for i in range(total) if i not in all_defect_idx]

    # Exact duplicates: copy every business field but the record id.
    for i in dup_exact:
        src = rng.choice(clean_sources)
        src_rec = dict(records[src])
        src_rec["record_id"] = records[i]["record_id"]
        records[i] = src_rec

    # Near duplicates: same business payload with whitespace noise (cleaning normalizes it).
    for i in dup_near:
        src = rng.choice(clean_sources)
        src_rec = dict(records[src])
        src_rec["record_id"] = records[i]["record_id"]
        src_rec["customer_message"] = src_rec["customer_message"].replace(" ", "  ", 1)
        records[i] = src_rec

    for i in missing:
        records[i]["customer_message"] = ""

    bad_timestamps = ["2026-13-45 25:61:00", "not-a-date", "0000-00-00 00:00:00", "2026/02/30 99:99"]
    for i in bad_ts:
        records[i]["created_at"] = rng.choice(bad_timestamps)

    bad_intents = ["unknown_intent", "退款咨询", "lost", "UNKNOWN", "other", ""]
    for i in bad_intent:
        records[i]["intent"] = rng.choice(bad_intents[:4])

    for i in pii:
        phone = "138" + "".join(str(rng.randrange(10)) for _ in range(8))
        records[i]["phone"] = phone
        records[i]["email"] = f"user{rng.randrange(1000, 9999)}@example.com"
        records[i]["id_number"] = "4403011990" + "".join(str(rng.randrange(10)) for _ in range(8))
        # Keep 18 digits exactly: 10 + 8 = 18.

    for i in ctrl:
        records[i]["customer_message"] = "  " + records[i]["customer_message"] + "\u200b\u000b"

    for i in lang_mismatch:
        cur = records[i]["language"]
        records[i]["language"] = "en" if cur == "zh" else "zh" if cur == "en" else "en"

    manifest = {
        "seed": seed,
        "total": total,
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "language_distribution": {k: languages.count(k) for k in ("zh", "en", "mixed")},
        "intent_distribution": {k: intents.count(k) for k in INTENTS},
        "defect_block_counts": {
            "duplicate_exact": len(dup_exact), "duplicate_near": len(dup_near),
            "missing_required": len(missing), "invalid_timestamp": len(bad_ts),
            "invalid_intent": len(bad_intent), "pii_unmasked": len(pii),
            "control_or_whitespace": len(ctrl), "language_mismatch": len(lang_mismatch),
        },
        "defect_rows": len(all_defect_idx),
        "expected_anomaly_rate": round(len(all_defect_idx) / total, 4),
    }
    return records, manifest


def write_raw(records: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(records[0].keys())
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--total", type=int, default=TOTAL)
    parser.add_argument("--out", default=str(ARTIFACTS / "raw_dataset.csv"))
    args = parser.parse_args()
    records, manifest = generate(args.seed, args.total)
    write_raw(records, Path(args.out))
    manifest_path = ARTIFACTS / "raw_generation_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"generated {len(records)} raw records -> {args.out}")
    print(json.dumps(manifest, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())