"""Tests for the FastAPI web app (webapp/app.py) — the deployed twin.

Runs in-process via FastAPI TestClient. The runtime DB is the app's own /tmp
copy of the bundled seed; the bundled data/mock_ledger.db is never mutated.
"""

from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from webapp.app import app, runtime_db


def _audit_count() -> int:
    conn = sqlite3.connect(runtime_db())
    try:
        return conn.execute("SELECT COUNT(*) FROM audit_records").fetchone()[0]
    finally:
        conn.close()


def _bundled_audit_count() -> int:
    import config

    conn = sqlite3.connect(config.PROJECT_ROOT / "data" / "mock_ledger.db")
    try:
        return conn.execute("SELECT COUNT(*) FROM audit_records").fetchone()[0]
    finally:
        conn.close()


def test_reset_restores_pristine_demo_state():
    """A demo reset must wipe audits accumulated on the warm instance and
    restore the bundled seed (so every evaluator sees README behaviour)."""
    client = TestClient(app)
    complaint = (
        "I paid Rs 2499 to ZippyCart Online on 2nd December at 6:45 pm but the "
        "money was debited and the merchant never received it. Transaction "
        "reference number is 41010020000101. Please refund. My UPI is "
        "aarav.sharma@okhdfc."
    )
    resp = client.post(
        "/dispute",
        data={
            "complaint": complaint,
            "account_id": "ACC100001",
            "utr": "41010020000101",
        },
    )
    assert resp.status_code == 200
    assert _audit_count() >= _bundled_audit_count() + 1

    resp = client.post("/reset", follow_redirects=False)
    assert resp.status_code in (302, 303)
    assert _audit_count() == _bundled_audit_count()
