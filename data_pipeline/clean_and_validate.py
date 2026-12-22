"""Pandas based cleaning + validation pipeline for the 5,200-row bilingual raw dataset.

Usage: .\.venv\Scripts\python.exe data_pipeline\clean_and_validate.py
Outputs: artifacts/cleaned_dataset.csv, artifacts/quarantine.csv,
         artifacts/data_qc_report.json, artifacts/cleaned_dataset.db
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
import time
import unicodedata
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts"
RAW_PATH = ARTIFACTS / "raw_dataset.csv"
CLEANED_PATH = ARTIFACTS / "cleaned_dataset.csv"
QUARANTINE_PATH = ARTIFACTS / "quarantine.csv"
REPORT_PATH = ARTIFACTS / "data_qc_report.json"
SQLITE_PATH = ARTIFACTS / "cleaned_dataset.db"

INTENTS = ["order_tracking", "refund_return", "product_inquiry", "payment_billing", "account_security", "complaint_escalation"]
REQUIRED_COLUMNS = ["created_at", "language", "intent", "customer_message", "agent_reply"]

PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
ID_RE = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
CONTROL_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u2028-\u202e\ufeff]")


def normalize_text(value: object) -> str:
    """Trim, NFKC normalize, remove zero-width/control chars, collapse whitespace."""
    s = unicodedata.normalize("NFKC", str(value))
    s = CONTROL_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def detect_language(text: object) -> str:
    """Heuristic language detector used to repair mismatched language labels."""
    s = str(text)
    cjk = len(re.findall(r"[\u4e00-\u9fff]", s))
    latin = len(re.findall(r"[A-Za-z]", s))
    if cjk == 0:
        return "en"
    ratio = cjk / (cjk + latin) if (cjk + latin) else 0.0
    if latin >= 8 and ratio < 0.75:
        return "mixed"
    return "zh"


def mask_phone(value: object) -> str:
    s = str(value).strip()
    digits = re.sub(r"\D", "", s)
    if len(digits) >= 11:
        return digits[:3] + "****" + digits[-4:]
    return "***"


def mask_email(value: object) -> str:
    s = str(value).strip()
    if "@" in s and "*" not in s:
        local, _, dom = s.partition("@")
        return (local[:1] or "*") + "***@" + dom
    return s


def mask_id(value: object) -> str:
    s = str(value).strip()
    if len(s) >= 10 and "*" not in s:
        return s[:3] + "*" * (len(s) - 7) + s[-4:]
    return s


def _has_control_or_edge_ws(series: pd.Series) -> pd.Series:
    return series.map(lambda x: bool(CONTROL_RE.search(str(x)))) | (series.str.strip() != series)


def compute_defect_flags(df: pd.DataFrame) -> dict[str, pd.Series]:
    """All detection rules operate on raw text and return boolean Series."""
    msg = df["customer_message"].astype(str)
    phone_hit = df["phone"].astype(str).str.match(PHONE_RE)
    email_hit = df["email"].astype(str).str.contains("@", regex=False) & ~df["email"].astype(str).str.contains("*", regex=False)
    id_hit = df["id_number"].astype(str).str.match(ID_RE)
    pii = phone_hit | email_hit | id_hit

    missing = df[REQUIRED_COLUMNS].astype(str).apply(lambda c: c.str.strip() == "").any(axis=1)
    invalid_ts = pd.to_datetime(df["created_at"], errors="coerce").isna()
    invalid_intent = ~df["intent"].isin(INTENTS)
    ctrl = _has_control_or_edge_ws(msg)
    lang_mismatch = msg.str.len().gt(0) & msg.map(detect_language).ne(df["language"].astype(str))
    duplicate = df["conversation_id"].astype(str).duplicated(keep="first")
    return {
        "duplicate": duplicate,
        "missing_required": missing,
        "invalid_timestamp": invalid_ts,
        "invalid_intent": invalid_intent,
        "pii_unmasked": pii,
        "control_or_whitespace": ctrl,
        "language_mismatch": lang_mismatch,
    }


def _write_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8", quoting=csv.QUOTE_MINIMAL)


def _write_sqlite(clean: pd.DataFrame, path: Path) -> None:
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(str(path))
    try:
        clean.to_sql("cleaned_records", conn, if_exists="replace", index=False)
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_cleaned_record ON cleaned_records(record_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS ix_cleaned_intent ON cleaned_records(intent)")
        conn.commit()
    finally:
        conn.close()


def run(raw_path: Path = RAW_PATH, out_dir: Path = ARTIFACTS) -> dict:
    started = time.perf_counter()
    df_raw = pd.read_csv(raw_path, dtype=str, keep_default_na=False)
    raw_total = int(len(df_raw))

    before_flags = compute_defect_flags(df_raw)
    counts = {k: int(v.sum()) for k, v in before_flags.items()}
    union_before = pd.Series(False, index=df_raw.index)
    for v in before_flags.values():
        union_before = union_before | v
    anomaly_before_n = int(union_before.sum())

    work = df_raw.copy()
    # 1) text normalization (also repairs control chars and edge whitespace)
    work["customer_message"] = work["customer_message"].map(normalize_text)
    work["agent_reply"] = work["agent_reply"].map(normalize_text)

    # 2) dedupe by business key conversation_id (covers exact + near duplicate rows)
    dup_mask = work["conversation_id"].duplicated(keep="first")
    duplicate_removed = int(dup_mask.sum())
    work = work.loc[~dup_mask].reset_index(drop=True)

    # 3) quarantine unfixable rows: missing required / corrupt timestamp / invalid intent
    missing_now = work[REQUIRED_COLUMNS].astype(str).apply(lambda c: c.str.strip() == "").any(axis=1)
    invalid_ts_now = pd.to_datetime(work["created_at"], errors="coerce").isna()
    invalid_intent_now = ~work["intent"].isin(INTENTS)
    quarantine_mask = missing_now | invalid_ts_now | invalid_intent_now
    quarantine = work.loc[quarantine_mask].copy()
    reasons = []
    for idx, row in quarantine.iterrows():
        r = []
        if bool(missing_now.loc[idx]):
            r.append("missing_required")
        if bool(invalid_ts_now.loc[idx]):
            r.append("invalid_timestamp")
        if bool(invalid_intent_now.loc[idx]):
            r.append("invalid_intent")
        reasons.append(";".join(r))
    quarantine["quarantine_reasons"] = reasons
    quarantine_count = int(len(quarantine))
    _write_csv(quarantine, out_dir / "quarantine.csv")

    clean = work.loc[~quarantine_mask].copy().reset_index(drop=True)

    # 4) PII masking on remaining rows
    pii_before = (clean["phone"].astype(str).str.match(PHONE_RE) | (
        clean["email"].astype(str).str.contains("@", regex=False) & ~clean["email"].astype(str).str.contains("*", regex=False)
    ) | clean["id_number"].astype(str).str.match(ID_RE))
    pii_masked_count = int(pii_before.sum())
    pii_field_count = 0
    for idx in clean.index[pii_before]:
        before_phone, before_email, before_id = clean.at[idx, "phone"], clean.at[idx, "email"], clean.at[idx, "id_number"]
        clean.at[idx, "phone"] = mask_phone(before_phone)
        clean.at[idx, "email"] = mask_email(before_email)
        clean.at[idx, "id_number"] = mask_id(before_id)
        pii_field_count += int(str(before_phone) != str(clean.at[idx, "phone"])) + int(str(before_email) != str(clean.at[idx, "email"])) + int(str(before_id) != str(clean.at[idx, "id_number"]))

    # 5) repair language labels from text content
    detected = clean["customer_message"].map(detect_language)
    lang_fix_mask = detected.ne(clean["language"])
    language_repaired = int(lang_fix_mask.sum())
    clean.loc[lang_fix_mask, "language"] = detected[lang_fix_mask]

    # 6) post-clean validation: no residual detectable defects
    after_flags = compute_defect_flags(clean)
    after_counts = {k: int(v.sum()) for k, v in after_flags.items()}
    residual = sum(after_counts.values())
    if residual:
        # Do not silently claim a clean dataset if the pipeline missed something.
        raise AssertionError(f"post-clean validation found residual defects: {after_counts}")

    clean["data_quality_status"] = "clean"
    _write_csv(clean, out_dir / "cleaned_dataset.csv")
    _write_sqlite(clean, out_dir / "cleaned_dataset.db")

    elapsed = max(time.perf_counter() - started, 1e-6)
    report = {
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "pipeline_version": "1.0.0",
        "raw_file": "artifacts/raw_dataset.csv",
        "cleaned_file": "artifacts/cleaned_dataset.csv",
        "quarantine_file": "artifacts/quarantine.csv",
        "raw_total": raw_total,
        "cleaned_count": int(len(clean)),
        "cleaned_total": int(len(clean)),
        "quarantined_count": quarantine_count,
        "duplicate_count": duplicate_removed,
        "defect_detection_counts": counts,
        "defect_detection_total": int(sum(counts.values())),
        "anomaly_rate_before": round(anomaly_before_n / raw_total * 100, 2),
        "anomaly_rate_after": round(residual / max(len(clean), 1) * 100, 2),
        "anomaly_rate_before_fraction": round(anomaly_before_n / raw_total, 4),
        "anomaly_rate_after_fraction": 0.0,
        "anomaly_before_rows": anomaly_before_n,
        "anomaly_after_rows": residual,
        "pii_masked_count": pii_masked_count,
        "pii_masked_field_count": pii_field_count,
        "repaired_count": int(language_repaired + counts["control_or_whitespace"]),
        "repaired_breakdown": {"language_mismatch": language_repaired, "control_or_whitespace": counts["control_or_whitespace"]},
        "language_repaired_count": language_repaired,
        "validation_errors_after": residual,
        "elapsed_seconds": round(elapsed, 4),
        "elapsed_ms": round(elapsed * 1000, 2),
        "throughput_rows_per_sec": round(raw_total / elapsed, 1),
        "language_distribution_after": clean["language"].value_counts().to_dict(),
        "intent_distribution_after": clean["intent"].value_counts().to_dict(),
        "after_defect_counts": after_counts,
    }
    (out_dir / "data_qc_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw", default=str(RAW_PATH))
    parser.add_argument("--out-dir", default=str(ARTIFACTS))
    args = parser.parse_args()
    run(Path(args.raw), Path(args.out_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())