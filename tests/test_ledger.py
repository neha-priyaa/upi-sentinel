"""Tests for agent/ledger.py — SQLite access layer."""

from __future__ import annotations

from agent.ledger import LedgerStore
from tests.conftest import UTR_ELIGIBLE_FAILED, UTR_UNAUTHORIZED_TARGET


def test_get_existing_transaction(store: LedgerStore):
    rec = store.get_transaction(UTR_ELIGIBLE_FAILED)
    assert rec is not None
    assert rec.utr == UTR_ELIGIBLE_FAILED
    assert rec.account_id == "ACC100001"
    assert rec.status == "FAILED"
    assert rec.amount == 2499.00
    assert rec.reversed is False


def test_get_missing_transaction_returns_none_never_fabricates(store: LedgerStore):
    assert store.get_transaction("00000000000000") is None
    assert store.get_transaction("") is None
    assert store.get_transaction("DROP-TABLE-INJECTION") is None


def test_account_exists(store: LedgerStore):
    assert store.account_exists("ACC100001") is True
    assert store.account_exists("ACC999999") is False


def test_count_txns_in_window_finds_velocity_cluster(store: LedgerStore, ledger_db):
    import sqlite3
    from datetime import datetime

    conn = sqlite3.connect(ledger_db)
    ts = conn.execute(
        "SELECT txn_timestamp FROM transactions WHERE utr='41010020000207'"
    ).fetchone()[0]  # last txn of the designed velocity cluster
    conn.close()

    window_start = datetime.fromisoformat(ts) - __import__("datetime").timedelta(hours=1)
    count = store.count_txns_in_window("ACC100007", window_start, datetime.fromisoformat(ts))
    assert count >= 8  # designed velocity cluster


def test_dispute_queries(store: LedgerStore):
    # DSP1000002 is an OPEN dispute on the unauthorized target by ACC100012
    assert store.has_open_dispute(UTR_UNAUTHORIZED_TARGET, "ACC100012") is True
    assert store.has_open_dispute(UTR_UNAUTHORIZED_TARGET, "ACC100001") is False
    assert store.has_open_dispute("41010020000099", "ACC100012") is False

    resolved = store.has_resolved_refund_dispute("41010020000107")
    assert resolved is True
    assert store.has_resolved_refund_dispute(UTR_ELIGIBLE_FAILED) is False


def test_record_dispute_and_audit_roundtrip(store: LedgerStore):
    from agent.models import Decision

    store.record_dispute(
        dispute_id="DSP-TEST-1",
        utr=UTR_ELIGIBLE_FAILED,
        account_id="ACC100001",
        category="failed_transaction",
        claimed_amount=2499.0,
        verdict=Decision.AUTO_REFUND,
        status="RESOLVED",
    )
    assert store.has_open_dispute(UTR_ELIGIBLE_FAILED, "ACC100001") is False
    assert store.has_resolved_refund_dispute(UTR_ELIGIBLE_FAILED) is True

    store.record_audit(
        audit_id="AUD-TEST-1",
        account_id="ACC100001",
        upi_id="aarav.sharma@okhdfc",
        utr=UTR_ELIGIBLE_FAILED,
        category="failed_transaction",
        claimed_amount=2499.0,
        verified_amount=2499.0,
        ledger_status="FOUND",
        risk_rating="LOW",
        indicators=[],
        rules=["auto_refund_gate"],
        verdict="AUTO_REFUND",
        reasoning=["ledger FAILED"],
        recommended_action="Credit refund",
        parser_used="deterministic_fallback",
        extraction={},
    )
    assert store.get_audit("AUD-TEST-1") is not None
    history = store.list_audit_records(limit=5)
    assert any(r["audit_id"] == "AUD-TEST-1" for r in history)


def test_npci_event_roundtrip(store: LedgerStore):
    store.record_npci_event(
        event_id="NPCI-TEST-1",
        audit_id="AUD-TEST-1",
        utr=UTR_ELIGIBLE_FAILED,
        payload={"event_id": "NPCI-TEST-1"},
        response_status="SENT",
        response_body={"ack": True},
        attempts=1,
    )
    events = store.list_npci_events()
    assert any(e["event_id"] == "NPCI-TEST-1" for e in events)


def test_transaction_search(store: LedgerStore):
    rows = store.search_transactions(query="4101002000010", limit=50)
    assert len(rows) == 9  # the nine designed edge-case UTRs (…101 …109)
    rows2 = store.search_transactions(status="FAILED", limit=200)
    assert all(r["status"] == "FAILED" for r in rows2)
