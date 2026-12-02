# UPI Sentinel — Design Spec

**Date:** 2026-12-03
**Status:** Approved
**Context:** Ziro FDE AI Agent Development Round — first-level UPI dispute auditing agent prototype.

## 1. Objective

An AI agent that automates first-level UPI dispute auditing: it ingests a customer complaint (+ account ID + UPI reference number), extracts structured dispute data, verifies against a mock SQLite banking ledger, runs deterministic fraud checks, and issues an explainable verdict. The LLM only extracts; **deterministic business rules alone authorize refunds**.

## 2. Verdicts

Exactly one of:

| Verdict | Conditions |
|---|---|
| `AUTO_REFUND` | Ledger confirms txn; account matches; status FAILED (or beneficiary-not-credited equivalent); category refund-eligible; amounts match; not already reversed/refunded; zero blocking fraud flags; claim within TAT window. |
| `REJECT` | Reliable evidence claim is invalid: already refunded/reversed, or demonstrably duplicate claim (same UTR already disputed & resolved). |
| `FLAG_FOR_MANUAL_INVESTIGATION` | **Fail-safe default.** Missing/conflicting records, identity mismatch, amount mismatch, velocity anomalies, unauthorized allegations, uncertain parses, anything not clearly covered above. |

Precedence: safety checks first; uncertain → FLAG. Missing evidence never becomes a refund.

## 3. Architecture

```
upi-sentinel/
├── app.py                    # Streamlit dashboard (6 sections)
├── config.py                 # All thresholds & rule knobs
├── agent/
│   ├── models.py             # Pydantic contracts (extraction, ledger record, indicators, verdict, audit)
│   ├── parser.py             # OpenAI structured extraction + deterministic fallback (same schema)
│   ├── ledger.py             # SQLite access; never fabricates records
│   ├── fraud_engine.py       # Deterministic checks → FraudIndicators
│   ├── decision_engine.py    # Pure rule chain → Verdict + reasoning
│   └── audit.py              # AuditRecord assembly + persistence; orchestrates pipeline
├── database/
│   ├── schema.sql            # transactions, disputes, audit_records, npci_events
│   ├── seed.py               # ~120 synthetic txns incl. all designed edge cases
│   └── mock_ledger.db        # generated
├── webhook/
│   ├── api.py                # FastAPI POST /npci/chargeback mock switch
│   └── simulator.py          # Client with timeout/retry/failure handling, logging
├── tests/                    # pytest: 11 scenarios (10 required + fail-safe escalation)
├── requirements.txt, .env.example, README.md
```

**Flow:** intake → parser (LLM w/ fallback) → ledger verify → fraud engine → decision engine → audit record → webhook (if eligible) → dashboard/persistence.

## 4. Data Contracts (Pydantic)

- `DisputeExtraction`: upi_id?, utr?, claimed_amount?, txn_datetime?, merchant_name?, category (enum of 7 incl. UNKNOWN), customer_statement, parser_used, confidence.
- `LedgerRecord`: mirrors schema + query metadata (found: bool).
- `FraudIndicators`: named booleans + list of human-readable reasons; `risk_rating` LOW/MEDIUM/HIGH.
- `Verdict`: decision enum, triggered_rules, reasoning (ordered), recommended_action.
- `AuditRecord`: per Step 6 of requirements incl. npci webhook status.

## 5. Fraud Checks (configurable in config.py)

duplicate_utr_in_ledger; multiple_open_disputes_same_utr; repeated_txns_short_interval; velocity_anomaly (per-account txn count > threshold/window); amount_mismatch; account_upi_identity_mismatch; merchant_inactive; previously_refunded; record_missing_or_inconsistent.

## 6. Seed Data (~120 txns)

Fictional accounts (`ACC……`), VPA-style UPI IDs, fictional merchants. Deliberate cases: failed+eligible refund; unauthorized claim on SUCCESS txn; duplicate UTR pair; already-refunded; amount-mismatch; high-velocity account cluster; INACTIVE merchant failed txn; multi-dispute magnet UTR. Timestamps relative to seed run for realistic interval checks.

## 7. Webhook Simulation

`POST /npci/chargeback` validates payload, returns event ack (mock). Simulator posts with timeout, marks SENT/FAILED/TIMEOUT in `npci_events`, retries once on failure. All logging explicit. **Clearly labeled simulation — no real NPCI connectivity.**

## 8. Testing (pytest)

10 required scenarios + fail-safe escalation (garbage/uncertain complaint on ambiguous ledger → FLAG, never refund). Tests run against a temp copy of the DB; real ledger never mutated. Parser fallback tested with API unavailable (no key / forced failure). Webhook failure via monkeypatched transport.

## 9. Dashboard

6 sections: Overview (KPIs), New Dispute (form), Audit Results (decision, risk, ledger summary, rule explanations, next steps), Transaction Ledger (searchable), Audit History, Webhook Monitor. Deep navy/charcoal, teal/emerald accents, card-based.

## 10. Engineering Standards

Env vars only for keys; fallback parser ⇒ runs keyless; exceptions handled; structured logs; no fabricated ledger data; deterministic decisions; easy deploy (Streamlit Community Cloud documented).
