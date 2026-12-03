"""Tests for the NPCI webhook simulation (Step 7).

Covers required scenario 10 (webhook failure handling) plus the mock switch
API contract. All transport is fake/monkeypatched or in-process — nothing
leaves the machine, and every event is persisted with its final status.
"""

from __future__ import annotations

import requests
from fastapi.testclient import TestClient

from agent.models import Decision, RiskRating, Verdict, WebhookStatus
from webhook.api import app
from webhook.simulator import NpciSimulator, build_chargeback_payload


def make_verdict():
    return Verdict(
        decision=Decision.AUTO_REFUND,
        triggered_rules=["auto_refund_gate"],
        risk_rating=RiskRating.LOW,
        reasoning=["test"],
        recommended_action="refund",
    )


class FakeResponse:
    def __init__(self, status_code=200, body='{"ack": true}'):
        self.status_code = status_code
        self.text = body

    def json(self):
        import json

        return json.loads(self.text)


# --- Simulator: success path ---------------------------------------------------


def test_successful_send(store):
    sim = NpciSimulator(store=store)
    calls = []

    def fake_post(url, json=None, timeout=None):
        calls.append((url, json, timeout))
        return FakeResponse(200, '{"ack": true, "switch_ref": "NPCI-ACK-1"}')

    requests.post = fake_post
    status, event_id = sim.send_chargeback(
        audit_id="AUD-TEST",
        utr="41010020000101",
        account_id="ACC100001",
        record=None,
        verdict=make_verdict(),
    )
    assert status is WebhookStatus.SENT
    assert event_id.startswith("NPCI-")
    assert len(calls) == 1
    payload = calls[0][1]
    assert payload["simulation_label"].startswith("SIMULATION")
    assert payload["utr"] == "41010020000101"
    events = store.list_npci_events()
    assert any(
        e["event_id"] == event_id and e["response_status"] == "SENT" for e in events
    )


# --- Required scenario 10: failure handling --------------------------------------


def test_timeout_handled_gracefully(store, monkeypatch):
    sim = NpciSimulator(store=store)

    def fake_post(url, json=None, timeout=None):
        raise requests.exceptions.Timeout("switch did not respond")

    monkeypatch.setattr("webhook.simulator.requests.post", fake_post)
    status, event_id = sim.send_chargeback(
        audit_id="AUD-TIMEOUT",
        utr="41010020000101",
        account_id="ACC100001",
        record=None,
        verdict=make_verdict(),
    )
    assert status is WebhookStatus.TIMEOUT
    event = [e for e in store.list_npci_events() if e["event_id"] == event_id][0]
    assert event["attempts"] == sim.max_attempts  # retried then gave up
    assert event["response_status"] == "TIMEOUT"


def test_connection_error_marks_unreachable(store, monkeypatch):
    sim = NpciSimulator(store=store)
    monkeypatch.setattr(
        "webhook.simulator.requests.post",
        lambda *a, **k: (_ for _ in ()).throw(
            requests.exceptions.ConnectionError("down")
        ),
    )
    status, _ = sim.send_chargeback(
        audit_id="AUD-CONN",
        utr=None,
        account_id="ACC100001",
        record=None,
        verdict=make_verdict(),
    )
    assert status is WebhookStatus.UNREACHABLE


def test_http_500_marks_failed_without_retry(store, monkeypatch):
    sim = NpciSimulator(store=store)
    attempts = []

    def fake_post(url, json=None, timeout=None):
        attempts.append(1)
        return FakeResponse(500, '{"error": "switch overloaded"}')

    monkeypatch.setattr("webhook.simulator.requests.post", fake_post)
    status, _ = sim.send_chargeback(
        audit_id="AUD-500",
        utr=None,
        account_id="ACC100001",
        record=None,
        verdict=make_verdict(),
    )
    assert status is WebhookStatus.FAILED
    assert len(attempts) == 1  # HTTP errors are not retried


def test_audit_pipeline_survives_webhook_outage(store, monkeypatch):
    """Integration: a webhook outage must not break the audit or the refund
    decision — the audit records the outage for later retry instead."""
    from agent.audit import handle_dispute
    from tests.conftest import UTR_ELIGIBLE_FAILED

    monkeypatch.setattr(
        "webhook.simulator.requests.post",
        lambda *a, **k: (_ for _ in ()).throw(
            requests.exceptions.ConnectionError("down")
        ),
    )
    audit = handle_dispute(
        "ACC100001",
        "Rs 2499 debited, merchant never credited. Ref 41010020000101.",
        UTR_ELIGIBLE_FAILED,
        store=store,
        send_webhook=True,
    )
    assert audit.final_verdict is Decision.AUTO_REFUND
    assert audit.webhook_status is WebhookStatus.UNREACHABLE
    saved = store.get_audit(audit.audit_id)
    assert saved["webhook_status"] == "UNREACHABLE"


# --- Mock switch API contract ------------------------------------------------------


def test_mock_switch_accepts_valid_notification():
    client = TestClient(app)
    resp = client.post(
        "/npci/chargeback",
        json=build_chargeback_payload(
            audit_id="AUD-1",
            utr="41010020000101",
            account_id="ACC100001",
            amount=2499.0,
            verdict=make_verdict(),
        ),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ack"] is True
    assert body["switch_ref"].startswith("NPCI-SWITCH")
    assert body["event_id"].startswith("NPCI-")


def test_mock_switch_rejects_invalid_payload():
    client = TestClient(app)
    resp = client.post("/npci/chargeback", json={"event_id": "x"})  # missing fields
    assert resp.status_code == 422


def test_health_endpoint():
    client = TestClient(app)
    assert client.get("/health").json()["status"] == "mock-npci-switch-up"
