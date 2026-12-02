"""Shared pytest fixtures.

Every test runs against a TEMP COPY of the seeded ledger so the real
data/mock_ledger.db is never mutated by the test suite.
"""

from __future__ import annotations

import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import config  # noqa: E402
from database import seed as seed_module  # noqa: E402


@pytest.fixture(scope="session")
def seeded_source_db(tmp_path_factory) -> Path:
    """Seed once per test session into a session-scoped template DB."""
    db = tmp_path_factory.mktemp("seed_template") / "template.db"
    seed_module.seed(db)
    return db


@pytest.fixture()
def ledger_db(seeded_source_db: Path, tmp_path: Path) -> Path:
    """Fresh writable copy of the seeded DB for each test."""
    target = tmp_path / "ledger_copy.db"
    shutil.copy(seeded_source_db, target)
    # Remove WAL/SHM leftovers from the copy source if any
    return target


@pytest.fixture()
def store(ledger_db: Path):
    from agent.ledger import LedgerStore

    return LedgerStore(ledger_db)


@pytest.fixture()
def conn(ledger_db: Path) -> sqlite3.Connection:
    c = sqlite3.connect(ledger_db)
    yield c
    c.close()


# UTR constants mirroring database/seed.py edge cases (kept here so tests
# fail loudly if seed conventions change).
UTR_ELIGIBLE_FAILED = "41010020000101"
UTR_UNAUTHORIZED_TARGET = "41010020000102"
UTR_DUPLICATE_FIRST = "41010020000103"
UTR_DUPLICATE_SECOND = "41010020000104"
UTR_ALREADY_REFUNDED = "41010020000105"
UTR_AMOUNT_MISMATCH = "41010020000106"
UTR_SUCCESS_CLAIMED_FAILED = "41010020000108"
UTR_MISMATCH = "41010020000109"
ACC_VELOCITY = "ACC100007"
