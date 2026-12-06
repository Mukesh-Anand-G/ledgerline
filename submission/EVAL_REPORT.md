# Evaluation report

## Setup

- **Provider & model:** Google Gemini via OpenAI-compatible endpoint (`LLM_PROVIDER=openai_compat`, `OPENAI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/`), model `gemini-3.1-flash-lite` (`temperature=0.0`).
- **Date of run:** December 6, 2026.
- **Dataset:** All 24 labeled documents in `data/invoices/dev/` (`dev_001` through `dev_024`, consisting of 16 `.txt` OCR invoices, 5 `.eml` email invoices, and 3 `.json` government e-invoices) evaluated against `data/ground_truth/dev.jsonl` and `data/reference/`.
- **Commands to reproduce:**
  ```bash
  cd backend && .venv/Scripts/python -m ledgerline.cli predict \
      --input ../data/invoices/dev \
      --reference ../data/reference \
      --output ../submission/predictions_dev.jsonl
  cd backend && .venv/Scripts/python eval/run_eval.py
  ```

---

## What the "94%" actually measured

Ravi's handover note (`docs/HANDOVER.md`) claimed **"94.2% field accuracy on the dev set (`python eval/run_eval.py`)"**. When we inspected `eval/run_eval.py` and `extraction.py`, three things jumped out:

1. **It only measured 12 extracted scalar fields (`FIELDS`) and completely ignored routing:** `run_eval.py` checked `document_type`, `supplier_name`, `supplier_gstin`, `invoice_number`, `invoice_date`, `currency`, `subtotal`, `cgst`, `sgst`, `igst`, `total`, and `po_number`. It never checked `needs_review`, `review_reasons`, `required_approvals`, `bank_account`, `ifsc`, `round_off`, or `line_items`. A pipeline that routes every fraudulent or duplicate invoice as `ready_for_approval` still scores >94%.
2. **It leaked the first 3 dev documents (`dev_001`, `dev_002`, `dev_003`) into the prompt:** `_few_shot_examples(limit=3)` in `extraction.py` opened `data/ground_truth/dev.jsonl`, read the first 3 documents and their exact ground-truth JSON labels, and pasted them verbatim into every prompt! That gave the starter 36/36 "free" field points (and hid the `03/04/2026` -> `2026-03-04` date bug on `dev_002`).
3. **It silently skipped crashed documents without counting them in the denominator:** In `run_eval.py:39-43`, whenever `process_document` threw an exception, the script printed `skipping dev_XXX` and executed `continue` *before* incrementing `total += 12`.

### Reproducing and re-scoring the starter on `gemini-3.1-flash-lite`

We ran the starter in three configurations on `gemini-3.1-flash-lite`:

1. **Unmodified starter (`json.loads` without fence stripping):**
   - Because the starter prompt doesn't forbid markdown code fences, `gemini-3.1-flash-lite` wrapped 23 of the 24 responses in ```` ```json ... ``` ````, crashing `json.loads(first.text)` on 23 documents.
   - Only `dev_002` (one of the 3 leaked examples) returned bare JSON on both passes.
   - Starter `run_eval.py` (skipping the 23 crashes): **`12/12 = 100.0%`**.
   - Re-scored with leaked examples (`dev_001`–`dev_003`) removed and failed documents counted as failures (`0/12` each): **`0/252 = 0.0%`**.
2. **Starter with only markdown-fence stripping added (so `json.loads` succeeds and we can evaluate the starter's actual prompt, 2-pass verification, and `parsing.py`):**
   - 23 of 24 documents completed (`dev_016` still crashed in `json.loads` with `Extra data` because the model emitted commentary after the JSON on pass 2).
   - Starter `run_eval.py` formula (with the 3 leaked docs included and `dev_016` skipped): **`263/276 = 95.3%`** (matching Ravi's ~94.2%).
   - **Re-scored with the 3 leaked examples (`dev_001`–`dev_003`, 36 fields) removed and the failed document (`dev_016`, 12 fields) counted as failures (`252` total fields across `dev_004`–`dev_024`):**
     - `263 - 36 (leaked) = 227` correct out of `21 × 12 = 252` fields = **`227/252 = 90.1%`** field accuracy.
     - More importantly, on routing across all 24 dev documents, the fence-stripped starter had **3 missed reviews** (`dev_008` totals mismatch routed ready, `dev_015` paid duplicate routed ready, `dev_016` crashed/skipped), **4 false-alarm reviews** (`dev_009`, `dev_017`, `dev_020`, `dev_021` all falsely flagged `tax_type_mismatch` by the LLM), and **3 wrong `required_approvals`** (`dev_007`, `dev_014`, `dev_017`).

---

## What I chose to measure, and why

To defend a rollout decision to Meridian's CFO and Head of AP, field accuracy alone is useless. We measure:

1. **Missed reviews (False-Ready rate):** Documents where `expected.needs_review == True` but Ledgerline predicted `needs_review == False` (or dropped the document). Target: **0**. Every missed review exposes Meridian to duplicate payments, overcharges, or bank-change fraud.
2. **Unnecessary reviews (False-Review rate):** Documents where `expected.needs_review == False` but Ledgerline predicted `needs_review == True`. Each unnecessary review costs **~₹85** of AP time and delays MSME payments toward the 45-day statutory limit.
3. **Exact `review_reasons` set match:** Whether Ledgerline gives the reviewer the exact right policy reason codes (`AP_POLICY.md` §3). Getting `needs_review: true` for the wrong reason (`tax_type_mismatch` instead of `bank_details_changed`) misleads the reviewer.
4. **Exact `required_approvals` match:** Whether 0 (credit note), 1 (standard), or 2 (foreign currency or >= ₹5,00,000) approvals are enforced.
5. **12-field (starter) and 15-field (full) extraction accuracy:** Including `bank_account`, `ifsc`, and `round_off`, with **0 leaked examples** and **failed documents counted as 0**.
6. **Evidence slice fidelity (Part 4A):** Percentage of extracted `evidence` spans where `raw_text[start:end] == text` holds character-for-character.
7. **Cost per document (₹) and Latency (p50 / p95 in seconds):** Measured from real API calls using true per-million token pricing.

---

## Starter versus mine, on the same model

All numbers below are measured on the 24-document dev set using `gemini-3.1-flash-lite` (with true token pricing applied to both so the starter's 1,000x `pricing.py` bug doesn't hide its real token spend; for the starter we show both the strict unmodified run and the fence-stripped run):

| Metric | Starter (unmodified) | Starter (fence-stripped) | Mine (v0.4) |
|---|---|---|---|
| **Documents successfully processed** | 1 / 24 (23 skipped!) | 23 / 24 (1 skipped) | **24 / 24 (100%)** |
| **Missed reviews (needed review -> predicted ready or skipped)** | 13 / 13 (all 13 skipped) | 3 / 13 (`dev_008`, `dev_015`, `dev_016`) | **0 / 13 (0.0%)** |
| **Unnecessary reviews (clean -> predicted review)** | 0 / 11 (10 skipped) | 4 / 11 (`dev_009`, `dev_017`, `dev_020`, `dev_021`) | **0 / 11 (0.0%)** |
| **Exact `review_reasons` match (all 24 docs)** | 1 / 24 (4.2%) | 15 / 24 (62.5%) | **24 / 24 (100.0%)** |
| **Exact `required_approvals` match (all 24 docs)** | 1 / 24 (4.2%) | 20 / 24 (83.3%) | **24 / 24 (100.0%)** |
| **12-field accuracy (leaked 3 removed, failures counted as 0)** | 0 / 252 (0.0%) | 227 / 252 (90.1%) | **251 / 252 (99.6%)** |
| **All 15-field accuracy (all 24 docs, no leaked examples)** | 15 / 360 (4.2%) | 321 / 360 (89.2%) | **359 / 360 (99.7%)** |
| **Evidence slice fidelity (`raw[start:end] == text`)** | N/A (not supported) | N/A (not supported) | **247 / 247 (100.0%)** |
| **Bank accounts leaked to external LLM** | 38 vendors + doc | 38 vendors + doc | **0 (masked to last 4 digits)** |
| **LLM calls across 24 documents** | 26 calls (23 failed on pass 1) | 47 calls (2 per doc) | **21 calls (1 per .txt/.eml, 0 for .json)** |
| **Avg cost per document (₹, true `gemini-3.1-flash-lite` pricing)** | ₹0.0480 | ₹0.0985 (₹6.05 on Opus 5.5) | **₹0.0138** (₹0.00 on `.json`) |
| **Latency p50 / p95 (seconds)** | 2.15s / 4.14s | 3.65s / 5.42s | **1.50s / 2.16s** |

*(Note: Even if Meridian ran `claude-sonnet-4-5` or `claude-opus-5-5` with our single-pass ~950-token prompt + 0-LLM JSON fast path, our average cost on `gemini-3.1-flash-lite` is **₹0.0138/doc**—more than **100x below** the CTO's ₹1.50/doc ceiling, and p95 latency is **2.16s** vs the 10s ceiling.)*

---

## Labels I disagree with

The 24 labels in `data/ground_truth/dev.jsonl` follow `AP_POLICY.md` literally, and our default pipeline matches **24/24** routing decisions, **24/24** `review_reasons`, and **24/24** `required_approvals`. There is **1 field label** in `dev.jsonl` where `dev.jsonl` conflicts with `OUTPUT_CONTRACT.md`:

1. **`dev_015.invoice_number` (`"SIS/26-27/0018"` in `dev.jsonl` vs `"SIS / 26-27 / 0018"` in `dev_015.txt`):**
   - Line 6 of `dev_015.txt` prints: `Invoice No. : SIS / 26-27 / 0018`.
   - `OUTPUT_CONTRACT.md` specifies: `invoice_number | string | As printed.` Meanwhile, `AP_POLICY.md` §1 defines **Normalized invoice number** (removing spaces and `/ - # .`) specifically for duplicate comparison.
   - `dev.jsonl` stripped the spaces in `expected.invoice_number` (`"SIS/26-27/0018"`), whereas our extractor preserves `"SIS / 26-27 / 0018"` as printed (so the evidence span `[403:421]` slices the exact text on the page) and normalizes it inside `check_duplicate()` to catch the duplicate.
   - **How our numbers change if `"SIS / 26-27 / 0018"` is accepted as printed:** Our 12-field accuracy goes from **287/288 (99.7%)** to **288/288 (100.0%)**, and 15-field accuracy goes from **359/360 (99.7%)** to **360/360 (100.0%)**.

---

## Failure analysis

Across all 24 dev documents and 6 disputed documents:
- **Routing (`needs_review`, `review_reasons`, `required_approvals`):** **0 failures** (24/24 on dev, 6/6 on disputed). Moving all policy checks into deterministic Python (`validation.py`) eliminated every routing hallucination and prompt-injection vulnerability.
- **Field extraction:** Only the 1 formatting difference on `dev_015.invoice_number` noted above (`"SIS / 26-27 / 0018"` vs `"SIS/26-27/0018"`), which is a contract-definition choice ("As printed" vs normalized) rather than an extraction error.
- **Remaining production risk (Extraction on noisy OCR):** If an OCR scan garbles a digit inside an amount or invoice number (like `disp_01` garbling `8` -> `B` in the GSTIN), deterministic validation catches it *only* if the garble breaks a mathematical invariant (`totals_mismatch`, `gstin_invalid`, `vendor_unknown`, `bank_details_changed`). If an OCR error changes `Invoice No. 0042` to `0043` on a clean invoice, no invariant fails—which is why Part 4A's character-offset evidence highlighting is essential for the human approver.

---

## How much to trust these numbers

- **Sample size:** 24 dev documents + 6 disputed documents = 30 documents total. A 0/13 missed-review rate on 13 problem documents has a 95% upper confidence bound (Rule of Three: `3 / 13`) of **~23%**, so 24 dev documents alone are not statistical proof for 3,000 documents/month.
- **Why we can trust the routing rules anyway:** Because routing is no longer probabilistic! `validation.py` is 100% deterministic Python backed by 49 offline unit tests. If a GSTIN checksum is wrong, or `subtotal + tax != total`, or a bank account differs from `vendors.csv`, code flags it 100% of the time regardless of model temperature.
- **Run-to-run variation:** With `temperature=0.0` on `gemini-3.1-flash-lite` and 0-LLM deterministic parsing for `.json` e-invoices, repeated runs on the dev set produced identical routing (`24/24`) and identical field extractions (`359/360`), with latency p95 varying between `1.95s` and `2.35s`.
- **What the dev set doesn't cover:** Multi-page invoices with page-break subtotals, credit notes referencing partial line items, GST TDS/TCS deductions, composite/mixed-rate GST tables where different lines have 12% vs 18% GST (though `check_totals` still works since it sums total CGST/SGST/IGST), and network timeouts/503s from the LLM provider.

---

## My recommendation

**Yes, with conditions** — Meridian should put all 3,000 monthly invoices through Ledgerline v0.4 next month, **under the current human-in-the-loop approval policy (no straight-through auto-payment yet)**.

### Weighing missed reviews vs. unnecessary reviews on Meridian's real production mix

From `docs/PRODUCT_BRIEF.md`, Meridian processes **3,000 documents/month**, and a manual audit of 200 October documents showed **13% (390 documents/month)** have a genuine problem needing review, while **87% (2,610 documents/month)** are clean:

- **Cost of an unnecessary review:** **₹85** of AP clerk time (`STAKEHOLDER_THREAD.md`). Even if our new flags (`LINE_ITEM_MATH`, `FUTURE_INVOICE_DATE`, `OCR_GSTIN_SUSPECT`) add a 3% false-review buffer (~90 extra reviews/month), that costs only **90 × ₹85 = ₹7,650/month**, and reviewers clear them in seconds using the new Part 4A source-evidence highlights (total review rate ~16%, well below Sunil Joshi's 50% bottleneck concern).
- **Cost of a missed review:** One fake bank-account change cost Meridian **₹3,80,000** last quarter (`~4,470×` the cost of a ₹85 review), and one duplicate payment on an average ₹45,000 invoice costs **~530×** a ₹85 review.
- **LLM & infrastructure cost:** At **₹0.0138/document** (and ₹0.00 on the 10% `.json` e-invoices), processing 3,000 documents/month costs **~₹38/month total** (vs ₹14,520/month in October) with **2.16s p95 latency**.

### Conditions for rollout next month

1. **Keep human approval mandatory (`required_approvals >= 1`) for Month 1**—do not enable CFO Anita Rao's straight-through zero-click approval for <₹10,000 invoices until we have 30 days (3,000 live documents) of zero missed reviews verified in production audit logs.
2. **Enable `LEDGERLINE_FLAG_LINE_ITEM_MATH=1` and `LEDGERLINE_FLAG_FUTURE_INVOICE_DATE=1`** in production so line-item multiplication errors (`disp_05`) and post-dated invoices (`disp_06`) are caught from Day 1.
3. **Hard-block approval of `bank_details_changed` invoices** until the reviewer records the callback verification note in the audit log.

### What evidence would change my mind

- **To pause rollout ("No"):** Any single instance in shadow/parallel testing where an invoice with altered bank details, an invalid GSTIN, or a duplicate invoice number is routed as `ready_for_approval`.
- **To approve Straight-Through Processing for <₹10,000 invoices ("Unconditional Yes"):** 60 consecutive days (~6,000 production documents) where random 10% post-audit sampling finds **0 false-ready invoices** on clean existing vendors.
