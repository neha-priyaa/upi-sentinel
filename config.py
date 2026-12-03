"""Central configuration for UPI Sentinel.

Every fraud-check threshold and business-rule knob lives here so behaviour is
auditable and tunable without touching engine logic. All values are documented
assumptions for the prototype; a production deployment would load these from a
risk team's policy service.
"""

from __future__ import annotations

import os
from pathlib import Path

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent

# DB lives outside version control (seed.py regenerates it deterministically).
DB_PATH = Path(
    os.environ.get("UPI_SENTINEL_DB", PROJECT_ROOT / "data" / "mock_ledger.db")
)

# ---------------------------------------------------------------------------
# LLM extraction (optional upgrade — never used for decisions)
# ---------------------------------------------------------------------------

OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
OPENAI_TIMEOUT_SECONDS = 12  # short on purpose: disputes must not hang the UI

# ---------------------------------------------------------------------------
# Fraud engine thresholds (documented assumptions)
# ---------------------------------------------------------------------------

# A customer account making more than this many UPI txns within one hour is a
# velocity anomaly (possible mule account / bot pattern).
VELOCITY_MAX_TXNS_PER_HOUR = 5
VELOCITY_WINDOW_HOURS = 1.0

# Two txns of identical amount to the identical counterparty within this many
# minutes are treated as a probable accidental duplicate.
REPEATED_TXN_WINDOW_MINUTES = 10

# Customer-claimed transaction DATE vs ledger date tolerance (in days). UPI
# complaints are frequently imprecise ("yesterday night"), and a one-day skew
# is almost always timezone / cross-midnight / fuzzy-parsing noise, so within
# one day the claim is accepted as verified. A LARGER divergence means the
# customer's stated timing cannot be reconciled with the ledger record and the
# dispute must be reviewed by a human (datetime_conflict -> FLAG).
CLAIMED_DATE_TOLERANCE_DAYS = 1

# How far back a dispute may reference a transaction (Turn Around Time).
# RBI's customer complaint TAT reference window for UPI is 3 business days,
# but the prototype's seed data spans a wider demo window, so we use a
# generous 45-day audit window. Claims outside it are flagged, not rejected.
TAT_DAYS = 45

# Maximum number of *open* disputes allowed against one UTR before the engine
# treats further claims from the same account as demonstrably duplicate.
MAX_OPEN_DISPUTES_PER_UTR = 1

# ---------------------------------------------------------------------------
# Decision engine — refund-eligible categories
# ---------------------------------------------------------------------------

# Only these categories can ever reach AUTO_REFUND, and only when the ledger
# proves the transaction FAILED (money deterministically recoverable bank-side).
# DUPLICATE_PAYMENT, UNAUTHORIZED, INCORRECT_AMOUNT, MERCHANT_DISPUTE always
# require human investigation — too much context for first-level automation.
REFUND_ELIGIBLE_CATEGORIES = {"failed_transaction", "debited_not_credited"}

# Merchant status is a bank-side refund does NOT depend on merchant health
# for FAILED transactions: money never left the payer bank's suspense, so an
# INACTIVE merchant does not block a failed-transaction auto refund. It does
# force FLAG for successful-transaction merchant disputes (rule 9).
#
# Blocking indicators: any indicator in this set vetoes AUTO_REFUND.
BLOCKING_INDICATORS = {
    "record_missing",
    "previously_refunded",
    "duplicate_claim",
    "multiple_claims_other_account",
    "identity_mismatch",
    "amount_mismatch",
    "unauthorized_allegation",
    "velocity_anomaly",
    "repeated_txns",
    "ledger_conflict",
    "insufficient_evidence",
    "outside_tat_window",
    "input_reference_mismatch",
    "datetime_conflict",
}

# ---------------------------------------------------------------------------
# NPCI webhook simulation
# ---------------------------------------------------------------------------

# On Vercel, VERCEL_URL is injected into the function environment and the mock
# switch lives inside the same deployment (POST /npci/chargeback).
_vercel_url = os.environ.get("VERCEL_URL", "").strip().rstrip("/")
NPCI_WEBHOOK_URL = (
    os.environ.get("NPCI_WEBHOOK_URL", "").strip()
    or (f"https://{_vercel_url}" if _vercel_url else "")
    or "http://127.0.0.1:8001"
)
NPCI_TIMEOUT_SECONDS = 4
NPCI_MAX_ATTEMPTS = 2  # initial attempt + one retry

# ---------------------------------------------------------------------------
# Misc
# ---------------------------------------------------------------------------

LOG_LEVEL = os.environ.get("UPI_SENTINEL_LOG_LEVEL", "INFO")
