"""Tests for agent/parser.py — dispute text extraction (LLM + deterministic fallback)."""

from __future__ import annotations

import pytest

from agent.models import DisputeCategory, ParserMode
from agent.parser import parse_dispute


COMPLAINT_FAILED = """
Sir, on 2nd December evening around 6:45 pm I paid Rs 2499 to ZippyCart Online
through UPI but the money was debited and the merchant never received it.
Transaction reference number is 41010020000101. Please refund my money.
My UPI ID is aarav.sharma@okhdfc.
"""

COMPLAINT_UNAUTHORIZED = """
Someone has done a fraud transaction of 44999 rupees from my account
ACC100002 without my knowledge on yesterday night 9:05pm.
UPI reference 41010020000102. I did not authorize this payment at all.
"""

COMPLAINT_DUPLICATE = """
I was charged twice! My account was debited 684.50 two times within 3 minutes
for UrbanEats Delivery order. Ref no 41010020000104. Duplicate payment, refund one.
"""

COMPLAINT_GARBAGE = (
    "hello hello what is this app I want to know my balance statement please"
)


def test_fallback_parses_failed_transaction_complaint():
    ext = parse_dispute(COMPLAINT_FAILED)
    assert ext.parser_used == ParserMode.FALLBACK
    assert ext.utr == "41010020000101"
    assert ext.claimed_amount == 2499.0
    assert ext.upi_id == "aarav.sharma@okhdfc"
    assert ext.merchant_name and "ZippyCart" in ext.merchant_name
    # The complaint says "debited ... never received" -> debited_not_credited
    assert ext.category == DisputeCategory.DEBITED_NOT_CREDITED
    assert ext.txn_datetime is not None
    assert 0.0 < ext.confidence <= 1.0


def test_fallback_parses_unauthorized_category():
    ext = parse_dispute(COMPLAINT_UNAUTHORIZED)
    assert ext.category == DisputeCategory.UNAUTHORIZED
    assert ext.utr == "41010020000102"
    assert ext.claimed_amount == 44999.0


def test_explicit_time_merges_instead_of_submission_time():
    """When the complaint states a wall-clock time, the claimed datetime must
    carry THAT time — never the submission time spliced in by the default."""
    ext = parse_dispute(COMPLAINT_FAILED)
    assert ext.txn_datetime is not None
    assert (ext.txn_datetime.hour, ext.txn_datetime.minute) == (18, 45)


def test_date_only_claim_normalizes_to_midnight():
    """A date without a stated time normalizes to midnight so the time is
    visibly 'not stated', not silently borrowed from the clock."""
    text = "Payment failed on 2nd December, ref 41010020000101, refund please."
    ext = parse_dispute(text)
    assert ext.txn_datetime is not None
    assert ext.txn_datetime.hour == 0
    assert ext.txn_datetime.minute == 0


def test_fallback_parses_duplicate_category():
    ext = parse_dispute(COMPLAINT_DUPLICATE)
    assert ext.category == DisputeCategory.DUPLICATE_PAYMENT
    assert ext.claimed_amount == 684.5


def test_garbage_input_yields_unknown_category_low_confidence():
    ext = parse_dispute(COMPLAINT_GARBAGE)
    assert ext.category == DisputeCategory.UNKNOWN
    assert ext.confidence <= 0.3
    assert ext.customer_statement == COMPLAINT_GARBAGE.strip()


def test_amount_words_and_symbols_variants():
    ext = parse_dispute(
        "Rs. 500 debited but beneficiary not credited, ref 41010020000499"
    )
    assert ext.claimed_amount == 500.0
    assert ext.category == DisputeCategory.DEBITED_NOT_CREDITED
    ext2 = parse_dispute("INR 1,250.75 was deducted twice ref 41010020000498")
    assert ext2.claimed_amount == 1250.75


def test_openai_unavailable_falls_back_gracefully(monkeypatch):
    """Required scenario 9: LLM/API unavailable — must still return a valid
    extraction via the deterministic fallback, identical schema."""
    monkeypatch.setattr(
        "agent.parser._call_openai",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("API down")),
    )
    ext = parse_dispute(COMPLAINT_FAILED, force_openai=True)
    assert ext.parser_used == ParserMode.FALLBACK
    assert ext.utr == "41010020000101"
    assert ext.category == DisputeCategory.DEBITED_NOT_CREDITED


def test_openai_path_used_when_key_present(monkeypatch):
    """When OpenAI returns a valid payload, parser_used must be openai."""
    from agent.models import DisputeExtraction

    payload = DisputeExtraction(
        utr="999900001111",
        claimed_amount=100.0,
        category=DisputeCategory.FAILED_TRANSACTION,
        customer_statement="x",
        parser_used=ParserMode.OPENAI,
        confidence=0.95,
    )
    monkeypatch.setattr("agent.parser._call_openai", lambda *a, **k: payload)
    ext = parse_dispute(COMPLAINT_FAILED, force_openai=True)
    assert ext.parser_used == ParserMode.OPENAI
    assert ext.utr == "999900001111"


def test_never_raises_on_weird_input():
    # Fuzz-ish: parser must be total (never throw) on untrusted text.
    for text in (
        "",
        "   ",
        "₹₹₹ @@@ 123",
        "UTR: " + "9" * 30,
        None if False else "x" * 5000,
    ):
        ext = parse_dispute(text)
        assert isinstance(ext.category, DisputeCategory)
