"""End-to-end pipeline tests for agent/audit.handle_dispute.

Covers the full flow: parse -> ledger verify -> fraud checks -> decision ->
audit persistence -> dispute record. Webhook is disabled here (covered in
test_webhook.py); failure cases in the webhook layer must never break the
audit itself.
"""

from __future__ import annotations

from agent.audit import handle_dispute
from agent.ledger import LedgerStore
from agent.models import Decision, DisputeCategory
from tests.conftest import (
    UTR_ALREADY_REFUNDED,
    UTR_ELIGIBLE_FAILED,
    UTR_SUCCESS_CLAIMED_FAILED,
    UTR_UNAUTHORIZED_TARGET,
)

COMPLAINT_ELIGIBLE = (
    "I paid Rs 2499 to ZippyCart Online on 2nd December at 6:45 pm but the "
    "money was debited and merchant never got it. Transaction reference "
    "number is 41010020000101. Please refund. My UPI is aarav.sharma@okhdfc."
)


def test_full_pipeline_auto_refund(store: LedgerStore):
    record = handle_dispute(
        account_id="ACC100001",
        complaint_text=COMPLAINT_ELIGIBLE,
        form_utr=UTR_ELIGIBLE_FAILED,
        store=store,
        send_webhook=False,
    )
    assert record.final_verdict is Decision.AUTO_REFUND
    assert record.fraud_risk_rating.value in ("LOW", "MEDIUM")
    assert record.verified_amount == 2499.0
    assert record.audit_id.startswith("AUD-")
    # persisted
    saved = store.get_audit(record.audit_id)
    assert saved is not None
    assert saved["verdict"] == "AUTO_REFUND"
    # dispute recorded and resolved
    assert store.has_resolved_refund_dispute(UTR_ELIGIBLE_FAILED)


def test_duplicate_dispute_gets_rejected_second_time(store: LedgerStore):
    """Required scenario 4: filing the same dispute twice -> first FLAG/OPEN,
    second claim is a demonstrably duplicate -> REJECT."""
    complaint = (
        "Fraud transaction of 44999 rupees from my account without my "
        "knowledge. UPI reference 41010020000102. I did not authorize it."
    )
    first = handle_dispute(
        "ACC100002", complaint, UTR_UNAUTHORIZED_TARGET, store=store, send_webhook=False
    )
    assert first.final_verdict is Decision.FLAG_FOR_MANUAL_INVESTIGATION
    assert store.has_open_dispute(UTR_UNAUTHORIZED_TARGET, "ACC100002")

    second = handle_dispute(
        "ACC100002", complaint, UTR_UNAUTHORIZED_TARGET, store=store, send_webhook=False
    )
    assert second.final_verdict is Decision.REJECT
    assert "duplicate_claim" in second.business_rules_triggered


def test_already_refunded_claim_rejected_end_to_end(store: LedgerStore):
    complaint = (
        "My payment of Rs 1499 to StreamFlix India failed and money is stuck. "
        "Ref 41010020000105. Please refund immediately."
    )
    record = handle_dispute(
        "ACC100004", complaint, UTR_ALREADY_REFUNDED, store=store, send_webhook=False
    )
    assert record.final_verdict is Decision.REJECT
    assert record.fraud_risk_rating.value == "HIGH"


def test_missing_utr_fail_safe(store: LedgerStore):
    """Required scenario 8 + fail-safe: no UTR anywhere -> escalate, never refund."""
    complaint = "Money was debited from my account but nothing credited, please help."
    record = handle_dispute(
        "ACC100001", complaint, form_utr=None, store=store, send_webhook=False
    )
    assert record.final_verdict is Decision.FLAG_FOR_MANUAL_INVESTIGATION


def test_form_utr_disagreeing_with_complaint_fails_safe(store: LedgerStore):
    complaint = COMPLAINT_ELIGIBLE  # cites ...101
    record = handle_dispute(
        "ACC100001",
        complaint,
        form_utr="41010020000109",
        store=store,
        send_webhook=False,
    )
    assert record.final_verdict is Decision.FLAG_FOR_MANUAL_INVESTIGATION
    assert "input_reference_mismatch" in record.risk_indicators


def test_success_txn_failed_claim_escalates(store: LedgerStore):
    complaint = (
        "Payment of Rs 860.75 to FreshKart Grocers failed, money stuck. Ref "
        "41010020000108. Refund please."
    )
    record = handle_dispute(
        "ACC100008",
        complaint,
        UTR_SUCCESS_CLAIMED_FAILED,
        store=store,
        send_webhook=False,
    )
    assert record.final_verdict is Decision.FLAG_FOR_MANUAL_INVESTIGATION
    assert "ledger_conflict" in record.risk_indicators


def test_audit_record_is_complete(store: LedgerStore):
    """Step 6 contract: every required field populated and persisted."""
    record = handle_dispute(
        "ACC100001",
        COMPLAINT_ELIGIBLE,
        UTR_ELIGIBLE_FAILED,
        store=store,
        send_webhook=False,
    )
    assert record.account_id == "ACC100001"
    assert record.utr == UTR_ELIGIBLE_FAILED
    assert record.category is not None
    assert record.ledger_verification.ledger_status.value == "FOUND"
    assert record.decision_reasoning
    assert record.recommended_next_action
    assert record.timestamp is not None
    assert record.parser_used is not None
    saved = store.get_audit(record.audit_id)
    assert saved["ledger_status"] == "FOUND"
    assert saved["risk_rating"] == record.fraud_risk_rating.value
