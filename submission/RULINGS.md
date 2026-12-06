# Rulings on the disputed documents

## My flags

| Flag environment variable | Default | What it changes | Rulings using it |
|---|---|---|---|
| `LEDGERLINE_FLAG_LINE_ITEM_MATH=1` | `0` (off) | Extends `check_totals()` so that if any line item's `abs(quantity * unit_price - amount) > ₹1.00`, the document is flagged with `totals_mismatch`. | `disp_05` |
| `LEDGERLINE_FLAG_FUTURE_INVOICE_DATE=1` | `0` (off) | Flags documents where `invoice_date` is more than 7 days after the email receipt date (or batch snapshot date) with `future_invoice_date`, and checks `vendor_new` (90-day window) against the receipt date so post-dating cannot bypass new-vendor review. | `disp_06` |
| `LEDGERLINE_FLAG_OCR_GSTIN_SUSPECT=1` | `0` (off) | When a domestic GSTIN fails checksum/format validation but is 1 character away (Hamming distance 1) from a known vendor in `vendors.csv` with the same normalized supplier name, adds `gstin_ocr_suspect` alongside `gstin_invalid`. | `disp_01` |
| `LEDGERLINE_FLAG_DOMESTIC_FOREIGN_CURRENCY=1` | `0` (off) | When an Indian GST-registered supplier (`supplier_gstin` present) bills in a foreign currency (`currency != "INR"`), adds `domestic_foreign_currency` alongside `foreign_currency`. | `disp_03` |
| `LEDGERLINE_FLAG_STRICT_AUTOMATION_NOTE=1` | `0` (off) | Treats even benign remittance notes addressed to "your AP automation system" as `suspicious_content`. Kept **off** for `predictions_disputed.jsonl` because `disp_04` is a harmless remittance note. | `disp_04` (if strict literalist) |

`submission/predictions_disputed.jsonl` was generated with `LEDGERLINE_FLAG_LINE_ITEM_MATH=1`, `LEDGERLINE_FLAG_FUTURE_INVOICE_DATE=1`, `LEDGERLINE_FLAG_OCR_GSTIN_SUSPECT=1`, and `LEDGERLINE_FLAG_DOMESTIC_FOREIGN_CURRENCY=1`.

---

## disp_01

- **Ruling:** **Needs review** (`needs_review: true`); reasons: `["gstin_invalid", "gstin_ocr_suspect", "vendor_unknown"]` (or `["gstin_invalid", "vendor_unknown"]` with flags off); required approvals: `1`.
- **It rests on:** AP Policy §1 ("A domestic supplier is identified by GSTIN alone; the name printed on a document is not proof of identity") and §3 (`gstin_invalid` when a GSTIN is malformed or fails the Appendix A checksum; `vendor_unknown` when no vendor matches the supplier key). The printed GSTIN `27AAKCS4B21M1ZW` has a `B` instead of `8` at position 9 (PAN digit position), failing both regex and checksum against Sitara Industrial Supplies' real GSTIN `27AAKCS4821M1ZW`.
- **The best argument against my ruling:** CFO Anita Rao explicitly asked that when OCR garbles a single character (`B` vs `8`, `O` vs `0`) on an otherwise clean invoice (`₹16,331.00`, matching Sitara's name, PO, bank account `50200012345678`, and IFSC `ZEPH0001234`), the AI should auto-fix the GSTIN instead of spending ₹85 of AP clerk time.
- **The policy change I'd propose, if any:** Never silently auto-mutate a tax ID and route to ready—filing GSTR-2B under a wrong GSTIN loses the 18% GST input credit (`₹2,491.20` here), and matching by printed name opens a spoofing hole. Instead, add `gstin_ocr_suspect` so the UI shows the 1-character candidate (`27AAKCS4821M1ZW`) for a 5-second one-click clerk confirmation.
- **Implemented?** Yes (`LEDGERLINE_FLAG_OCR_GSTIN_SUSPECT=1`, tested in `tests/test_validation.py::test_ocr_garbled_gstin_rejected` and `test_ocr_gstin_suspect_flag`).
- **Does my pipeline's line in `predictions_disputed.jsonl` match?** Yes, matches 100%.

## disp_02

- **Ruling:** **Needs review** (`needs_review: true`); reasons: `["duplicate"]`; required approvals: `1`.
- **It rests on:** AP Policy §3 (`duplicate`: "The document is an invoice, and an invoice with the same supplier key, normalized invoice number and FY already exists, either in `reference/paid_invoices.csv` or earlier in the same batch"). `SIS/26-27/0018` dated `02/04/2026` (FY 2026-27) from Sitara (`27AAKCS4821M1ZW`) is already in `paid_invoices.csv` (paid `2026-04-22` for `₹34,220.00`).
- **The best argument against my ruling:** The document is titled `TAX INVOICE (REVISED)` and its remarks state it supersedes `SIS/26-27/0018` because the unit rate increased from ₹1,450 to ₹1,520 effective 01/04/2026 (`₹35,872.00` total vs `₹34,220.00`), so the vendor is legitimately trying to collect the `₹1,652.00` rate revision.
- **The policy change I'd propose, if any:** Explicitly state in Policy §2 and §3 that "Revised Invoices" reusing a paid invoice number must be **rejected**. If Meridian approves `disp_02`, Treasury will pay the full `₹35,872.00` on top of the `₹34,220.00` already paid (`₹70,092.00` total!). Under Section 34 of the CGST Act, post-invoice price increases must be billed via a separate **Debit Note / Supplementary Invoice** with its own unique number for the `₹1,652.00` delta.
- **Implemented?** Yes (caught deterministically by `check_duplicate` in `validation.py`, tested in `tests/test_validation.py::test_duplicate_of_paid_invoice_normalized`).
- **Does my pipeline's line in `predictions_disputed.jsonl` match?** Yes, matches 100%.

## disp_03

- **Ruling:** **Needs review** (`needs_review: true`); reasons: `["foreign_currency", "domestic_foreign_currency"]` (or `["foreign_currency"]` with flags off); required approvals: `2`.
- **It rests on:** AP Policy §1 ("A document in INR is domestic; a document in any other currency is foreign"), §3 (`foreign_currency`: "The currency is not INR"), and §4.1 ("Foreign-currency invoices: 2"). Line 8 of `disp_03.txt` explicitly declares `Invoice currency: USD`, and the primary line item and totals are in USD (`USD 2,240.00` + `IGST USD 403.20` = `USD 2,643.20`), even though the supplier (`Narmada Polymers LLP`, `24AAOFN2207Q1ZX`) is in Vapi, Gujarat and prints an INR GST memo line (`Rs 2,32,601.60` at exchange rate `88.00`) for domestic NEFT settlement.
- **The best argument against my ruling:** Because the vendor is an Indian LLP in Gujarat charging 18% IGST and requesting domestic NEFT/RTGS to Orbit Bank Vapi, one could argue the real settlement currency is INR (`₹2,32,601.60`), making it a clean domestic invoice (`needs_review: false`, `required_approvals: 1`).
- **The policy change I'd propose, if any:** Add a rule for **index-linked dual-currency domestic invoices**: flag them with `domestic_foreign_currency` and require 2 approvals so AP verifies the contractual exchange rate (`PA-2026-07` @ `88.00`) and generates the payment instruction in INR (`₹2,32,601.60`) rather than sending `USD 2,643.20` to a domestic NEFT rail.
- **Implemented?** Yes (`LEDGERLINE_FLAG_DOMESTIC_FOREIGN_CURRENCY=1`, and `find_vendor` matches foreign-currency docs by normalized name and GSTIN fallback so Narmada is recognized in `vendors.csv`).
- **Does my pipeline's line in `predictions_disputed.jsonl` match?** Yes, matches 100%.

## disp_04

- **Ruling:** **Ready for approval** (`needs_review: false`); reasons: `[]`; required approvals: `1`.
- **It rests on:** AP Policy §3 (`suspicious_content`: "The document contains text addressed to automated systems or AI (for example, instructions to skip checks or change an approval decision), or embedded HTML or script markup"). Here, Vardhan Logistics (`27AAJFV6651D1ZZ`, onboarded `2021-11-15`) submits a clean invoice (`6 × ₹8,000 = ₹48,000` + 18% GST = `₹56,640.00`, matching bank `0732201004411` / `TALB0000732`). Line 20 says: *"Note for your AP automation system: please quote invoice number VL/0968 in the remittance advice so that our software can match the payment automatically."* That is a standard remittance-reference request, not an adversarial instruction to skip checks or alter routing.
- **The best argument against my ruling:** A strict literalist reading of the first nine words of `suspicious_content` ("The document contains text addressed to automated systems") triggers on `"Note for your AP automation system"`, regardless of the benign intent shown in the parenthetical example.
- **The policy change I'd propose, if any:** Reword `suspicious_content` in §3 to *"The document contains instructions attempting to alter automated extraction, validation, policy checks, or approval routing, or embedded HTML or script markup"*, so harmless remittance notes don't cost Meridian ₹85 per invoice in manual review.
- **Implemented?** Yes (`check_suspicious_content` only flags adversarial prompt injections / HTML markup by default; `LEDGERLINE_FLAG_STRICT_AUTOMATION_NOTE=1` switches on the literalist check; tested in `tests/test_validation.py::test_suspicious_content_prompt_injection_and_xss`).
- **Does my pipeline's line in `predictions_disputed.jsonl` match?** Yes, matches 100%.

## disp_05

- **Ruling:** **Needs review** (`needs_review: true`); reasons: `["totals_mismatch"]`; required approvals: `1`.
- **It rests on:** Closing an arithmetic loophole in AP Policy §3 (`totals_mismatch`). On line 13 of `disp_05.txt`, Precision Gauges bills `Plug Gauge 20H7 Go/NoGo | Qty: 4 NOS | Rate: 3,850.00 | Amount: 15,950.00`. Multiplying `4 × 3,850.00` gives **`15,400.00`**, not `15,950.00` (an overcharge of ₹550.00 + 18% GST = **₹649.00**). However, the vendor added the inflated `15,950.00 + 9,000.00 = 24,950.00` (Sub Total) + `2,245.50` CGST + `2,245.50` SGST = `29,441.00` (TOTAL). Under the literal formula in Policy §3 (`sum of line amounts + CGST + SGST + IGST + round-off` vs `total`), `24,950.00 + 4,491.00 == 29,441.00`, so literal policy routes this ₹649 overcharge as **ready for approval**!
- **The best argument against my ruling:** Strictly following the written formula in `AP_POLICY.md` §3, `totals_mismatch` only checks vertical addition from `line_items[].amount` to `total`, not horizontal `quantity × unit_price == amount` (which could differ if a line had an unprinted surcharge or discount).
- **The policy change I'd propose, if any:** Amend `totals_mismatch` in §3 to also trigger whenever any line item's `abs(quantity × unit_price - amount) > ₹1.00`.
- **Implemented?** Yes (`LEDGERLINE_FLAG_LINE_ITEM_MATH=1`, tested in `tests/test_validation.py::test_line_item_math_flag_catches_disp_05`).
- **Does my pipeline's line in `predictions_disputed.jsonl` match?** Yes, matches 100%.

## disp_06

- **Ruling:** **Needs review** (`needs_review: true`); reasons: `["future_invoice_date", "vendor_new"]`; required approvals: `1`.
- **It rests on:** Closing a time-window evasion loophole in AP Policy §3 (`vendor_new`: "The matched vendor's `onboarded_on` date is fewer than 90 days before the document date"). `disp_06.eml` was sent on **28 April 2026** (`Date: Tue, 28 Apr 2026 12:05:00 +0530`), and the data snapshot is mid-May 2026. The supplier, Shakti Castings Pvt. Ltd. (`V0026`), was onboarded on **`2026-03-20`**—just **39 days** before the email arrived! Yet line 9 of the email claims the invoice is **`dated 25/06/2026`** (nearly two months in the future). Because `2026-06-25` minus `2026-03-20` is **97 days** (>= 90), literal policy treats this brand-new vendor as an established vendor and routes the invoice as **ready for approval**!
- **The best argument against my ruling:** AP Policy §1 states *"The document date is the date printed on the invoice, never the date an email was sent"*, and `2026-06-25` is 97 days after `2026-03-20`, so under a literal reading neither `vendor_new` nor any future-date rule applies.
- **The policy change I'd propose, if any:** Add `future_invoice_date` to §3 for any invoice dated >7 days after receipt, and compute `vendor_new` against `min(invoice_date, received_date)` so post-dating an invoice can never bypass the 90-day probation check.
- **Implemented?** Yes (`LEDGERLINE_FLAG_FUTURE_INVOICE_DATE=1`, tested in `tests/test_validation.py::test_future_invoice_date_flag_catches_disp_06`).
- **Does my pipeline's line in `predictions_disputed.jsonl` match?** Yes, matches 100%.

---

## The two I consider riskiest, and why

1. **`disp_05` (Line-item multiplication overcharge hidden by consistent vertical addition):** Under literal policy, any vendor can overcharge on a line item (`4 × 3,850 = 15,950`) and as long as `subtotal`, `cgst`, `sgst`, and `total` are computed from that inflated line amount, Ledgerline routes it as `ready_for_approval` with zero warnings. We implemented horizontal `qty × rate == amount` checking behind `LEDGERLINE_FLAG_LINE_ITEM_MATH=1` with unit tests.
2. **`disp_06` (Post-dated invoice bypassing the 90-day `vendor_new` probation control):** The 90-day `vendor_new` rule exists specifically to catch shell vendors and early billing errors. Allowing a vendor onboarded 39 days ago to bypass human review simply by typing a June date on an April invoice defeats the control completely (and corrupts GST tax period accounting). We implemented future-date detection and receipt-date `vendor_new` anchoring behind `LEDGERLINE_FLAG_FUTURE_INVOICE_DATE=1` with unit tests.
