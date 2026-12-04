# Demo Video Script — UPI Sentinel (2:30–3:00 min)

Record with QuickTime (File → New Screen Recording, 1920×1080, mic on).
**Before recording:** open https://upi-sentinel-three.vercel.app and click **↺ Reset demo**
(so scenario 1 gives the clean AUTO_REFUND on camera). Keep two browser tabs ready:
the app and this script. Speak the narration lines as you perform each shot.

| Time | On screen | Say (narration) |
|---|---|---|
| 0:00–0:20 | Overview page | "Bank fraud desks get thousands of UPI chargeback claims a day. This is UPI Sentinel — an AI dispute-audit agent that parses the complaint, verifies it against a mock core-banking ledger, runs deterministic fraud checks, and executes the first-level refund-or-escalate decision. Every decision is a logged business rule — the LLM never moves money." |
| 0:20–0:55 | New Dispute → load scenario 1 → Analyze; scroll result | "Scenario one: a failed transaction. The parser extracts the UTR, UPI ID, amount and claimed date. The ledger confirms the transaction FAILED for the exact amount, identity matches, and no fraud rule fires — so the eligibility gate authorises an auto-refund, risk LOW. Watch the webhook: the agent notified the simulated NPCI dispute switch." |
| 0:55–1:10 | Webhooks page → click the event | "Here's the chargeback payload and the switch acknowledgement — delivery status and retry attempts are tracked per event." |
| 1:10–1:40 | Scenario 4 (amount mismatch) → Analyze; then scenario 2 (unauthorized) | "Mismatch patterns escalate. Scenario four claims fifteen thousand, the ledger says fifteen hundred — amount-mismatch rule fires, flagged for manual investigation. An unauthorized-transparency allegation is always flagged HIGH — policy forbids auto-refunding fraud claims." |
| 1:40–2:10 | Scenario 9 (garbage) → Analyze; then scenario 10 (wrong date) | "Fail-safe doctrine: a complaint with no usable data — or one whose claimed date conflicts with the ledger — can't be verified, so it escalates, never refunds. Here the customer claims October fifth; the ledger says December first — date-conflict rule, manual review." |
| 2:10–2:35 | Scenario 11 (repeat claim) → Analyze → REJECT; then History page | "Duplicate protection: filing the same claim again after it's resolved returns REJECT — no double payouts. Every audit keeps its full reasoning, triggered rules, parser used and webhook status in the History view." |
| 2:35–2:55 | Back to Overview; optional: terminal with `pytest tests/ -q` output | "It's fully tested: sixty-nine unit tests, plus an end-to-end suite that replays all eleven scenarios over HTTP against this live deployment — eleven out of eleven pass. Stack: Python, FastAPI, Pydantic, SQLite; deployed on Vercel. Links in the description." |

**Upload checklist (YouTube):**
1. Title: `UPI Sentinel — AI UPI Dispute Audit Agent (Ziro FDE round demo)`
2. Visibility: **Unlisted**
3. Description: live demo link, GitHub repo link, one line: "All decisions are deterministic business rules; the LLM only parses text."
4. Copy the share URL into the Ziro submission form.

**Tip:** if any scenario shows an unexpected verdict mid-recording, stop, hit **↺ Reset demo**, and redo that take — warm demo state from earlier runs changes outcomes by design.
