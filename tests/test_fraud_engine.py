"""Tests for agent/fraud_engine.py — deterministic fraud checks."""

from __future__ import annotations

from agent.fraud_engine import run_fraud_checks
from agent.ledger import LedgerStore
from agent.models import DisputeCategory, DisputeExtraction, LedgerStatus
from tests.conftest import (
    ACC_VELOCITY,
    UTR_ALREADY_REFUNDED,
    UTR_AMOUNT_MISMATCH,
    UTR_DUPLICATE_SECOND,
    UTR_ELIGIBLE_FAILED,
    UTR_MISMATCH,
    UTR_SUCCESS_CLAIMED_FAILED,
    UTR_UNAUTHORIZED_TARGET,
)


def make_ext(
    utr=None, upi_id=None, amount=None, category=DisputeCategory.DEBITED_NOT_CREDITED
):
    return DisputeExtraction(
        utr=utr,
        upi_id=upi_id,
        claimed_amount=amount,
        category=category,
        customer_statement="test",
    )


def verify(store: LedgerStore, utr):
    rec = store.get_transaction(utr)
    from agent.models import LedgerRecord, LedgerVerification

    if rec is None:
        return LedgerVerification(ledger_status=LedgerStatus.NOT_FOUND)
    return LedgerVerification(ledger_status=LedgerStatus.FOUND, record=rec)


def test_clean_eligible_case_no_indicators(store: LedgerStore):
    ind = run_fraud_checks(
        make_ext(utr=UTR_ELIGIBLE_FAILED, amount=2499.0, upi_id="aarav.sharma@okhdfc"),
        verify(store, UTR_ELIGIBLE_FAILED),
        account_id="ACC100001",
        store=store,
    )
    assert ind.triggered == []
    assert ind.worst_rating().value == "LOW"


def test_record_missing(store: LedgerStore):
    ind = run_fraud_checks(
        make_ext(utr="00000000000000"),
        verify(store, "00000000000000"),
        account_id="ACC100001",
        store=store,
    )
    assert ind.record_missing is True
    assert ind.insufficient_evidence is False  # UTR and category present; record absent
    assert ind.worst_rating().value == "HIGH"


def test_previously_refunded(store: LedgerStore):
    ind = run_fraud_checks(
        make_ext(utr=UTR_ALREADY_REFUNDED, amount=1499.0),
        verify(store, UTR_ALREADY_REFUNDED),
        account_id="ACC100004",
        store=store,
    )
    assert ind.previously_refunded is True


def test_identity_mismatch_wrong_account(store: LedgerStore):
    ind = run_fraud_checks(
        make_ext(utr=UTR_ELIGIBLE_FAILED, amount=2499.0),
        verify(store, UTR_ELIGIBLE_FAILED),
        account_id="ACC100009",  # not the ledger account
        store=store,
    )
    assert ind.identity_mismatch is True
    assert ind.worst_rating().value == "HIGH"


def test_identity_mismatch_wrong_upi(store: LedgerStore):
    ind = run_fraud_checks(
        make_ext(utr=UTR_MISMATCH, upi_id="imposter@wrongbank", amount=540.0),
        verify(store, UTR_MISMATCH),
        account_id="ACC100009",
        store=store,
    )
    assert ind.identity_mismatch is True


def test_amount_mismatch(store: LedgerStore):
    ind = run_fraud_checks(
        make_ext(utr=UTR_AMOUNT_MISMATCH, amount=15000.0),
        verify(store, UTR_AMOUNT_MISMATCH),
        account_id="ACC100005",
        store=store,
    )
    assert ind.amount_mismatch is True
    assert ind.worst_rating().value == "MEDIUM"


def test_unauthorized_allegation_flagged(store: LedgerStore):
    ind = run_fraud_checks(
        make_ext(
            utr=UTR_UNAUTHORIZED_TARGET,
            amount=44999.0,
            category=DisputeCategory.UNAUTHORIZED,
        ),
        verify(store, UTR_UNAUTHORIZED_TARGET),
        account_id="ACC100002",
        store=store,
    )
    assert ind.unauthorized_allegation is True
    assert ind.worst_rating().value == "HIGH"


def test_velocity_anomaly(store: LedgerStore):
    ind = run_fraud_checks(
        make_ext(utr="41010020000207", amount=1460.75),
        verify(store, "41010020000207"),
        account_id=ACC_VELOCITY,
        store=store,
    )
    assert ind.velocity_anomaly is True
    assert ind.worst_rating().value == "HIGH"


def test_repeated_txns_duplicate_pair(store: LedgerStore):
    ind = run_fraud_checks(
        make_ext(utr=UTR_DUPLICATE_SECOND, amount=684.5),
        verify(store, UTR_DUPLICATE_SECOND),
        account_id="ACC100003",
        store=store,
    )
    assert ind.repeated_txns is True
    assert ind.worst_rating().value == "MEDIUM"


def test_ledger_conflict_success_claimed_failed(store: LedgerStore):
    ind = run_fraud_checks(
        make_ext(
            utr=UTR_SUCCESS_CLAIMED_FAILED,
            amount=860.75,
            category=DisputeCategory.FAILED_TRANSACTION,
        ),
        verify(store, UTR_SUCCESS_CLAIMED_FAILED),
        account_id="ACC100008",
        store=store,
    )
    assert ind.ledger_conflict is True


def test_merchant_inactive_not_blocking_for_failed(store: LedgerStore):
    ind = run_fraud_checks(
        make_ext(utr=UTR_AMOUNT_MISMATCH, amount=1500.0),
        verify(store, UTR_AMOUNT_MISMATCH),
        account_id="ACC100005",
        store=store,
    )
    assert ind.merchant_inactive is True
    assert ind.ledger_conflict is False  # txn FAILED -> no conflict


def test_insufficient_evidence_unknown_category(store: LedgerStore):
    ind = run_fraud_checks(
        make_ext(
            utr=UTR_ELIGIBLE_FAILED, amount=2499.0, category=DisputeCategory.UNKNOWN
        ),
        verify(store, UTR_ELIGIBLE_FAILED),
        account_id="ACC100001",
        store=store,
    )
    assert ind.insufficient_evidence is True


def test_every_indicator_carry_a_human_reason(store: LedgerStore):
    ind = run_fraud_checks(
        make_ext(
            utr=UTR_UNAUTHORIZED_TARGET,
            amount=999.0,
            category=DisputeCategory.UNAUTHORIZED,
            upi_id="x@y",
        ),
        verify(store, UTR_UNAUTHORIZED_TARGET),
        account_id="ACC100002",
        store=store,
    )
    assert len(ind.reasons) >= len(ind.triggered)  # every fired indicator explained
    assert all(isinstance(r, str) and r for r in ind.reasons)


# --- Claimed-date vs ledger-date validation ---------------------------------


def make_ext_at(utr, amount, claimed_dt, category=DisputeCategory.DEBITED_NOT_CREDITED):
    return DisputeExtraction(
        utr=utr,
        claimed_amount=amount,
        txn_datetime=claimed_dt,
        category=category,
        customer_statement="test",
    )


def test_datetime_conflict_fires_beyond_tolerance(store: LedgerStore):
    """A claimed date far from the ledger date is an unverifiable claim."""
    from datetime import timedelta

    rec = store.get_transaction(UTR_ELIGIBLE_FAILED)
    claimed = rec.txn_timestamp - timedelta(days=10)
    ind = run_fraud_checks(
        make_ext_at(UTR_ELIGIBLE_FAILED, 2499.0, claimed),
        verify(store, UTR_ELIGIBLE_FAILED),
        account_id="ACC100001",
        store=store,
    )
    assert ind.datetime_conflict is True
    assert any("ledger date" in r for r in ind.reasons)
    assert ind.worst_rating().value == "MEDIUM"


def test_datetime_within_tolerance_no_conflict(store: LedgerStore):
    """Skew inside the documented tolerance (timezone / cross-midnight noise)
    must NOT block an otherwise-clean refund."""
    from datetime import timedelta

    rec = store.get_transaction(UTR_ELIGIBLE_FAILED)
    claimed = rec.txn_timestamp + timedelta(hours=20)  # lands on the next day
    ind = run_fraud_checks(
        make_ext_at(
            UTR_ELIGIBLE_FAILED,
            2499.0,
            claimed,
            category=DisputeCategory.FAILED_TRANSACTION,
        ),
        verify(store, UTR_ELIGIBLE_FAILED),
        account_id="ACC100001",
        store=store,
    )
    assert ind.datetime_conflict is False


def test_datetime_skipped_when_not_claimed(store: LedgerStore):
    """No stated datetime -> nothing to compare -> no conflict."""
    ind = run_fraud_checks(
        make_ext_at(UTR_ELIGIBLE_FAILED, 2499.0, None),
        verify(store, UTR_ELIGIBLE_FAILED),
        account_id="ACC100001",
        store=store,
    )
    assert ind.datetime_conflict is False
