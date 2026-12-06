"""Comprehensive evaluation of Ledgerline on the labelled dev set.
Usage (from backend/):  python eval/run_eval.py
"""
from __future__ import annotations

import json
import math
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ledgerline import db  # noqa: E402
from ledgerline.cli import to_contract  # noqa: E402
from ledgerline.config import get_settings  # noqa: E402
from ledgerline.pipeline import process_document  # noqa: E402
from ledgerline.reference import load_reference  # noqa: E402

STARTER_FIELDS = [
    "document_type", "supplier_name", "supplier_gstin", "invoice_number", "invoice_date", "currency",
    "subtotal", "cgst", "sgst", "igst", "total", "po_number",
]

ALL_EXTRACTED_FIELDS = [
    "document_type", "supplier_name", "supplier_gstin", "invoice_number", "invoice_date", "currency",
    "subtotal", "cgst", "sgst", "igst", "round_off", "total", "bank_account", "ifsc", "po_number",
]


def _norm(value) -> str:
    if value is None:
        return ""
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return str(value).strip().lower()


def _percentile(vals: list[float], pct: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, math.ceil((pct / 100.0) * len(s)) - 1))
    return float(s[idx])


def main() -> None:
    settings = get_settings()
    ref = load_reference()
    conn = db.connect(str(Path(tempfile.mkdtemp()) / "eval.db"))
    with open(settings.data_dir / "ground_truth" / "dev.jsonl", encoding="utf-8") as f:
        rows = [json.loads(line) for line in f]

    starter_correct = starter_total = 0
    all_field_correct = all_field_total = 0
    missed_reviews = 0
    false_alarms = 0
    exact_reasons_match = 0
    approvals_match = 0
    evidence_valid_spans = 0
    evidence_total_spans = 0
    costs_inr: list[float] = []
    latencies_ms: list[float] = []

    for row in rows:
        doc_id = row["document_id"]
        exp = row["expected"]
        path = settings.data_dir / "invoices" / "dev" / row["filename"]
        raw_text = path.read_text(encoding="utf-8")
        got_raw = process_document(conn, ref, raw_text, doc_id, filename=row["filename"])
        got = to_contract(got_raw)

        for field in STARTER_FIELDS:
            starter_total += 1
            if _norm(got.get(field)) == _norm(exp.get(field)):
                starter_correct += 1
            else:
                print(f"  [mismatch] {doc_id}.{field}: got={got.get(field)!r} vs exp={exp.get(field)!r}")

        for field in ALL_EXTRACTED_FIELDS:
            all_field_total += 1
            all_field_correct += _norm(got.get(field)) == _norm(exp.get(field))

        if exp["needs_review"] and not got["needs_review"]:
            missed_reviews += 1
        if not exp["needs_review"] and got["needs_review"]:
            false_alarms += 1
        if set(got["review_reasons"]) == set(exp["review_reasons"]):
            exact_reasons_match += 1
        if got["required_approvals"] == exp["required_approvals"]:
            approvals_match += 1

        for _f, span in (got.get("evidence") or {}).items():
            evidence_total_spans += 1
            if raw_text[span["start"] : span["end"]] == span["text"]:
                evidence_valid_spans += 1

        costs_inr.append(got["usage"]["cost_inr"])
        latencies_ms.append(got["usage"]["latency_ms"])

    n = len(rows)
    print(f"Field accuracy (12 starter fields): {starter_correct}/{starter_total} = {starter_correct / starter_total:.1%}")
    print(f"Field accuracy (all 15 fields):     {all_field_correct}/{all_field_total} = {all_field_correct / all_field_total:.1%}")
    print(f"Missed reviews (needed -> ready):   {missed_reviews}/{sum(1 for r in rows if r['expected']['needs_review'])}")
    print(f"Unnecessary reviews (ready -> rev): {false_alarms}/{sum(1 for r in rows if not r['expected']['needs_review'])}")
    print(f"Exact review_reasons match:         {exact_reasons_match}/{n} = {exact_reasons_match / n:.1%}")
    print(f"Required approvals match:           {approvals_match}/{n} = {approvals_match / n:.1%}")
    print(f"Evidence slice fidelity:            {evidence_valid_spans}/{evidence_total_spans}")
    print(f"Avg cost per document (INR):        INR {sum(costs_inr) / n:.4f} (total INR {sum(costs_inr):.4f})")
    print(f"Latency p50 / p95 (seconds):        {_percentile(latencies_ms, 50)/1000:.2f}s / {_percentile(latencies_ms, 95)/1000:.2f}s")


if __name__ == "__main__":
    main()
