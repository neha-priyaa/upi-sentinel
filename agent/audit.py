"""Audit orchestrator (Steps 1, 6) — ties the pipeline together.

handle_dispute(): intake -> parse -> ledger verify -> fraud checks -> decision
-> dispute + audit persistence -> NPCI webhook dispatch for auto-refunds.

Webhook failures NEVER break the audit: they are recorded as a webhook status
on the audit record and surfaced for retry.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime
from typing import Optional

import config
from agent.decision_engine import decide
from agent.fraud_engine import run_fraud_checks
from agent.ledger import LedgerStore
from agent.models import (
    AuditRecord,
    Decision,
    DisputeCategory,
    DisputeExtraction,
    LedgerStatus,
    ParserMode,
    WebhookStatus,
)
from agent.parser import parse_dispute

logger = logging.getLogger("upi_sentinel.audit")


def _new_audit_id() -> str:
    return f"AUD-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:8].upper()}"


def _dispute_status_for(verdict: Decision) -> str:
    if verdict is Decision.FLAG_FOR_MANUAL_INVESTIGATION:
        return "OPEN"
    return "RESOLVED"  # refund decided or claim closed


def handle_dispute(
    account_id: str,
    complaint_text: str,
    form_utr: Optional[str] = None,
    store: Optional[LedgerStore] = None,
    send_webhook: bool = True,
) -> AuditRecord:
    """Run the full dispute pipeline and return the persisted audit record."""
    store = store or LedgerStore(config.DB_PATH)
    audit_id = _new_audit_id()
    account_id = (account_id or "").strip()
    form_utr = (form_utr or "").strip() or None

    # Step 1/2 — intake + intelligent parsing (untrusted text, total function)
    extraction: DisputeExtraction = parse_dispute(complaint_text)
    logger.info(
        "Audit %s: parsed via %s (category=%s, utr=%s, confidence=%.2f)",
        audit_id,
        extraction.parser_used.value,
        extraction.category.value,
        extraction.utr,
        extraction.confidence,
    )

    # The explicit intake field is authoritative when present; disagreement
    # between form and complaint text is itself a fraud signal (checked below).
    effective_utr = form_utr or extraction.utr

    # Step 3 — ledger verification (never fabricates)
    verification = store.verify_transaction(
        effective_utr,
        account_id,
        extraction.upi_id,
        extraction.claimed_amount,
    )

    # Step 4 — deterministic fraud checks
    indicators = run_fraud_checks(extraction, verification, account_id, store)
    if form_utr and extraction.utr and form_utr != extraction.utr:
        indicators.input_reference_mismatch = True
        indicators.reasons.append(
            f"Input inconsistency: intake form cites UTR {form_utr} while the "
            f"complaint text cites {extraction.utr}."
        )

    # Step 5 — deterministic decision (LLM output cannot reach this path)
    verdict = decide(extraction, verification, indicators)

    # Step 6 — persist dispute + audit record
    dispute_id = f"DSP-{audit_id.split('-', 2)[2]}"
    store.record_dispute(
        dispute_id=dispute_id,
        utr=effective_utr or "UNKNOWN",
        account_id=account_id or "UNKNOWN",
        category=extraction.category.value,
        claimed_amount=extraction.claimed_amount,
        verdict=verdict.decision,
        status=_dispute_status_for(verdict.decision),
    )

    webhook_status = WebhookStatus.NOT_SENT
    webhook_event_id: Optional[str] = None

    # Step 7 — NPCI chargeback simulation for auto-refund cases
    if verdict.decision is Decision.AUTO_REFUND and send_webhook:
        from webhook.simulator import NpciSimulator  # local import: optional dep path

        sim = NpciSimulator(store=store)
        webhook_status, webhook_event_id = sim.send_chargeback(
            audit_id=audit_id,
            utr=effective_utr,
            account_id=account_id,
            record=verification.record,
            verdict=verdict,
        )

    store.record_audit(
        audit_id=audit_id,
        account_id=account_id or "UNKNOWN",
        upi_id=extraction.upi_id
        or (verification.record.upi_id if verification.record else None),
        utr=effective_utr,
        category=extraction.category.value,
        claimed_amount=extraction.claimed_amount,
        verified_amount=verification.record.amount if verification.record else None,
        ledger_status=verification.ledger_status.value,
        risk_rating=verdict.risk_rating.value,
        indicators=indicators.triggered,
        rules=verdict.triggered_rules,
        verdict=verdict.decision.value,
        reasoning=verdict.reasoning,
        recommended_action=verdict.recommended_action,
        parser_used=extraction.parser_used.value,
        extraction=extraction.model_dump(mode="json"),
        webhook_status=webhook_status.value,
        webhook_event_id=webhook_event_id,
    )

    audit = AuditRecord(
        audit_id=audit_id,
        account_id=account_id,
        upi_id=extraction.upi_id
        or (verification.record.upi_id if verification.record else None),
        utr=effective_utr,
        category=extraction.category,
        claimed_amount=extraction.claimed_amount,
        verified_amount=verification.record.amount if verification.record else None,
        ledger_verification=verification,
        fraud_risk_rating=verdict.risk_rating,
        risk_indicators=indicators.triggered,
        business_rules_triggered=verdict.triggered_rules,
        final_verdict=verdict.decision,
        decision_reasoning=verdict.reasoning,
        timestamp=datetime.now(),
        recommended_next_action=verdict.recommended_action,
        parser_used=extraction.parser_used,
        extraction=extraction,
        webhook_status=webhook_status,
        webhook_event_id=webhook_event_id,
    )
    logger.info(
        "Audit %s: verdict=%s risk=%s",
        audit_id,
        verdict.decision.value,
        verdict.risk_rating.value,
    )
    return audit
