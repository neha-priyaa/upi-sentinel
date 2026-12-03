"""Decision engine (Step 5).

A PURE, deterministic rule chain: (extraction, ledger verification, fraud
indicators) -> Verdict. No LLM, no I/O, no randomness. The LLM's extraction
can only influence WHICH facts are checked — it can never authorize a refund.

Fail-safe doctrine:
  * Missing, conflicting or uncertain evidence -> FLAG_FOR_MANUAL_INVESTIGATION.
  * REJECT requires positive proof the claim is invalid (refund already made,
    demonstrably duplicate claim).
  * AUTO_REFUND requires every element of the eligibility gate to hold.

Rule precedence (first match decides the verdict; ALL applicable rule ids are
reported for auditability):
   REJECT evidence  >  FLAG conditions  >  AUTO_REFUND gate  >  residual FLAG.
"""

from __future__ import annotations

import config
from agent.models import (
    Decision,
    DisputeCategory,
    DisputeExtraction,
    FraudIndicators,
    LedgerStatus,
    LedgerVerification,
    RiskRating,
    Verdict,
)

# Ordered rule table: (indicator, verdict-if-fired, rule id, explanation fragment)
_REJECT_RULES = [
    (
        "previously_refunded",
        "Transaction was already reversed/refunded — claim is invalid.",
    ),
    (
        "duplicate_claim",
        "An open dispute for this transaction already exists from this account — "
        "claim is demonstrably duplicate.",
    ),
]

_FLAG_RULES = [
    (
        "record_missing",
        "No ledger record exists for the cited UTR — cannot verify the claim.",
    ),
    (
        "multiple_claims_other_account",
        "A different account has disputed the same transaction.",
    ),
    (
        "identity_mismatch",
        "Claimant identity does not match ledger ownership of the transaction.",
    ),
    ("amount_mismatch", "Claimed amount disagrees with the verified ledger amount."),
    (
        "unauthorized_allegation",
        "Unauthorized transaction allegation — forensics required by policy.",
    ),
    ("velocity_anomaly", "Unusual transaction velocity detected on the account."),
    (
        "repeated_txns",
        "Duplicate-pattern transactions detected around this transaction.",
    ),
    ("ledger_conflict", "Ledger state conflicts with the customer's claim."),
    (
        "insufficient_evidence",
        "Required dispute information missing or unclassifiable.",
    ),
    ("outside_tat_window", "Claim falls outside the dispute TAT window."),
    (
        "input_reference_mismatch",
        "Cited UTR disagrees between the intake form and the complaint text.",
    ),
    (
        "datetime_conflict",
        "Customer-claimed transaction date conflicts with the ledger record.",
    ),
]


def _recommended_action(decision: Decision, verification: LedgerVerification) -> str:
    if decision is Decision.AUTO_REFUND:
        record = verification.record
        return (
            f"Credit refund of INR {record.amount:.2f} to account {record.account_id} "
            "via standard UPI reversal rail, dispatch NPCI chargeback notification, "
            "and mark the dispute RESOLVED."
        )
    if decision is Decision.REJECT:
        return (
            "Close the dispute as invalid, notify the customer with the evidence "
            "summary, and attach this audit record to the case file."
        )
    return (
        "Route to the manual investigation queue with evidence attached. "
        "Do NOT credit any refund until an investigator clears the case."
    )


def decide(
    extraction: DisputeExtraction,
    verification: LedgerVerification,
    indicators: FraudIndicators,
) -> Verdict:
    """Apply the deterministic rule chain and return an explainable Verdict."""
    triggered: list[str] = []
    reasoning: list[str] = [
        f"Dispute category: {extraction.category.value}.",
    ]
    if verification.ledger_status is LedgerStatus.FOUND and verification.record:
        r = verification.record
        reasoning.append(
            f"Ledger: UTR {r.utr} | account {r.account_id} | INR {r.amount:.2f} | "
            f"status {r.status}" + (" | already reversed" if r.reversed else "")
        )
    else:
        reasoning.append("Ledger: no record found for the cited UTR.")
    if indicators.reasons:
        reasoning.append("Fraud indicators: " + "; ".join(indicators.reasons))

    # --- REJECT evidence first ------------------------------------------
    for name, why in _REJECT_RULES:
        if getattr(indicators, name):
            triggered.append(name)
    for name, why in _REJECT_RULES:
        if getattr(indicators, name):
            reasoning.append(f"REJECT: {why}")
            return Verdict(
                decision=Decision.REJECT,
                triggered_rules=triggered,
                risk_rating=indicators.worst_rating(),
                reasoning=reasoning,
                recommended_action=_recommended_action(Decision.REJECT, verification),
            )

    # --- FLAG conditions ---------------------------------------------------
    flag_hit = None
    for name, why in _FLAG_RULES:
        if getattr(indicators, name):
            triggered.append(name)
            flag_hit = flag_hit or why
    if flag_hit:
        reasoning.append(f"FLAG FOR MANUAL INVESTIGATION: {flag_hit}")
        return Verdict(
            decision=Decision.FLAG_FOR_MANUAL_INVESTIGATION,
            triggered_rules=triggered,
            risk_rating=indicators.worst_rating(),
            reasoning=reasoning,
            recommended_action=_recommended_action(
                Decision.FLAG_FOR_MANUAL_INVESTIGATION, verification
            ),
        )

    # --- AUTO_REFUND eligibility gate ---------------------------------------
    # Defensive veto: config.BLOCKING_INDICATORS is the documented policy
    # authority; any fired indicator in that set vetoes the refund even if the
    # chain above is ever edited.
    blocking_fired = set(indicators.triggered) & config.BLOCKING_INDICATORS
    record = verification.record
    gate_ok = (
        verification.ledger_status is LedgerStatus.FOUND
        and record is not None
        and record.status == "FAILED"
        and not record.reversed
        and extraction.category
        in [DisputeCategory(c) for c in config.REFUND_ELIGIBLE_CATEGORIES]
        and not blocking_fired
    )
    if gate_ok:
        triggered.append("auto_refund_gate")
        reasoning.append(
            "AUTO-REFUND: ledger confirms the transaction FAILED and is not "
            "reversed; the dispute is refund-eligible; identity and amounts "
            "verify cleanly; no blocking fraud indicators; claim is within the "
            f"{config.TAT_DAYS}-day TAT window."
        )
        return Verdict(
            decision=Decision.AUTO_REFUND,
            triggered_rules=triggered,
            risk_rating=indicators.worst_rating(),
            reasoning=reasoning,
            recommended_action=_recommended_action(Decision.AUTO_REFUND, verification),
        )

    # --- Residual fail-safe ---------------------------------------------------
    triggered.append("residual_uncertainty")
    reasoning.append(
        "FLAG FOR MANUAL INVESTIGATION (fail-safe): the case does not clearly "
        "qualify for auto-refund and there is no proof the claim is invalid. "
        "Escalating rather than risking an incorrect payout."
    )
    return Verdict(
        decision=Decision.FLAG_FOR_MANUAL_INVESTIGATION,
        triggered_rules=triggered,
        risk_rating=indicators.worst_rating(),
        reasoning=reasoning,
        recommended_action=_recommended_action(
            Decision.FLAG_FOR_MANUAL_INVESTIGATION, verification
        ),
    )
