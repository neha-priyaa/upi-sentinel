"""UPI Sentinel — Streamlit operations dashboard.

SIMULATION PROTOTYPE: all data is synthetic; the NPCI integration is a local
mock. Run with:  streamlit run app.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

import config  # noqa: E402
from agent.audit import handle_dispute  # noqa: E402
from agent.ledger import LedgerStore  # noqa: E402
from agent.models import AuditRecord, Decision, Verdict, WebhookStatus  # noqa: E402

# ---------------------------------------------------------------------------
# Page + theme setup
# ---------------------------------------------------------------------------

st.set_page_config(
    page_title="UPI Sentinel — Dispute Audit Agent",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)

CSS = """
<style>
    .block-container { padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1200px; }
    h1 { font-weight: 700; letter-spacing: -0.5px; }
    section[data-testid="stSidebar"] { background: #080F1C; border-right: 1px solid #1C2942; }
    .kpi-grid { display: grid; grid-template-columns: repeat(5, 1fr); gap: 14px; }
    .kpi {
        background: #121C31; border: 1px solid #1E2B47; border-radius: 12px;
        padding: 18px 18px 14px 18px;
    }
    .kpi .num { font-size: 34px; font-weight: 700; color: #F2F6FC; line-height: 1.1; }
    .kpi .lbl { font-size: 12.5px; color: #8CA0BE; margin-top: 6px; letter-spacing: 0.3px;
                text-transform: uppercase; }
    .kpi.teal .num { color: #2DD4BF; } .kpi.red .num { color: #F87171; }
    .kpi.amber .num { color: #FBBF24; } .kpi.grey .num { color: #B7C3D6; }
    .banner {
        border-radius: 12px; padding: 20px 22px; margin: 4px 0 18px 0;
        border: 1px solid #1E2B47; border-left-width: 6px; background: #121C31;
    }
    .banner .t { font-size: 22px; font-weight: 700; }
    .banner .s { color: #9DB0CC; font-size: 14px; margin-top: 4px; }
    .banner.good { border-left-color: #10B981; } .banner.good .t { color: #34D399; }
    .banner.warn { border-left-color: #F59E0B; } .banner.warn .t { color: #FBBF24; }
    .banner.bad  { border-left-color: #EF4444; } .banner.bad .t { color: #F87171; }
    .chip {
        display: inline-block; padding: 3px 12px; border-radius: 999px;
        font-size: 12.5px; font-weight: 600; margin-right: 8px;
    }
    .chip.good { background: rgba(16,185,129,.14); color: #34D399; border: 1px solid rgba(16,185,129,.4); }
    .chip.warn { background: rgba(245,158,11,.14); color: #FBBF24; border: 1px solid rgba(245,158,11,.4); }
    .chip.bad  { background: rgba(239,68,68,.14);  color: #F87171; border: 1px solid rgba(239,68,68,.4); }
    .chip.info { background: rgba(20,184,166,.14); color: #2DD4BF; border: 1px solid rgba(20,184,166,.4); }
    .chip.grey { background: rgba(183,195,214,.12); color: #B7C3D6; border: 1px solid rgba(183,195,214,.35); }
    .card { background: #121C31; border: 1px solid #1E2B47; border-radius: 12px; padding: 18px 20px; }
    .reason { padding: 8px 0 8px 14px; border-left: 2px solid #24365C; margin: 6px 0;
              color: #C6D3E6; font-size: 14px; }
    .sim-note {
        background: rgba(20,184,166,.08); border: 1px dashed rgba(20,184,166,.45);
        border-radius: 10px; padding: 10px 14px; color: #8FD8CF; font-size: 13px;
    }
    div[data-testid="stDataFrame"] { border: 1px solid #1E2B47; border-radius: 10px; }
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)

VERDICT_STYLE = {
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

RISK_CHIP = {"LOW": "good", "MEDIUM": "warn", "HIGH": "bad"}

EXAMPLES = [
    ("— Load a demo scenario —", None),
    (
        "1 · Eligible failed txn → AUTO-REFUND",
        dict(
            account="ACC100001",
            utr="41010020000101",
            complaint="I paid Rs 2499 to ZippyCart Online on 2nd December at 6:45 pm but the money was debited and the merchant never received it. Transaction reference number is 41010020000101. Please refund. My UPI is aarav.sharma@okhdfc.",
        ),
    ),
    (
        "2 · Unauthorized claim on SUCCESS txn → FLAG",
        dict(
            account="ACC100002",
            utr="41010020000102",
            complaint="Someone has done a fraud transaction of 44999 rupees from my account without my knowledge yesterday night 9:05pm. UPI reference 41010020000102. I did not authorize this payment at all.",
        ),
    ),
    (
        "3 · Already refunded → REJECT",
        dict(
            account="ACC100004",
            utr="41010020000105",
            complaint="My payment of Rs 1499 to StreamFlix India failed and money is stuck. Ref 41010020000105. Please refund immediately.",
        ),
    ),
    (
        "4 · Amount mismatch (claims 15000, ledger 1500) → FLAG",
        dict(
            account="ACC100005",
            utr="41010020000106",
            complaint="Sunrise Travels debited Rs 15000 from my account on 29 Nov 11:20am and transaction failed, nothing delivered. Ref 41010020000106. Refund my 15000.",
        ),
    ),
    (
        "5 · High-velocity account → FLAG",
        dict(
            account="ACC100007",
            utr="41010020000207",
            complaint="Payment of Rs 1460.75 failed on 2 Dec, money debited not credited. Ref 41010020000207. Refund please.",
        ),
    ),
    (
        "6 · Ledger says SUCCESS but claim says failed → FLAG",
        dict(
            account="ACC100008",
            utr="41010020000108",
            complaint="Payment of Rs 860.75 to FreshKart Grocers failed, money stuck. Ref 41010020000108. Refund please.",
        ),
    ),
    (
        "7 · Duplicate pair → FLAG (repeated txns)",
        dict(
            account="ACC100003",
            utr="41010020000104",
            complaint="I was charged twice! My account was debited 684.50 two times within 3 minutes for UrbanEats Delivery order. Ref no 41010020000104. Duplicate payment, refund one.",
        ),
    ),
    (
        "8 · Missing UTR → fail-safe FLAG",
        dict(
            account="ACC100006",
            utr="",
            complaint="Money was debited from my account but nothing was credited, please help.",
        ),
    ),
    (
        "9 · Garbage / unclassifiable → fail-safe FLAG",
        dict(
            account="ACC100010",
            utr="",
            complaint="hello what is this app I want to know my balance statement please",
        ),
    ),
    (
        "10 · Wrong-date claim → FLAG (datetime check)",
        dict(
            account="ACC100009",
            utr="41010020000109",
            complaint="RelianceMedPlus charged me Rs 540 on 5th October at 8:12 pm and the transaction failed, my money was debited but never credited. Ref 41010020000109. Please refund. My UPI is karan.joshi@axl.",
        ),
    ),
    (
        "11 · Repeat a claim → REJECT (duplicate dispute)",
        dict(
            account="ACC100002",
            utr="41010020000102",
            complaint="Fraud transaction of 44999 rupees without my knowledge. UPI reference 41010020000102. I did not authorize it.",
        ),
    ),
]

# ---------------------------------------------------------------------------
# Data helpers
# ---------------------------------------------------------------------------


def get_store() -> LedgerStore:
    return LedgerStore(config.DB_PATH)


def render_audit(audit: AuditRecord, store: LedgerStore) -> None:
    style, title, subtitle = VERDICT_STYLE[audit.final_verdict]
    st.markdown(
        f'<div class="banner {style}"><div class="t">{title}</div>'
        f'<div class="s">{subtitle}</div></div>',
        unsafe_allow_html=True,
    )

    risk_chip = RISK_CHIP[audit.fraud_risk_rating.value]
    parser_chip = "info" if audit.parser_used.value == "openai" else "grey"
    parser_label = (
        "LLM extraction (OpenAI)"
        if audit.parser_used.value == "openai"
        else "Deterministic fallback parser"
    )
    st.markdown(
        f'<span class="chip {risk_chip}">RISK: {audit.fraud_risk_rating.value}</span>'
        f'<span class="chip info">{audit.audit_id}</span>'
        f'<span class="chip {parser_chip}">{parser_label} · confidence {audit.extraction.confidence:.2f}</span>'
        f'<span class="chip {"good" if audit.webhook_status is WebhookStatus.SENT else "warn"}">'
        f"NPCI: {audit.webhook_status.value}</span>",
        unsafe_allow_html=True,
    )

    c1, c2 = st.columns([1, 1.2], gap="medium")
    with c1:
        st.markdown("#### 🧾 Ledger verification")
        v = audit.ledger_verification
        st.markdown(f'<div class="card">', unsafe_allow_html=True)
        st.write(f"**UTR:** {audit.utr or '—'}")
        st.write(
            f"**Verified amount:** {'₹{:,.2f}'.format(audit.verified_amount) if audit.verified_amount is not None else '—'}"
        )
        st.write(
            f"**Claimed amount:** {'₹{:,.2f}'.format(audit.claimed_amount) if audit.claimed_amount is not None else 'not stated'}"
        )
        st.write(f"**Ledger status:** {v.ledger_status.value}")
        for check, ok in (v.checks or {}).items():
            st.write(f"{'✅' if ok else '❌'} {check.replace('_', ' ')}")
        for note in v.notes:
            st.markdown(f'<div class="reason">⚠️ {note}</div>', unsafe_allow_html=True)
        st.markdown("</div>", unsafe_allow_html=True)

        st.markdown("#### 📌 Recommended next action")
        st.markdown(
            f'<div class="card">{audit.recommended_next_action}</div>',
            unsafe_allow_html=True,
        )

        if (
            audit.final_verdict is Decision.AUTO_REFUND
            and audit.webhook_status is not WebhookStatus.SENT
        ):
            if st.button("🔁 Re-send NPCI notification", key="resend"):
                from webhook.simulator import NpciSimulator

                sim = NpciSimulator(store=store)
                status, event_id = sim.send_chargeback(
                    audit_id=audit.audit_id,
                    utr=audit.utr,
                    account_id=audit.account_id,
                    record=v.record,
                    verdict=Verdict(
                        decision=audit.final_verdict,
                        triggered_rules=audit.business_rules_triggered,
                        risk_rating=audit.fraud_risk_rating,
                        reasoning=audit.decision_reasoning,
                        recommended_action=audit.recommended_next_action,
                    ),
                )
                store.update_audit_webhook(audit.audit_id, status.value, event_id)
                st.toast(f"NPCI event {event_id}: {status.value}")
                st.rerun()

    with c2:
        st.markdown("#### 🚨 Fraud indicators & reasoning")
        if audit.risk_indicators:
            st.markdown('<div class="card">', unsafe_allow_html=True)
            for r in audit.decision_reasoning:
                st.markdown(f'<div class="reason">{r}</div>', unsafe_allow_html=True)
            st.markdown("</div>", unsafe_allow_html=True)
        else:
            st.markdown(
                '<div class="card">No fraud indicators fired — all checks clean.</div>',
                unsafe_allow_html=True,
            )

        st.markdown("#### ⚙️ Rules triggered")
        st.code(", ".join(audit.business_rules_triggered) or "—", language="text")

        with st.expander("Structured audit record (JSON)"):
            st.json(audit.model_dump(mode="json"))


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------

with st.sidebar:
    st.markdown("## 🛡️ UPI Sentinel")
    st.caption("AI dispute audit & resolution agent\n\nZiro FDE prototype")
    page = st.radio(
        "Navigation",
        [
            "📊 Overview",
            "🆕 New Dispute",
            "🔍 Audit Results",
            "🏦 Transaction Ledger",
            "🗂 Audit History",
            "📡 Webhook Monitor",
        ],
        label_visibility="collapsed",
    )
    st.divider()
    st.markdown(
        '<div class="sim-note">⚠️ <b>SIMULATION</b> — synthetic data only. '
        "The NPCI endpoint is a local mock; no real bank or NPCI systems "
        "are contacted.</div>",
        unsafe_allow_html=True,
    )

store = get_store()

# ---------------------------------------------------------------------------
# 1 · Overview
# ---------------------------------------------------------------------------

if page.startswith("📊"):
    st.title("Fraud Operations Overview")
    stats = store.overview_stats()
    bv = stats["by_verdict"]
    n_auto = bv.get("AUTO_REFUND", 0)
    n_rej = bv.get("REJECT", 0)
    n_flag = bv.get("FLAG_FOR_MANUAL_INVESTIGATION", 0)
    st.markdown(
        f"""<div class="kpi-grid">
        <div class="kpi"><div class="num">{stats["total_disputes"]}</div><div class="lbl">Disputes processed</div></div>
        <div class="kpi teal"><div class="num">{n_auto}</div><div class="lbl">Auto-refunds</div></div>
        <div class="kpi red"><div class="num">{n_rej}</div><div class="lbl">Rejected</div></div>
        <div class="kpi amber"><div class="num">{n_flag}</div><div class="lbl">Manual investigations</div></div>
        <div class="kpi"><div class="num">{stats["high_risk"]}</div><div class="lbl">High-risk disputes</div></div>
        </div>""",
        unsafe_allow_html=True,
    )
    st.divider()
    st.markdown(
        f'<div class="sim-note">🏦 Mock ledger size: <b>{stats["transactions"]}</b> '
        f"synthetic transactions · thresholds: velocity &gt; {config.VELOCITY_MAX_TXNS_PER_HOUR}/h · "
        f"dup window {config.REPEATED_TXN_WINDOW_MINUTES} min · TAT {config.TAT_DAYS} days</div>",
        unsafe_allow_html=True,
    )
    history = store.list_audit_records(limit=8)
    if history:
        st.subheader("Latest audits")
        st.dataframe(pd.DataFrame(history), use_container_width=True, hide_index=True)
    else:
        st.info(
            "No disputes processed yet. Head to **New Dispute** and load a demo scenario."
        )

# ---------------------------------------------------------------------------
# 2 · New Dispute
# ---------------------------------------------------------------------------

elif page.startswith("🆕"):
    st.title("New Dispute Intake")
    ex_name = st.selectbox("Load example scenario (for demo)", [e[0] for e in EXAMPLES])
    pre = dict(EXAMPLES)[ex_name] or {}
    with st.form("dispute_form", clear_on_submit=False):
        complaint = st.text_area(
            "Customer complaint (free text)",
            value=pre.get("complaint", ""),
            height=170,
            placeholder="Describe what happened…",
        )
        c1, c2 = st.columns(2)
        account_id = c1.text_input(
            "Customer account ID", value=pre.get("account", ""), placeholder="ACC100001"
        )
        form_utr = c2.text_input(
            "UPI reference number (UTR)",
            value=pre.get("utr", ""),
            placeholder="e.g. 41010020000101",
        )
        submitted = st.form_submit_button(
            "⚡ Analyze Dispute", use_container_width=True
        )

    if submitted:
        if not complaint.strip():
            st.error("Complaint text is required.")
        else:
            with st.spinner(
                "Running pipeline: parse → verify → fraud checks → decision…"
            ):
                try:
                    audit = handle_dispute(
                        account_id=account_id.strip(),
                        complaint_text=complaint,
                        form_utr=form_utr.strip() or None,
                        store=store,
                        send_webhook=True,
                    )
                    st.session_state["last_audit"] = audit
                    st.success(
                        f"Audit {audit.audit_id} recorded — verdict below and in Audit History."
                    )
                    render_audit(audit, store)
                except Exception as exc:  # noqa: BLE001
                    st.error(f"Pipeline error (fail-safe: nothing was refunded): {exc}")

# ---------------------------------------------------------------------------
# 3 · Audit Results
# ---------------------------------------------------------------------------

elif page.startswith("🔍"):
    st.title("Audit Results")
    audit = st.session_state.get("last_audit")
    if audit is None:
        st.info("No audit in this session yet. Submit a dispute first.")
    else:
        render_audit(audit, store)

# ---------------------------------------------------------------------------
# 4 · Transaction Ledger
# ---------------------------------------------------------------------------

elif page.startswith("🏦"):
    st.title("Transaction Ledger (mock)")
    c1, c2 = st.columns([2.4, 1])
    query = c1.text_input(
        "Search UTR / account / UPI / merchant", placeholder="e.g. 4101002 or ACC100007"
    )
    status = c2.selectbox("Status filter", ["", "SUCCESS", "FAILED", "PENDING"])
    rows = store.search_transactions(query=query.strip(), status=status, limit=200)
    st.caption(f"{len(rows)} transaction(s)")
    if rows:
        st.dataframe(
            pd.DataFrame(rows), use_container_width=True, hide_index=True, height=460
        )

# ---------------------------------------------------------------------------
# 5 · Audit History
# ---------------------------------------------------------------------------

elif page.startswith("🗂"):
    st.title("Audit History")
    history = store.list_audit_records(limit=200)
    if not history:
        st.info("No audits yet.")
    else:
        df = pd.DataFrame(history)
        st.dataframe(df, use_container_width=True, hide_index=True, height=420)
        selected = st.selectbox(
            "Inspect an audit record", ["—"] + [r["audit_id"] for r in history]
        )
        if selected != "—":
            rec = store.get_audit(selected)
            import json

            for k in ("indicators", "rules", "reasoning", "extraction"):
                rec[k] = json.loads(rec[k])
            with st.expander(f"Full record — {selected}", expanded=True):
                st.json(rec)

# ---------------------------------------------------------------------------
# 6 · Webhook Monitor
# ---------------------------------------------------------------------------

elif page.startswith("📡"):
    st.title("NPCI Webhook Monitor")
    st.markdown(
        '<div class="sim-note">📡 <b>SIMULATION</b> — these events go to a local mock '
        "dispute switch (webhook/api.py). Nothing leaves this machine.</div>",
        unsafe_allow_html=True,
    )
    c1, c2 = st.columns([1, 2])
    if c1.button("Check mock switch health"):
        import requests

        try:
            r = requests.get(f"{config.NPCI_WEBHOOK_URL}/health", timeout=2)
            c2.success(f"Mock switch: {r.json()}")
        except Exception as exc:  # noqa: BLE001
            c2.warning(
                f"Mock switch not reachable ({exc}). Start it: `python -m webhook.api`"
            )
    events = store.list_npci_events(limit=100)
    st.caption(f"{len(events)} simulated event(s)")
    if events:
        df = pd.DataFrame(events)[
            ["event_id", "audit_id", "utr", "response_status", "attempts", "created_at"]
        ]
        st.dataframe(df, use_container_width=True, hide_index=True, height=380)
        sel = st.selectbox("Inspect payload", ["—"] + [e["event_id"] for e in events])
        if sel != "—":
            ev = [e for e in events if e["event_id"] == sel][0]
            import json

            with st.expander(f"Payload & response — {sel}", expanded=True):
                st.write("**Request payload**")
                st.json(json.loads(ev["payload"]))
                st.write("**Response**")
                st.json(
                    json.loads(ev["response_body"]) if ev["response_body"] else None
                )
    else:
        st.info(
            "No webhook events yet — they fire automatically for AUTO-REFUND verdicts."
        )
