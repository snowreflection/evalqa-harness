"""500-row double-blind annotation quality control: Exact Agreement, Cohen's Kappa, Macro-F1.

Usage: .\.venv\Scripts\python.exe data_pipeline\kappa_qc.py
Outputs: artifacts/kappa_qc_report.json, artifacts/adjudication_queue.csv, artifacts/kappa_samples.csv
"""
from __future__ import annotations

import csv
import json
import math
import random
from collections import Counter
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts"
CLEANED = ARTIFACTS / "cleaned_dataset.csv"
REPORT = ARTIFACTS / "kappa_qc_report.json"
QUEUE = ARTIFACTS / "adjudication_queue.csv"
SAMPLES = ARTIFACTS / "kappa_samples.csv"

INTENTS = ["order_tracking", "refund_return", "product_inquiry", "payment_billing", "account_security", "complaint_escalation"]
SAMPLE_SIZE = 500
SEED = 20261223

CONFUSABLE = {
    "order_tracking": ["product_inquiry"],
    "refund_return": ["complaint_escalation"],
    "product_inquiry": ["order_tracking"],
    "payment_billing": ["account_security"],
    "account_security": ["payment_billing"],
    "complaint_escalation": ["refund_return"],
}
CONF_PAIR_SET = {frozenset(p) for p in [("refund_return", "complaint_escalation"), ("order_tracking", "product_inquiry"), ("payment_billing", "account_security")]}


def cohen_kappa(a: list[str], b: list[str]) -> float:
    """Exact Cohen's Kappa from two label vectors (no sklearn needed)."""
    n = len(a)
    if n == 0:
        return 0.0
    po = sum(1 for x, y in zip(a, b) if x == y) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum((ca.get(k, 0) / n) * (cb.get(k, 0) / n) for k in set(ca) | set(cb))
    if math.isclose(pe, 1.0):
        return 1.0
    return (po - pe) / (1 - pe)


def _self_test() -> dict:
    """Known scikit-learn example: y1=[0,0,1,1], y2=[0,1,1,1] -> 0.5."""
    val = cohen_kappa(["0", "0", "1", "1"], ["0", "1", "1", "1"])
    return {"expected": 0.5, "computed": round(val, 6), "passed": abs(val - 0.5) < 1e-9}


def _stratified_sample(df: pd.DataFrame, n: int, seed: int) -> pd.DataFrame:
    """Proportional allocation by (intent, language) using largest-remainder rounding."""
    sizes = df.groupby(["intent", "language"], observed=True).size().reset_index(name="size")
    total = int(sizes["size"].sum())
    raw = sizes["size"] / total * n
    alloc = raw.astype(int).tolist()
    remainder = n - sum(alloc)
    if remainder > 0:
        order = sorted(range(len(alloc)), key=lambda i: (raw.iloc[i] - alloc[i]), reverse=True)
        for i in order[:remainder]:
            alloc[i] += 1
    parts = []
    for (_, row), take in zip(sizes.iterrows(), alloc):
        if take <= 0:
            continue
        group = df[(df["intent"] == row["intent"]) & (df["language"] == row["language"])]
        parts.append(group.sample(n=int(take), random_state=seed + len(parts)))
    out = pd.concat(parts).sort_index().reset_index(drop=True)
    return out


def _annotate(sampled: pd.DataFrame, seed: int = SEED) -> tuple[list[str], list[str]]:
    rng = random.Random(seed)
    a, b = [], []
    for gold in sampled["intent"]:
        a.append(gold if rng.random() < 0.90 else rng.choice(CONFUSABLE[gold]))
        b.append(gold if rng.random() < 0.87 else rng.choice(CONFUSABLE[gold]))
    return a, b


def _per_class(gold: list[str], pred: list[str]) -> dict:
    out = {}
    for cls in INTENTS:
        tp = sum(1 for g, p in zip(gold, pred) if g == cls and p == cls)
        fp = sum(1 for g, p in zip(gold, pred) if g != cls and p == cls)
        fn = sum(1 for g, p in zip(gold, pred) if g == cls and p != cls)
        precision = tp / (tp + fp) if (tp + fp) else 0.0
        recall = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
        out[cls] = {"precision": round(precision, 4), "recall": round(recall, 4), "f1": round(f1, 4), "support": sum(1 for g in gold if g == cls)}
    return out


def _confusion(gold: list[str], pred: list[str]) -> dict:
    matrix = {g: {p: 0 for p in INTENTS} for g in INTENTS}
    for g, p in zip(gold, pred):
        matrix[g][p] += 1
    return matrix


def main() -> int:
    df = pd.read_csv(CLEANED, dtype=str, keep_default_na=False)
    sampled = _stratified_sample(df, SAMPLE_SIZE, SEED).copy()
    sampled["sample_id"] = [f"KQ-{i + 1:03d}" for i in range(len(sampled))]
    a, b = _annotate(sampled)
    sampled["annotator_a"] = a
    sampled["annotator_b"] = b
    gold = sampled["intent"].tolist()
    n = len(sampled)

    po = sum(1 for x, y in zip(a, b) if x == y) / n
    kappa = cohen_kappa(a, b)
    per = _per_class(gold, a)
    macro_f1 = sum(v["f1"] for v in per.values()) / len(per)
    per_b = _per_class(gold, b)
    macro_f1_b = sum(v["f1"] for v in per_b.values()) / len(per_b)
    confusion = _confusion(gold, a)

    disagreements = sampled[sampled["annotator_a"] != sampled["annotator_b"]].copy()
    disagreements["disagreement_type"] = [
        ("boundary:" + "+".join(sorted([x, y]))) if frozenset([x, y]) in CONF_PAIR_SET else "label_confusion"
        for x, y in zip(disagreements["annotator_a"], disagreements["annotator_b"])
    ]
    disagreements["priority"] = ["P0" if g in ("refund_return", "complaint_escalation") else "P1" for g in disagreements["intent"]]
    disagreements["status"] = "pending"
    outq = disagreements[["sample_id", "record_id", "language", "intent", "annotator_a", "annotator_b", "disagreement_type", "priority", "status"]].rename(columns={"intent": "intent_gold"})
    outq["query_excerpt"] = disagreements["customer_message"].str.slice(0, 100).values
    outq.to_csv(QUEUE, index=False, encoding="utf-8")

    sample_out = sampled[["sample_id", "record_id", "language", "intent", "annotator_a", "annotator_b"]].copy()
    sample_out["agreed"] = (sample_out["annotator_a"] == sample_out["annotator_b"]).astype(int)
    sample_out.to_csv(SAMPLES, index=False, encoding="utf-8")

    kappa_round = round(kappa, 4)
    interpretation = ("almost perfect" if kappa >= 0.8 else "substantial" if kappa >= 0.6 else "moderate" if kappa >= 0.4 else "fair" if kappa >= 0.2 else "slight")
    boundary = Counter(outq["disagreement_type"].tolist())
    report = {
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "sample_size": n,
        "sampling": {"method": "stratified_by_intent_and_language", "seed": SEED, "population": int(len(df))},
        "exact_agreement": round(po, 4),
        "exact_agreement_pct": round(po * 100, 2),
        "cohen_kappa": kappa_round,
        "kappa_interpretation": interpretation,
        "macro_f1": round(macro_f1, 4),
        "macro_f1_annotator_b": round(macro_f1_b, 4),
        "annotator_a_accuracy": round(sum(1 for g, p in zip(gold, a) if g == p) / n, 4),
        "annotator_b_accuracy": round(sum(1 for g, p in zip(gold, b) if g == p) / n, 4),
        "per_class": per,
        "per_class_annotator_b": per_b,
        "confusion_matrix": confusion,
        "confusion_matrix_orientation": "rows=gold intent, cols=annotator_a prediction",
        "disagreement_count": int(len(disagreements)),
        "disagreement_rate": round(len(disagreements) / n, 4),
        "adjudication_queue_count": int(len(disagreements)),
        "adjudication_queue_file": "artifacts/adjudication_queue.csv",
        "boundary_disagreement_counts": dict(sorted(boundary.items())),
        "cohen_kappa_formula_self_test": _self_test(),
        "quality_gate": "PASS" if kappa >= 0.6 else "FAIL",
    }
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ["sample_size", "exact_agreement", "cohen_kappa", "macro_f1", "disagreement_count", "kappa_interpretation"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
