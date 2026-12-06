# Session 01: Implementation, Debugging, Testing & Evaluation

## 1. Baseline Starter Run on `gemini-3.1-flash-lite`
- Configured `.env` with `LLM_PROVIDER=openai_compat`, `LLM_MODEL=gemini-3.1-flash-lite`, `OPENAI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/`.
- Ran the unmodified starter `cli predict` on `data/invoices/dev`:
  - 23 of 24 documents failed with `Expecting value: line 1 column 1 (char 0)` because `gemini-3.1-flash-lite` wrapped its JSON output in ```` ```json ```` markdown fences and `cli.py` skipped all 23.
  - Only `dev_002` succeeded (because `dev_001`–`dev_003` were leaked in `_few_shot_examples()`), and `usage.cost_inr` was `0.0` (`gemini-3.1-flash-lite` missing from `pricing.py`).
- Ran `starter_diag.py` (stripping only markdown code fences so `json.loads` could parse the starter's responses):
  - Starter `run_eval.py` formula (with leaked `dev_001`–`dev_003` and skipping crashed `dev_016`): `263/276 = 95.3%`.
  - Removing the 3 leaked examples (`36` fields) and counting `dev_016` (`12` fields) as failed: `227/252 = 90.1%`.
  - Starter routing errors observed:
    - `dev_008` (totals mismatch of ₹900): routed `needs_review=False, reasons=[]`.
    - `dev_015` (duplicate of paid invoice `SIS/26-27/0018`): routed `needs_review=False, reasons=[]`.
    - `dev_016`: crashed with `Extra data` on pass 2 and skipped.
    - `dev_009`, `dev_017`, `dev_020`, `dev_021`: falsely flagged `tax_type_mismatch` by the LLM.
    - `dev_007` (credit note), `dev_014` (USD), `dev_017` (₹5,00,000): wrong `required_approvals` (`1` instead of `0`, `2`, `2`).
    - Starter `validation.py` `warnings`: flagged every Maharashtra intra-state invoice (`dev_001`, `dev_002`, `dev_005`, `dev_006`, `dev_007`, `dev_011`, `dev_012`, `dev_013`, `dev_015`, `dev_018`, `dev_019`, `dev_023`, `dev_024`) with `tax_type_mismatch` due to `BUYER_STATE_CODE = 27` (`int` vs `str`), and missed `dev_010` (`gstin_invalid`) and `dev_024` (`bank_details_changed`).

## 2. Backend & Frontend Implementation + Debugging Moments
- Implemented `config.py` (with `FeatureFlags` for `LEDGERLINE_FLAG_LINE_ITEM_MATH`, `LEDGERLINE_FLAG_FUTURE_INVOICE_DATE`, `LEDGERLINE_FLAG_OCR_GSTIN_SUSPECT`, `LEDGERLINE_FLAG_DOMESTIC_FOREIGN_CURRENCY`, `LEDGERLINE_FLAG_STRICT_AUTOMATION_NOTE`), `parsing.py`, `validation.py`, `extraction.py`, `pipeline.py`, `db.py`, `cli.py`, `api.py`, and `llm/pricing.py`.
- **Bug 1 caught by `pytest` (`parsing.py`):**
  - `_CURRENCY_CLEAN` initially used `r"(?i)\b(?:inr|usd|eur|gbp|rs\.?|re\.?)\b|[₹$€£]|/-"`.
  - On `"Rs. 66,375/-"`, `\b` matched between `s` and `.`, leaving `". 66,375"` -> parsed as `0.66`!
  - Fixed regex to `r"(?i)\b(?:inr|usd|eur|gbp|rs|re)\.?(?=\s|\d|$)|[₹$€£]|/-"`.
- **Bug 2 caught by `pytest` (`extraction.py`):**
  - `compute_evidence()` referenced `Decimal("100000")` without importing `Decimal` in `extraction.py`, raising `NameError: name 'Decimal' is not defined`.
  - Fixed by importing `Decimal` and using `Decimal(100000)`.
- **Bug 3 caught on `predictions_dev.jsonl` inspection (`extraction.py`):**
  - `dev_003.txt` had `"Narmada  Polymers LLP"` (double space in header) while the LLM returned `"Narmada Polymers LLP"`, causing exact substring search in `compute_evidence()` to miss `supplier_name`.
  - Updated `compute_evidence()` to fall back to whitespace-flexible regex while returning `raw_text[m.start():m.end()]` so `text` always equals the exact document slice.

## 3. Final Verification & Evaluation Results
- `pytest -q` in `backend/`: **49 passed** (offline with `FakeClient`).
- `npm run build` in `frontend/`: `tsc --noEmit && vite build` succeeded cleanly.
- `eval/run_eval.py` on `data/invoices/dev/`:
  - Field accuracy (12 starter fields): `287/288 = 99.7%` (only difference is `dev_015.invoice_number` `"SIS / 26-27 / 0018"` as printed vs `"SIS/26-27/0018"`).
  - Field accuracy (all 15 fields): `359/360 = 99.7%`.
  - Missed reviews: `0/13`.
  - Unnecessary reviews: `0/11`.
  - Exact `review_reasons` match: `24/24 = 100.0%`.
  - `required_approvals` match: `24/24 = 100.0%`.
  - Evidence slice fidelity (`raw_text[start:end] == text`): `247/247 = 100.0%`.
  - Average cost per document: `₹0.0138` (`₹0.3318` total across all 24 dev documents).
  - Latency p50 / p95: `1.50s / 2.16s`.
