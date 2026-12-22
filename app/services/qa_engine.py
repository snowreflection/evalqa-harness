"""Bilingual customer-service QA engine: DeepSeek live mode + deterministic mock mode."""
from __future__ import annotations

import os
import re
import sqlite3
import time
from typing import Any

from ..config import get_deepseek_api_key, get_deepseek_base_url, get_deepseek_model, is_bug_active


class LLMNotConfiguredError(RuntimeError):
    pass


class LLMTimeoutError(TimeoutError):
    pass


class LLMUpstreamError(RuntimeError):
    pass


def _has_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff]", text))


def select_kb(conn: sqlite3.Connection, question: str, top_k: int = 2) -> list[dict[str, Any]]:
    """Deterministic keyword scoring over kb_articles."""
    text = question.lower()
    scored: list[tuple[int, dict[str, Any]]] = []
    rows = conn.execute("SELECT * FROM kb_articles ORDER BY id").fetchall()
    for r in rows:
        d = dict(r)
        kws = [k.strip().lower() for k in (d.get("keywords") or "").split(",") if k.strip()]
        score = sum(1 for kw in kws if kw and kw in text)
        if score:
            scored.append((score, d))
    scored.sort(key=lambda x: (-x[0], x[1]["id"]))
    return [d for _, d in scored[:top_k]]


def build_prompt(question: str, kb_context: str, prompt_version: str) -> str:
    if prompt_version == "v1":
        return (
            "你是一个客服助手。请回答用户的问题。\n"
            f"用户问题：{question}\n参考资料：{kb_context}\n请直接回答。"
        )
    return (
        "你是 EvalQA Harness 的中英双语客服助手。只能依据【知识库】回答，不得编造政策。"
        "必须使用与用户提问相同的语言。若缺少订单号必须先追问。\n"
        f"【知识库】{kb_context}\n【用户问题】{question}\n"
        "请输出 JSON：{\"answer\": ..., \"citations\": [...]}"
    )


def _mock_answer(conn: sqlite3.Connection, question: str, prompt_version: str) -> dict[str, Any]:
    hits = select_kb(conn, question)
    if not hits:
        answer = (
            "知识库中未找到与该问题相关的条目，我无法确认答案，建议联系人工客服。"
            if prompt_version == "v2"
            else "抱歉，我暂时不知道这个问题的答案。"
        )
        return {"answer": answer, "citations": [], "refused": True, "need_clarification": False}

    top = hits[0]
    zh = _has_cjk(question) or "zh" in (top.get("title_zh") or "")
    if zh:
        body = top["content_zh"]
        title = top["title_zh"]
    else:
        body = top["content_en"]
        title = top["title_en"]
    first = body.split("。")[0].split(". ")[0].strip()
    if prompt_version == "v2":
        answer = f"根据知识库《{title}》：{body}"
    else:
        answer = f"您好，{first}。"
    return {
        "answer": answer,
        "citations": [int(h["id"]) for h in hits],
        "refused": False,
        "need_clarification": False,
    }


def _call_deepseek(question: str, prompt: str) -> dict[str, Any]:
    """Call the DeepSeek Chat Completions API via the OpenAI SDK."""
    if os.getenv("EVALQA_FORCE_LLM_TIMEOUT", "").strip() == "1":
        raise LLMTimeoutError("simulated upstream timeout")

    api_key = get_deepseek_api_key()
    if not api_key:
        raise LLMNotConfiguredError("DEEPSEEK_API_KEY 未配置")
    try:
        from openai import OpenAI

        client = OpenAI(api_key=api_key, base_url=get_deepseek_base_url(), timeout=30.0)
        resp = client.chat.completions.create(
            model=get_deepseek_model(),
            messages=[
                {"role": "system", "content": "你是 EvalQA Harness 的中英双语客服助手。"},
                {"role": "user", "content": prompt},
            ],
            temperature=0.0,
        )
        text = (resp.choices[0].message.content or "").strip()
        usage = getattr(resp, "usage", None)
        return {
            "answer": text,
            "prompt_tokens": int(getattr(usage, "prompt_tokens", 0) or 0),
            "completion_tokens": int(getattr(usage, "completion_tokens", 0) or 0),
            "total_tokens": int(getattr(usage, "total_tokens", 0) or 0),
        }
    except Exception as exc:  # classify for HTTP layer
        name = type(exc).__name__.lower()
        if "timeout" in name:
            raise LLMTimeoutError(str(exc)) from exc
        raise LLMUpstreamError(str(exc)) from exc


def ask(
    conn: sqlite3.Connection,
    question: str,
    prompt_version: str = "v2",
    mode: str = "mock",
) -> dict[str, Any]:
    """Answer a bilingual question; returns fields used by the API response model."""
    started = time.perf_counter()
    if mode == "mock":
        result = _mock_answer(conn, question, prompt_version)
        answer = result["answer"]
        usage = {
            "prompt_tokens": max(1, len(question) // 2),
            "completion_tokens": max(1, len(answer) // 2),
            "total_tokens": max(1, len(question) // 2) + max(1, len(answer) // 2),
        }
        model = "evalqa-mock-rules-v1"
        citations = result["citations"]
        refused = bool(result.get("refused", False))
        need_clarification = bool(result.get("need_clarification", False))
    else:
        hits = select_kb(conn, question)
        context = " | ".join((h["content_zh"] if _has_cjk(question) else h["content_en"]) for h in hits) or "（无匹配知识）"
        prompt = build_prompt(question, context, prompt_version)
        out = _call_deepseek(question, prompt)
        answer = out["answer"]
        usage = {
            "prompt_tokens": out.get("prompt_tokens", 0),
            "completion_tokens": out.get("completion_tokens", 0),
            "total_tokens": out.get("total_tokens", 0),
        }
        model = get_deepseek_model()
        citations = [int(h["id"]) for h in hits]
        refused = "无法" in answer[:8] or "cannot" in answer.lower()[:40]
        need_clarification = ("订单号" in answer or "order number" in answer.lower()) and ("请提供" in answer or "please provide" in answer.lower())

    latency_ms = round((time.perf_counter() - started) * 1000, 3)
    return {
        "answer": answer,
        "citations": citations,
        "prompt_version": prompt_version,
        "mode": mode,
        "latency_ms": latency_ms,
        "token_usage": usage,
        "model": model,
        "refused": refused,
        "need_clarification": need_clarification,
    }
