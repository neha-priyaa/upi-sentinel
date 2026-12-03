"""Tests for agent/decision_engine.py — deterministic verdicts (Step 5).

The decision engine is a PURE function of (extraction, verification,
indicators). No store, no LLM, no I/O — the same inputs MUST always produce
the same verdict.
"""

from __future__ import annotations

from agent.decision_engine import decide
from agent.models import (
    Decision,
    DisputeCategory,
    DisputeExtraction,
    FraudIndicators,
    LedgerRecord,
    LedgerStatus,
    LedgerVerification,
    RiskRating,
)
from datetime import datetime


def make_record(
    status="FAILED",
    reversed_=False,
    amount=2499.0,
    account_id="ACC100001",
    utr="41010020000101",
    merchant_status="ACTIVE",
    merchant="ZippyCart Online",
):
    return LedgerRecord(
        utr=utr,
        account_id=account_id,
        upi_id="aarav.sharma@okhdfc",
        counterparty_upi=merchant,
        merchant_name=merchant,
        merchant_status=merchant_status,
        amount=amount,
        status=status,
        txn_timestamp=datetime(2026, 12, 1, 18, 42),
        reversed=reversed_,
        remarks="test",
    )


def make_ext(
    category=DisputeCategory.DEBITED_NOT_CREDITED,
    amount=2499.0,
    utr="41010020000101",
    upi_id="aarav.sharma@okhdfc",
):
    return DisputeExtraction(
        utr=utr,
        upi_id=upi_id,
        claimed_amount=amount,
        category=category,
        customer_statement="test",
        confidence=0.7,
    )


def found(record):
    return LedgerVerification(
        ledger_status=LedgerStatus.FOUND, record=record, checks={"utr_exists": True}
    )


NOT_FOUND = LedgerVerification(ledger_status=LedgerStatus.NOT_FOUND)


# --- 1. Successful eligible refund ------------------------------------------


def test_eligible_failed_txn_auto_refund():
    verdict = decide(make_ext(), found(make_record(status="FAILED")), FraudIndicators())
    assert verdict.decision is Decision.AUTO_REFUND
    assert verdict.risk_rating is RiskRating.LOW
    assert "auto_refund_gate" in verdict.triggered_rules
    assert verdict.recommended_action
    assert verdict.reasoning  # explainable


# --- 2. Invalid transaction reference ----------------------------------------


def test_invalid_utr_flagged_not_rejected():
    """Unknown UTR = insufficient evidence = FLAG. Never REJECT (which would
    require positive proof the claim is false) and never refund."""
    verdict = decide(make_ext(), NOT_FOUND, FraudIndicators(record_missing=True))
    assert verdict.decision is Decision.FLAG_FOR_MANUAL_INVESTIGATION
    assert verdict.risk_rating is RiskRating.HIGH
    assert "record_missing" in verdict.triggered_rules


# --- 3. Account mismatch -------------------------------------------------------


def test_account_mismatch_flagged_high_risk():
    ind = FraudIndicators(identity_mismatch=True)
    verdict = decide(make_ext(), found(make_record()), ind)
    assert verdict.decision is Decision.FLAG_FOR_MANUAL_INVESTIGATION
    assert verdict.risk_rating is RiskRating.HIGH
    assert "identity_mismatch" in verdict.triggered_rules


# --- 4. Duplicate dispute -------------------------------------------------------


def test_duplicate_claim_rejected():
    ind = FraudIndicators(duplicate_claim=True)
    verdict = decide(make_ext(), found(make_record()), ind)
    assert verdict.decision is Decision.REJECT
    assert "duplicate_claim" in verdict.triggered_rules


# --- 5. Already refunded --------------------------------------------------------


def test_already_refunded_rejected():
    record = make_record(status="FAILED", reversed_=True)
    ind = FraudIndicators(previously_refunded=True)
    verdict = decide(make_ext(), found(record), ind)
    assert verdict.decision is Decision.REJECT
    assert "previously_refunded" in verdict.triggered_rules


# --- 6. High transaction velocity ------------------------------------------------


def test_velocity_flagged_high():
    ind = FraudIndicators(velocity_anomaly=True)
    verdict = decide(make_ext(), found(make_record()), ind)
    assert verdict.decision is Decision.FLAG_FOR_MANUAL_INVESTIGATION
    assert verdict.risk_rating is RiskRating.HIGH


# --- 7. Amount mismatch ------------------------------------------------------------


def test_amount_mismatch_flagged():
    ind = FraudIndicators(amount_mismatch=True)
    verdict = decide(make_ext(amount=15000.0), found(make_record(amount=1500.0)), ind)
    assert verdict.decision is Decision.FLAG_FOR_MANUAL_INVESTIGATION
    assert verdict.risk_rating is RiskRating.MEDIUM


# --- 8. Missing required information ---------------------------------------------


def test_missing_information_flagged():
    ind = FraudIndicators(insufficient_evidence=True)
    ext = make_ext(category=DisputeCategory.UNKNOWN, utr=None)
    verdict = decide(ext, NOT_FOUND, ind)
    assert verdict.decision is Decision.FLAG_FOR_MANUAL_INVESTIGATION
    assert "insufficient_evidence" in verdict.triggered_rules


# --- Fail-safe: unauthorized allegation never auto-refunds -------------------------


def test_unauthorized_never_auto_refunds():
    ext = make_ext(category=DisputeCategory.UNAUTHORIZED)
    verdict = decide(
        ext,
        found(make_record(status="FAILED")),
        FraudIndicators(unauthorized_allegation=True),
    )
    assert verdict.decision is Decision.FLAG_FOR_MANUAL_INVESTIGATION
    assert Decision.AUTO_REFUND != verdict.decision


# --- Fail-safe: SUCCESS ledger vs failed claim --------------------------------------


def test_success_txn_with_failed_claim_never_refunds():
    ext = make_ext(category=DisputeCategory.FAILED_TRANSACTION)
    record = make_record(status="SUCCESS")
    ind = FraudIndicators(ledger_conflict=True)
    verdict = decide(ext, found(record), ind)
    assert verdict.decision is Decision.FLAG_FOR_MANUAL_INVESTIGATION


# --- Fail-safe: PENDING status (uncertain) escalates, never refunds -----------------


def test_pending_txn_escalates_not_refunds():
    """Documented fail-safe: an uncertain ledger state (PENDING) must escalate
    to manual investigation rather than issue any refund."""
    record = make_record(status="PENDING")
    verdict = decide(make_ext(), found(record), FraudIndicators())
    assert verdict.decision is Decision.FLAG_FOR_MANUAL_INVESTIGATION
    assert "residual_uncertainty" in verdict.triggered_rules


# --- Precedence: reject evidence beats refund eligibility --------------------------


def test_reject_evidence_overrides_refund_eligibility():
    record = make_record(status="FAILED", reversed_=True)
    ind = FraudIndicators(previously_refunded=True, duplicate_claim=True)
    verdict = decide(make_ext(), found(record), ind)
    assert verdict.decision is Decision.REJECT
    assert set(["previously_refunded", "duplicate_claim"]).issubset(
        set(verdict.triggered_rules)
    )


# --- Out of TAT window ----------------------------------------------------------------


def test_outside_tat_window_flagged():
    ind = FraudIndicators(outside_tat_window=True)
    verdict = decide(make_ext(), found(make_record()), ind)
    assert verdict.decision is Decision.FLAG_FOR_MANUAL_INVESTIGATION


# --- Inactive merchant does not block a clean failed-txn refund ----------------


def test_inactive_merchant_failed_txn_still_auto_refunds():
    """Merchant health does not gate bank-side failed-transaction refunds;
    the indicator raises risk to MEDIUM but does not block."""
    record = make_record(
        status="FAILED",
        merchant_status="INACTIVE",
        merchant="Sunrise Travels",
        utr="41010020000106",
    )
    ind = FraudIndicators(merchant_inactive=True)
    verdict = decide(make_ext(amount=1500.0, utr="41010020000106"), found(record), ind)
    assert verdict.decision is Decision.AUTO_REFUND
    assert verdict.risk_rating is RiskRating.MEDIUM
    assert "merchant_inactive" in [i for i in ind.triggered]


# --- Determinism ------------------------------------------------------------------------


def test_verdict_is_deterministic():
    inputs = (make_ext(), found(make_record()), FraudIndicators())
    assert decide(*inputs) == decide(*inputs)


# --- Claimed datetime vs ledger timestamp conflict ----------------------------


def test_datetime_conflict_flagged_medium():
    ind = FraudIndicators(datetime_conflict=True)
    verdict = decide(make_ext(), found(make_record()), ind)
    assert verdict.decision is Decision.FLAG_FOR_MANUAL_INVESTIGATION
    assert verdict.risk_rating is RiskRating.MEDIUM
    assert "datetime_conflict" in verdict.triggered_rules


def test_datetime_conflict_is_a_blocking_indicator():
    import config

    assert "datetime_conflict" in config.BLOCKING_INDICATORS
