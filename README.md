# 🛡️ UPI Sentinel — AI-Powered UPI Dispute Audit & Resolution Agent

> **Prototype for the Ziro FDE AI Agent Development Round.**
> **Live on Vercel: https://upi-sentinel-three.vercel.app**
> All data, accounts, merchants and the NPCI integration are **synthetic simulations**. No real customer, bank, or NPCI systems are involved.

UPI Sentinel automates **first-level UPI dispute auditing** for banking fraud operations: it reads a customer complaint, extracts structured facts (LLM with deterministic fallback), verifies them against a mock banking ledger, runs deterministic fraud checks, and issues an **explainable verdict** — with every decision made by **deterministic business rules, never by the LLM**.

## Verdicts

| Verdict | Meaning |
|---|---|
| ✅ `AUTO_REFUND` | Ledger proves the transaction FAILED, claim is refund-eligible, identity/amounts verify, no blocking fraud flags, within TAT. |
| ⛔ `REJECT` | Positive proof the claim is invalid (already refunded, demonstrably duplicate claim). |
| 🚩 `FLAG_FOR_MANUAL_INVESTIGATION` | **Fail-safe default** — missing/conflicting/uncertain evidence, identity mismatches, velocity anomalies, unauthorized allegations. |

## Architecture

```
complaint + account + UTR
        │
        ▼
┌──────────────┐   ┌──────────────┐   ┌──────────────┐   ┌──────────────┐
│ 1·2 PARSER   │──▶│ 3 LEDGER     │──▶│ 4 FRAUD      │──▶│ 5 DECISION   │
│ OpenAI or    │   │ VERIFY       │   │ ENGINE       │   │ ENGINE       │
│ deterministic│   │ SQLite, never│   │ 14 checks    │   │ pure rules   │
│ fallback     │   │ fabricates   │   │ + reasons    │   │ (no LLM)     │
└──────────────┘   └──────────────┘   └──────────────┘   └──────┬───────┘
                                                                ▼
                                              ┌──────────────────────────────┐
                                              │ 6 AUDIT RECORD (SQLite)      │
                                              │ 7 NPCI WEBHOOK SIMULATION    │──▶ mock switch (FastAPI)
                                              └──────────────────────────────┘
                                                                ▼
                                                   Streamlit dashboard (6 views)
```

| Component | File | Responsibility |
|---|---|---|
| Contracts | `agent/models.py` | Pydantic models shared by every stage |
| Parsing | `agent/parser.py` | OpenAI structured extraction → regex/keyword fallback (same schema) |
| Ledger | `agent/ledger.py` | SQLite reads/writes; **never fabricates records** |
| Fraud | `agent/fraud_engine.py` | Deterministic checks, each with a human-readable reason |
| Decision | `agent/decision_engine.py` | Pure rule chain → verdict + reasoning |
| Orchestrator | `agent/audit.py` | Full pipeline + persistence + webhook dispatch |
| Webhook | `webhook/api.py`, `webhook/simulator.py` | **Simulated** NPCI chargeback switch + client w/ timeout & retry |
| Dashboard | `app.py` | 6-section fintech operations UI |
| Config | `config.py` | Every threshold/knob, documented |

## Quick Start

```bash
cd upi-sentinel
pip install -r requirements.txt

# 1. Seed the mock ledger (~127 synthetic transactions, deterministic)
python database/seed.py

# 2. (optional, separate terminal) start the mock NPCI dispute switch
python -m webhook.api          # http://127.0.0.1:8001

# 3. run the dashboard
streamlit run app.py           # http://localhost:8501
```

The app runs **fully without an OpenAI key** (deterministic fallback parser). To enable LLM extraction: `cp .env.example .env`, set `OPENAI_API_KEY`, and export it (`set -a; source .env; set +a` on macOS/Linux).

## Run the Tests

```bash
pytest tests/ -v                # 69 tests
pytest tests/ --cov=agent --cov=webhook   # with coverage (pytest-cov)
```

Covers all 10 required scenarios (eligible refund, invalid UTR, account mismatch, duplicate dispute, already refunded, velocity, amount mismatch, missing info, API unavailable, webhook failure) **plus documented fail-safe tests** proving uncertain disputes escalate instead of refunding (`test_pending_txn_escalates_not_refunds`, `test_success_txn_with_failed_claim_never_refunds`, `test_missing_utr_fail_safe`), the claimed-date vs ledger-date validation, the demo-reset endpoint, and webhook status aggregation.

## Example Inputs & Expected Outputs

| # | Scenario | Account | UTR | Expected verdict |
|---|---|---|---|---|
| 1 | Failed txn, merchant not credited | `ACC100001` | `41010020000101` | ✅ AUTO_REFUND (LOW) |
| 2 | Unauthorized claim on successful txn | `ACC100002` | `41010020000102` | 🚩 FLAG (HIGH) |
| 3 | Already refunded txn | `ACC100004` | `41010020000105` | ⛔ REJECT |
| 4 | Claims ₹15,000, ledger says ₹1,500 | `ACC100005` | `41010020000106` | 🚩 FLAG (amount_mismatch) |
| 5 | 8 txns in 49 min (velocity) | `ACC100007` | `41010020000207` | 🚩 FLAG (velocity_anomaly) |
| 6 | Ledger SUCCESS but claim says failed | `ACC100008` | `41010020000108` | 🚩 FLAG (ledger_conflict) |
| 7 | Duplicate payment pair | `ACC100003` | `41010020000104` | 🚩 FLAG (repeated_txns) |
| 8 | No UTR provided | `ACC100006` | — | 🚩 FLAG (fail-safe) |
| 9 | Garbage / unclassifiable complaint | `ACC100010` | — | 🚩 FLAG (fail-safe) |
| 10 | Claim date conflicts with ledger | `ACC100009` | `41010020000109` | 🚩 FLAG (datetime_conflict) |
| 11 | Same dispute filed twice | `ACC100002` | `41010020000102` | 1st 🚩 FLAG (OPEN) → 2nd ⛔ REJECT (duplicate_claim) |

Sample complaint (scenario 1):
```
I paid Rs 2499 to ZippyCart Online on 2nd December at 6:45 pm but the money was
debited and the merchant never received it. Transaction reference number is
41010020000101. Please refund. My UPI is aarav.sharma@okhdfc.
```

The dashboard's **New Dispute** page has a *Load example scenario* dropdown preloading all of these.

## Safety & Engineering Doctrine

1. **The LLM never authorizes money movement.** `decision_engine.decide()` is a pure function of (extraction, ledger facts, fraud indicators). The extraction can only influence *which facts are checked*.
2. **Customer text is untrusted input.** It is parsed as data, never followed as instructions.
3. **Fail-safe default.** Missing, conflicting, or uncertain evidence → `FLAG_FOR_MANUAL_INVESTIGATION`. A `PENDING` ledger state, a UTR disagreement between form and complaint, an unclassifiable complaint — all escalate, never refund.
4. **The ledger is never fabricated.** Unknown UTR → `NOT_FOUND`, never a synthesized record.
5. **Webhook trouble never breaks audits.** Transport failures are recorded (`SENT/FAILED/TIMEOUT/UNREACHABLE`) for retry.
6. **No secrets in code.** Keys come from env vars; `.env.example` documents them; `.gitignore` excludes `.env` and `*.db`.

**Configured thresholds** (all in `config.py`, documented assumptions): velocity > 5 txns/hour → anomaly; identical amount+counterparty within 10 min → duplicate pattern; dispute TAT window 45 days; claimed-vs-ledger **date** tolerance ±1 day (larger divergence → `datetime_conflict` FLAG — time-of-day is advisory because complaint wording is imprecise); refund-eligible categories = `failed_transaction`, `debited_not_credited` (only when ledger status = `FAILED`); `unauthorized` allegations always require investigation.

## Testing Summary

- **69 pytest tests** across parser, ledger, fraud engine, decision engine, pipeline, webhook, and web-app layers.
- Tests run against a **temp copy** of the seeded DB — the real ledger is never mutated.
- Webhook transport is faked via monkeypatching; the mock switch API is tested in-process via FastAPI `TestClient`.
- Determinism test: identical inputs always produce the identical verdict.

## Deployment (Vercel — live)

The production deployment is the **FastAPI + Jinja twin** of the Streamlit dashboard (`webapp/app.py`, `templates/`, entrypoint `api/index.py`), deployed as a Vercel Python serverless function:

```bash
vercel deploy --prod --yes
```

Serverless behaviour, by design:
- The bundled seeded ledger (`data/mock_ledger.db`) is copied to `/tmp` at cold start — **every fresh instance starts from pristine demo state**; audit history persists while the instance stays warm and resets on cold starts/redeploys. A **↺ Reset demo** button (header) restores the pristine ledger on a warm instance at any time via `POST /reset` — use it if earlier disputes are changing scenario outcomes.
- The mock NPCI dispute switch runs **inside the same app** (`POST /npci/chargeback`); the simulator posts to the public production URL via the `NPCI_WEBHOOK_URL` env var (set it to your `*.vercel.app` alias — deployment-internal URLs are blocked by Vercel Authentication).

## Deployment (Streamlit Community Cloud — local variant)

1. Push this repo to GitHub.
2. In Streamlit Community Cloud: **New app →** pick the repo, branch `main`, main file `app.py`.
3. Add secret `OPENAI_API_KEY` (optional) in the app's *Settings → Secrets*.
4. The DB must exist at deploy time: `data/mock_ledger.db` is generated by `python database/seed.py` — commit it **once** for cloud deploys (or add an app-startup seeding hook). Note: cloud apps get ephemeral storage; audit history resets on redeploy. For persistent demo data, run locally.

> The FastAPI webhook simulator can be deployed separately (e.g. `uvicorn webhook.api:app`) and pointed to via the `NPCI_WEBHOOK_URL` env var.

## Known Limitations

- Prototype: no auth/roles, no real money movement, single-tenant SQLite.
- Complaint parsing is English/heuristic; LLM path improves it when a key is configured.
- NPCI integration is a **simulation** by design (clearly labeled everywhere).
- Timestamp-dependent checks (TAT, velocity) operate on seeded relative dates.

## Demo Walkthrough (2–3 min)

1. `streamlit run app.py` → **Overview** shows the KPI strip (all zeros on a fresh DB).
2. **New Dispute** → load scenario *1 · Eligible failed txn* → **Analyze**: verdict ✅ AUTO-REFUND, ledger checks all green, rule `auto_refund_gate`, refund recommendation; the mock switch (if running) shows `NPCI: SENT`.
3. Load scenario *2 · Unauthorized* → 🚩 FLAG, HIGH risk, forensics rationale. Load scenario *10 · Wrong-date claim* → 🚩 FLAG `datetime_conflict`. Re-submit scenario *11* (same claim twice) → 2nd filing is ⛔ REJECT `duplicate_claim`.
4. **Audit History** → the two filings with timestamps, risk, rules; inspect full JSON.
5. **Transaction Ledger** → search `4101002` to see the designed edge cases.
6. **Webhook Monitor** → event payload + ack from the mock switch; health button confirms the simulation endpoint.
