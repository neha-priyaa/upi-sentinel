"""UPI Sentinel web application (FastAPI + Jinja2).

The Vercel-deployable twin of the Streamlit dashboard: same pipeline, same
deterministic engine, same six sections, rendered server-side.

Deployment notes (serverless):
  * The bundled seeded SQLite ledger is copied to /tmp at cold start, so every
    fresh instance begins from pristine demo state; writes persist while the
    instance stays warm.
  * The mock NPCI dispute switch runs INSIDE this app (POST /npci/chargeback)
    and the simulator posts to the deployment's own public URL.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

from fastapi import FastAPI, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from agent.audit import handle_dispute  # noqa: E402
from agent.ledger import LedgerStore  # noqa: E402
from agent.models import AuditRecord, Decision, Verdict, WebhookStatus  # noqa: E402
from webhook.simulator import NpciSimulator  # noqa: E402

templates = Jinja2Templates(directory=str(ROOT / "templates"))

VERDICT = {
    Decision.AUTO_REFUND: (
        "good",
        "✅ AUTO-REFUND AUTHORIZED",
        "Deterministic rules cleared this dispute for automatic refund.",
    ),
    Decision.REJECT: (
        "bad",
        "⛔ CLAIM REJECTED",
        "Evidence proves this claim is invalid under business rules.",
    ),
    Decision.FLAG_FOR_MANUAL_INVESTIGATION: (
        "warn",
        "🚩 FLAGGED FOR MANUAL INVESTIGATION",
        "Fail-safe escalation — an investigator must review before any payout.",
    ),
}

EXAMPLES = [
    dict(
        id=1,
        label="1 · Eligible failed txn → AUTO-REFUND",
        account="ACC100001",
        utr="41010020000101",
        complaint="I paid Rs 2499 to ZippyCart Online on 2nd December at 6:45 pm but the money was debited and the merchant never received it. Transaction reference number is 41010020000101. Please refund. My UPI is aarav.sharma@okhdfc.",
    ),
    dict(
        id=2,
        label="2 · Unauthorized claim on SUCCESS txn → FLAG",
        account="ACC100002",
        utr="41010020000102",
        complaint="Someone has done a fraud transaction of 44999 rupees from my account without my knowledge yesterday night 9:05pm. UPI reference 41010020000102. I did not authorize this payment at all.",
    ),
    dict(
        id=3,
        label="3 · Already refunded → REJECT",
        account="ACC100004",
        utr="41010020000105",
        complaint="My payment of Rs 1499 to StreamFlix India failed and money is stuck. Ref 41010020000105. Please refund immediately.",
    ),
    dict(
        id=4,
        label="4 · Amount mismatch (claims 15000, ledger 1500) → FLAG",
        account="ACC100005",
        utr="41010020000106",
        complaint="Sunrise Travels debited Rs 15000 from my account on 29 Nov 11:20am and transaction failed, nothing delivered. Ref 41010020000106. Refund my 15000.",
    ),
    dict(
        id=5,
        label="5 · High-velocity account → FLAG",
        account="ACC100007",
        utr="41010020000207",
        complaint="Payment of Rs 1460.75 failed on 2 Dec, money debited not credited. Ref 41010020000207. Refund please.",
    ),
    dict(
        id=6,
        label="6 · Ledger SUCCESS but claim says failed → FLAG",
        account="ACC100008",
        utr="41010020000108",
        complaint="Payment of Rs 860.75 to FreshKart Grocers failed, money stuck. Ref 41010020000108. Refund please.",
    ),
    dict(
        id=7,
        label="7 · Duplicate pair → FLAG (repeated txns)",
        account="ACC100003",
        utr="41010020000104",
        complaint="I was charged twice! My account was debited 684.50 two times within 3 minutes for UrbanEats Delivery order. Ref no 41010020000104. Duplicate payment, refund one.",
    ),
    dict(
        id=8,
        label="8 · Missing UTR → fail-safe FLAG",
        account="ACC100006",
        utr="",
        complaint="Money was debited from my account but nothing was credited, please help.",
    ),
    dict(
        id=9,
        label="9 · Garbage / unclassifiable → fail-safe FLAG",
        account="ACC100010",
        utr="",
        complaint="hello what is this app I want to know my balance statement please",
    ),
    dict(
        id=10,
        label="10 · Wrong-date claim → FLAG (datetime check)",
        account="ACC100009",
        utr="41010020000109",
        complaint="RelianceMedPlus charged me Rs 540 on 5th October at 8:12 pm and the transaction failed, my money was debited but never credited. Ref 41010020000109. Please refund. My UPI is karan.joshi@axl.",
    ),
    dict(
        id=11,
        label="11 · Repeat a claim → REJECT (duplicate dispute)",
        account="ACC100002",
        utr="41010020000102",
        complaint="Fraud transaction of 44999 rupees without my knowledge. UPI reference 41010020000102. I did not authorize it.",
    ),
]

# ---------------------------------------------------------------------------
# Serverless-safe DB: bundled seed copied to /tmp on cold start
# ---------------------------------------------------------------------------

_runtime_db: Path | None = None


def runtime_db() -> Path:
    global _runtime_db
    if _runtime_db is None:
        tmp = Path(tempfile.gettempdir()) / "upi_sentinel_ledger.db"
        if not tmp.exists():
            bundled = config.PROJECT_ROOT / "data" / "mock_ledger.db"
            if bundled.exists():
                shutil.copy(bundled, tmp)
            else:
                from database import seed as seed_module

                seed_module.seed(tmp)
        _runtime_db = tmp
    return _runtime_db


def get_store() -> LedgerStore:
    return LedgerStore(runtime_db())


app = FastAPI(
    title="UPI Sentinel — Dispute Audit Agent",
    description="SIMULATION prototype. No real bank/NPCI systems involved.",
)


def ctx(**kw) -> dict:
    kw["cfg"] = config
    kw["active"] = kw.get("active", "")
    return kw


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------


@app.get("/", response_class=HTMLResponse)
def overview(request: Request):
    store = get_store()
    stats = store.overview_stats()
    bv = stats["by_verdict"]
    history = store.list_audit_records(limit=8)
    return templates.TemplateResponse(
        request,
        "overview.html",
        ctx(
            active="overview",
            total=stats["total_disputes"],
            n_auto=bv.get("AUTO_REFUND", 0),
            n_rej=bv.get("REJECT", 0),
            n_flag=bv.get("FLAG_FOR_MANUAL_INVESTIGATION", 0),
            high=stats["high_risk"],
            txns=stats["transactions"],
            history=history,
        ),
    )


@app.get("/dispute", response_class=HTMLResponse)
def dispute_form(request: Request, example: int = 0):
    pre = next((e for e in EXAMPLES if e["id"] == example), None)
    return templates.TemplateResponse(
        request,
        "dispute_form.html",
        ctx(
            active="dispute",
            examples=EXAMPLES,
            pre=pre,
            complaint=pre["complaint"] if pre else "",
            account=pre["account"] if pre else "",
            utr=pre["utr"] if pre else "",
        ),
    )


@app.post("/dispute", response_class=HTMLResponse)
def analyze(
    request: Request,
    complaint: str = Form(""),
    account_id: str = Form(""),
    utr: str = Form(""),
):
    store = get_store()
    error = None
    audit: AuditRecord | None = None
    if not complaint.strip():
        error = "Complaint text is required."
    else:
        try:
            audit = handle_dispute(
                account_id=account_id.strip(),
                complaint_text=complaint,
                form_utr=utr.strip() or None,
                store=store,
                send_webhook=True,
            )
        except Exception as exc:  # noqa: BLE001
            error = f"Pipeline error (fail-safe: nothing was refunded): {exc}"
    return templates.TemplateResponse(
        request,
        "result.html",
        ctx(
            active="dispute",
            error=error,
            audit=audit,
            VERDICT=VERDICT,
            WebhookStatus=WebhookStatus,
            examples=EXAMPLES,
            complaint=complaint,
            account=account_id,
            utr=utr,
        ),
    )


@app.post("/reset")
def reset_demo():
    """Restore the pristine seeded demo ledger (wipes audits accumulated on
    this warm instance). SIMULATION affordance for evaluators — the same reset
    happens naturally on every serverless cold start."""
    tmp = runtime_db()
    for suffix in ("", "-wal", "-shm"):
        Path(str(tmp) + suffix).unlink(missing_ok=True)
    bundled = config.PROJECT_ROOT / "data" / "mock_ledger.db"
    if bundled.exists():
        shutil.copy(bundled, tmp)
    else:
        from database import seed as seed_module

        seed_module.seed(tmp)
    return RedirectResponse("/", status_code=303)


@app.get("/ledger", response_class=HTMLResponse)
def ledger(request: Request, q: str = "", status: str = ""):
    rows = get_store().search_transactions(
        query=q.strip(), status=status.strip(), limit=200
    )
    return templates.TemplateResponse(
        request,
        "ledger.html",
        ctx(
            active="ledger",
            rows=rows,
            q=q,
            status=status,
            n=len(rows),
        ),
    )


@app.get("/history", response_class=HTMLResponse)
def history(request: Request, id: str = ""):
    store = get_store()
    rows = store.list_audit_records(limit=200)
    selected = None
    if id:
        raw = store.get_audit(id)
        if raw:
            for k in ("indicators", "rules", "reasoning", "extraction"):
                raw[k] = json.loads(raw[k])
            selected = raw
    return templates.TemplateResponse(
        request,
        "history.html",
        ctx(
            active="history",
            rows=rows,
            selected=selected,
            sel_id=id,
        ),
    )


@app.get("/webhooks", response_class=HTMLResponse)
def webhooks(request: Request, event: str = ""):
    store = get_store()
    events = store.list_npci_events(limit=100)
    selected = None
    if event:
        raw = [e for e in events if e["event_id"] == event]
        if raw:
            selected = dict(raw[0])
            selected["payload"] = json.loads(selected["payload"])
            selected["response_body"] = (
                json.loads(selected["response_body"])
                if selected["response_body"]
                else None
            )
    return templates.TemplateResponse(
        request,
        "webhooks.html",
        ctx(
            active="webhooks",
            events=events,
            selected=selected,
            sel_event=event,
            switch_url=config.NPCI_WEBHOOK_URL,
            webhook_summary=store.npci_status_summary(),
        ),
    )


# ---------------------------------------------------------------------------
# Mock NPCI dispute switch (SIMULATION — runs inside this app on Vercel)
# ---------------------------------------------------------------------------


@app.post("/npci/chargeback")
def npci_chargeback(payload: dict):
    """Mock dispute switch: validate minimal shape, acknowledge."""
    required = ("event_id", "audit_id", "account_id", "amount")
    missing = [k for k in required if k not in payload]
    if missing:
        from fastapi import HTTPException

        raise HTTPException(status_code=422, detail=f"missing fields: {missing}")
    import uuid
    from datetime import datetime

    return {
        "ack": True,
        "event_id": payload.get("event_id"),
        "switch_ref": f"NPCI-SWITCH-{uuid.uuid4().hex[:10].upper()}",
        "received_at": datetime.now().isoformat(),
        "simulation": True,
        "note": "Mock endpoint — no funds movement, no real NPCI system involved.",
    }


@app.get("/npci/health")
def npci_health():
    return {"status": "mock-npci-switch-up", "simulation": True}
