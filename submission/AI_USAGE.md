# How I worked with AI

## Tools and models

- **Interactive CLI coding agent:** OpenCode CLI (`opencode-go/gemini-4-argon`) used for codebase exploration, test scaffolding, running starter vs. fixed evaluations, and verifying character-offset slices.
- **Pipeline LLM:** Google Gemini (`gemini-3.1-flash-lite`) via the OpenAI-compatible `/v1beta/openai/chat/completions` endpoint (`LLM_PROVIDER=openai_compat`).

## How I set up context

Instead of jumping straight into editing code, I had the agent read all 6 markdown documents in `docs/`, all 3 reference files in `data/reference/`, all 24 `dev` documents + `ground_truth/dev.jsonl`, all 6 `disputed` documents, and every Python/TypeScript file in `backend/` and `frontend/`. Having the full policy (`AP_POLICY.md`), stakeholder thread (`STAKEHOLDER_THREAD.md`), and raw invoice texts in context up front meant we caught cross-file issues immediately—like `BUYER_STATE_CODE = 27` (int vs string), `pricing.py`'s 1,000x unit error matching Deepak's $165 vs ₹15 email, and `disp_06.eml`'s post-dated `25/06/2026` invoice date vs its `28 Apr 2026` email `Date:` header.

## My workflow

1. **Audit & Part 0 first:** Walked through every document and code file before touching `backend/` or `frontend/`, and wrote `submission/FIRST_HOUR.md`.
2. **Baseline measurement:** Ran the unmodified starter on `gemini-3.1-flash-lite` (and a fence-stripped diagnostic script) to record what the starter actually outputs on `dev_001`–`dev_024`.
3. **Deterministic core & test-driven fixes:** Moved all 11 policy rules and `compute_required_approvals()` into `validation.py`, fixed `parsing.py` (`Rs.`, `/-`, `lakh`, Indian vs US dates), added bank-account masking (`mask_sensitive_text`) and 0-LLM `.json` e-invoice extraction (`extract_from_einvoice_json`), and hardened `/approve` in `api.py`.
4. **Disputed rulings & Part 4A UI:** Implemented the 5 feature flags (`LEDGERLINE_FLAG_*`), exact character-offset evidence finder (`compute_evidence`), and the React source-highlighting reviewer UI.
5. **Verification:** Checked every generated line in `predictions_dev.jsonl` and `predictions_disputed.jsonl`, ran `pytest` (49 tests offline) and `npm run build`.

## Where the AI was wrong

1. **Regex word-boundary bug on `"Rs. 66,375/-"` in `parsing.py` (`submission/ai-logs/01_implementation_and_eval.md`):**
   - **What happened:** When writing `_CURRENCY_CLEAN` in `parsing.py` to strip `Rs.` and `Rs`, the AI wrote `r"(?i)\b(?:inr|usd|eur|gbp|rs\.?|re\.?)\b|[₹$€£]|/-"`. Because `.` is not a word character, `\b` after `rs\.?` matched right between `s` and `.`, leaving the leading period `.` behind in `". 66,375/-"`—which then parsed `"Rs. 66,375/-"` (`dev_003.txt`) as `0.66` (`Decimal(".66375")` quantized to `0.66`)!
   - **How I noticed & fixed it:** I went along with the regex at first, then ran `pytest` (`test_parse_amount_rs_prefix_and_slash_dash_suffix`) and saw `AssertionError: assert 0.66 == 66375.0`. Replaced the trailing `\b` with `\.?(?=\s|\d|$)`.
2. **Missing `Decimal` import in `extraction.py` (`submission/ai-logs/01_implementation_and_eval.md`):**
   - **What happened:** The AI used `Decimal("100000")` inside `compute_evidence()` in `extraction.py` to match `"1.2 lakh"` spans (`dev_005.eml`), assuming `Decimal` was already imported because `parse_decimal` was imported from `.parsing`.
   - **How I noticed & fixed it:** Running `pytest` failed with `NameError: name 'Decimal' is not defined` on `extraction.py:293`. Imported `Decimal` from `decimal` and simplified `Decimal(100000)`.
3. **ALL-CAPS vs Title-Case `supplier_name` extraction breaking exact evidence spans (`submission/ai-logs/01_implementation_and_eval.md`):**
   - **What happened:** On our first full `cli predict` run, the LLM extracted `"SITARA INDUSTRIAL SUPPLIES PVT. LTD."` from the top banner of `dev_001.txt`, whereas `dev.jsonl` used `"Sitara Industrial Supplies Pvt. Ltd."` from the signatory line, and on `dev_003.txt` (`"Narmada  Polymers LLP"` with two spaces in the header) exact string matching missed the `supplier_name` evidence span.
   - **How I noticed & fixed it:** Inspected `predictions_dev.jsonl`, saw `supplier_name` missing from `dev_003`'s `evidence` dict, and updated both the prompt instruction and `compute_evidence()` to handle multi-space OCR headers while returning the exact slice from `raw_text`.

## What I deliberately didn't delegate, and why

- **Rulings on the 6 disputed documents (`submission/RULINGS.md`) and policy trade-offs:** Deciding whether to auto-fix OCR GSTINs (`disp_01`), how to treat a revised invoice for an already-paid invoice number (`disp_02`), and whether to grant CFO Anita Rao's zero-click <₹10k auto-approval request are business risk decisions where an AI assistant will happily argue whichever side you prompt it for.
- **Ranking the top 8 findings by business impact (`submission/FINDINGS.md`) and final rollout recommendation (`submission/EVAL_REPORT.md`):** Weighing a ₹85 manual review against a ₹3.8 lakh bank-change fraud or 45-day MSME late-payment interest requires owning the financial recommendation.

## Time

About **5.5 hours** total:
- **0.75h:** Reading all docs, reference CSVs, 24 dev docs, 6 disputed docs, codebase, and writing `FIRST_HOUR.md`.
- **1.5h:** Rebuilding `validation.py`, `parsing.py`, `extraction.py` (PII masking + 0-LLM e-invoice JSON fast path + evidence offsets), `pipeline.py`, `api.py`, and `pricing.py`.
- **1.0h:** Building Part 4A reviewer UI (`App.tsx`, `api.ts`, `styles.css`) and writing 49 unit/regression tests.
- **0.75h:** Running starter vs. fixed evaluations on `gemini-3.1-flash-lite` and verifying `predictions_dev.jsonl` and `predictions_disputed.jsonl`.
- **1.5h:** Writing `FINDINGS.md`, `RULINGS.md`, `EVAL_REPORT.md`, `DECISIONS.md`, `REFLECTION.md`, and `AI_USAGE.md`.

## Transcripts

- `submission/ai-logs/00_first_hour.md`: Initial codebase, policy, and data audit session before code changes.
- `submission/ai-logs/01_implementation_and_eval.md`: Implementation, debugging (`Rs.` regex bug, `Decimal` import, evidence spans), test runs, and evaluation session.
