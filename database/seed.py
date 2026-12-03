"""Seed the UPI Sentinel mock ledger with synthetic transactions.

Generates a deterministic dataset (seed 42) of ~120 UPI transactions across
fictional customers and merchants, including deliberately designed edge cases
for every fraud-check and decision-rule scenario.

Run:  python -m database.seed          (from project root)
      python database/seed.py          (also works; fixes sys.path)
"""

from __future__ import annotations

import random
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import config  # noqa: E402

SCHEMA_PATH = PROJECT_ROOT / "database" / "schema.sql"

# ---------------------------------------------------------------------------
# Fictional reference data (all names/IDs are synthetic)
# ---------------------------------------------------------------------------

ACCOUNTS = {
    "ACC100001": "aarav.sharma@okhdfc",
    "ACC100002": "priya.nair@ybl",
    "ACC100003": "rohan.mehta@axl",
    "ACC100004": "isha.verma@okaxis",
    "ACC100005": "vikram.singh@paytm",
    "ACC100006": "neha.gupta@ibl",
    "ACC100007": "arjun.reddy@ybl",
    "ACC100008": "divya.iyer@okicici",
    "ACC100009": "karan.joshi@axl",
    "ACC100010": "meera.pillai@okhdfc",
    "ACC100011": "sana.khan@paytm",
    "ACC100012": "rahul.bose@ibl",
    "ACC100013": "tara.menon@ybl",
    "ACC100014": "imran.sheikh@okaxis",
    "ACC100015": "lakshmi.rao@okicici",
}

MERCHANTS = {
    "ZippyCart Online": "ACTIVE",
    "FreshKart Grocers": "ACTIVE",
    "MetroFuel Petroleum": "ACTIVE",
    "ChaiPoint Cafe": "ACTIVE",
    "QuickCab Rides": "ACTIVE",
    "StreamFlix India": "ACTIVE",
    "UrbanEats Delivery": "ACTIVE",
    "SilverLine Utilities": "ACTIVE",
    "GadgetHub Electronics": "ACTIVE",
    "RelianceMedPlus": "ACTIVE",
    "Sunrise Travels": "INACTIVE",  # deliberately INACTIVE merchant
    "VineMart Superstore": "ACTIVE",
}

P2P_PAYEES = [
    "suresh.kumar@ybl",
    "anita.desai@okhdfc",
    "farhan.ali@paytm",
    "gaurav.jain@axl",
    "pooja.sethi@okaxis",
    "ramesh.raut@ibl",
    "kavya.krishnan@okicici",
    "nitin.bansal@ybl",
]


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def build_edge_case_rows(now: datetime) -> tuple[list[dict], dict[str, str]]:
    """Deliberately designed test transactions. Returns (rows, legend of UTRs)."""
    rows: list[dict] = []

    def add(
        utr,
        account,
        payee,
        amount,
        status,
        days_ago,
        hour,
        minute,
        merchant=None,
        merchant_status="ACTIVE",
        reversed_=False,
        reversal_days_ago=None,
        remarks="",
    ):
        ts = now - timedelta(
            days=days_ago, hours=now.hour - hour, minutes=now.minute - minute
        )
        row = {
            "utr": utr,
            "account_id": account,
            "upi_id": ACCOUNTS[account],
            "counterparty_upi": payee,
            "merchant_name": merchant,
            "merchant_status": merchant_status if merchant else None,
            "amount": amount,
            "currency": "INR",
            "status": status,
            "txn_timestamp": _iso(ts),
            "reversed": 1 if reversed_ else 0,
            "reversal_timestamp": (
                _iso(now - timedelta(days=reversal_days_ago))
                if reversal_days_ago is not None
                else None
            ),
            "remarks": remarks,
        }
        rows.append(row)
        return ts

    legend: dict[str, str] = {}

    # 1) Valid failed transaction, eligible for auto-refund (2 days ago, INR 2,499)
    add(
        "41010020000101",
        "ACC100001",
        "ZippyCart Online",
        2499.00,
        "FAILED",
        days_ago=2,
        hour=18,
        minute=42,
        merchant="ZippyCart Online",
        remarks="Debit attempted, beneficiary credit failed (NPCI U42)",
    )
    legend["eligible_failed"] = "41010020000101"

    # 2) Successful transaction that will receive an UNAUTHORIZED claim
    add(
        "41010020000102",
        "ACC100002",
        "GadgetHub Electronics",
        44999.00,
        "SUCCESS",
        days_ago=1,
        hour=21,
        minute=5,
        merchant="GadgetHub Electronics",
        remarks="OTP-confirmed at payer device",
    )
    legend["unauthorized_claim_target"] = "41010020000102"

    # 3) Duplicate pair: two identical payments 3 minutes apart (both SUCCESS)
    add(
        "41010020000103",
        "ACC100003",
        "UrbanEats Delivery",
        684.50,
        "SUCCESS",
        days_ago=3,
        hour=13,
        minute=15,
        merchant="UrbanEats Delivery",
    )
    add(
        "41010020000104",
        "ACC100003",
        "UrbanEats Delivery",
        684.50,
        "SUCCESS",
        days_ago=3,
        hour=13,
        minute=18,
        merchant="UrbanEats Delivery",
        remarks="Second capture within duplicate window",
    )
    legend["duplicate_first"] = "41010020000103"
    legend["duplicate_second"] = "41010020000104"

    # 4) Already refunded transaction (reversed=1)
    add(
        "41010020000105",
        "ACC100004",
        "StreamFlix India",
        1499.00,
        "FAILED",
        days_ago=6,
        hour=9,
        minute=30,
        merchant="StreamFlix India",
        reversed_=True,
        reversal_days_ago=5,
        remarks="Auto-credit reversal completed by payer bank",
    )
    legend["already_refunded"] = "41010020000105"

    # 5) Amount-mismatch target: ledger INR 1,500 (claims will assert 15,000)
    add(
        "41010020000106",
        "ACC100005",
        "Sunrise Travels",
        1500.00,
        "FAILED",
        days_ago=4,
        hour=11,
        minute=20,
        merchant="Sunrise Travels",
        merchant_status="INACTIVE",
        remarks="Beneficiary bank declined (INACTIVE merchant VPA)",
    )
    legend["amount_mismatch_target"] = "41010020000106"
    legend["inactive_merchant_failed"] = "41010020000106"

    # 6) Multi-dispute magnet: a UTR that already has a resolved refund dispute
    add(
        "41010020000107",
        "ACC100006",
        "VineMart Superstore",
        3200.00,
        "FAILED",
        days_ago=10,
        hour=16,
        minute=10,
        merchant="VineMart Superstore",
        reversed_=True,
        reversal_days_ago=8,
        remarks="Refunded via dispute DSP1000001",
    )
    legend["already_disputed_refunded"] = "41010020000107"

    # 7) Velocity cluster: ACC100007 fires 8 txns in one hour (window = anomaly)
    for i in range(8):
        add(
            f"4101002000020{i}",
            "ACC100007",
            P2P_PAYEES[i % len(P2P_PAYEES)],
            round(500 + 137.25 * i, 2),
            "SUCCESS",
            days_ago=1,
            hour=2,
            minute=i * 7,
        )
    legend["velocity_account"] = "ACC100007"

    # 8) Successful txn that a customer will wrongly claim as "failed"
    add(
        "41010020000108",
        "ACC100008",
        "FreshKart Grocers",
        860.75,
        "SUCCESS",
        days_ago=1,
        hour=8,
        minute=55,
        merchant="FreshKart Grocers",
    )
    legend["success_claimed_failed"] = "41010020000108"

    # 9) UPI-id mismatch target: ledger shows payer VPA different from claim
    add(
        "41010020000109",
        "ACC100009",
        "RelianceMedPlus",
        540.00,
        "FAILED",
        days_ago=2,
        hour=20,
        minute=12,
        merchant="RelianceMedPlus",
    )
    legend["mismatch_utr"] = "41010020000109"

    return rows, legend


def build_baseline_rows(
    rng: random.Random, now: datetime, start_index: int, count: int
) -> list[dict]:
    """Generate realistic mixed traffic: mostly SUCCESS, some FAILED/PENDING."""
    rows: list[dict] = []
    accounts = list(ACCOUNTS)
    merchant_names = list(MERCHANTS)
    for i in range(count):
        account = rng.choice(accounts)
        use_merchant = rng.random() < 0.55
        if use_merchant:
            name = rng.choice(merchant_names)
            payee = name
            merchant_status = MERCHANTS[name]
        else:
            payee = rng.choice(P2P_PAYEES)
            name = None
            merchant_status = None
        roll = rng.random()
        status = "SUCCESS" if roll < 0.82 else ("FAILED" if roll < 0.95 else "PENDING")
        amount = round(rng.uniform(49, 12000), 2)
        days_ago = rng.randint(0, 40)
        ts = now - timedelta(
            days=days_ago,
            hours=rng.randint(0, 23),
            minutes=rng.randint(0, 59),
            seconds=rng.randint(0, 59),
        )
        rows.append(
            {
                "utr": f"4101002{start_index + i:07d}",
                "account_id": account,
                "upi_id": ACCOUNTS[account],
                "counterparty_upi": payee,
                "merchant_name": name,
                "merchant_status": merchant_status,
                "amount": amount,
                "currency": "INR",
                "status": status,
                "txn_timestamp": _iso(ts),
                "reversed": 0,
                "reversal_timestamp": None,
                "remarks": "Synthetic baseline traffic",
            }
        )
    return rows


# Historic disputes seeded so duplicate-claim / refunded logic has state.
SEED_DISPUTES = [
    {
        # resolved refund against UTR 41010020000107 -> new claim must REJECT
        "dispute_id": "DSP1000001",
        "utr": "41010020000107",
        "account_id": "ACC100006",
        "category": "failed_transaction",
        "claimed_amount": 3200.00,
        "verdict": "AUTO_REFUND",
        "status": "RESOLVED",
        "created_at": "SEED_TIME_MINUS_9D",
    },
    {
        # still-open dispute by another account on the unauthorized target
        "dispute_id": "DSP1000002",
        "utr": "41010020000102",
        "account_id": "ACC100012",
        "category": "merchant_dispute",
        "claimed_amount": 44999.00,
        "verdict": "FLAG_FOR_MANUAL_INVESTIGATION",
        "status": "OPEN",
        "created_at": "SEED_TIME_MINUS_12H",
    },
]


def seed(db_path: Path | None = None) -> dict[str, str]:
    """Create schema and load data. Returns legend {case_name: utr/account}."""
    db_path = Path(db_path) if db_path else config.DB_PATH
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()

    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        rng = random.Random(42)
        now = datetime.now()

        rows, legend = build_edge_case_rows(now)
        rows.extend(build_baseline_rows(rng, now, start_index=300_0000, count=110))

        conn.executemany(
            """INSERT INTO transactions
               (utr, account_id, upi_id, counterparty_upi, merchant_name,
                merchant_status, amount, currency, status, txn_timestamp,
                reversed, reversal_timestamp, remarks)
               VALUES (:utr, :account_id, :upi_id, :counterparty_upi,
                       :merchant_name, :merchant_status, :amount, :currency,
                       :status, :txn_timestamp, :reversed, :reversal_timestamp,
                       :remarks)""",
            rows,
        )

        for d in SEED_DISPUTES:
            created = (
                (now - timedelta(days=9)).isoformat()
                if d["created_at"] == "SEED_TIME_MINUS_9D"
                else (now - timedelta(hours=12)).isoformat()
            )
            conn.execute(
                """INSERT INTO disputes
                   (dispute_id, utr, account_id, category, claimed_amount,
                    verdict, status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    d["dispute_id"],
                    d["utr"],
                    d["account_id"],
                    d["category"],
                    d["claimed_amount"],
                    d["verdict"],
                    d["status"],
                    created,
                ),
            )

        conn.commit()
        legend["total_transactions"] = str(len(rows))
        return legend
    finally:
        conn.close()


def main() -> None:
    legend = seed()
    print("Mock ledger seeded at", config.DB_PATH)
    for k, v in legend.items():
        print(f"  {k:32s} -> {v}")


if __name__ == "__main__":
    main()
