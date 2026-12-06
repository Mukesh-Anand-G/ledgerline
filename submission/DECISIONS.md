# Decisions

## Architecture

- **The LLM only extracts; deterministic Python decides (`extraction.py`, `validation.py`, `pipeline.py`).** We reversed Ravi's v0.3 change that put `AP_POLICY.md` and `vendors.csv` into the LLM prompt. LLMs are probabilistic and vulnerable to prompt injection (`dev_012.eml`). Our extractor makes **1 compact LLM call** (~950 input tokens) to pull raw fields from `.txt` and `.eml` documents, and **0 LLM calls** for `.json` government e-invoices (`extract_from_einvoice_json` parses NIC v1.1 JSON directly in <1ms for ₹0.00).
- **Exact decimal math and country-aware normalization (`parsing.py`, `validation.py`).** Amounts (including `Rs.`, `/-`, `$`, `lakh`, and `crore`) are parsed into two-place `Decimal` objects so floating-point drift never triggers false `totals_mismatch` alerts. Dates default to Indian `DD/MM/YYYY` and switch to `MM/DD/YYYY` only when the matched vendor's `country == "US"`.
- **Hostile document defense (`validation.py`, `App.tsx`, `pipeline.py`).**
  1. Prompt injections (`dev_012`) cannot alter routing because the LLM no longer outputs `requires_review` or `review_reasons`; `check_suspicious_content()` scans raw text and notes deterministically.
  2. Stored XSS payloads (`dev_013` `<img src=x onerror=...>`) are neutralized by removing `dangerouslySetInnerHTML` in `App.tsx` and flagging HTML/script markup as `suspicious_content`.
  3. Unparseable or crashed documents are caught in `pipeline.py` and `cli.py` and written with `needs_review: true` and `review_reasons: ["processing_error"]` so no invoice is ever silently dropped.
- **Data protection & DPDP compliance (`extraction.py`, `db.py`).** Before any text leaves Meridian's servers, `mask_sensitive_text()` replaces bank account numbers with `**********1234` (preserving only the last 4 digits per AP Policy §5.1) and stores the full number in a local in-memory vault (`unmask_bank_account()`). Neither `vendors.csv` nor `dev.jsonl` is ever sent to the LLM. Every LLM call logs `prompt_version`, `policy_version`, `masked_prompt`, `raw_response`, tokens, latency, and true USD/INR cost in `llm_calls`.

---

## Part 4: what I went deep on, and why

I chose **Option A (Evidence-linked review)** as the primary deep dive (while also adding connection pooling, retry/fallback model support, and structured observability from B/C).

**Why Option A mattered most for Meridian next month:**
1. **Reviewer trust is the immediate adoption blocker.** Farhan Sheikh (Head of AP) made it clear his 6 clerks stopped trusting Ledgerline and are re-keying every invoice by hand from the PDF because they can't see where extracted numbers came from. Without source-linked evidence, even 100% backend accuracy won't stop manual re-keying.
2. **Server-side approval integrity stops financial loss today.** Treasury caught a double payment last week because `/approve` wasn't idempotent and didn't enforce distinct approvers, duplicate blocks, credit-note blocks, or mandatory review notes.
3. **Cost and latency are already solved.** Switching to single-pass `gemini-3.1-flash-lite` + 0-LLM `.json` parsing cut cost to **₹0.0138/doc** (100x below the ₹1.50 target) and p95 latency to **2.16s** (well under 10s), so reviewer workflow and server-side payment safety had the highest marginal value.

**What we built for Part 4A:**
- `compute_evidence()` in `extraction.py` maps every extracted field (`supplier_name`, `supplier_gstin`, `invoice_number`, `invoice_date`, `po_number`, `subtotal`, `cgst`, `sgst`, `igst`, `round_off`, `total`, `bank_account`, `ifsc`) to its exact `{start, end, text}` UTF-8 character slice in `raw_text` (**247/247 = 100%** verified slice accuracy on `dev`), omitting any field it cannot verify rather than guessing.
- In `frontend/src/App.tsx`, every field displays a clickable `src [start:end]` badge (or `unverified` warning badge) that highlights the exact character slice in the original document viewer, plus queue filters (`All`, `Needs review`, `Ready`), plain-English descriptions for every review code, a reviewer switcher to test 2-person approvals, button disable states during requests, and server-side enforcement of all 7 rules in AP Policy §4.

---

## Replies to stakeholders

### Anita Rao, CFO

We are ready for the month-end rollout at **₹0.014/invoice** LLM cost and **2.16s p95** latency, and we added clickable source-highlighting so clerks stop re-keying (saving the ₹85 manual touch on clean invoices). However, I am **not** enabling zero-click auto-approval for <₹10,000 invoices or silent auto-fixing of garbled GSTINs in Month 1. Policy §4.3 forbids automatic approval, and silently mutating a GSTIN (`disp_01`) risks losing 18% GST input credit or masking an unknown vendor. Instead, we added a `gstin_ocr_suspect` flag that highlights the 1-character vendor match so a clerk confirms it in 5 seconds. After 60 days of zero false-ready audit logs, we can revisit <₹10k straight-through processing with the board.

### Farhan Sheikh, Head of AP

I agree with holding off on zero-click approval, and I fixed every issue your team raised:
1. **Source tracing:** Every extracted number, date, GSTIN, and bank account now has a clickable `src [start:end]` badge in the UI that highlights the exact characters in the original document (`unverified` if not found).
2. **Bank-change protection:** Fixed the bug where `validation.py` ignored changed bank account numbers when the IFSC stayed the same (`dev_024`), and required a mandatory audit note before any reviewed invoice can be approved.
3. **Double payments fixed:** `/approve` is now idempotent (`UNIQUE(invoice_id)` on `payments`, `UNIQUE(invoice_id, user_id)` on `approvals`), blocks duplicate/credit-note approvals, and enforces 2 distinct approvers on high-value/foreign invoices.

### Deepak Menon, CTO

Your **$165 Anthropic bill (~₹14,520)** is the right number; Ledgerline's dashboard said **₹15** because `pricing.py` stored per-1K token prices (`0.004, 0.020`) in `USD_PER_MTOK` and divided by `1,000,000`—making dashboard costs **1,000x too low** (`₹14,520 / 1,000 = ₹14.52`). Worse, v0.3 ran 2 `claude-opus-5-5` calls per invoice with `AP_POLICY.md` and `vendors.csv` stuffed in every prompt (~₹6.05/invoice).

We fixed `pricing.py`, switched to single-pass `gemini-3.1-flash-lite` + 0-LLM deterministic parsing for `.json` e-invoices, and kept your SQLite/FastAPI stack with zero new infrastructure. Average cost is now **₹0.0138/document** (<₹45/month for 3,000 docs) and **p95 latency is 2.16s**. Don't fine-tune: our bottleneck was deterministic policy rules, which code now handles at 100% accuracy.

### Priya Natarajan, Data Protection Officer

In v0.3, Ledgerline was violating Section 5 of the AP policy in two ways: it sent the raw invoice text (including full vendor bank account numbers) to the external LLM, **and** it pasted the entire `vendors.csv` (all 38 vendors' bank accounts) plus 3 `dev.jsonl` examples into every prompt.

I have fixed both:
1. `vendors.csv`, `AP_POLICY.md`, and `dev.jsonl` are never sent to the LLM.
2. `mask_sensitive_text()` masks all bank account numbers in the document to `**********1234` (leaving only the last 4 digits per Section 5.1) before any external API call, and restores the full number locally after extraction.
3. Every masked prompt, raw response, and approval/rejection decision is stored in SQLite (`llm_calls` and `audit_logs`) for audit.

### Sunil Joshi, Finance Controller

We did not adopt "send everything to review." On the dev set, our deterministic policy engine achieved **0 unnecessary reviews (0/11 false positives)** and **0 missed reviews (0/13)**—fixing the starter bug that falsely flagged every Maharashtra intra-state invoice as `tax_type_mismatch`. On Meridian's real production mix (13% problem rate per `PRODUCT_BRIEF.md`), 87% of invoices go straight to `ready_for_approval`, protecting your 45-day MSME payment window.

For Farhan's bank-change callback rule, here is the concrete workflow: when `bank_details_changed` triggers, `/approve` blocks approval unless the reviewer enters the callback verification note (recorded in `audit_logs` with `user_id` and timestamp). Once you add `contact_phone` to `vendors.csv`, the UI will display that verified number right inside the `bank_details_changed` alert.

### Ravi Kulkarni, contractor

Thanks for the handover notes. I understand why you put `AP_POLICY.md` and `vendors.csv` into the prompt so Finance could edit markdown without a code deployment, but in an AP system that moves money, prompt-driven policy routing isn't safe:
1. `dev_012.eml` contains a prompt injection telling the AI to set `requires_review: false`, and on `dev_008` and `dev_015` the model missed a ₹900 math error and an already-paid duplicate (`paid_invoices.csv` wasn't even in the prompt).
2. Stuffing `vendors.csv` into the prompt leaked all 38 vendor bank accounts to the LLM provider (violating Policy §5.1) and cost $165/month.

We kept the LLM where it shines—extracting messy layouts and name variations—and moved the 11 policy checks back into clean, well-tested Python (`validation.py`).

---

## Policy changes I propose

1. **Validate line-item multiplication (`quantity × unit_price == amount`) under `totals_mismatch` (Section 3):**
   - **What changes:** Add *"or when any line item's `quantity × unit_price` differs from its stated `amount` by more than ₹1.00"* to `totals_mismatch`.
   - **Why:** In `disp_05.txt`, `4 × ₹3,850.00` is printed as `₹15,950.00` instead of `₹15,400.00` (a ₹649 overcharge with GST), but because the subtotal and total add up from `15,950.00`, current policy routes it as ready.
   - **Cost/risk:** Built behind `LEDGERLINE_FLAG_LINE_ITEM_MATH=1`. Nearly zero false positives unless vendors print un-itemized line discounts.
2. **Block post-dated invoices and anchor `vendor_new` to `min(invoice_date, received_date)` (Section 3):**
   - **What changes:** Flag invoices dated >7 days after receipt (`future_invoice_date`) and require `onboarded_on` to be >=90 days before both `invoice_date` and `received_date`.
   - **Why:** In `disp_06.eml` (received 28 Apr 2026), newly onboarded Shakti Castings post-dated the invoice to `25/06/2026` (97 days after `2026-03-20`), bypassing the 90-day `vendor_new` review.
   - **Cost/risk:** Built behind `LEDGERLINE_FLAG_FUTURE_INVOICE_DATE=1`. Zero risk to legitimate invoices.
3. **Add `contact_phone` to `vendors.csv` and require out-of-band callback verification for `bank_details_changed` (Section 3 & 4):**
   - **What changes:** Add verified phone numbers to the vendor master and require the reviewer's approval note on `bank_details_changed` to log the callback person and timestamp.
   - **Why:** Prevents another ₹3.8 lakh email bank-change fraud (`dev_005.eml`, `dev_024.txt`).
4. **Narrow `suspicious_content` wording to adversarial instructions (Section 3):**
   - **What changes:** Clarify that benign remittance-matching notes (`disp_04.eml`) do not trigger `suspicious_content` unless they attempt to influence extraction, validation, or approval routing.
   - **Why:** Saves ₹85 of unnecessary review per invoice from vendors using automated AR matching.
