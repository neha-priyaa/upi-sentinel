"""Fraud detection engine (Step 4).

Purely deterministic checks over (extraction, ledger verification, dispute
history). Each fired indicator carries a human-readable reason so every audit
is explainable. Thresholds come from config.py — documented assumptions.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from typing import Optional

import config
from agent.ledger import LedgerStore
from agent.models import (
    DisputeCategory,
    DisputeExtraction,
    FraudIndicators,
    LedgerStatus,
    LedgerVerification,
)

logger = logging.getLogger("upi_sentinel.fraud")


def run_fraud_checks(
    extraction: DisputeExtraction,
    verification: LedgerVerification,
    account_id: Optional[str],
    store: LedgerStore,
    now=None,
) -> FraudIndicators:
    """Run every deterministic fraud check and return the indicator set."""
    ind = FraudIndicators()
    record = verification.record

    # 1) Record existence -------------------------------------------------
    if verification.ledger_status is LedgerStatus.NOT_FOUND or record is None:
        ind.record_missing = True
        ind.reasons.append(
            "No transaction record exists in the bank ledger for the supplied "
            "UPI reference number."
        )

    # 2) Evidence completeness -------------------------------------------
    if (
        extraction.category is DisputeCategory.UNKNOWN
        or not account_id
        or not extraction.utr
    ):
        ind.insufficient_evidence = True
        ind.reasons.append(
            "Required dispute information is missing or unclassifiable "
            "(category unknown, or account/UTR not provided)."
        )

    # 3) Refund/duplicate claim history -----------------------------------
    if record is not None:
        if record.reversed or store.has_resolved_refund_dispute(record.utr):
            ind.previously_refunded = True
            ind.reasons.append(
                "This transaction has already been reversed/refunded according "
                "to the ledger or a previously resolved dispute."
            )
        if account_id and store.has_open_dispute(record.utr, account_id):
            ind.duplicate_claim = True
            ind.reasons.append(
                "An OPEN dispute for this transaction already exists from the "
                "same customer account — this claim is a duplicate."
            )
        if account_id and store.has_dispute_from_other_account(record.utr, account_id):
            ind.multiple_claims_other_account = True
            ind.reasons.append(
                "Another customer account has raised a dispute against this "
                "same transaction reference."
            )

    # 4) Identity checks ---------------------------------------------------
    if record is not None and account_id and record.account_id != account_id.strip():
        ind.identity_mismatch = True
        ind.reasons.append(
            f"Account mismatch: claim filed by {account_id}, ledger shows the "
            f"transaction belongs to {record.account_id}."
        )
    if record is not None and extraction.upi_id:
        if record.upi_id.lower() != extraction.upi_id.strip().lower():
            ind.identity_mismatch = True
            ind.reasons.append(
                f"UPI ID mismatch: complaint cites {extraction.upi_id}, ledger "
                f"shows {record.upi_id}."
            )

    # 5) Amount check -------------------------------------------------------
    if record is not None and extraction.claimed_amount is not None:
        if abs(record.amount - float(extraction.claimed_amount)) >= 0.01:
            ind.amount_mismatch = True
            ind.reasons.append(
                f"Amount mismatch: customer claims {extraction.claimed_amount}, "
                f"ledger shows {record.amount:.2f}."
            )

    # 6) Unauthorized allegations always need investigation -----------------
    if extraction.category is DisputeCategory.UNAUTHORIZED:
        ind.unauthorized_allegation = True
        ind.reasons.append(
            "Unauthorized transaction allegation: requires device/OTP forensics "
            "and cannot be auto-refunded under policy."
        )

    # 7) Velocity + duplicate-pattern checks ---------------------------------
    if record is not None:
        now = now or record.txn_timestamp
        window_start = record.txn_timestamp - timedelta(
            hours=config.VELOCITY_WINDOW_HOURS
        )
        txn_count = store.count_txns_in_window(
            record.account_id, window_start, record.txn_timestamp
        )
        if txn_count > config.VELOCITY_MAX_TXNS_PER_HOUR:
            ind.velocity_anomaly = True
            ind.reasons.append(
                f"Velocity anomaly: {txn_count} transactions from account "
                f"{record.account_id} within {config.VELOCITY_WINDOW_HOURS:.0f}h "
                f"(threshold {config.VELOCITY_MAX_TXNS_PER_HOUR})."
            )

        repeated = store.has_repeated_txn(
            record.account_id,
            record.amount,
            record.txn_timestamp,
            window_minutes=config.REPEATED_TXN_WINDOW_MINUTES,
        )
        if repeated:
            ind.repeated_txns = True
            ind.reasons.append(
                "An identical-amount transaction to the same counterparty "
                f"exists within {config.REPEATED_TXN_WINDOW_MINUTES} minutes — "
                "possible accidental duplicate payment."
            )

    # 8) Ledger-vs-claim conflicts -------------------------------------------
    if record is not None:
        claim_says_failed = extraction.category in (
            DisputeCategory.FAILED_TRANSACTION,
            DisputeCategory.DEBITED_NOT_CREDITED,
        )
        if record.status == "SUCCESS" and claim_says_failed:
            ind.ledger_conflict = True
            ind.reasons.append(
                "Ledger shows the transaction SUCCESSFUL, contradicting a "
                "failed/not-credited claim."
            )
        if (
            record.merchant_status == "INACTIVE"
            and record.status == "SUCCESS"
            and extraction.category is DisputeCategory.MERCHANT_DISPUTE
        ):
            ind.ledger_conflict = True
            ind.reasons.append(
                "Merchant is INACTIVE in the ledger while the transaction "
                "shows SUCCESS — possible shutdown fraud pattern."
            )

    # 9) Merchant status (informational; NOT blocking for FAILED txns —
    #    failed-transaction refunds are executed bank-side) -------------------
    if record is not None and record.merchant_status == "INACTIVE":
        ind.merchant_inactive = True
        ind.reasons.append(
            f"Merchant '{record.merchant_name}' is marked INACTIVE in the ledger."
        )

    # 10) TAT window -----------------------------------------------------------
    if record is not None:
        now = now or record.txn_timestamp
        age_days = (now - record.txn_timestamp).days
        if age_days > config.TAT_DAYS:
            ind.outside_tat_window = True
            ind.reasons.append(
                f"Transaction is {age_days} days old, beyond the "
                f"{config.TAT_DAYS}-day dispute TAT window."
            )

    # 11) Claimed date vs ledger date ------------------------------------------
    if record is not None and extraction.txn_datetime is not None:
        claimed_date = extraction.txn_datetime.date()
        ledger_date = record.txn_timestamp.date()
        drift_days = abs((ledger_date - claimed_date).days)
        if drift_days > config.CLAIMED_DATE_TOLERANCE_DAYS:
            ind.datetime_conflict = True
            ind.reasons.append(
                f"Claimed transaction date {claimed_date.isoformat()} differs "
                f"from the ledger date {ledger_date.isoformat()} by "
                f"{drift_days} days (tolerance "
                f"{config.CLAIMED_DATE_TOLERANCE_DAYS} day(s)) — the "
                "customer-stated timing could not be verified."
            )

    logger.info(
        "Fraud checks: fired=%s rating=%s",
        ind.triggered or "none",
        ind.worst_rating().value,
    )
    return ind
