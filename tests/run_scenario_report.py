#!/usr/bin/env python3
"""End-to-end scenario suite for UPI Sentinel.

Drives a RUNNING web app (local uvicorn instance or the Vercel deployment)
over HTTP with the same form POSTs the browser makes, for all nine preloaded
"Load example scenario" cases plus a duplicate-resubmission probe, and emits a
markdown report: input, expected verdict/rules, actual verdict/rules, PASS/FAIL.

Usage:
    python tests/run_scenario_report.py http://127.0.0.1:8502 local > docs/report_local.md
    python tests/run_scenario_report.py https://upi-sentinel-three.vercel.app prod > docs/report_prod.md
"""
from __future__ import annotations

import re
import sys
from datetime import datetime

import requests

# The nine scenarios the dashboard preloads (kept in sync with webapp/app.py
# EXAMPLES — the report must exercise exactly what an evaluator sees).
SCENARIOS = [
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
        complaint=(
            "RelianceMedPlus charged me Rs 540 on 5th October at 8:12 pm and "
            "the transaction failed, my money was debited but never credited. "
            "Ref 41010020000109. Please refund. My UPI is karan.joshi@axl."
        ),
    ),
]

# Probe: resubmit scenario 2 verbatim (README table row 9 — duplicate claim).
DUP_PROBE = dict(
    SCENARIOS[1], id=11, label="11 · Scenario 2 resubmitted verbatim (duplicate claim)"
)

# Expected outcomes: (verdict, rule that must be among triggered rules,
# allowed risk ratings — empty tuple means "don't assert risk").
EXPECTED = {
    1: ("AUTO_REFUND", "auto_refund_gate", ("LOW", "MEDIUM")),
    2: ("FLAG_FOR_MANUAL_INVESTIGATION", "unauthorized_allegation", ("HIGH",)),
    3: ("REJECT", "previously_refunded", ()),
    4: ("FLAG_FOR_MANUAL_INVESTIGATION", "amount_mismatch", ()),
    5: ("FLAG_FOR_MANUAL_INVESTIGATION", "velocity_anomaly", ()),
    6: ("FLAG_FOR_MANUAL_INVESTIGATION", "ledger_conflict", ()),
    7: ("FLAG_FOR_MANUAL_INVESTIGATION", "repeated_txns", ()),
    8: ("FLAG_FOR_MANUAL_INVESTIGATION", "insufficient_evidence", ()),
    9: ("FLAG_FOR_MANUAL_INVESTIGATION", "insufficient_evidence", ()),
    10: ("FLAG_FOR_MANUAL_INVESTIGATION", "datetime_conflict", ()),
    11: ("REJECT", "duplicate_claim", ()),
}

VERDICT_MAP = {
    "AUTO-REFUND": "AUTO_REFUND",
    "REJECTED": "REJECT",
    "FLAGGED": "FLAG_FOR_MANUAL_INVESTIGATION",
}


def parse_result(html: str) -> dict:
    """Extract the decision fields from a rendered result page."""
    out: dict = {}
    banner = re.search(r'class="banner \w+"><div class="t">([^<]+)</div>', html)
    if banner:
        title = banner.group(1)
        for key, verdict in VERDICT_MAP.items():
            if key in title:
                out["verdict"] = verdict
                break
    if 'class="alert"' in html:
        alert = re.search(r'class="alert">([^<]*)</div>', html)
        out["error"] = alert.group(1).strip() if alert else "(alert present)"
    for chip in re.findall(r'<span class="chip [^"]+">(.*?)</span>', html):
        if chip.startswith("RISK:"):
            out["risk"] = chip.split("RISK:", 1)[1].strip()
        elif chip.startswith("AUD-"):
            out["audit_id"] = chip.strip()
        elif chip.startswith("NPCI:"):
            out["npci"] = chip.split("NPCI:", 1)[1].strip()
        elif "parser" in chip or "Deterministic fallback" in chip:
            out["parser"] = chip.strip()
    rules = re.search(r'<code class="inline">([^<]*)</code>', html)
    out["rules"] = (
        [r.strip() for r in rules.group(1).split(",") if r.strip()] if rules else []
    )
    dt = re.search(r"<b>Datetime:</b>\s*([^<]*)", html)
    out["claimed_datetime"] = dt.group(1).strip() if dt else ""
    led = re.search(r"<b>Ledger status:</b>\s*([^<]*)", html)
    out["ledger_status"] = led.group(1).strip() if led else ""
    amt = re.search(r"<b>Verified amount:</b>\s*[^<]*", html)
    out["verified_amount"] = amt.group(0).split("</b>")[1].strip() if amt else ""
    return out


def run_suite(base_url: str, label: str) -> int:
    base = base_url.rstrip("/")
    failures = 0
    results: list[dict] = []

    print(f"# UPI Sentinel — Scenario Test Report ({label})")
    print()
    print(f"- **Target:** `{base}`")
    print(f"- **Executed:** {datetime.now().isoformat(timespec='seconds')}")
    print(
        "- **Method:** HTTP POST `/dispute` (the exact request the browser form sends), "
        "scenarios submitted sequentially in dropdown order, then scenario 2 resubmitted."
    )
    print()

    for sc in SCENARIOS + [DUP_PROBE]:
        exp_verdict, exp_rule, exp_risk = EXPECTED[sc["id"]]
        try:
            resp = requests.post(
                f"{base}/dispute",
                data={
                    "complaint": sc["complaint"],
                    "account_id": sc["account"],
                    "utr": sc["utr"],
                },
                timeout=90,
            )
        except requests.RequestException as exc:
            print(f"TRANSPORT ERROR scenario {sc['id']}: {exc}")
            failures += 1
            continue

        actual = parse_result(resp.text)
        ok_verdict = actual.get("verdict") == exp_verdict
        ok_rule = exp_rule in actual.get("rules", [])
        risk = actual.get("risk", "")
        ok_risk = (not exp_risk) or (risk in exp_risk)
        passed = ok_verdict and ok_rule and ok_risk and "error" not in actual
        failures += 0 if passed else 1

        results.append(
            dict(
                sc=sc, exp=(exp_verdict, exp_rule, exp_risk), act=actual, passed=passed
            )
        )
        status = "✅ PASS" if passed else "❌ FAIL"
        print(
            f"scenario {sc['id']:>2}: {status}  expected={exp_verdict}/{exp_rule}  "
            f"actual={actual.get('verdict', '?')}/{','.join(actual.get('rules', [])) or '—'}  "
            f"risk={risk or '—'} npci={actual.get('npci', '—')} audit={actual.get('audit_id', '—')}"
        )

    # ---- markdown tables --------------------------------------------------
    print()
    print("## Results")
    print()
    print(
        "| # | Scenario | Account | UTR | Expected verdict | Expected rule | Actual verdict | Risk | Actual rules | NPCI | Result |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for r in results:
        sc, (ev, er, _), act = r["sc"], r["exp"], r["act"]
        rules = ", ".join(act.get("rules", [])) or "—"
        print(
            f"| {sc['id']} | {sc['label'].split(' · ', 1)[1]} | {sc['account'] or '—'} | "
            f"{sc['utr'] or '—'} | {ev} | {er} | {act.get('verdict', 'ERROR: ' + act.get('error', '?'))} | "
            f"{act.get('risk', '—')} | {rules} | {act.get('npci', '—')} | "
            f"{'✅ PASS' if r['passed'] else '❌ FAIL'} |"
        )

    print()
    print("## Evidence appendix")
    print()
    for r in results:
        sc, act = r["sc"], r["act"]
        print(f"### Scenario {sc['id']} — {sc['label']}")
        print()
        print(f"- **Complaint input:** \"{sc['complaint']}\"")
        print(
            f"- **Account / UTR field:** {sc['account'] or '(empty)'} / {sc['utr'] or '(empty)'}"
        )
        print(f"- **Audit ID:** {act.get('audit_id', '—')}")
        print(f"- **Parser:** {act.get('parser', '—')}")
        print(
            f"- **Ledger status:** {act.get('ledger_status', '—')} · verified amount: {act.get('verified_amount', '—')}"
        )
        print(
            f"- **Customer-claimed datetime (extracted):** {act.get('claimed_datetime') or '—'}"
        )
        print(f"- **NPCI webhook:** {act.get('npci', '—')}")
        if "error" in act:
            print(f"- **⚠️ Pipeline error:** {act['error']}")
        print()

    print(
        f"**Summary: {len(results) - failures}/{len(results)} passed, {failures} failed.**"
    )
    return failures


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(1 if run_suite(sys.argv[1], sys.argv[2]) else 0)
