"""Process one document end to end: extract -> normalise -> check -> route -> persist."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict

from . import db
from .config import POLICY_VERSION, PROMPT_VERSION, get_flags
from .extraction import compute_evidence, extract, mask_sensitive_text
from .llm.pricing import cost_usd
from .models import Invoice, LineItem
from .parsing import parse_amount, parse_date
from .reference import ReferenceData
from .validation import compute_required_approvals, find_vendor, run_checks


def normalize(data: dict, ref: ReferenceData | None = None) -> Invoice:
    currency = (data.get("currency") or "INR").strip().upper()
    supplier_name = data.get("supplier_name")
    supplier_gstin = data.get("supplier_gstin")
    if isinstance(supplier_gstin, str):
        supplier_gstin = supplier_gstin.strip().upper() or None

    # Determine date format: US vendors print MM/DD/YYYY (dayfirst=False); Indian vendors DD/MM/YYYY
    dayfirst = True
    if ref is not None:
        vendor = find_vendor(ref, supplier_name=supplier_name, supplier_gstin=supplier_gstin, currency=currency)
        if vendor and (vendor.get("country") or "").upper() == "US":
            dayfirst = False
    elif currency == "USD" and not supplier_gstin:
        dayfirst = False

    items = [
        LineItem(
            description=str(item.get("description", "")).strip(),
            quantity=parse_amount(item.get("quantity")),
            unit_price=parse_amount(item.get("unit_price")),
            amount=parse_amount(item.get("amount")) or 0.0,
        )
        for item in data.get("line_items") or []
    ]
    doc_type = (data.get("document_type") or "invoice").strip().lower()
    if doc_type not in {"invoice", "credit_note"}:
        doc_type = "invoice"

    return Invoice(
        document_type=doc_type,
        supplier_name=supplier_name.strip() if isinstance(supplier_name, str) else supplier_name,
        supplier_gstin=supplier_gstin,
        invoice_number=str(data["invoice_number"]).strip() if data.get("invoice_number") else None,
        invoice_date=parse_date(data.get("invoice_date"), dayfirst=dayfirst),
        currency=currency,
        subtotal=parse_amount(data.get("subtotal")),
        cgst=parse_amount(data.get("cgst")) or 0.0,
        sgst=parse_amount(data.get("sgst")) or 0.0,
        igst=parse_amount(data.get("igst")) or 0.0,
        round_off=parse_amount(data.get("round_off")) or 0.0,
        total=parse_amount(data.get("total")),
        bank_account=str(data["bank_account"]).strip() if data.get("bank_account") else None,
        ifsc=str(data["ifsc"]).strip().upper() if data.get("ifsc") else None,
        po_number=str(data["po_number"]).strip() if data.get("po_number") else None,
        notes=data.get("notes"),
        line_items=items,
    )


def _persist_failed_document(
    conn: sqlite3.Connection,
    raw_text: str,
    document_id: str,
    org_id: str,
    filename: str | None,
    error_msg: str,
) -> dict:
    """AP Policy §3 & OUTPUT_CONTRACT.md: Never skip a document. Route to review with processing_error."""
    reasons = ["processing_error"]
    cur = conn.execute(
        """INSERT INTO invoices (org_id, document_id, filename, raw_text, document_type, supplier_name,
               supplier_gstin, invoice_number, invoice_date, currency, subtotal, cgst, sgst, igst, round_off,
               total, bank_account, ifsc, po_number, notes, line_items_json, warnings_json, needs_review,
               review_reasons_json, required_approvals, evidence_json, status)
           VALUES (?, ?, ?, ?, 'invoice', NULL, NULL, NULL, NULL, 'INR', 0.0, 0.0, 0.0, 0.0, 0.0,
               0.0, NULL, NULL, NULL, ?, '[]', ?, 1, ?, 1, '{}', 'needs_review')""",
        (org_id, document_id, filename, raw_text, f"Processing error: {error_msg}", json.dumps(reasons), json.dumps(reasons)),
    )
    conn.commit()
    return db.get_invoice(conn, cur.lastrowid)


def process_document(
    conn: sqlite3.Connection,
    ref: ReferenceData,
    raw_text: str,
    document_id: str,
    org_id: str = "meridian",
    filename: str | None = None,
) -> dict:
    try:
        data, responses = extract(raw_text, ref)
        inv = normalize(data, ref)
    except Exception as exc:
        return _persist_failed_document(conn, raw_text, document_id, org_id, filename, str(exc))

    flags = get_flags()
    review_reasons = run_checks(conn, ref, inv, raw_text=raw_text, flags=flags)
    warnings = list(review_reasons)
    needs_review = len(review_reasons) > 0
    required_approvals = compute_required_approvals(inv)
    status = "needs_review" if needs_review else "ready_for_approval"

    evidence_payload = {
        "supplier_name": inv.supplier_name,
        "supplier_gstin": inv.supplier_gstin,
        "invoice_number": inv.invoice_number,
        "invoice_date": inv.invoice_date.isoformat() if inv.invoice_date else None,
        "subtotal": inv.subtotal,
        "cgst": inv.cgst,
        "sgst": inv.sgst,
        "igst": inv.igst,
        "round_off": inv.round_off,
        "total": inv.total,
        "bank_account": inv.bank_account,
        "ifsc": inv.ifsc,
        "po_number": inv.po_number,
    }
    evidence = compute_evidence(raw_text, evidence_payload)
    masked_doc, _ = mask_sensitive_text(raw_text)

    cur = conn.execute(
        """INSERT INTO invoices (org_id, document_id, filename, raw_text, document_type, supplier_name,
               supplier_gstin, invoice_number, invoice_date, currency, subtotal, cgst, sgst, igst, round_off,
               total, bank_account, ifsc, po_number, notes, line_items_json, warnings_json, needs_review,
               review_reasons_json, required_approvals, evidence_json, status)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            org_id, document_id, filename, raw_text, inv.document_type, inv.supplier_name, inv.supplier_gstin,
            inv.invoice_number, inv.invoice_date.isoformat() if inv.invoice_date else None, inv.currency,
            inv.subtotal, inv.cgst, inv.sgst, inv.igst, inv.round_off, inv.total, inv.bank_account, inv.ifsc,
            inv.po_number, inv.notes, json.dumps([asdict(i) for i in inv.line_items]), json.dumps(warnings),
            int(needs_review), json.dumps(review_reasons), required_approvals, json.dumps(evidence), status,
        ),
    )
    invoice_id = cur.lastrowid
    for r in responses:
        conn.execute(
            "INSERT INTO llm_calls (invoice_id, document_id, model, prompt_version, policy_version, "
            "masked_prompt, raw_response, input_tokens, output_tokens, cost_usd, latency_ms) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                invoice_id,
                document_id,
                r.model,
                PROMPT_VERSION,
                POLICY_VERSION,
                masked_doc,
                r.text,
                r.input_tokens,
                r.output_tokens,
                cost_usd(r.model, r.input_tokens, r.output_tokens),
                r.latency_ms,
            ),
        )
    conn.commit()
    return db.get_invoice(conn, invoice_id)
