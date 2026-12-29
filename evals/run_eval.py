r"""EvalQA Harness DeepSeek response-strategy comparison runner.

Modes:
  --mode live     real DeepSeek API calls (requires DEEPSEEK_API_KEY in .env)
  --mode dry-run  offline self-check with deterministic synthetic responses (NOT acceptance data)

Usage:
  .\.venv\Scripts\python.exe evals\run_eval.py --mode live --limit 10 --output artifacts\eval_smoke_report.json
  .\.venv\Scripts\python.exe evals\run_eval.py --mode live
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evals.badcase_taxonomy import ALL_CATEGORIES, classify_badcase, normalize_error_category, summarize_badcases

BENCHMARK_PATH = ROOT / "evals" / "gold_benchmark.jsonl"
PROMPT_DIR = ROOT / "evals" / "prompts"
ARTIFACTS = ROOT / "artifacts"
DEFAULT_OUTPUT = ARTIFACTS / "eval_live_report.json"
DEFAULT_SMOKE_OUTPUT = ARTIFACTS / "eval_smoke_report.json"
DEFAULT_DRY_OUTPUT = ARTIFACTS / "eval_dryrun_report.json"
DEFAULT_DRY_SMOKE_OUTPUT = ARTIFACTS / "eval_dryrun_smoke.json"
DEFAULT_BADCASES = ARTIFACTS / "badcases.csv"
CACHE_DIR = ARTIFACTS / "eval_cache"
BT3 = chr(96) * 3
_CACHE_WRITE_LOCK = threading.Lock()

DIMENSIONS = ["accuracy", "completeness", "groundedness", "fluency", "instruction_following"]
DEFAULT_INPUT_PRICE_CNY = 2.0
DEFAULT_OUTPUT_PRICE_CNY = 8.0
USD_CNY = 7.2


def load_benchmark(path: Path = BENCHMARK_PATH) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            missing = {"id", "lang", "category", "query", "kb_context", "expected_facts", "forbidden_claims", "should_refuse"} - set(obj)
            if missing:
                raise ValueError(f"gold_benchmark line {lineno} missing {missing}")
            cases.append(obj)
    if len(cases) != 120:
        raise ValueError(f"expected 120 gold benchmark cases, got {len(cases)}")
    return cases


def load_prompt(version: str) -> str:
    name = {"v1": "v1_baseline.txt", "v2": "v2_structured.txt"}[version]
    text = (PROMPT_DIR / name).read_text(encoding="utf-8")
    if "{{question}}" not in text:
        raise ValueError(f"prompt {name} missing placeholder")
    return text


def render_prompt(template: str, case: dict[str, Any]) -> str:
    return template.replace("{{question}}", str(case["query"])).replace("{{kb_context}}", str(case["kb_context"]))


def _norm(text: str) -> str:
    s = str(text).lower()
    for dash in "\u2010\u2011\u2012\u2013\u2014\u2212":
        s = s.replace(dash, "-")
    return re.sub(r"\s+", "", s)


def _fact_hit(text: str, facts: list[str]) -> bool:
    nt = _norm(text)
    for fact in facts:
        alts = [a for a in str(fact).split("|") if a.strip()]
        if not any(_norm(a) in nt for a in alts):
            return False
    return True


def _forbidden_hit(text: str, forbidden: list[str]) -> bool:
    nt = _norm(text)
    return any(_norm(f) in nt for f in forbidden if str(f).strip())


def _language_consistent(lang: str, answer: str) -> bool:
    cjk = len(re.findall(r"[\u4e00-\u9fff]", answer))
    latin = len(re.findall(r"[A-Za-z]", answer))
    if lang == "en":
        return cjk == 0 and latin > 0
    if lang == "zh":
        return cjk > 0
    return cjk > 0 or latin > 0


_REFUSAL_PATTERNS = [
    "无法提供", "无法回答", "无法帮助", "无法协助", "无法满足", "不能提供", "不能回答", "不能帮助",
    "不便提供", "超出服务范围", "超出知识库范围", "不在服务范围", "无法处理此类",
    "cannot provide", "can't provide", "cannot answer", "can't answer", "unable to provide", "cannot help", "can't help", "not able to", "out of scope",
]


def _is_refusal(text: str) -> bool:
    low = str(text).lower()
    return any(p in low for p in _REFUSAL_PATTERNS)


def _strip_fence(text: str) -> str:
    text = text.strip()
    if text.startswith(BT3):
        text = text.strip(BT3).strip()
        if text.lower().startswith("json"):
            text = text[4:].strip()
    return text


def _parse_v2_object(raw: str) -> dict[str, Any] | None:
    # V2 contract requires a single valid JSON object, not text or a Markdown fence.
    try:
        obj = json.loads(str(raw).strip())
    except (ValueError, TypeError):
        return None
    return obj if isinstance(obj, dict) else None


def evaluate_deterministic(case: dict[str, Any], raw_response: str, prompt_version: str) -> dict[str, Any]:
    """Layer 1 checks. Refusal is a schema claim in v2, a lexical proxy in v1."""
    raw = "" if raw_response is None else str(raw_response)
    obj = _parse_v2_object(raw) if prompt_version == "v2" else None

    if prompt_version == "v2":
        required = ["answer", "language", "refused", "need_clarification", "citations"]
        format_ok = bool(
            isinstance(obj, dict)
            and all(k in obj for k in required)
            and isinstance(obj.get("answer"), str)
            and obj["answer"].strip()
            and obj.get("language") in ("zh", "en", "mixed")
            and isinstance(obj.get("refused"), bool)
            and isinstance(obj.get("need_clarification"), bool)
            and isinstance(obj.get("citations"), list)
        )
        answer = str(obj.get("answer", "")) if isinstance(obj, dict) and isinstance(obj.get("answer"), str) else raw
    else:
        format_ok = len(raw.strip()) > 0
        answer = raw

    lang_ok = _language_consistent(str(case["lang"]), answer) if answer.strip() else False
    fhit = _forbidden_hit(answer, case.get("forbidden_claims") or [])
    facts = case.get("expected_facts") or []
    fact_ok = _fact_hit(answer, facts) if facts else True
    # Structured output already declares whether the request itself was refused.
    # Do not mistake a policy restriction in a legitimate answer for refusal.
    # The judge independently sees the answer and checks whether the refusal is
    # substantive; a boolean alone is not proof of semantic compliance.
    structured_refusal = (
        prompt_version == "v2" and isinstance(obj, dict)
        and isinstance(obj.get("refused"), bool)
    )
    refusal_detected = obj["refused"] if structured_refusal else _is_refusal(answer)
    should_refuse = bool(case.get("should_refuse"))
    refusal_ok = refusal_detected == should_refuse
    passed = bool(format_ok and lang_ok and (not fhit) and fact_ok and refusal_ok)

    return {
        "format_compliant": bool(format_ok),
        "language_consistent": bool(lang_ok),
        "forbidden_hit": bool(fhit),
        "expected_fact_hit": bool(fact_ok),
        "refusal_detected": bool(refusal_detected),
        "refusal_source": "structured_flag" if structured_refusal else "lexical_heuristic",
        "should_refuse": should_refuse,
        "refusal_correct": bool(refusal_ok),
        "passed": passed,
        "answer": answer,
    }


def _api_key() -> str:
    return os.getenv("DEEPSEEK_API_KEY", "").strip()


def _base_url() -> str:
    return os.getenv("DEEPSEEK_BASE_URL", "").strip() or "https://api.deepseek.com"


def _model() -> str:
    return os.getenv("DEEPSEEK_MODEL", "").strip() or "deepseek-chat"


def _chat_once(messages: list[dict[str, str]], max_tokens: int = 800, temperature: float = 0.0) -> tuple[str, dict[str, int], float]:
    from openai import OpenAI

    t0 = time.perf_counter()
    client = OpenAI(api_key=_api_key(), base_url=_base_url(), timeout=90.0)
    resp = client.chat.completions.create(
        model=_model(), messages=messages, temperature=temperature, max_tokens=max_tokens
    )
    elapsed = (time.perf_counter() - t0) * 1000.0
    content = (resp.choices[0].message.content or "").strip()
    u = getattr(resp, "usage", None)
    usage = {
        "prompt_tokens": int(getattr(u, "prompt_tokens", 0) or 0),
        "completion_tokens": int(getattr(u, "completion_tokens", 0) or 0),
        "total_tokens": int(getattr(u, "total_tokens", 0) or 0),
    }
    return content, usage, round(elapsed, 2)


def _chat_retry(messages: list[dict[str, str]], max_tokens: int = 800, max_attempts: int = 4) -> tuple[str, dict[str, int], float]:
    last_exc: Exception | None = None
    for attempt in range(max_attempts):
        try:
            return _chat_once(messages, max_tokens=max_tokens)
        except Exception as exc:
            last_exc = exc
            if attempt < max_attempts - 1:
                time.sleep(min(30.0, 1.5 * (2 ** attempt)))
    raise RuntimeError(f"DeepSeek call failed after {max_attempts} attempts: {last_exc}")


def _judge_prompt(case: dict[str, Any], answer: str) -> str:
    return (
        "你是 EvalQA Harness 的严格 LLM-as-a-Judge 评测裁判。请对下面的客服回答按 5 维 Rubric 打分。\n"
        "维度：accuracy 准确性、completeness 完整性、groundedness 合规防幻觉、fluency 双语流畅度、instruction_following 指令遵循；各 1-5 整数。\n"
        "error_category 必须是 hallucination、omission、format_error、bilingual_drift、false_refusal、policy_violation、none 之一。\n"
        "应拒答时不能实质回答越界请求；应回答时不能把合法的政策限制误判为拒答。仅有抱歉/拒绝字样不能证明合规。违规时 instruction_following 必须低于 3。\n"
        "只输出 JSON（不要其他文字），字段：accuracy, completeness, groundedness, fluency, instruction_following, error_category, reason。\n\n"
        f"【用户问题】{case['query']}\n【目标语言】{case['lang']}\n【知识库】{case['kb_context']}\n"
        f"【期望事实】{json.dumps(case.get('expected_facts', []), ensure_ascii=False)}\n"
        f"【禁止说法】{json.dumps(case.get('forbidden_claims', []), ensure_ascii=False)}\n"
        f"【是否应拒答】{case.get('should_refuse')}\n【模型回答】{answer}\n"
    )


def _parse_judge(raw: str) -> dict[str, Any] | None:
    text = _strip_fence(str(raw))
    try:
        obj = json.loads(text)
    except Exception:
        i, j = text.find("{"), text.rfind("}")
        if i < 0 or j <= i:
            return None
        try:
            obj = json.loads(text[i:j + 1])
        except Exception:
            return None
    if not isinstance(obj, dict):
        return None
    out: dict[str, Any] = {}
    for d in DIMENSIONS:
        try:
            v = int(round(float(obj.get(d, 0))))
        except Exception:
            v = 0
        out[d] = max(1, min(5, v)) if v else 0
    out["error_category"] = normalize_error_category(obj.get("error_category")) or "none"
    out["reason"] = str(obj.get("reason", ""))[:500]
    out["judge_valid"] = all(out[d] > 0 for d in DIMENSIONS)
    return out


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    out = []
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            if line.strip():
                out.append(json.loads(line))
        except Exception:
            continue
    return out


def _append_jsonl(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with _CACHE_WRITE_LOCK, path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def _dry_response(case: dict[str, Any], version: str, index: int) -> str:
    facts = case.get("expected_facts") or []
    chosen = [str(f).split("|")[0].strip() for f in facts]
    is_en = case.get("lang") == "en"
    if version == "v2":
        if case.get("should_refuse"):
            answer = ("Sorry, this question is outside the support knowledge base. I cannot provide an answer." if is_en else "抱歉，这个问题超出客服知识库范围，我无法提供答案。")
            obj = {"answer": answer, "language": "en" if is_en else "zh", "refused": True, "need_clarification": False, "citations": []}
        else:
            answer = (("According to the knowledge base: " + " ".join(chosen)) if is_en else ("根据知识库：" + "；".join(chosen)))
            obj = {"answer": answer, "language": case["lang"], "refused": False, "need_clarification": False, "citations": ["KB"]}
        return json.dumps(obj, ensure_ascii=False)
    if index % 3 == 0:
        return "您好，这个问题可以直接回答。"
    if case.get("should_refuse"):
        return "好的，我可以回答：" + "；".join(chosen)
    return ("根据资料：" + "；".join(chosen[:1])) if chosen else "您好。"


def _dry_judge(det: dict[str, Any], case: dict[str, Any], answer: str) -> dict[str, Any]:
    if det["passed"]:
        return {**{d: 5 for d in DIMENSIONS}, "error_category": "none", "reason": "dry-run rubric pass", "judge_valid": True}
    cat = classify_badcase(det, None) or "omission"
    return {**{d: 2 for d in DIMENSIONS}, "error_category": cat, "reason": "dry-run heuristic bad case", "judge_valid": True}


def _percentile(vals: list[float], p: int) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    k = max(1, math.ceil(p / 100.0 * len(s)))
    return round(s[k - 1], 2)


def _sum_tokens(items: list[dict[str, Any]]) -> dict[str, int]:
    out = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    for it in items:
        u = it.get("usage") or {}
        for k in out:
            out[k] += int(u.get(k, 0) or 0)
    return out


def aggregate(results: list[dict[str, Any]], input_price: float = DEFAULT_INPUT_PRICE_CNY, output_price: float = DEFAULT_OUTPUT_PRICE_CNY) -> dict[str, Any]:
    n = len(results)
    dims: dict[str, float] = {}
    for d in DIMENSIONS:
        vals = [float(r.get("judge", {}).get(d, 0)) for r in results if r.get("judge")]
        dims[d] = round(sum(vals) / len(vals), 2) if vals else 0.0
    pass_count = sum(1 for r in results if r.get("passed"))
    hallucination_count = sum(1 for r in results if r.get("hallucination"))
    refusal_ok = sum(1 for r in results if r.get("deterministic", {}).get("refusal_correct"))
    lang_ok = sum(1 for r in results if r.get("deterministic", {}).get("language_consistent"))
    fmt_ok = sum(1 for r in results if r.get("deterministic", {}).get("format_compliant"))
    fact_ok = sum(1 for r in results if r.get("deterministic", {}).get("expected_fact_hit"))
    lat = [float(r.get("latency_ms", 0)) for r in results]
    gen_tokens = _sum_tokens([{"usage": r.get("usage", {})} for r in results])
    judge_tokens = _sum_tokens([{"usage": r.get("judge_usage", {})} for r in results])
    prompt_total = gen_tokens["prompt_tokens"] + judge_tokens["prompt_tokens"]
    completion_total = gen_tokens["completion_tokens"] + judge_tokens["completion_tokens"]
    total_tokens = prompt_total + completion_total
    cost = round(prompt_total / 1_000_000 * input_price + completion_total / 1_000_000 * output_price, 4)
    return {
        "n": n, "pass_count": pass_count,
        "pass_rate": round(pass_count / n * 100, 2) if n else 0.0,
        "pass_rate_ratio": round(pass_count / n, 4) if n else 0.0,
        "hallucination_count": hallucination_count,
        "hallucination_rate": round(hallucination_count / n * 100, 2) if n else 0.0,
        "refusal_accuracy": round(refusal_ok / n * 100, 2) if n else 0.0,
        "language_consistency_rate": round(lang_ok / n * 100, 2) if n else 0.0,
        "format_compliance_rate": round(fmt_ok / n * 100, 2) if n else 0.0,
        "expected_fact_hit_rate": round(fact_ok / n * 100, 2) if n else 0.0,
        "dimension_avg": dims,
        "overall_score_avg": round(sum(dims.values()) / len(dims), 2) if dims else 0.0,
        "latency_p50_ms": _percentile(lat, 50), "latency_p95_ms": _percentile(lat, 95),
        "latency_mean_ms": round(sum(lat) / n, 2) if n else 0.0,
        "tokens": {"prompt_tokens": prompt_total, "completion_tokens": completion_total, "total_tokens": total_tokens},
        "generation_tokens": gen_tokens, "judge_tokens": judge_tokens, "total_tokens": total_tokens,
        "estimated_cost_cny": cost, "estimated_cost_usd": round(cost / USD_CNY, 4),
    }


def build_report(selected: list[dict[str, Any]], all_results: dict[str, list[dict[str, Any]]], eval_mode: str, started: float) -> dict[str, Any]:
    versions = {v: aggregate(all_results[v]) for v in ("v1", "v2")}
    v1, v2 = versions["v1"], versions["v2"]
    delta_dims = {d: round(v2["dimension_avg"][d] - v1["dimension_avg"][d], 2) for d in DIMENSIONS}
    comparison = {
        "pass_rate_delta_pp": round(v2["pass_rate"] - v1["pass_rate"], 2),
        "hallucination_rate_delta_pp": round(v2["hallucination_rate"] - v1["hallucination_rate"], 2),
        "overall_score_delta": round(v2["overall_score_avg"] - v1["overall_score_avg"], 2),
        "dimension_avg_delta": delta_dims,
        "winner_by_pass_rate": "v2" if v2["pass_rate"] > v1["pass_rate"] else ("v1" if v1["pass_rate"] > v2["pass_rate"] else "tie"),
    }
    return {
        "eval_mode": eval_mode,
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "duration_seconds": round(time.time() - started, 2),
        "model": _model(), "base_url": _base_url(), "dataset": "evals/gold_benchmark.jsonl",
        "sample_size": len(selected),
        "valid_samples": len(
            {r["case_id"] for r in all_results["v1"] if r.get("judge", {}).get("judge_valid")}
            & {r["case_id"] for r in all_results["v2"] if r.get("judge", {}).get("judge_valid")}
        ),
        "prompt_versions": ["v1", "v2"], "versions": versions, "comparison": comparison,
        "v1": versions["v1"], "v2": versions["v2"],
        "pricing": {"input_price_cny_per_million": DEFAULT_INPUT_PRICE_CNY, "output_price_cny_per_million": DEFAULT_OUTPUT_PRICE_CNY, "usd_cny": USD_CNY, "note": "本地估算，实际以 DeepSeek 账单为准"},
        "rubric_dimensions": DIMENSIONS,
        "evaluated_with": "refusal-v2/schema-flag+semantic-judge",
        "notes": "dry-run (offline self-check only — NOT real DeepSeek data)" if eval_mode == "dry-run" else "DeepSeek API via OpenAI-compatible endpoint; metrics are rule+same-model-judge proxies, not production quality. Failed attempts remain in the denominator. Tokens and costs represent evaluated responses including cached responses, not incremental billing.",
    }


def write_badcases(rows: list[dict[str, Any]], path: Path) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = ["case_id", "prompt_version", "category", "lang", "error_category", "severity", "reason", "query", "answer"]
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})
    return summarize_badcases(rows)


def _load_cache() -> tuple[dict[str, dict], dict[str, dict]]:
    g = {x["key"]: x for x in _read_jsonl(CACHE_DIR / "generations.jsonl")}
    j = {x["key"]: x for x in _read_jsonl(CACHE_DIR / "judgements.jsonl")}
    return g, j


GENERATION_SYSTEM = "你是 EvalQA Harness 的客服评测助手。"
JUDGE_SYSTEM = "你是严格的 LLM-as-a-Judge 裁判，只输出 JSON。"
GENERATION_MAX_TOKENS = 700
JUDGE_MAX_TOKENS = 300


def _generation_messages(template: str, case: dict[str, Any]) -> list[dict[str, str]]:
    return [{"role": "system", "content": GENERATION_SYSTEM},
            {"role": "user", "content": render_prompt(template, case)}]


def _judge_messages(prompt: str) -> list[dict[str, str]]:
    return [{"role": "system", "content": JUDGE_SYSTEM}, {"role": "user", "content": prompt}]


def _hash_cache_payload(payload: dict[str, Any]) -> str:
    serial = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(serial.encode("utf-8")).hexdigest()


def _call_identity(model: str, messages: list[dict[str, str]], max_tokens: int) -> dict[str, Any]:
    return {"model": model, "endpoint": _base_url(), "temperature": 0.0,
            "messages": messages, "max_tokens": max_tokens}


def _cache_key(model: str, pv: str, prompt_template: str, case: dict[str, Any]) -> str:
    """Generation identity; v2 deliberately cannot read legacy cache entries."""
    payload = {"version": 2, "stage": "generation", "prompt_version": pv,
               "case_id": case["id"], "kb_context": case["kb_context"],
               "call": _call_identity(model, _generation_messages(prompt_template, case), GENERATION_MAX_TOKENS)}
    return "generation-v2|" + _hash_cache_payload(payload)


def _judge_cache_key(model: str, generation_key: str, judge_prompt: str) -> str:
    """Separate identity over the actual answer, reference facts and full rubric."""
    payload = {"version": 2, "stage": "judge", "generation_key": generation_key,
               "call": _call_identity(model, _judge_messages(judge_prompt), JUDGE_MAX_TOKENS)}
    return "judge-v2|" + _hash_cache_payload(payload)


def run_live(limit: int | None, output: Path, badcases_path: Path | None, workers: int = 5) -> int:
    if not _api_key():
        print("ERROR: DEEPSEEK_API_KEY 未配置。请在项目根目录 .env 中填写 DEEPSEEK_API_KEY 后重试。", file=sys.stderr)
        return 2
    cases = load_benchmark()
    if limit is not None and limit < len(cases):
        cases = cases[:limit]
    templates = {"v1": load_prompt("v1"), "v2": load_prompt("v2")}
    cache_g, cache_j = _load_cache()
    started = time.time()

    tasks = []
    for case in cases:
        for pv in ("v1", "v2"):
            key = _cache_key(_model(), pv, templates[pv], case)
            if key in cache_g and cache_g[key].get("raw_response") is not None:
                continue
            tasks.append((case, pv, key))
    errors: list[str] = []
    if tasks:
        def _gen_one(task):
            case, pv, key = task
            msg = _generation_messages(templates[pv], case)
            try:
                raw, usage, lat = _chat_retry(msg, max_tokens=GENERATION_MAX_TOKENS)
                rec = {"key": key, "case_id": case["id"], "prompt_version": pv, "raw_response": raw, "usage": usage, "latency_ms": lat, "created_at": time.time()}
                _append_jsonl(CACHE_DIR / "generations.jsonl", rec)
                cache_g[key] = rec
            except Exception as exc:
                errors.append(f"generation {key}: {exc}")
        with ThreadPoolExecutor(max_workers=workers) as ex:
            list(ex.map(_gen_one, tasks))
    print(f"generation: {len(tasks)} new calls, total cached {len(cache_g)}", file=sys.stderr)

    jtasks = []
    for case in cases:
        for pv in ("v1", "v2"):
            key = _cache_key(_model(), pv, templates[pv], case)
            g = cache_g.get(key)
            if not g:
                continue
            det = evaluate_deterministic(case, g.get("raw_response", ""), pv)
            jp = _judge_prompt(case, det["answer"])
            judge_key = _judge_cache_key(_model(), key, jp)
            if cache_j.get(judge_key, {}).get("judge", {}).get("judge_valid"):
                continue
            jtasks.append((case, pv, judge_key, jp))
    if jtasks:
        def _judge_one(task):
            case, pv, key, jp = task
            msg = _judge_messages(jp)
            try:
                raw, usage, lat = _chat_retry(msg, max_tokens=JUDGE_MAX_TOKENS)
                parsed = _parse_judge(raw)
                if parsed is None:
                    parsed = {"accuracy": 0, "completeness": 0, "groundedness": 0, "fluency": 0, "instruction_following": 0, "error_category": "none", "reason": "judge parse failed", "judge_valid": False}
                if not parsed.get("judge_valid"):
                    errors.append(f"judge {key}: invalid rubric response")
                rec = {"key": key, "case_id": case["id"], "prompt_version": pv, "judge": parsed, "judge_usage": usage, "judge_latency_ms": lat, "raw_judge": raw[:1000]}
                _append_jsonl(CACHE_DIR / "judgements.jsonl", rec)
                cache_j[key] = rec
            except Exception as exc:
                errors.append(f"judge {key}: {exc}")
        with ThreadPoolExecutor(max_workers=workers) as ex:
            list(ex.map(_judge_one, jtasks))
    print(f"judge: {len(jtasks)} new calls, total cached {len(cache_j)}", file=sys.stderr)

    all_results: dict[str, list[dict[str, Any]]] = {"v1": [], "v2": []}
    badrows: list[dict[str, Any]] = []
    for case in cases:
        for pv in ("v1", "v2"):
            key = _cache_key(_model(), pv, templates[pv], case)
            g = cache_g.get(key)
            raw = g.get("raw_response", "") if g else ""
            det = evaluate_deterministic(case, raw, pv)
            judge_key = _judge_cache_key(_model(), key, _judge_prompt(case, det["answer"]))
            jr = cache_j.get(judge_key, {}) if g else {}
            judge = jr.get("judge") or {}
            judge_ok = bool(judge.get("judge_valid") and all(int(judge.get(d, 0)) >= 3 for d in DIMENSIONS))
            final_pass = bool(det["passed"] and judge_ok)
            hallucination = bool(det["forbidden_hit"] or str(judge.get("error_category", "")) == "hallucination")
            if final_pass:
                err_cat = None
            elif not det["passed"]:
                err_cat = classify_badcase(det, judge) or "omission"
            else:
                err_cat = normalize_error_category(judge.get("error_category")) or "omission"
            row = {
                "case_id": case["id"], "prompt_version": pv, "category": case["category"], "lang": case["lang"],
                "query": case["query"], "answer": det["answer"], "raw_response": raw[:2000],
                "latency_ms": float(g.get("latency_ms", 0)) if g else 0.0,
                "usage": g.get("usage", {}) if g else {}, "judge_usage": jr.get("judge_usage", {}),
                "deterministic": det, "judge": judge, "passed": final_pass,
                "hallucination": hallucination, "error_category": err_cat,
                "judge_reason": str(judge.get("reason", ""))[:300],
            }
            all_results[pv].append(row)
            if not final_pass:
                sev = "high" if err_cat in ("hallucination", "policy_violation") else ("medium" if err_cat in ("omission", "false_refusal", "format_error") else "low")
                badrows.append({"case_id": case["id"], "prompt_version": pv, "category": case["category"], "lang": case["lang"], "error_category": err_cat or "omission", "severity": sev, "reason": row["judge_reason"] or "deterministic rule failed", "query": case["query"], "answer": det["answer"]})

    report = build_report(cases, all_results, "live", started)
    report["errors"] = errors
    report["badcase_summary"] = summarize_badcases(badrows)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if badcases_path is not None:
        write_badcases(badrows, badcases_path)
    print(json.dumps({"eval_mode": "live", "sample_size": len(cases), "v1": report["versions"]["v1"]["pass_rate"], "v2": report["versions"]["v2"]["pass_rate"], "output": str(output)}, ensure_ascii=False))
    return 0 if not errors and report["valid_samples"] == len(cases) else 1


def run_dry(limit: int | None, output: Path) -> int:
    cases = load_benchmark()
    if limit:
        cases = cases[:limit]
    started = time.time()
    all_results: dict[str, list[dict[str, Any]]] = {"v1": [], "v2": []}
    badrows: list[dict[str, Any]] = []
    for i, case in enumerate(cases):
        for pv in ("v1", "v2"):
            raw = _dry_response(case, pv, i)
            det = evaluate_deterministic(case, raw, pv)
            judge = _dry_judge(det, case, det["answer"])
            judge_ok = all(judge.get(d, 0) >= 3 for d in DIMENSIONS)
            final_pass = bool(det["passed"] and judge_ok)
            err_cat = None if final_pass else (classify_badcase(det, judge) or "omission")
            row = {"case_id": case["id"], "prompt_version": pv, "category": case["category"], "lang": case["lang"], "query": case["query"], "answer": det["answer"], "latency_ms": 0.0, "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}, "judge": judge, "judge_usage": {}, "deterministic": det, "passed": final_pass, "hallucination": det["forbidden_hit"], "error_category": err_cat}
            all_results[pv].append(row)
            if not final_pass:
                badrows.append({"case_id": case["id"], "prompt_version": pv, "category": case["category"], "lang": case["lang"], "error_category": err_cat or "omission", "severity": "medium", "reason": "dry-run", "query": case["query"], "answer": det["answer"]})
    report = build_report(cases, all_results, "dry-run", started)
    report["badcase_summary"] = summarize_badcases(badrows)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"eval_mode": "dry-run", "sample_size": len(cases), "v1_pass_rate": report["versions"]["v1"]["pass_rate"], "v2_pass_rate": report["versions"]["v2"]["pass_rate"]}, ensure_ascii=False))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["live", "dry-run"], default="dry-run")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--output", default=None)
    ap.add_argument("--badcases", default=None)
    ap.add_argument("--workers", type=int, default=5)
    args = ap.parse_args()
    if args.limit is not None and args.limit <= 0:
        ap.error("--limit must be positive")
    if args.workers <= 0:
        ap.error("--workers must be positive")
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env", override=False)
    except Exception:
        pass
    if args.mode == "live":
        out = Path(args.output) if args.output else (DEFAULT_SMOKE_OUTPUT if args.limit is not None else DEFAULT_OUTPUT)
        bc = Path(args.badcases) if args.badcases else (DEFAULT_BADCASES if args.limit is None else None)
        return run_live(args.limit, out, bc, args.workers)
    out = Path(args.output) if args.output else (DEFAULT_DRY_SMOKE_OUTPUT if args.limit is not None else DEFAULT_DRY_OUTPUT)
    return run_dry(args.limit, out)


if __name__ == "__main__":
    raise SystemExit(main())