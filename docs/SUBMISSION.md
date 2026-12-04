# Ziro Agent Studio — Submission Pack (UPI Sentinel)

**Framework:** Custom Python (FastAPI + Pydantic + SQLite; Streamlit twin included)
**Live demo:** https://upi-sentinel-three.vercel.app
**Repo (public):** https://github.com/neha-priyaa/upi-sentinel
**Video:** see docs/DEMO_VIDEO_SCRIPT.md → record → upload unlisted → paste URL here

---

## Form field 1 — "How your agent works, step by step" (paste-ready)

Custom Python agent (FastAPI + Jinja on Vercel, Pydantic contracts, SQLite mock ledger). Input: dispute message + customer account ID + UPI reference number, POSTed to /dispute. (1) PARSE — an OpenAI structured-extraction parser with a deterministic regex fallback extracts UTR, UPI ID, claimed amount, claimed date, merchant and category (unauthorized / failed / duplicate / debited-not-credited / etc.). (2) VERIFY — it queries the seeded core-banking ledger for ground truth: transaction existence, timestamp, amount, account & UPI identity, reversal status, merchant status; unknown UTRs are never fabricated. (3) DETECT — a fraud engine runs 12 deterministic checks: velocity >5 txns/hour, duplicate-payment patterns, claimed-vs-ledger date conflict, amount/identity mismatch, already-refunded and duplicate-claim history, merchant-inactive and ledger-conflict patterns. (4) DECIDE — a pure rule-chain decision engine (REJECT evidence > FLAG conditions > auto-refund eligibility gate) issues AUTO_REFUND / REJECT / FLAG_FOR_MANUAL_INVESTIGATION with logged reasoning — the LLM only parses text and can never authorise money movement. Output: a structured audit record (risk rating, ledger verification status, triggered rules, evidence, recommended action), plus a simulated chargeback webhook to the mock NPCI dispute switch for auto-refunds, with SENT/FAILED/TIMEOUT/UNREACHABLE delivery tracking. All audits are browsable in the app's History and Webhook Monitor views.

## Form field 2 — "How you tested it, including one case where it fails safely" (paste-ready)

69 pytest unit tests across parser, ledger, fraud engine, decision engine, pipeline, webhook and web-app layers, plus an end-to-end runner (tests/run_scenario_report.py) that replays 11 preloaded dispute scenarios over HTTP against the live deployment — 11/11 pass; the full report with inputs, expected vs actual verdicts is in docs/TEST_REPORT.md. Fail-safe case: a complaint with a missing UTR or unclassifiable text ("hello what is this app I want to know my balance") can't be verified against the ledger, so the agent refuses to act and returns FLAG_FOR_MANUAL_INVESTIGATION (insufficient_evidence) — never a refund. Two more safety behaviours are tested: re-filing an already-resolved dispute returns REJECT (previously_refunded / duplicate_claim — no double payouts), and an NPCI webhook outage is recorded as TIMEOUT/UNREACHABLE without breaking the audit pipeline.

---

## Pre-submit checklist

- [x] Public repo with run instructions in README
- [x] Live demo deployed and reset to pristine state
- [ ] **Record the 2–3 min video** (script: docs/DEMO_VIDEO_SCRIPT.md) → YouTube unlisted
- [ ] Paste both form texts above into Ziro Agent Studio
- [ ] Framework select: **Custom Python**
- [ ] Submit (up to 5 updates allowed before the deadline)

## Interview prep (voice interview with Zoya — know every part)

1. **Why deterministic decisions?** The LLM extracts; rules decide. `agent/decision_engine.decide()` is a pure function — explainable, testable, auditable.
2. **Rule precedence:** REJECT evidence (previously_refunded, duplicate_claim) > FLAG conditions > auto-refund gate (ledger FAILED, refund-eligible category, no blocking indicator, within TAT).
3. **Fail-safe default:** missing/conflicting evidence escalates — PENDING ledger state, date conflicts, unclassifiable text all FLAG, never refund.
4. **Timestamp rule:** claimed DATE vs ledger date, ±1-day tolerance (timezone/parsing noise), larger divergence → `datetime_conflict` FLAG; time-of-day is advisory (complaints are imprecise).
5. **Serverless state:** ledger copied to /tmp per cold start; `POST /reset` restores pristine demo state.
6. **Numbers to quote:** 127 seeded transactions, 12 fraud checks (11 indicators + TAT), 69 tests, 11 E2E scenarios, 3 verdicts.
