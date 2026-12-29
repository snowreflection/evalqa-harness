"""Recalculate legacy aggregate token totals without rerunning model requests.

Only the documented 2x aggregation defect is eligible. Historical pass rates,
judgements, bad cases, latencies and run timestamps are left untouched.
The input/output token components are retained in the original report.
"""
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts"
REVISION = {
    "kind": "historical_token_aggregation_correction",
    "source_commit": "81c38f38a7a2d6b617b2323b6de79a425055621d",
    "method": "total_tokens = prompt_tokens + completion_tokens",
    "live_rerun": False,
    "evaluation_rules": "legacy; pass rates and badcases not recomputed",
    "correction_date": "2026-12-29",
}


def fix_total(section: dict) -> None:
    tokens = section["tokens"]
    corrected = int(tokens["prompt_tokens"]) + int(tokens["completion_tokens"])
    # Reject unexpected discrepancies rather than conceal or silently "repair" them.
    for old in (tokens["total_tokens"], section["total_tokens"]):
        if old not in (corrected, corrected * 2):
            raise ValueError(f"Unexpected token total {old}; expected {corrected} or {corrected * 2}")
    tokens["total_tokens"] = corrected
    section["total_tokens"] = corrected


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    for name in ("eval_live_report.json", "eval_smoke_report.json"):
        path = ARTIFACTS / name
        data = load(path)
        if data.get("evaluated_with") not in (None, "legacy-refusal-heuristic"):
            raise ValueError("Refusing to relabel a newly evaluated report as historical")
        for version in ("v1", "v2"):
            fix_total(data["versions"][version])
            if version in data:
                fix_total(data[version])
                assert data[version] == data["versions"][version]
        data["report_revision"] = REVISION.copy()
        data["evaluated_with"] = "legacy-refusal-heuristic"
        write(path, data)

    path = ARTIFACTS / "run_summary.json"
    data = load(path)
    for version in ("v1", "v2"):
        fix_total(data["evals"][version])
    data["evals"]["report_revision"] = REVISION.copy()
    data["evals"]["evaluated_with"] = "legacy-refusal-heuristic"
    write(path, data)


if __name__ == "__main__":
    main()
