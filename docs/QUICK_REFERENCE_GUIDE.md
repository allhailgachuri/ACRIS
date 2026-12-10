# ACRIS quick reference (training aid, Implementation Plan section 5)

**Log in** at http://127.0.0.1:8000. First login with a temporary password forces a new password (10+ characters, upper, lower, number, symbol). Five wrong passwords lock the account; ask your administrator. "Forgot password?" sends a one-time code.
**Credit officer:** Credit Officer tab > enter the applicant (use a reference or the national ID; the ID is stored only as a hash) > tick the privacy-notice box > Assess risk. Read the score (0–1000), tier and recommended action, the plain-English factors, and "What would improve this result?". ACRIS only recommends: press **Record final decision**, choose Approve / Manual review / Decline and write a reason. Overrides are logged.
**Tiers:** Low PD < 5% Approve; Medium 5–15% Conditional Approve; High 15–30% Manual Review; Very high > 30% Decline.
**Alert inbox:** Acknowledge an alert, then Resolve it with the action you took. Record a loan outcome (Repaid / Defaulted) from the assessment list when it closes.
**Batch:** Batch scoring > template > fill > upload; rejected rows say why.
**Escalate** anything that looks wrong (a score that makes no sense, an error, suspected data exposure) to the system owner and keep the screen and loan ID.

## Practice scenarios (knowledge check before pilot access)
1. A complete, ordinary application: score it, record Approve with a reason.
2. A very risky application (grade F, previous default): note the Decline recommendation; decide, and if you disagree write why.
3. An incomplete application (blank income): see the validation message, fix it.
4. A borderline case: use "What would improve this result?" and explain it to the applicant.
5. Simulate a credit-bureau outage (administrator turns it on): read the warning and continue.
6. A CRITICAL alert arrives: acknowledge it, resolve it with an action.
