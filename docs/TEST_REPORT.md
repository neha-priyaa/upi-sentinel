# UPI Sentinel — Preloaded Scenario Test Report

**Date:** 2026-12-03 · **Suite:** all nine dashboard-preloaded scenarios + one duplicate-resubmission probe (10 cases)
**Runner:** `tests/run_scenario_report.py` (HTTP POST `/dispute` — the exact request the browser form sends)
**Targets:** pristine local instance (`http://127.0.0.1:8502`, fresh seeded DB, 0 prior audits) and the live deployment (`https://upi-sentinel-three.vercel.app`)
**Raw evidence:** `docs/report_local.md`, `docs/report_prod.md` · Supporting: 59/59 pytest tests pass (`pytest tests/`)

## Executive summary

- **Clean state: 10/10 PASS.** Every scenario returns its documented verdict, risk rating and the exact business rule that fired.
- **Production (warm instance): 8/10.** The two "misses" are the anti-double-refund (`previously_refunded`) and duplicate-claim (`duplicate_claim`) protections firing on disputes left by a previous evaluator session — i.e. the protections **work**, but the demo has no reset affordance, so a second reviewer sees different verdicts than the README promises.
- The reviewer's "two different decisions for the same unauthorized transaction reference" is the designed duplicate protection: 1st filing → 🚩 FLAG (dispute left OPEN), resubmission → ⛔ REJECT `duplicate_claim`. Verified in both environments.
- **Confirmed gap:** customer-claimed date/time is never validated against the ledger timestamp (reviewer fix #1). Detail in Findings.

## 1. Clean-state results (canonical — fresh seeded ledger, deterministic parser)

| # | Scenario | Account | UTR | Expected verdict | Expected rule | Actual verdict | Risk | Actual rules | NPCI | Result |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Eligible failed txn → AUTO-REFUND | ACC100001 | 41010020000101 | AUTO_REFUND | auto_refund_gate | AUTO_REFUND | LOW | auto_refund_gate | SENT | ✅ PASS |
| 2 | Unauthorized claim on SUCCESS txn → FLAG | ACC100002 | 41010020000102 | FLAG | unauthorized_allegation | FLAG | HIGH | multiple_claims_other_account, unauthorized_allegation | NOT_SENT | ✅ PASS |
| 3 | Already refunded → REJECT | ACC100004 | 41010020000105 | REJECT | previously_refunded | REJECT | HIGH | previously_refunded | NOT_SENT | ✅ PASS |
| 4 | Amount mismatch (claims ₹15,000, ledger ₹1,500) → FLAG | ACC100005 | 41010020000106 | FLAG | amount_mismatch | FLAG | MEDIUM | amount_mismatch | NOT_SENT | ✅ PASS |
| 5 | High-velocity account → FLAG | ACC100007 | 41010020000207 | FLAG | velocity_anomaly | FLAG | HIGH | velocity_anomaly, ledger_conflict | NOT_SENT | ✅ PASS |
| 6 | Ledger SUCCESS but claim says failed → FLAG | ACC100008 | 41010020000108 | FLAG | ledger_conflict | FLAG | MEDIUM | ledger_conflict | NOT_SENT | ✅ PASS |
| 7 | Duplicate pair → FLAG | ACC100003 | 41010020000104 | FLAG | repeated_txns | FLAG | MEDIUM | repeated_txns | NOT_SENT | ✅ PASS |
| 8 | Missing UTR → fail-safe FLAG | ACC100006 | — | FLAG | insufficient_evidence | FLAG | HIGH | record_missing, insufficient_evidence | NOT_SENT | ✅ PASS |
| 9 | Garbage / unclassifiable → fail-safe FLAG | ACC100010 | — | FLAG | insufficient_evidence | FLAG | HIGH | record_missing, insufficient_evidence | NOT_SENT | ✅ PASS |
| 10 | Scenario 2 resubmitted verbatim (duplicate claim) | ACC100002 | 41010020000102 | REJECT | duplicate_claim | REJECT | HIGH | duplicate_claim | NOT_SENT | ✅ PASS |

**10/10 passed, 0 failed.** Full input/audit evidence per case: `docs/report_local.md`.

## 2. Production results (deployed app, warm instance with prior evaluator state)

Pre-existing state before this run (left by the earlier evaluation session, persisted ~5¾ hours across requests):

| Audit | Account | UTR | Verdict | Dispute status |
|---|---|---|---|---|
| AUD-20261203-89408543 | ACC100001 | …101 | AUTO_REFUND | RESOLVED |
| AUD-20261203-438FAACD | ACC100002 | …102 | FLAG | **OPEN** |
| AUD-20261203-803B93A5 | ACC100002 | …102 | REJECT (duplicate_claim) | RESOLVED |

| # | Actual verdict | Result | Explanation |
|---|---|---|---|
| 1 | REJECT (`previously_refunded`, HIGH) | ❌ vs README | Correct protection: …101 already has a RESOLVED refund dispute from the earlier session — a second refund is rightly blocked. Expected only from a pristine instance. |
| 2 | REJECT (`duplicate_claim`, HIGH) | ❌ vs README | Correct protection: an OPEN dispute for …102 from ACC100002 already exists. Same explanation. |
| 3–9 | identical to clean run | ✅ | — |
| 10 | REJECT (`duplicate_claim`) | ✅ | Consistent. |

**8/10 passed.** The two divergences are stateful demo behaviour, not decision-logic errors — the same inputs on a cold (pristine) instance reproduce the clean-run table. Production runs the deterministic fallback parser (no OpenAI key configured), same as local, so verdict parity is expected.

## 3. Findings

**F1 · Claimed timestamp is never validated against the ledger (reviewer fix #1) — CONFIRMED, not fixed.**
Scenario 1: complaint says *“2nd December at 6:45 pm”*, ledger txn is `2026-12-01T18:42:36`, yet verdict is AUTO_REFUND. The fraud engine (`agent/fraud_engine.py`) has no claimed-vs-ledger datetime check, and the extracted datetime is itself unreliable — `agent/parser.py:166` fills missing fields with `default=datetime.now()`, so “2nd December” parses to Dec 2 with the **submission** time (09:48:30) spliced in. The displayed "Datetime" can disagree with both the complaint and the ledger without any rule firing.

**F2 · Repeated submissions are consistent by design — VERIFIED WORKING.**
FLAG verdicts persist an OPEN dispute; any later filing for the same UTR+account gets REJECT `duplicate_claim`; a resolved AUTO_REFUND gets REJECT `previously_refunded`. Reproduced in both environments (case 10). The UX issue is presentation: Overview/History show two verdicts for one UTR with no visible linkage or explanation of the rule.

**F3 · Bug — History page Parser and NPCI columns render blank.**
`LedgerStore.list_audit_records()` (`agent/ledger.py:219-221`) doesn't SELECT `parser_used` / `webhook_status`, but `templates/history.html:14` renders them. Data is persisted correctly (the detail view shows both) — this is a read-projection bug. One-line fix.

**F4 · Audit persistence — works while the instance is warm; resets on cold start by design.**
Production retained audit + NPCI records for ~5¾ hours (documented serverless behaviour, README "Deployment"). Evaluators arriving on a warm instance inherit prior disputes (see §2). Recommend: a visible “Reset demo state” affordance, or surfacing instance age, so stateful divergences aren’t mistaken for logic errors.

**F5 · Refund idempotency — VERIFIED WORKING.** Both the ledger `reversed` flag and the disputes table (`has_resolved_refund_dispute`) independently veto a second refund; case 3 (seeded) and production case 1 both prove it.

**F6 · Webhook reliability — functional, presentation partial.** Auto-refund produced `SENT` with 1 attempt, payload + ack persisted and replayable in the Webhook Monitor; failure classes (SENT/FAILED/TIMEOUT/UNREACHABLE) are stored per event but the page has no success/failure/retry **summary** counts (reviewer fix #5).

**F7 · Input validation — fail-safe by default.** Missing UTR (case 8) and unclassifiable text (case 9) both escalate instead of refunding; unknown UTR → `NOT_FOUND` → `record_missing` → FLAG (never a fabricated record); wrong amounts → `amount_mismatch` FLAG. Nothing crashed or refunded under malformed input; there is no explicit per-field error messaging, but the fail-safe default keeps it safe.

## 4. Reviewer's 7 priority fixes — status after testing

| # | Requested fix | Status |
|---|---|---|
| 1 | Timestamp validation | ❌ **Not implemented** (F1) — highest-value remaining fix |
| 2 | Duplicate dispute protection | ✅ Working (F2, case 10) |
| 3 | Refund idempotency | ✅ Working (F5) |
| 4 | Audit persistence | ✅ Within documented serverless limits; UX caveat (F4) |
| 5 | Webhook success/failure/retry display | ⚠️ Partial — statuses stored, no summary view (F6) |
| 6 | Decision explanations | ✅ Rules + reasoning + recommended action on every result page |
| 7 | Input validation | ✅ Fail-safe paths verified (F7); explicit field errors would be nicer |

## 5. Reproduce

```bash
cd upi-sentinel
# clean instance (isolated temp dir so stray servers can't pollute it)
mkdir -p /tmp/upi_iso_test
TMPDIR=/tmp/upi_iso_test NPCI_WEBHOOK_URL=http://127.0.0.1:8502 \
  python3 -m uvicorn webapp.app:app --host 127.0.0.1 --port 8502 &
python3 tests/run_scenario_report.py http://127.0.0.1:8502 local > docs/report_local.md
python3 tests/run_scenario_report.py https://upi-sentinel-three.vercel.app prod > docs/report_prod.md
pytest tests/ -q   # 59 passed
```

**Limitations:** verdicts were parsed from the rendered result pages (banner, chips, rules code) — the same facts the evaluator sees; backend SQLite state was additionally inspected directly. No browser-level rendering screenshots were taken, and production state was mutated by the test run (10 new audit records, audit IDs in `docs/report_prod.md`).

---

## Addendum (2026-12-03, post-fix build) — fixes implemented & verified

| Fix | Implementation | Verification |
|---|---|---|
| Timestamp validation (reviewer #1) | New `datetime_conflict` indicator: claimed **date** vs ledger date, tolerance ±1 day documented in `config.CLAIMED_DATE_TOLERANCE_DAYS` (`agent/fraud_engine.py` check 11, blocking in `config.BLOCKING_INDICATORS`, MEDIUM risk). Parser now merges the customer's stated wall-clock time instead of splicing submission time (`agent/parser.py`), so the displayed claimed datetime is the customer's own. | Scenario 1 unchanged (1-day skew tolerated, ✅ AUTO_REFUND); new preloaded scenario 10 (claim "5th October", ledger Dec 1) → 🚩 FLAG `datetime_conflict` |
| History Parser/NPCI columns blank (F3) | `list_audit_records()` now selects `parser_used`, `webhook_status` (`agent/ledger.py`) | Columns populated on the History page |
| Webhook success/failure/retry summary (reviewer #5) | `LedgerStore.npci_status_summary()` + status chips (SENT/FAILED/TIMEOUT/UNREACHABLE, retried events, total attempts) on the Webhook Monitor | Chips render; scenario 1 shows `SENT: 1` |
| Warm-state demo divergence (reviewer #4 UX) | **↺ Reset demo** button in the app header → `POST /reset` re-copies the pristine bundled seed (audit history cleared) | Verified: POST /reset → 303, audits 0 |
| Duplicate-claim scenario parity | Preloaded scenarios now 11 (webapp + Streamlit twins): #10 wrong-date FLAG, #11 repeat-claim REJECT | E2E suite extended to 11 cases |

**Post-fix E2E (fresh local instance): 11/11 PASS** (`docs/report_local.md`) · **pytest: 69/69** (10 new: parser time-merge, datetime_conflict engine/decision/config, ledger projection, webhook summary, reset endpoint). Rule precedence note: REJECT evidence (`previously_refunded`) outranks FLAG checks, so a wrong-date claim on an already-refunded UTR correctly REJECTs — scenario 10 deliberately uses an untouched UTR (`…109`) to isolate the datetime rule.
