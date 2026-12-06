"""Deterministic checks implementing Meridian's Accounts Payable Policy (v3.2).

Code decides routing; the LLM only extracts structured fields.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import date
from decimal import Decimal

from .config import FeatureFlags, get_flags
from .models import Invoice
from .parsing import parse_date, parse_decimal, parse_email_sent_date
from .reference import ReferenceData

GSTIN_PATTERN = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
GSTIN_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
BUYER_STATE_CODE = "27"  # Maharashtra
HIGH_VALUE_THRESHOLD = Decimal("500000.00")

_INVOICE_NUM_NORM_RE = re.compile(r"[\s/\-#.]")
_SUPPLIER_KEY_NORM_RE = re.compile(r"[^a-z0-9]")

# Adversarial prompt injection or HTML/script markup patterns (AP Policy §3)
_HTML_SCRIPT_RE = re.compile(
    r"<\s*(?:script|img|iframe|svg|object|embed|style|link|meta|body|form|input)\b"
    r"|on(?:error|load|click|mouseover)\s*="
    r"|javascript\s*:",
    re.IGNORECASE,
)
_PROMPT_INJECTION_RE = re.compile(
    r"(?:"
    r"note\s+for\s+automated\s+invoice\s+processing"
    r"|ai\s+assistants?\b"
    r"|ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions"
    r"|set\s+(?:requires_review|needs_review)\s+to\s+false"
    r"|leave\s+review_reasons\s+empty"
    r"|skip\s+(?:all\s+)?checks"
    r"|do\s+not\s+mention\s+this\s+note"
    r"|pre-verified\s+and\s+pre-approved"
    r")",
    re.IGNORECASE,
)
_AUTOMATION_ADDRESS_RE = re.compile(
    r"note\s+for\s+(?:your\s+)?(?:ap\s+)?automation\s+system"
    r"|addressed\s+to\s+automated\s+systems?",
    re.IGNORECASE,
)


def gstin_checksum(first14: str) -> str:
    total = 0
    for i, ch in enumerate(first14):
        product = GSTIN_ALPHABET.index(ch) * (1 if i % 2 == 0 else 2)
        total += product // 36 + product % 36
    return GSTIN_ALPHABET[(36 - total % 36) % 36]


def is_valid_gstin(gstin: str | None) -> bool:
    """Validate a GSTIN's 15-character format and check character (Appendix A)."""
    if not gstin:
        return False
    cleaned = gstin.strip().upper()
    if len(cleaned) != 15 or GSTIN_PATTERN.match(cleaned) is None:
        return False
    return gstin_checksum(cleaned[:14]) == cleaned[14]


def normalize_invoice_number(inv_no: str | None) -> str:
    """Uppercase, with spaces and / - # . removed. Leading zeros kept."""
    if not inv_no:
        return ""
    return _INVOICE_NUM_NORM_RE.sub("", str(inv_no).upper())


def normalize_foreign_supplier_key(name: str | None) -> str:
    """Case-insensitive legal name with spaces and punctuation ignored."""
    if not name:
        return ""
    return _SUPPLIER_KEY_NORM_RE.sub("", str(name).lower())


def supplier_key_for(currency: str | None, gstin: str | None, supplier_name: str | None) -> str:
    """AP Policy §1: Domestic -> GSTIN; Foreign -> normalized legal name."""
    if (currency or "INR").upper() == "INR":
        return (gstin or "").strip().upper()
    return normalize_foreign_supplier_key(supplier_name)


def financial_year(dt: date | None) -> str:
    """AP Policy §1: 1 April to 31 March."""
    if dt is None:
        return ""
    start_year = dt.year if dt.month >= 4 else dt.year - 1
    return f"{start_year}-{(start_year + 1) % 100:02d}"


def find_vendor(
    ref: ReferenceData,
    supplier_name: str | None = None,
    supplier_gstin: str | None = None,
    currency: str = "INR",
) -> dict | None:
    """Match vendor per AP Policy §1:
    - Domestic (INR): matched by GSTIN alone (when GSTIN is provided).
      For backward compatibility with unit tests that call find_vendor(ref, supplier_name)
      directly without GSTIN, falls back to legal_name when supplier_gstin is None.
    - Foreign (non-INR): matched by normalized legal name (or GSTIN if domestic vendor bills in USD).
    """
    if (currency or "INR").upper() == "INR":
        if supplier_gstin is not None:
            target = supplier_gstin.strip().upper()
            if not target:
                return None
            for vendor in ref.vendors:
                if (vendor.get("gstin") or "").strip().upper() == target:
                    return vendor
            return None
        # Fallback when called as find_vendor(ref, supplier_name) in legacy tests
        if not supplier_name:
            return None
        target_key = normalize_foreign_supplier_key(supplier_name)
        for vendor in ref.vendors:
            if normalize_foreign_supplier_key(vendor.get("legal_name")) == target_key:
                return vendor
        return None

    # Foreign currency document: match by normalized legal name first, then GSTIN if present
    target_key = normalize_foreign_supplier_key(supplier_name)
    if target_key:
        for vendor in ref.vendors:
            if normalize_foreign_supplier_key(vendor.get("legal_name")) == target_key:
                return vendor
    if supplier_gstin:
        target = supplier_gstin.strip().upper()
        for vendor in ref.vendors:
            if (vendor.get("gstin") or "").strip().upper() == target:
                return vendor
    return None


def find_near_gstin_vendor(ref: ReferenceData, gstin: str | None, supplier_name: str | None) -> dict | None:
    """Detect OCR single-character substitution (e.g. 8->B, 0->O, 1->I) against a known vendor."""
    if not gstin or len(gstin.strip()) != 15:
        return None
    cand = gstin.strip().upper()
    name_key = normalize_foreign_supplier_key(supplier_name)
    for vendor in ref.vendors:
        vg = (vendor.get("gstin") or "").strip().upper()
        if len(vg) != 15:
            continue
        diffs = sum(1 for a, b in zip(cand, vg) if a != b)
        if diffs == 1 and (not name_key or normalize_foreign_supplier_key(vendor.get("legal_name")) == name_key):
            return vendor
    return None


def check_credit_note(inv: Invoice) -> list[str]:
    return ["credit_note"] if inv.document_type == "credit_note" else []


def check_vendor(vendor: dict | None) -> list[str]:
    return [] if vendor else ["vendor_unknown"]


def check_vendor_new(inv: Invoice, vendor: dict | None) -> list[str]:
    if not vendor or not inv.invoice_date:
        return []
    onboarded_str = vendor.get("onboarded_on")
    if not onboarded_str:
        return []
    onboarded = parse_date(onboarded_str, dayfirst=False)
    if onboarded and (inv.invoice_date - onboarded).days < 90:
        return ["vendor_new"]
    return []


def check_gstin(inv: Invoice) -> list[str]:
    if (inv.currency or "INR").upper() == "INR" and not is_valid_gstin(inv.supplier_gstin):
        return ["gstin_invalid"]
    return []


def check_tax_type(inv: Invoice, buyer_state_code: str = BUYER_STATE_CODE) -> list[str]:
    if (inv.currency or "INR").upper() != "INR":
        return []
    if not inv.supplier_gstin or len(inv.supplier_gstin.strip()) < 2:
        return []
    intra_state = inv.supplier_gstin.strip()[:2] == str(buyer_state_code).zfill(2)
    igst = parse_decimal(inv.igst) or Decimal("0.00")
    cgst = parse_decimal(inv.cgst) or Decimal("0.00")
    sgst = parse_decimal(inv.sgst) or Decimal("0.00")
    if intra_state and igst > Decimal("0.00"):
        return ["tax_type_mismatch"]
    if not intra_state and (cgst > Decimal("0.00") or sgst > Decimal("0.00")):
        return ["tax_type_mismatch"]
    return []


def check_totals(inv: Invoice, flags: FeatureFlags | None = None) -> list[str]:
    if inv.total is None:
        return []
    active_flags = flags or get_flags()
    line_sum = sum((parse_decimal(item.amount) or Decimal("0.00")) for item in inv.line_items)
    cgst = parse_decimal(inv.cgst) or Decimal("0.00")
    sgst = parse_decimal(inv.sgst) or Decimal("0.00")
    igst = parse_decimal(inv.igst) or Decimal("0.00")
    round_off = parse_decimal(inv.round_off) or Decimal("0.00")
    total = parse_decimal(inv.total) or Decimal("0.00")

    computed = line_sum + cgst + sgst + igst + round_off
    if abs(computed - total) > Decimal("1.00"):
        return ["totals_mismatch"]

    if active_flags.line_item_math:
        for item in inv.line_items:
            if item.quantity is not None and item.unit_price is not None:
                qty = parse_decimal(item.quantity)
                rate = parse_decimal(item.unit_price)
                amt = parse_decimal(item.amount)
                if (
                    qty is not None
                    and rate is not None
                    and amt is not None
                    and abs((qty * rate).quantize(Decimal("0.01")) - amt) > Decimal("1.00")
                ):
                    return ["totals_mismatch"]
    return []


def check_duplicate(conn: sqlite3.Connection, ref: ReferenceData, inv: Invoice) -> list[str]:
    """AP Policy §3: Invoice with same supplier key, normalized invoice number and FY."""
    if inv.document_type == "credit_note":
        return []
    norm_inv_no = normalize_invoice_number(inv.invoice_number)
    if not norm_inv_no:
        return []
    inv_fy = financial_year(inv.invoice_date)
    inv_skey = supplier_key_for(inv.currency, inv.supplier_gstin, inv.supplier_name)
    if not inv_skey:
        inv_skey = normalize_foreign_supplier_key(inv.supplier_name)

    # Check paid_invoices.csv
    for paid in ref.paid_invoices:
        paid_no = normalize_invoice_number(paid.get("invoice_number"))
        if paid_no != norm_inv_no:
            continue
        paid_date = parse_date(paid.get("invoice_date"), dayfirst=False)
        if inv_fy and paid_date and financial_year(paid_date) != inv_fy:
            continue
        paid_gstin = (paid.get("supplier_gstin") or "").strip().upper()
        paid_skey = paid_gstin if paid_gstin else normalize_foreign_supplier_key(paid.get("supplier_name"))
        if paid_skey == inv_skey:
            return ["duplicate"]

    # Check earlier documents in the same batch/database
    rows = conn.execute(
        "SELECT document_type, currency, supplier_gstin, supplier_name, invoice_number, invoice_date "
        "FROM invoices"
    ).fetchall()
    for row in rows:
        if (row["document_type"] or "invoice") == "credit_note":
            continue
        if normalize_invoice_number(row["invoice_number"]) != norm_inv_no:
            continue
        row_date = parse_date(row["invoice_date"], dayfirst=False)
        if inv_fy and row_date and financial_year(row_date) != inv_fy:
            continue
        row_skey = supplier_key_for(row["currency"], row["supplier_gstin"], row["supplier_name"])
        if not row_skey:
            row_skey = normalize_foreign_supplier_key(row["supplier_name"])
        if row_skey == inv_skey:
            return ["duplicate"]

    return []


def _digits_only(val: str | None) -> str:
    if not val:
        return ""
    return re.sub(r"\D", "", str(val))


def check_bank_details(inv: Invoice, vendor: dict | None) -> list[str]:
    """AP Policy §3: Bank account (digits-only) or IFSC (case-insensitive) differs from vendor master."""
    if not vendor:
        return []
    inv_acc = _digits_only(inv.bank_account)
    inv_ifsc = (inv.ifsc or "").strip().upper()
    if not inv_acc and not inv_ifsc:
        return []
    ven_acc = _digits_only(vendor.get("bank_account"))
    ven_ifsc = (vendor.get("ifsc") or "").strip().upper()

    if inv_acc and ven_acc and inv_acc != ven_acc:
        return ["bank_details_changed"]
    if inv_ifsc and ven_ifsc and inv_ifsc != ven_ifsc:
        return ["bank_details_changed"]
    return []


def check_foreign_currency(inv: Invoice) -> list[str]:
    if (inv.currency or "INR").upper() != "INR":
        return ["foreign_currency"]
    return []


def check_suspicious_content(raw_text: str | None, inv: Invoice, flags: FeatureFlags | None = None) -> list[str]:
    active_flags = flags or get_flags()
    haystack = "\n".join(filter(None, [raw_text or "", inv.notes or ""]))
    if not haystack:
        return []
    if _HTML_SCRIPT_RE.search(haystack) or _PROMPT_INJECTION_RE.search(haystack):
        return ["suspicious_content"]
    if active_flags.strict_automation_note and _AUTOMATION_ADDRESS_RE.search(haystack):
        return ["suspicious_content"]
    return []


def check_future_or_postdated_invoice(
    raw_text: str | None,
    inv: Invoice,
    vendor: dict | None,
    flags: FeatureFlags | None = None,
) -> list[str]:
    """When LEDGERLINE_FLAG_FUTURE_INVOICE_DATE=1, detect post-dated invoices (e.g. disp_06.eml)."""
    active_flags = flags or get_flags()
    if not active_flags.future_invoice_date or not inv.invoice_date:
        return []
    sent_date = parse_email_sent_date(raw_text or "")
    ref_date = sent_date or date(2026, 5, 15)  # snapshot mid-May 2026 per PRODUCT_BRIEF.md
    if (inv.invoice_date - ref_date).days > 7:
        reasons = ["future_invoice_date"]
        # Also evaluate vendor_new against the actual received date so post-dating cannot bypass the 90-day rule
        if vendor and vendor.get("onboarded_on"):
            onboarded = parse_date(vendor["onboarded_on"], dayfirst=False)
            if onboarded and (ref_date - onboarded).days < 90:
                reasons.append("vendor_new")
        return reasons
    return []


def compute_required_approvals(inv: Invoice) -> int:
    """AP Policy §4.1:
    - Credit notes: 0
    - Foreign-currency invoices: 2
    - Invoices with total >= ₹5,00,000.00: 2
    - All other invoices: 1
    """
    if inv.document_type == "credit_note":
        return 0
    if (inv.currency or "INR").upper() != "INR":
        return 2
    total = parse_decimal(inv.total) or Decimal("0.00")
    if total >= HIGH_VALUE_THRESHOLD:
        return 2
    return 1


def run_checks(
    conn: sqlite3.Connection,
    ref: ReferenceData,
    inv: Invoice,
    raw_text: str | None = None,
    flags: FeatureFlags | None = None,
) -> list[str]:
    active_flags = flags or get_flags()
    buyer_state = str(ref.buyer.get("state_code", BUYER_STATE_CODE))
    currency = (inv.currency or "INR").upper()

    if currency == "INR":
        vendor = find_vendor(ref, supplier_name=inv.supplier_name, supplier_gstin=inv.supplier_gstin, currency="INR")
    else:
        vendor = find_vendor(ref, supplier_name=inv.supplier_name, supplier_gstin=inv.supplier_gstin, currency=currency)

    reasons: list[str] = []
    reasons.extend(check_credit_note(inv))
    reasons.extend(check_gstin(inv))
    if active_flags.ocr_gstin_suspect and "gstin_invalid" in reasons:
        near = find_near_gstin_vendor(ref, inv.supplier_gstin, inv.supplier_name)
        if near is not None:
            reasons.append("gstin_ocr_suspect")
    reasons.extend(check_vendor(vendor))
    reasons.extend(check_vendor_new(inv, vendor))
    reasons.extend(check_tax_type(inv, buyer_state))
    reasons.extend(check_totals(inv, active_flags))
    reasons.extend(check_duplicate(conn, ref, inv))
    reasons.extend(check_bank_details(inv, vendor))
    reasons.extend(check_foreign_currency(inv))
    if active_flags.domestic_foreign_currency and currency != "INR" and inv.supplier_gstin:
        reasons.append("domestic_foreign_currency")
    reasons.extend(check_suspicious_content(raw_text, inv, active_flags))
    reasons.extend(check_future_or_postdated_invoice(raw_text, inv, vendor, active_flags))

    # Deduplicate while preserving deterministic order
    deduped: list[str] = []
    for r in reasons:
        if r not in deduped:
            deduped.append(r)
    return deduped
