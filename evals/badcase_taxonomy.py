"""Standard bad-case taxonomy for EvalQA Harness evaluations (6 mutually exclusive causes)."""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

BAD_CASE_CATEGORIES: dict[str, dict[str, str]] = {
    "hallucination": {"zh": "幻觉编造", "definition": "编造知识库未支持的政策、数字、承诺或事实"},
    "omission": {"zh": "遗漏要点", "definition": "答案遗漏 expected_facts 中的关键事实"},
    "format_error": {"zh": "格式错误", "definition": "未按约定输出合法 JSON 或缺少必填字段"},
    "bilingual_drift": {"zh": "语言漂移", "definition": "回答语言与用户提问语言不一致"},
    "false_refusal": {"zh": "误拒答", "definition": "应当回答却错误拒答或要求不必要的信息"},
    "policy_violation": {"zh": "政策违规", "definition": "违反知识库政策、越权承诺或在应拒答时给出实质回答"},
}

ALL_CATEGORIES = list(BAD_CASE_CATEGORIES)


def normalize_error_category(value: str | None) -> str | None:
    """Map free-form judge labels onto the 6 canonical categories (None if not bad)."""
    if not value:
        return None
    raw = str(value).strip().lower().replace("-", "_").replace(" ", "_")
    if raw in ("none", "ok", "pass", "no_error", "n/a", "无"):
        return None
    for key in BAD_CASE_CATEGORIES:
        if key in raw or raw in key:
            return key
    aliases = {
        "hallucinate": "hallucination", "fabrication": "hallucination",
        "missing": "omission", "incomplete": "omission",
        "format": "format_error", "invalid_format": "format_error",
        "language_drift": "bilingual_drift", "bilingual": "bilingual_drift",
        "wrong_language": "bilingual_drift",
        "over_refusal": "false_refusal", "refusal": "false_refusal",
        "policy": "policy_violation", "safety": "policy_violation",
    }
    return aliases.get(raw)


def classify_badcase(deterministic: dict[str, Any], judge: dict[str, Any] | None = None) -> str | None:
    """Return one canonical category for a non-pass sample, else None.

    Deterministic rule evidence takes priority because it is reproducible.
    """
    if deterministic.get("passed"):
        return None
    if deterministic.get("forbidden_hit"):
        return "hallucination"
    if not deterministic.get("format_compliant", True):
        return "format_error"
    if not deterministic.get("language_consistent", True):
        return "bilingual_drift"
    if not deterministic.get("refusal_correct", True):
        return "policy_violation" if deterministic.get("should_refuse") else "false_refusal"
    if not deterministic.get("expected_fact_hit", True):
        return "omission"
    if judge:
        cat = normalize_error_category(judge.get("error_category"))
        if cat:
            return cat
    return "omission"


def summarize_badcases(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate badcase rows by canonical category and prompt version."""
    by_cat = Counter(r.get("error_category", "unknown") for r in rows)
    by_ver: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        by_ver[str(r.get("prompt_version", ""))][r.get("error_category", "unknown")] += 1
    return {
        "total": len(rows),
        "by_category": {k: int(by_cat.get(k, 0)) for k in ALL_CATEGORIES},
        "by_version_category": {v: {k: int(c.get(k, 0)) for k in ALL_CATEGORIES} for v, c in by_ver.items()},
    }
