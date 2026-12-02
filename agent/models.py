"""Pydantic data contracts for the UPI Sentinel agent pipeline.

These models are the single source of truth exchanged between pipeline stages:
parser -> ledger -> fraud engine -> decision engine -> audit record.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class DisputeCategory(str, Enum):
    """Supported dispute categories (Step 2 of the workflow)."""

    DEBITED_NOT_CREDITED = "debited_not_credited"      # money debited, beneficiary not credited
    UNAUTHORIZED = "unauthorized"                       # transaction customer never authorised
    DUPLICATE_PAYMENT = "duplicate_payment"             # same payment captured twice
    FAILED_TRANSACTION = "failed_transaction"           # txn failed, money stuck
    INCORRECT_AMOUNT = "incorrect_amount"               # wrong amount debited
    MERCHANT_DISPUTE = "merchant_dispute"               # goods/service not received etc.
    UNKNOWN = "unknown"                                 # parser could not classify


class Decision(str, Enum):
    AUTO_REFUND = "AUTO_REFUND"
    REJECT = "REJECT"
    FLAG_FOR_MANUAL_INVESTIGATION = "FLAG_FOR_MANUAL_INVESTIGATION"


class RiskRating(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class ParserMode(str, Enum):
    OPENAI = "openai"
    FALLBACK = "deterministic_fallback"


class LedgerStatus(str, Enum):
    FOUND = "FOUND"
    NOT_FOUND = "NOT_FOUND"


class WebhookStatus(str, Enum):
    NOT_SENT = "NOT_SENT"
    SENT = "SENT"
    FAILED = "FAILED"
    TIMEOUT = "TIMEOUT"
    UNREACHABLE = "UNREACHABLE"


# ---------------------------------------------------------------------------
# Pipeline stage models
# ---------------------------------------------------------------------------


class DisputeExtraction(BaseModel):
    """Structured dispute facts extracted from free text (untrusted input)."""

    utr: Optional[str] = Field(None, description="UPI reference number claimed by customer")
    upi_id: Optional[str] = Field(None, description="Payer VPA mentioned in complaint")
    claimed_amount: Optional[float] = Field(None, gt=0)
    txn_datetime: Optional[datetime] = Field(None)
    merchant_name: Optional[str] = Field(None)
    category: DisputeCategory = DisputeCategory.UNKNOWN
    customer_statement: str = Field("", description="Trimmed original complaint text")
    parser_used: ParserMode = ParserMode.FALLBACK
    confidence: float = Field(0.0, ge=0.0, le=1.0)


class LedgerRecord(BaseModel):
    """One row from the mock banking ledger (ground truth — never fabricated)."""

    utr: str
    account_id: str
    upi_id: str
    counterparty_upi: Optional[str] = None
    merchant_name: Optional[str] = None
    merchant_status: Optional[str] = None
    amount: float
    currency: str = "INR"
    status: str
    txn_timestamp: datetime
    reversed: bool = False
    reversal_timestamp: Optional[datetime] = None
    remarks: Optional[str] = None


class LedgerVerification(BaseModel):
    """Outcome of Step 3 (ledger verification) with per-check detail."""

    ledger_status: LedgerStatus
    record: Optional[LedgerRecord] = None
    checks: dict[str, bool] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class FraudIndicators(BaseModel):
    """Output of Step 4 — deterministic fraud checks."""

    record_missing: bool = False
    previously_refunded: bool = False
    duplicate_claim: bool = False
    multiple_claims_other_account: bool = False
    identity_mismatch: bool = False
    amount_mismatch: bool = False
    unauthorized_allegation: bool = False
    velocity_anomaly: bool = False
    repeated_txns: bool = False
    ledger_conflict: bool = False
    insufficient_evidence: bool = False
    outside_tat_window: bool = False
    merchant_inactive: bool = False
    input_reference_mismatch: bool = False

    reasons: list[str] = Field(default_factory=list)

    @property
    def triggered(self) -> list[str]:
        """Names of every indicator that fired."""
        return [
            field
            for field in FraudIndicators.model_fields
            if field != "reasons" and getattr(self, field)
        ]

    def worst_rating(self) -> RiskRating:
        """Derive risk rating from the most severe fired indicator."""
        high = {
            "record_missing",
            "previously_refunded",
            "multiple_claims_other_account",
            "identity_mismatch",
            "unauthorized_allegation",
            "velocity_anomaly",
            "input_reference_mismatch",
        }
        medium = {
            "duplicate_claim",
            "amount_mismatch",
            "repeated_txns",
            "ledger_conflict",
            "insufficient_evidence",
            "outside_tat_window",
            "merchant_inactive",
        }
        fired = set(self.triggered)
        if fired & high:
            return RiskRating.HIGH
        if fired & medium:
            return RiskRating.MEDIUM
        return RiskRating.LOW


class Verdict(BaseModel):
    """Output of Step 5 — deterministic decision."""

    decision: Decision
    triggered_rules: list[str] = Field(default_factory=list)
    risk_rating: RiskRating = RiskRating.LOW
    reasoning: list[str] = Field(default_factory=list)
    recommended_action: str = ""


class AuditRecord(BaseModel):
    """Step 6 — the persisted, explainable audit trail entry."""

    audit_id: str
    account_id: str
    upi_id: Optional[str] = None
    utr: Optional[str] = None
    category: DisputeCategory
    claimed_amount: Optional[float] = None
    verified_amount: Optional[float] = None
    ledger_verification: LedgerVerification
    fraud_risk_rating: RiskRating
    risk_indicators: list[str] = Field(default_factory=list)
    business_rules_triggered: list[str] = Field(default_factory=list)
    final_verdict: Decision
    decision_reasoning: list[str] = Field(default_factory=list)
    timestamp: datetime
    recommended_next_action: str
    parser_used: ParserMode
    extraction: DisputeExtraction
    webhook_status: WebhookStatus = WebhookStatus.NOT_SENT
    webhook_event_id: Optional[str] = None
