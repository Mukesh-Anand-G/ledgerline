# My first hour

## What I think is going on

Ravi (the contractor) moved all AP policy checks out of deterministic Python (`validation.py`) and shoved them into the LLM prompt in v0.3, while demoting `validation.py` to UI-only warnings. Worse, `validation.py` itself is half-broken. The "94.2%" accuracy in his handover note only measures 12 extracted scalar fields (ignoring routing decisions completly), leaks the first 3 `dev.jsonl` ground-truth answers straight into the prompt as few-shot examples, and silently skips crashed documents (`dev_003`, `dev_005`, etc. fail in `parse_amount` on `Rs.`, `/-`, and `lakh`).

Meanwhile, the CTO's cost dashboard is off by 1,000x because `pricing.py` puts per-1K token prices into a `USD_PER_MTOK` dictionary that divides by `1,000,000` ($165 actual bill * 88 / 1000 ≈ ₹14.52, shown as ₹15).

## The risks I suspect, most serious first

1. **Duplicate & unauthorized payments (`api.py`, `pipeline.py`):** `/approve` isn't idempotent, doesn't block same-user double approvals, allows approving credit notes (`dev_007`) and duplicates (`dev_015`, `dev_019`), and inserts a new payment row on every click. `required_approvals` also checks `> 500000` instead of `>= 500000` (`dev_017`), ignores foreign currency (`dev_014`), and gives credit notes 1 instead of 0.
2. **Prompt injection & Stored XSS (`dev_012`, `dev_013`, `App.tsx`):** `dev_012` injects instructions telling the LLM to set `requires_review: false` (hiding a new vendor). `dev_013` injects `<img src=x onerror=...>` into `notes`, which `App.tsx` renders via `dangerouslySetInnerHTML`.
3. **DPDP / Policy §5 data leak (`extraction.py`):** Unmasked bank account numbers from both the invoice and the entire `vendors.csv` + `dev.jsonl` are sent to external LLM providers on every call.
4. **Broken validation & parsing (`validation.py`, `parsing.py`):** `BUYER_STATE_CODE = 27` (int) compared to `"27"` (str) is always False; GSTIN checksum is never called; `check_bank_details` ignores account numbers (`dev_024`); `parse_date` defaults to month-first (`03/04/2026` becomes March 4); `check_duplicate` ignores FY (`dev_016`), GSTIN, and normalized invoice numbers.

## My plan for the time I have

First, lock down deterministic validation, parsing, PII masking, single-pass extraction (plus a 0-LLM fast path for `.json` e-invoices), and server-side approval invariants with unit tests. Next, rule on the 6 disputed docs behind feature flags and run a real evaluation comparing starter vs fixed pipeline. Then build Part 4A (exact character-offset evidence highlighting + hardened review queue UI) and add structured observability. I'll skip full multi-provider load testing and fine-tuning experiments since deterministic code + one fast model solves the core issues.

## What I would ask Meridian

1. For `disp_05` (line item `4 * 3850 = 15400`, printed as `15950`), should `totals_mismatch` check `qty * unit_price == amount`, or only line amounts vs subtotal/total?
2. On `disp_03` (Indian vendor billing in USD with INR GST equivalent), does Treasury settle in INR or USD, and which currency governs the ₹5L dual-approval threshold?
3. When bank details change (`dev_005`, `dev_024`), should approval be hard-blocked in the API until a vendor master callback verification flag is recorded, or is a reviewer note enough today?
