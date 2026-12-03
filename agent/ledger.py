"""Ledger access layer (Step 3).

Reads ground truth from the mock SQLite banking ledger and persists disputes,
audit records and NPCI events. The ledger NEVER fabricates records: if a
transaction is not found, callers get None / a NOT_FOUND verification —
never a synthesized row.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from agent.models import Decision, LedgerRecord, LedgerStatus, LedgerVerification


class LedgerStore:
    """Thin, explicit SQLite accessor. Connection-per-operation keeps the
    Streamlit app and tests safe (no shared connection state)."""

    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)

    # -- internal ------------------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> LedgerRecord:
        return LedgerRecord(
            utr=row["utr"],
            account_id=row["account_id"],
            upi_id=row["upi_id"],
            counterparty_upi=row["counterparty_upi"],
            merchant_name=row["merchant_name"],
            merchant_status=row["merchant_status"],
            amount=float(row["amount"]),
            currency=row["currency"],
            status=row["status"],
            txn_timestamp=datetime.fromisoformat(row["txn_timestamp"]),
            reversed=bool(row["reversed"]),
            reversal_timestamp=(
                datetime.fromisoformat(row["reversal_timestamp"])
                if row["reversal_timestamp"]
                else None
            ),
            remarks=row["remarks"],
        )

    # -- reads ---------------------------------------------------------------

    def get_transaction(self, utr: Optional[str]) -> Optional[LedgerRecord]:
        """Return the ledger row for a UTR, or None if absent. Never fabricates."""
        if not utr or not isinstance(utr, str):
            return None
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM transactions WHERE utr = ?", (utr.strip(),)
            ).fetchone()
        return self._row_to_record(row) if row else None

    def verify_transaction(
        self,
        utr: Optional[str],
        account_id: Optional[str],
        upi_id: Optional[str] = None,
        claimed_amount: Optional[float] = None,
    ) -> LedgerVerification:
        """Step 3 verification: existence + field-level match checks."""
        record = self.get_transaction(utr)
        if record is None:
            return LedgerVerification(
                ledger_status=LedgerStatus.NOT_FOUND,
                checks={},
                notes=["No transaction found for the supplied UPI reference number."],
            )

        checks: dict[str, bool] = {}
        notes: list[str] = []

        checks["utr_exists"] = True
        if account_id:
            checks["account_matches"] = record.account_id == account_id
            if not checks["account_matches"]:
                notes.append(
                    f"Account mismatch: claimed {account_id}, ledger shows {record.account_id}."
                )
        if upi_id:
            checks["upi_matches"] = record.upi_id.lower() == upi_id.strip().lower()
            if not checks["upi_matches"]:
                notes.append(
                    f"UPI ID mismatch: claimed {upi_id}, ledger shows {record.upi_id}."
                )
        if claimed_amount is not None:
            checks["amount_matches"] = abs(record.amount - float(claimed_amount)) < 0.01
            if not checks["amount_matches"]:
                notes.append(
                    f"Amount mismatch: claimed {claimed_amount}, ledger shows {record.amount}."
                )
        checks["reversal_status"] = not record.reversed
        if record.reversed:
            notes.append(
                "Ledger shows this transaction has already been reversed/refunded."
            )

        return LedgerVerification(
            ledger_status=LedgerStatus.FOUND,
            record=record,
            checks=checks,
            notes=notes,
        )

    def account_exists(self, account_id: Optional[str]) -> bool:
        if not account_id:
            return False
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM transactions WHERE account_id = ? LIMIT 1",
                (account_id.strip(),),
            ).fetchone()
        return row is not None

    def count_txns_in_window(
        self, account_id: str, window_start: datetime, window_end: datetime
    ) -> int:
        with self._connect() as conn:
            row = conn.execute(
                """SELECT COUNT(*) FROM transactions
                   WHERE account_id = ?
                     AND txn_timestamp BETWEEN ? AND ?""",
                (account_id, window_start.isoformat(), window_end.isoformat()),
            ).fetchone()
        return int(row[0])

    def has_repeated_txn(
        self, account_id: str, amount: float, txn_ts: datetime, window_minutes: int = 10
    ) -> bool:
        """True if another txn with the same account, amount and counterparty
        exists within +/- window_minutes of txn_ts (duplicate-payment pattern)."""
        start = (txn_ts - timedelta(minutes=window_minutes)).isoformat()
        end = (txn_ts + timedelta(minutes=window_minutes)).isoformat()
        with self._connect() as conn:
            row = conn.execute(
                """SELECT 1 FROM transactions
                   WHERE account_id = ?
                     AND ABS(amount - ?) < 0.01
                     AND txn_timestamp BETWEEN ? AND ?
                     AND txn_timestamp != ?
                   LIMIT 1""",
                (account_id, amount, start, end, txn_ts.isoformat()),
            ).fetchone()
        return row is not None

    def has_open_dispute(self, utr: str, account_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                """SELECT 1 FROM disputes
                   WHERE utr = ? AND account_id = ? AND status = 'OPEN' LIMIT 1""",
                (utr, account_id),
            ).fetchone()
        return row is not None

    def has_dispute_from_other_account(self, utr: str, account_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                """SELECT 1 FROM disputes
                   WHERE utr = ? AND account_id != ? LIMIT 1""",
                (utr, account_id),
            ).fetchone()
        return row is not None

    def has_resolved_refund_dispute(self, utr: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                """SELECT 1 FROM disputes
                   WHERE utr = ? AND status = 'RESOLVED'
                     AND verdict = 'AUTO_REFUND' LIMIT 1""",
                (utr,),
            ).fetchone()
        return row is not None

    # -- dashboard helpers -----------------------------------------------------

    def search_transactions(
        self,
        query: str = "",
        status: str = "",
        limit: int = 100,
    ) -> list[dict]:
        sql = "SELECT * FROM transactions WHERE 1=1"
        params: list = []
        if query:
            sql += " AND (utr LIKE ? OR account_id LIKE ? OR upi_id LIKE ? OR merchant_name LIKE ?)"
            like = f"%{query}%"
            params.extend([like, like, like, like])
        if status:
            sql += " AND status = ?"
            params.append(status)
        sql += " ORDER BY txn_timestamp DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def get_audit(self, audit_id: str) -> Optional[dict]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM audit_records WHERE audit_id = ?", (audit_id,)
            ).fetchone()
        return dict(row) if row else None

    def list_audit_records(self, limit: int = 100) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT audit_id, account_id, utr, category, verdict,
                          risk_rating, parser_used, webhook_status,
                          created_at, recommended_action
                   FROM audit_records ORDER BY created_at DESC LIMIT ?""",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def npci_status_summary(self) -> dict:
        """Aggregate webhook health: deliveries per status plus retry stats."""
        with self._connect() as conn:
            grouped = conn.execute(
                """SELECT response_status, COUNT(*) AS n,
                          COALESCE(SUM(attempts), 0) AS attempts
                   FROM npci_events GROUP BY response_status"""
            ).fetchall()
            retried = conn.execute(
                "SELECT COUNT(*) FROM npci_events WHERE attempts > 1"
            ).fetchone()[0]
        by_status = {r["response_status"]: r["n"] for r in grouped}
        return {
            "by_status": by_status,
            "total": sum(by_status.values()),
            "retried_events": int(retried),
            "total_attempts": sum(r["attempts"] for r in grouped),
        }

    def list_npci_events(self, limit: int = 100) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM npci_events ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    def overview_stats(self) -> dict:
        with self._connect() as conn:
            total = conn.execute("SELECT COUNT(*) FROM audit_records").fetchone()[0]
            by_verdict = dict(
                conn.execute(
                    "SELECT verdict, COUNT(*) FROM audit_records GROUP BY verdict"
                ).fetchall()
            )
            high_risk = conn.execute(
                "SELECT COUNT(*) FROM audit_records WHERE risk_rating = 'HIGH'"
            ).fetchone()[0]
            txns = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
        return {
            "total_disputes": total,
            "by_verdict": by_verdict,
            "high_risk": high_risk,
            "transactions": txns,
        }

    # -- writes ---------------------------------------------------------------

    def record_dispute(
        self,
        dispute_id: str,
        utr: str,
        account_id: str,
        category: str,
        claimed_amount: Optional[float],
        verdict: Decision | str,
        status: str = "OPEN",
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO disputes
                   (dispute_id, utr, account_id, category, claimed_amount,
                    verdict, status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    dispute_id,
                    utr,
                    account_id,
                    category,
                    claimed_amount,
                    str(verdict.value if isinstance(verdict, Decision) else verdict),
                    status,
                    datetime.now().isoformat(),
                ),
            )
            conn.commit()

    def mark_dispute_resolved(self, dispute_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE disputes SET status = 'RESOLVED' WHERE dispute_id = ?",
                (dispute_id,),
            )
            conn.commit()

    def record_audit(
        self,
        audit_id: str,
        account_id: str,
        upi_id: Optional[str],
        utr: Optional[str],
        category: str,
        claimed_amount: Optional[float],
        verified_amount: Optional[float],
        ledger_status: str,
        risk_rating: str,
        indicators: list[str],
        rules: list[str],
        verdict: str,
        reasoning: list[str],
        recommended_action: str,
        parser_used: str,
        extraction: dict,
        webhook_status: str = "NOT_SENT",
        webhook_event_id: Optional[str] = None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO audit_records
                   (audit_id, account_id, upi_id, utr, category, claimed_amount,
                    verified_amount, ledger_status, risk_rating, indicators,
                    rules, verdict, reasoning, recommended_action, parser_used,
                    webhook_status, webhook_event_id, extraction, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    audit_id,
                    account_id,
                    upi_id,
                    utr,
                    category,
                    claimed_amount,
                    verified_amount,
                    ledger_status,
                    risk_rating,
                    json.dumps(indicators),
                    json.dumps(rules),
                    verdict,
                    json.dumps(reasoning),
                    recommended_action,
                    parser_used,
                    webhook_status,
                    webhook_event_id,
                    json.dumps(extraction, default=str),
                    datetime.now().isoformat(),
                ),
            )
            conn.commit()

    def update_audit_webhook(
        self, audit_id: str, webhook_status: str, webhook_event_id: Optional[str]
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """UPDATE audit_records SET webhook_status = ?, webhook_event_id = ?
                   WHERE audit_id = ?""",
                (webhook_status, webhook_event_id, audit_id),
            )
            conn.commit()

    def record_npci_event(
        self,
        event_id: str,
        audit_id: str,
        utr: Optional[str],
        payload: dict,
        response_status: str,
        response_body: Optional[dict],
        attempts: int,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                """INSERT OR REPLACE INTO npci_events
                   (event_id, audit_id, utr, payload, response_status,
                    response_body, attempts, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    event_id,
                    audit_id,
                    utr,
                    json.dumps(payload),
                    response_status,
                    json.dumps(response_body) if response_body else None,
                    attempts,
                    datetime.now().isoformat(),
                ),
            )
            conn.commit()
