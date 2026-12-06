# Reflection

## Three things I didn't know when I started, and how I learned each one

1. **How easily an eval script can lie without touching the model weights (`eval/run_eval.py` & `extraction.py`).** When I read `HANDOVER.md`, "94.2% accuracy" sounded plausible for a two-pass LLM pipeline. Reading `_few_shot_examples()` in `extraction.py` and the `try...except: continue` block in `run_eval.py` showed me how three separate flaws—pasting the first 3 `dev.jsonl` answers into the prompt, skipping crashed documents before incrementing the denominator, and measuring only 12 scalar fields while ignoring `needs_review` and `review_reasons`—combined to hide a pipeline that crashed on 23/24 documents on strict JSON parsing and missed paid duplicates (`dev_015`) and math errors (`dev_008`).
2. **How post-dating an invoice (`disp_06.eml`) can defeat a time-window policy control (`vendor_new`).** When I first looked at `disp_06.eml`, I checked `2026-06-25` minus `2026-03-20` = 97 days and thought `vendor_new` didn't apply. Then I compared the email's `Date: Tue, 28 Apr 2026` header against `PRODUCT_BRIEF.md` ("snapshot taken in mid-May 2026") and realized the invoice was post-dated 2 months into the future—turning a 39-day-old vendor into a "97-day-old" vendor to bypass the 90-day review window.
3. **Why NIC v1.1 government e-invoices (`dev_006.json`, `dev_007.json`, `dev_021.json`) should never touch an LLM.** Inspecting the three `.json` files showed they follow India's standard NIC e-Invoice schema (`DocDtls`, `SellerDtls`, `ValDtls`, `ItemList`, `PayDtls`, `RefDtls`). Writing `extract_from_einvoice_json()` cut LLM cost and latency on 10% of Meridian's volume to literally ₹0.00 and 0ms while guaranteeing 100% extraction and character-offset accuracy.

---

## The decision I'm least sure of

**How to handle `disp_03.txt` (Narmada Polymers LLP—an Indian GST-registered vendor in Gujarat billing in USD with an INR equivalent line for 18% IGST).**

In `predictions_disputed.jsonl`, I extracted the primary invoice currency and amounts in `USD` (`currency: "USD"`, `subtotal: "2240.00"`, `igst: "403.20"`, `total: "2643.20"`, `required_approvals: 2`, `review_reasons: ["foreign_currency", "domestic_foreign_currency"]`) while matching Narmada Polymers against `vendors.csv` so it isn't falsely flagged `vendor_unknown`.

- **Why I made it:** `AP_POLICY.md` §1 states *"A document in INR is domestic; a document in any other currency is foreign"*, and line 8 of `disp_03.txt` explicitly says `Invoice currency: USD`. Routing it with `foreign_currency` + `domestic_foreign_currency` and 2 approvals guarantees two humans verify the `88.00` index-linked exchange rate before payment.
- **What would show me it was wrong:** If Meridian's ERP / Treasury batch consumer expects every domestic NEFT payment instruction (`Orbit Bank, Vapi`) to be stored in `INR` (`2,32,601.60`) rather than `USD` (`2,643.20`), then storing `total: 2643.20` with `currency: USD` would either fail in the NEFT file generator or underpay the vendor `₹2,643.20` instead of `₹2,32,601.60` when approved.

---

## What I cut for time, and why

- **Multi-model escalation benchmarking (Part 4B):** Once deterministic validation (`validation.py`), 0-LLM `.json` parsing, and a single pass of `gemini-3.1-flash-lite` achieved 24/24 routing accuracy at ₹0.0138/doc and 2.16s p95 latency, building a multi-tier model cascade had much lower business value than building Part 4A's source-linked evidence viewer and server-side approval guards (though we still built retry/backoff and `LLM_FALLBACK_MODEL` support into `openai_compat.py`).
- **Inline field editing in the UI and SQLite integer-paise migration:** Left out to keep database schema changes backward-compatible with the starter test suite and focus on the highest-risk payment and compliance bugs first.

---

## With one more week

1. **Allow inline field corrections in the Reviewer UI before approval (Days 1–2):** Right now, if OCR garbles a GSTIN (`disp_01` `27AAKCS4B21M1ZW`) or date, a clerk can see the highlighted source span and reject/approve with a note, but can't edit `supplier_gstin` in-place and re-run `validation.run_checks()` with an audit trail of the manual edit.
2. **Migrate SQLite money columns from `REAL` to integer paise (`_paise INTEGER`) with a compatibility view (Day 2):** All validation and JSON formatting already use `Decimal("0.01")`, but storing integer paise in SQLite (`ARCHITECTURE.md` §Storage) removes the last trace of binary floating point in persistence.
3. **Add vendor callback verification workflow & `contact_phone` in `vendors.csv` (Day 3):** Add a dedicated `bank_change_verifications` table recording who called the vendor, at what phone number from `vendors.csv`, and block `/approve` on `bank_details_changed` until that record exists.
4. **Shadow-mode batch runner & drift alerting (Days 4–5):** Run Ledgerline in shadow mode against 500 historical invoices from Meridian's archive, alerting whenever `processing_error` exceeds 1% or when token/latency p95 drifts above 5 seconds.
