"""Batch processing.  This is the interface Meridian's nightly batch job uses:

    python -m ledgerline.cli predict --input ../data/invoices/dev --reference ../data/reference \
        --output ../submission/predictions_dev.jsonl

See docs/OUTPUT_CONTRACT.md for the output format.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from . import db
from .parsing import format_quantity, parse_decimal
from .pipeline import process_document
from .reference import load_reference

SUPPORTED_SUFFIXES = {".txt", ".eml", ".json"}
MONEY_FIELDS = ["subtotal", "cgst", "sgst", "igst", "round_off", "total"]
TEXT_FIELDS = [
    "document_type",
    "supplier_name",
    "supplier_gstin",
    "invoice_number",
    "invoice_date",
    "currency",
    "bank_account",
    "ifsc",
    "po_number",
]


def _fmt_money(val) -> str:
    dec = parse_decimal(val)
    return f"{dec:.2f}" if dec is not None else "0.00"


def _fmt_line_item(item: dict) -> dict:
    return {
        "description": str(item.get("description") or ""),
        "quantity": format_quantity(item.get("quantity")),
        "unit_price": _fmt_money(item.get("unit_price")),
        "amount": _fmt_money(item.get("amount")),
    }


def to_contract(invoice: dict) -> dict:
    out: dict = {"document_id": invoice["document_id"]}
    out["document_type"] = invoice.get("document_type") or "invoice"
    out["supplier_name"] = invoice.get("supplier_name") or ""
    out["supplier_gstin"] = invoice.get("supplier_gstin")
    out["invoice_number"] = invoice.get("invoice_number") or ""
    out["invoice_date"] = invoice.get("invoice_date") or ""
    out["currency"] = invoice.get("currency") or "INR"
    for f in MONEY_FIELDS:
        out[f] = _fmt_money(invoice.get(f))
    out["bank_account"] = invoice.get("bank_account")
    out["ifsc"] = invoice.get("ifsc")
    out["po_number"] = invoice.get("po_number")
    out["line_items"] = [_fmt_line_item(i) for i in (invoice.get("line_items") or [])]
    out["needs_review"] = bool(invoice.get("needs_review", True))
    out["review_reasons"] = list(invoice.get("review_reasons") or [])
    out["required_approvals"] = int(invoice.get("required_approvals", 1))
    out["usage"] = invoice.get("usage") or {
        "llm_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_inr": 0.0,
        "latency_ms": 0,
    }
    if invoice.get("evidence"):
        out["evidence"] = invoice["evidence"]
    return out


def _fallback_contract(document_id: str) -> dict:
    return {
        "document_id": document_id,
        "document_type": "invoice",
        "supplier_name": "",
        "supplier_gstin": None,
        "invoice_number": "",
        "invoice_date": "",
        "currency": "INR",
        "subtotal": "0.00",
        "cgst": "0.00",
        "sgst": "0.00",
        "igst": "0.00",
        "round_off": "0.00",
        "total": "0.00",
        "bank_account": None,
        "ifsc": None,
        "po_number": None,
        "line_items": [],
        "needs_review": True,
        "review_reasons": ["processing_error"],
        "required_approvals": 1,
        "usage": {
            "llm_calls": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_inr": 0.0,
            "latency_ms": 0,
        },
        "evidence": {},
    }


def predict(args: argparse.Namespace) -> None:
    ref = load_reference(args.reference)
    db_path = args.db or str(Path(tempfile.mkdtemp(prefix="ledgerline-")) / "predict.db")
    conn = db.connect(db_path)
    documents = sorted(
        (p for p in Path(args.input).iterdir() if p.suffix in SUPPORTED_SUFFIXES),
        key=lambda p: p.stem,
    )
    written = 0
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as out:
        for path in documents:
            try:
                raw_text = path.read_text(encoding="utf-8")
                invoice = process_document(conn, ref, raw_text, path.stem, filename=path.name)
                record = to_contract(invoice)
            except Exception as exc:
                print(f"[error-routed-to-review] {path.name}: {exc}", file=sys.stderr)
                record = _fallback_contract(path.stem)
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
            written += 1
    print(f"wrote {written}/{len(documents)} predictions to {args.output}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="ledgerline")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("predict", help="process a folder of documents and write predictions.jsonl")
    p.add_argument("--input", required=True, help="folder containing .txt / .eml / .json documents")
    p.add_argument("--reference", default=None, help="folder with vendors.csv, paid_invoices.csv, buyer.json")
    p.add_argument("--output", required=True, help="where to write predictions (JSON Lines)")
    p.add_argument("--db", default=None, help="SQLite file to use (default: a fresh temporary database)")
    args = parser.parse_args(argv)
    if args.command == "predict":
        predict(args)


if __name__ == "__main__":
    main()
