# UPI Sentinel — Scenario Test Report (local-v2)

- **Target:** `http://127.0.0.1:8502`
- **Executed:** 2026-12-03T09:58:34
- **Method:** HTTP POST `/dispute` (the exact request the browser form sends), scenarios submitted sequentially in dropdown order, then scenario 2 resubmitted.

scenario  1: ✅ PASS  expected=AUTO_REFUND/auto_refund_gate  actual=AUTO_REFUND/auto_refund_gate  risk=LOW npci=SENT audit=AUD-20261203-0219218A
scenario  2: ✅ PASS  expected=FLAG_FOR_MANUAL_INVESTIGATION/unauthorized_allegation  actual=FLAG_FOR_MANUAL_INVESTIGATION/multiple_claims_other_account,unauthorized_allegation  risk=HIGH npci=NOT_SENT audit=AUD-20261203-4E82C7D1
scenario  3: ✅ PASS  expected=REJECT/previously_refunded  actual=REJECT/previously_refunded  risk=HIGH npci=NOT_SENT audit=AUD-20261203-CB88FD2F
scenario  4: ✅ PASS  expected=FLAG_FOR_MANUAL_INVESTIGATION/amount_mismatch  actual=FLAG_FOR_MANUAL_INVESTIGATION/amount_mismatch  risk=MEDIUM npci=NOT_SENT audit=AUD-20261203-D0E4F357
scenario  5: ✅ PASS  expected=FLAG_FOR_MANUAL_INVESTIGATION/velocity_anomaly  actual=FLAG_FOR_MANUAL_INVESTIGATION/velocity_anomaly,ledger_conflict  risk=HIGH npci=NOT_SENT audit=AUD-20261203-185B797F
scenario  6: ✅ PASS  expected=FLAG_FOR_MANUAL_INVESTIGATION/ledger_conflict  actual=FLAG_FOR_MANUAL_INVESTIGATION/ledger_conflict  risk=MEDIUM npci=NOT_SENT audit=AUD-20261203-A7B6E235
scenario  7: ✅ PASS  expected=FLAG_FOR_MANUAL_INVESTIGATION/repeated_txns  actual=FLAG_FOR_MANUAL_INVESTIGATION/repeated_txns  risk=MEDIUM npci=NOT_SENT audit=AUD-20261203-E9690802
scenario  8: ✅ PASS  expected=FLAG_FOR_MANUAL_INVESTIGATION/insufficient_evidence  actual=FLAG_FOR_MANUAL_INVESTIGATION/record_missing,insufficient_evidence  risk=HIGH npci=NOT_SENT audit=AUD-20261203-1CB6C5E8
scenario  9: ✅ PASS  expected=FLAG_FOR_MANUAL_INVESTIGATION/insufficient_evidence  actual=FLAG_FOR_MANUAL_INVESTIGATION/record_missing,insufficient_evidence  risk=HIGH npci=NOT_SENT audit=AUD-20261203-3C433FE4
scenario 10: ✅ PASS  expected=FLAG_FOR_MANUAL_INVESTIGATION/datetime_conflict  actual=FLAG_FOR_MANUAL_INVESTIGATION/datetime_conflict  risk=MEDIUM npci=NOT_SENT audit=AUD-20261203-A719F6FC
scenario 11: ✅ PASS  expected=REJECT/duplicate_claim  actual=REJECT/duplicate_claim  risk=HIGH npci=NOT_SENT audit=AUD-20261203-39A36AFD

## Results

| # | Scenario | Account | UTR | Expected verdict | Expected rule | Actual verdict | Risk | Actual rules | NPCI | Result |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Eligible failed txn → AUTO-REFUND | ACC100001 | 41010020000101 | AUTO_REFUND | auto_refund_gate | AUTO_REFUND | LOW | auto_refund_gate | SENT | ✅ PASS |
| 2 | Unauthorized claim on SUCCESS txn → FLAG | ACC100002 | 41010020000102 | FLAG_FOR_MANUAL_INVESTIGATION | unauthorized_allegation | FLAG_FOR_MANUAL_INVESTIGATION | HIGH | multiple_claims_other_account, unauthorized_allegation | NOT_SENT | ✅ PASS |
| 3 | Already refunded → REJECT | ACC100004 | 41010020000105 | REJECT | previously_refunded | REJECT | HIGH | previously_refunded | NOT_SENT | ✅ PASS |
| 4 | Amount mismatch (claims 15000, ledger 1500) → FLAG | ACC100005 | 41010020000106 | FLAG_FOR_MANUAL_INVESTIGATION | amount_mismatch | FLAG_FOR_MANUAL_INVESTIGATION | MEDIUM | amount_mismatch | NOT_SENT | ✅ PASS |
| 5 | High-velocity account → FLAG | ACC100007 | 41010020000207 | FLAG_FOR_MANUAL_INVESTIGATION | velocity_anomaly | FLAG_FOR_MANUAL_INVESTIGATION | HIGH | velocity_anomaly, ledger_conflict | NOT_SENT | ✅ PASS |
| 6 | Ledger SUCCESS but claim says failed → FLAG | ACC100008 | 41010020000108 | FLAG_FOR_MANUAL_INVESTIGATION | ledger_conflict | FLAG_FOR_MANUAL_INVESTIGATION | MEDIUM | ledger_conflict | NOT_SENT | ✅ PASS |
| 7 | Duplicate pair → FLAG (repeated txns) | ACC100003 | 41010020000104 | FLAG_FOR_MANUAL_INVESTIGATION | repeated_txns | FLAG_FOR_MANUAL_INVESTIGATION | MEDIUM | repeated_txns | NOT_SENT | ✅ PASS |
| 8 | Missing UTR → fail-safe FLAG | ACC100006 | — | FLAG_FOR_MANUAL_INVESTIGATION | insufficient_evidence | FLAG_FOR_MANUAL_INVESTIGATION | HIGH | record_missing, insufficient_evidence | NOT_SENT | ✅ PASS |
| 9 | Garbage / unclassifiable → fail-safe FLAG | ACC100010 | — | FLAG_FOR_MANUAL_INVESTIGATION | insufficient_evidence | FLAG_FOR_MANUAL_INVESTIGATION | HIGH | record_missing, insufficient_evidence | NOT_SENT | ✅ PASS |
| 10 | Wrong-date claim → FLAG (datetime check) | ACC100009 | 41010020000109 | FLAG_FOR_MANUAL_INVESTIGATION | datetime_conflict | FLAG_FOR_MANUAL_INVESTIGATION | MEDIUM | datetime_conflict | NOT_SENT | ✅ PASS |
| 11 | Scenario 2 resubmitted verbatim (duplicate claim) | ACC100002 | 41010020000102 | REJECT | duplicate_claim | REJECT | HIGH | duplicate_claim | NOT_SENT | ✅ PASS |

## Evidence appendix

### Scenario 1 — 1 · Eligible failed txn → AUTO-REFUND

- **Complaint input:** "I paid Rs 2499 to ZippyCart Online on 2nd December at 6:45 pm but the money was debited and the merchant never received it. Transaction reference number is 41010020000101. Please refund. My UPI is aarav.sharma@okhdfc."
- **Account / UTR field:** ACC100001 / 41010020000101
- **Audit ID:** AUD-20261203-0219218A
- **Parser:** Deterministic fallback parser · confidence 0.85
- **Ledger status:** FOUND · verified amount: ₹2499.00
- **Customer-claimed datetime (extracted):** 2026-12-02 18:45:00
- **NPCI webhook:** SENT

### Scenario 2 — 2 · Unauthorized claim on SUCCESS txn → FLAG

- **Complaint input:** "Someone has done a fraud transaction of 44999 rupees from my account without my knowledge yesterday night 9:05pm. UPI reference 41010020000102. I did not authorize this payment at all."
- **Account / UTR field:** ACC100002 / 41010020000102
- **Audit ID:** AUD-20261203-4E82C7D1
- **Parser:** Deterministic fallback parser · confidence 0.85
- **Ledger status:** FOUND · verified amount: ₹44999.00
- **Customer-claimed datetime (extracted):** 2026-12-02 09:58:34.569317
- **NPCI webhook:** NOT_SENT

### Scenario 3 — 3 · Already refunded → REJECT

- **Complaint input:** "My payment of Rs 1499 to StreamFlix India failed and money is stuck. Ref 41010020000105. Please refund immediately."
- **Account / UTR field:** ACC100004 / 41010020000105
- **Audit ID:** AUD-20261203-CB88FD2F
- **Parser:** Deterministic fallback parser · confidence 0.85
- **Ledger status:** FOUND · verified amount: ₹1499.00
- **Customer-claimed datetime (extracted):** —
- **NPCI webhook:** NOT_SENT

### Scenario 4 — 4 · Amount mismatch (claims 15000, ledger 1500) → FLAG

- **Complaint input:** "Sunrise Travels debited Rs 15000 from my account on 29 Nov 11:20am and transaction failed, nothing delivered. Ref 41010020000106. Refund my 15000."
- **Account / UTR field:** ACC100005 / 41010020000106
- **Audit ID:** AUD-20261203-D0E4F357
- **Parser:** Deterministic fallback parser · confidence 0.85
- **Ledger status:** FOUND · verified amount: ₹1500.00
- **Customer-claimed datetime (extracted):** 2026-11-29 11:20:00
- **NPCI webhook:** NOT_SENT

### Scenario 5 — 5 · High-velocity account → FLAG

- **Complaint input:** "Payment of Rs 1460.75 failed on 2 Dec, money debited not credited. Ref 41010020000207. Refund please."
- **Account / UTR field:** ACC100007 / 41010020000207
- **Audit ID:** AUD-20261203-185B797F
- **Parser:** Deterministic fallback parser · confidence 0.85
- **Ledger status:** FOUND · verified amount: ₹1460.75
- **Customer-claimed datetime (extracted):** 2026-12-02 00:00:00
- **NPCI webhook:** NOT_SENT

### Scenario 6 — 6 · Ledger SUCCESS but claim says failed → FLAG

- **Complaint input:** "Payment of Rs 860.75 to FreshKart Grocers failed, money stuck. Ref 41010020000108. Refund please."
- **Account / UTR field:** ACC100008 / 41010020000108
- **Audit ID:** AUD-20261203-A7B6E235
- **Parser:** Deterministic fallback parser · confidence 0.85
- **Ledger status:** FOUND · verified amount: ₹860.75
- **Customer-claimed datetime (extracted):** —
- **NPCI webhook:** NOT_SENT

### Scenario 7 — 7 · Duplicate pair → FLAG (repeated txns)

- **Complaint input:** "I was charged twice! My account was debited 684.50 two times within 3 minutes for UrbanEats Delivery order. Ref no 41010020000104. Duplicate payment, refund one."
- **Account / UTR field:** ACC100003 / 41010020000104
- **Audit ID:** AUD-20261203-E9690802
- **Parser:** Deterministic fallback parser · confidence 0.85
- **Ledger status:** FOUND · verified amount: ₹684.50
- **Customer-claimed datetime (extracted):** —
- **NPCI webhook:** NOT_SENT

### Scenario 8 — 8 · Missing UTR → fail-safe FLAG

- **Complaint input:** "Money was debited from my account but nothing was credited, please help."
- **Account / UTR field:** ACC100006 / (empty)
- **Audit ID:** AUD-20261203-1CB6C5E8
- **Parser:** Deterministic fallback parser · confidence 0.70
- **Ledger status:** NOT_FOUND · verified amount: —
- **Customer-claimed datetime (extracted):** —
- **NPCI webhook:** NOT_SENT

### Scenario 9 — 9 · Garbage / unclassifiable → fail-safe FLAG

- **Complaint input:** "hello what is this app I want to know my balance statement please"
- **Account / UTR field:** ACC100010 / (empty)
- **Audit ID:** AUD-20261203-3C433FE4
- **Parser:** Deterministic fallback parser · confidence 0.00
- **Ledger status:** NOT_FOUND · verified amount: —
- **Customer-claimed datetime (extracted):** —
- **NPCI webhook:** NOT_SENT

### Scenario 10 — 10 · Wrong-date claim → FLAG (datetime check)

- **Complaint input:** "RelianceMedPlus charged me Rs 540 on 5th October at 8:12 pm and the transaction failed, my money was debited but never credited. Ref 41010020000109. Please refund. My UPI is karan.joshi@axl."
- **Account / UTR field:** ACC100009 / 41010020000109
- **Audit ID:** AUD-20261203-A719F6FC
- **Parser:** Deterministic fallback parser · confidence 0.85
- **Ledger status:** FOUND · verified amount: ₹540.00
- **Customer-claimed datetime (extracted):** 2026-10-05 20:12:00
- **NPCI webhook:** NOT_SENT

### Scenario 11 — 11 · Scenario 2 resubmitted verbatim (duplicate claim)

- **Complaint input:** "Someone has done a fraud transaction of 44999 rupees from my account without my knowledge yesterday night 9:05pm. UPI reference 41010020000102. I did not authorize this payment at all."
- **Account / UTR field:** ACC100002 / 41010020000102
- **Audit ID:** AUD-20261203-39A36AFD
- **Parser:** Deterministic fallback parser · confidence 0.85
- **Ledger status:** FOUND · verified amount: ₹44999.00
- **Customer-claimed datetime (extracted):** 2026-12-02 09:58:34.609145
- **NPCI webhook:** NOT_SENT

**Summary: 11/11 passed, 0 failed.**
