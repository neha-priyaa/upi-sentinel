-- UPI Sentinel mock banking ledger schema (SQLite).
-- SYNTHETIC DATA ONLY — no real customer, merchant, or bank records.

PRAGMA journal_mode = WAL;

-- Core mock banking ledger -------------------------------------------------
CREATE TABLE IF NOT EXISTS transactions (
    utr                 TEXT PRIMARY KEY,          -- UPI reference number (12 digits, synthetic)
    account_id          TEXT NOT NULL,             -- internal customer account identifier
    upi_id              TEXT NOT NULL,             -- payer VPA
    counterparty_upi    TEXT,                      -- payee VPA (NULL for some merchant flows)
    merchant_name       TEXT,                      -- NULL for P2P transfers
    merchant_status     TEXT CHECK (merchant_status IN ('ACTIVE','INACTIVE')),
    amount              REAL NOT NULL CHECK (amount > 0),
    currency            TEXT NOT NULL DEFAULT 'INR',
    status              TEXT NOT NULL CHECK (status IN ('SUCCESS','FAILED','PENDING')),
    txn_timestamp       TEXT NOT NULL,             -- ISO-8601
    reversed            INTEGER NOT NULL DEFAULT 0,  -- 1 = refund/reversal already completed
    reversal_timestamp  TEXT,
    remarks             TEXT
);

CREATE INDEX IF NOT EXISTS idx_txn_account_time ON transactions (account_id, txn_timestamp);
CREATE INDEX IF NOT EXISTS idx_txn_amount_counterparty ON transactions (amount, counterparty_upi);

-- Dispute claims raised against transactions -------------------------------
CREATE TABLE IF NOT EXISTS disputes (
    dispute_id     TEXT PRIMARY KEY,
    utr            TEXT NOT NULL,
    account_id     TEXT NOT NULL,
    category       TEXT NOT NULL,
    claimed_amount REAL,
    verdict        TEXT NOT NULL,                 -- AUTO_REFUND / REJECT / FLAG_FOR_MANUAL_INVESTIGATION
    status         TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN','RESOLVED')),
    created_at     TEXT NOT NULL,
    FOREIGN KEY (utr) REFERENCES transactions (utr)
);

CREATE INDEX IF NOT EXISTS idx_disputes_utr ON disputes (utr);

-- Immutable-ish audit trail -------------------------------------------------
CREATE TABLE IF NOT EXISTS audit_records (
    audit_id           TEXT PRIMARY KEY,
    account_id         TEXT NOT NULL,
    upi_id             TEXT,
    utr                TEXT,
    category           TEXT NOT NULL,
    claimed_amount     REAL,
    verified_amount    REAL,
    ledger_status      TEXT,                      -- e.g. 'FOUND' / 'NOT_FOUND'
    risk_rating        TEXT NOT NULL,             -- LOW / MEDIUM / HIGH
    indicators         TEXT NOT NULL,             -- JSON
    rules              TEXT NOT NULL,             -- JSON: triggered rule ids
    verdict            TEXT NOT NULL,
    reasoning          TEXT NOT NULL,             -- JSON: ordered explanation list
    recommended_action TEXT NOT NULL,
    parser_used        TEXT NOT NULL,
    webhook_status     TEXT NOT NULL DEFAULT 'NOT_SENT',
    webhook_event_id   TEXT,
    extraction         TEXT NOT NULL,             -- JSON
    created_at         TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_records (created_at);

-- Simulated NPCI dispute-switch event log -----------------------------------
CREATE TABLE IF NOT EXISTS npci_events (
    event_id        TEXT PRIMARY KEY,
    audit_id        TEXT NOT NULL,
    utr             TEXT,
    payload         TEXT NOT NULL,                -- JSON sent to mock switch
    response_status TEXT NOT NULL,                -- SENT / FAILED / TIMEOUT / UNREACHABLE
    response_body   TEXT,
    attempts        INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT NOT NULL
);
