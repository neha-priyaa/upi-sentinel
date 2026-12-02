# UPI Sentinel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> **Execution note:** User directive requires immediate in-session implementation — executed inline in this session.

**Goal:** AI agent that audits UPI disputes: LLM/fallback extraction → SQLite ledger verification → deterministic fraud rules → explainable verdict (AUTO_REFUND / REJECT / FLAG_FOR_MANUAL_INVESTIGATION) → audit record + NPCI webhook simulation + Streamlit dashboard.

**Architecture:** Modular pipeline (`agent/`), SQLite persistence, Pydantic contracts, deterministic decision engine (LLM never authorizes refunds), FastAPI mock NPCI switch, Streamlit UI.

**Tech Stack:** Python 3.12, Streamlit, SQLite3, Pydantic v2, OpenAI SDK (optional at runtime), FastAPI/uvicorn, pandas, pytest, requests/httpx.

---

## File Map

| File | Responsibility |
|---|---|
| `config.py` | All thresholds/knobs: TAT_DAYS=45, VELOCITY_MAX_PER_HOUR=5, REPEATED_TXN_WINDOW_MIN=10, OPENAI_MODEL, DB path resolution, refund-eligible categories |
| `database/schema.sql` | `transactions`, `disputes`, `audit_records`, `npci_events` |
| `database/seed.py` | Creates db from schema, seeds ~120 synthetic txns incl. 10 edge cases (deterministic seed=42) |
| `agent/models.py` | Pydantic: `DisputeCategory` enum, `DisputeExtraction`, `LedgerRecord`, `FraudIndicators`, `Verdict`, `Decision`, `RiskRating`, `AuditRecord`, `ParserMode` |
| `agent/parser.py` | `parse_dispute(text)` → extraction; OpenAI structured path w/ short timeout → regex/keyword fallback; records `parser_used` + `confidence` |
| `agent/ledger.py` | `LedgerStore` (read: `get_transaction(utr)`, `account_exists`, `count_txns_window`, `count_disputes(utr)`; write: `record_dispute`, `record_audit`, `record_npci_event`, `mark_dispute_resolved`) — never fabricates |
| `agent/fraud_engine.py` | `run_fraud_checks(extraction, ledger_record, account_id, store)` → `FraudIndicators` (named booleans + reasons + risk rating) |
| `agent/decision_engine.py` | `decide(extraction, ledger_record, indicators)` → `Verdict` (pure function) |
| `agent/audit.py` | `AuditRecord.build(...)` + `handle_dispute(account_id, utr, complaint)` orchestrator incl. webhook dispatch for AUTO_REFUND |
| `webhook/api.py` | FastAPI app: `POST /npci/chargeback` (mock switch), `GET /health` |
| `webhook/simulator.py` | `NpciSimulator.send_chargeback(payload)` → status SENT/FAILED/TIMEOUT/UNREACHABLE, 1 retry, logs + persists event |
| `app.py` | Streamlit dashboard, 6 sections, navy/teal theme, `analyze_dispute()` |
| `tests/` | `conftest.py` (temp DB fixture), `test_parser.py`, `test_ledger.py`, `test_decisions.py` (10 scenarios + fail-safe), `test_webhook.py` |
| `README.md`, `.env.example`, `requirements.txt` | Docs, env template, deps |

## DB Schema (key columns)

- `transactions(utr TEXT PK, account_id, upi_id, counterparty_upi, merchant_name, merchant_status TEXT CHECK IN ('ACTIVE','INACTIVE'), amount REAL, status TEXT CHECK IN ('SUCCESS','FAILED','PENDING'), txn_timestamp TEXT, reversed INTEGER DEFAULT 0, reversal_timestamp TEXT, remarks TEXT)`
- `disputes(dispute_id TEXT PK, utr, account_id, category, claimed_amount REAL, verdict, status TEXT DEFAULT 'OPEN', created_at)`
- `audit_records(audit_id TEXT PK, account_id, upi_id, utr, category, claimed_amount REAL, verified_amount REAL, ledger_status, risk_rating, indicators TEXT, rules TEXT, verdict, reasoning TEXT, recommended_action, parser_used, webhook_status TEXT DEFAULT 'NOT_SENT', webhook_event_id TEXT, extraction TEXT, created_at)`
- `npci_events(event_id TEXT PK, audit_id, utr, payload TEXT, response_status TEXT, response_body TEXT, attempts INTEGER, created_at)`

## Decision Engine — exact rule chain (first match wins)

1. `record_missing` (no ledger row) → **FLAG**, HIGH — fail-safe.
2. `previously_refunded` (txns.reversed=1 OR resolved REFUND dispute for UTR) → **REJECT**.
3. `duplicate_claim` (OPEN dispute on UTR by same account) → **REJECT**.
4. `multiple_claims_other_account` (dispute on UTR by *different* account) → **FLAG**, HIGH.
5. `identity_mismatch` (account_id ≠ ledger account, or provided upi_id ≠ ledger upi_id) → **FLAG**, HIGH.
6. `amount_mismatch` (claimed present and ≠ ledger amount) → **FLAG**, MEDIUM.
7. `unauthorized_allegation` (category UNAUTHORIZED) → **FLAG**, HIGH (always manual per policy).
8. `velocity_anomaly` or `repeated_txns` → **FLAG**, HIGH / MEDIUM resp.
9. `ledger_conflict` (ledger SUCCESS but claim says failed/not-credited, or merchant_status INACTIVE on SUCCESS) → **FLAG**, MEDIUM.
10. `insufficient_evidence` (category UNKNOWN, or missing utr/amount/account in extraction+input) → **FLAG**.
11. **AUTO_REFUND gate (all must hold):** status=FAILED ∧ category ∈ {FAILED_TRANSACTION, DEBITED_NOT_CREDITED} ∧ amount match ∧ identity match ∧ not reversed ∧ no blocking indicators ∧ within TAT_DAYS → **AUTO_REFUND**, LOW.
12. Residual → **FLAG** (fail-safe).

Risk rating derived from worst triggered indicator (HIGH > MEDIUM > LOW). Reasoning = ordered human-readable list; every verdict cites its rule IDs.

## Seed Edge Cases (UTR conventions)

- ` FAIL00000001` style — concrete UTRs: `10012024123456` failed+eligible (2 days ago); `10022024123456` SUCCESS + target of unauthorized claim; `10032024123456`/`10032024123457` duplicate pair within 3 min; `10042024123456` reversed=1 (already refunded); `10052024123456` amount 1500 vs claim 15000 test; `10062024123456` multi-dispute magnet; velocity account with 8 txns in 1 hour; INACTIVE merchant failed txn; plus ~110 normal mixed txns across ~15 accounts/merchants (fictional, seed=42).

## Test Matrix (pytest)

1. eligible failed → AUTO_REFUND; 2. invalid UTR → FLAG record_missing; 3. account mismatch → FLAG identity; 4. duplicate dispute → REJECT; 5. already refunded → REJECT; 6. velocity → FLAG high-risk; 7. amount mismatch → FLAG; 8. missing required info → FLAG/parse-safe; 9. parser fallback w/ API down → identical schema via fallback; 10. webhook failure handled (monkeypatched transport) → FAILED/TIMEOUT status recorded; 11. **fail-safe:** ambiguous complaint on SUCCESS txn → FLAG (never refund). Fixture copies seeded DB to tmp_path; primary DB untouched.

## Task Order

1. Scaffold: requirements.txt, .env.example, config.py, schema.sql, agent/models.py → commit
2. seed.py → run → verify counts/edge cases → commit
3. TDD: ledger.py + test_ledger.py → commit
4. TDD: parser.py fallback + test_parser.py → commit
5. TDD: fraud_engine.py + tests → commit
6. TDD: decision_engine.py + test_decisions.py (matrix 1–8, 11) → commit
7. audit.py orchestrator (missing-info case) → commit
8. TDD: webhook simulator + api (test_webhook.py incl. failure) → commit
9. app.py dashboard → smoke-run headless → commit
10. README + examples + deploy docs → commit
11. Full `pytest -v`, flake8-style sanity, end-to-end CLI demo, final report
