# Massachusetts SNAP in FEEL: one end-to-end test

This is a hosted AskLIT Studio example, not a screening service to publish for
applicants. It reproduces the October 2026 mixed-income comparison for a
two-person Massachusetts household with the non-heating utility allowance.
It assumes no elderly/disabled member, special eligibility path, other
countable income, or other deductions. Use fictional data only.

In an empty AskLIT running the rules branch, open **Settings → Import workspace**
and select [the example workspace](ma-snap-feel-2026-10.yaml). In **Rules**,
open **Calculated facts (FEEL)** to see the actual expressions. Use
**Test this rule** first. To try as a participant, open the published test
AskLIT in a fresh browser session and select **Tools and rules → Use question cards**.
Publish only on a local or designated test deployment.

Use these fictional answers in both views:

| Answer | Value |
| --- | ---: |
| Fits this test case | Yes |
| Weekly gross wages | $200 |
| Gross wages every two weeks | $300 |
| Unearned income paid twice monthly | $125 |
| Unearned income paid monthly | $100 |
| Monthly child support paid | $50 |
| Monthly dependent care | $80 |
| Monthly shelter cost | $500 |

Expected under **Calculated facts**: **$749.54** net monthly income,
**$337** estimated ongoing benefit. The original MLRI workbook returned
$337.138 before the federal whole-dollar contribution round-up. Changing the
monthly unearned income to $2,000 produces an above-guideline message, not a
denial. An out-of-scope answer also withholds the estimate.

Every derived amount in this workspace comes from FEEL, not the built-in
SNAP check or a model. The tests compare it with the independent Decimal
implementation, including a one-cent rounding boundary, the shelter cap,
the minimum allotment, and missing/invalid/out-of-scope answers. The figures
are versioned to October 2026, not looked up live.

The test exposes two limits to address before porting the full
[SNAP estimator](ma-snap-estimate-2026-10.md): author-created checks
only take predefined scalar facts, so a participant cannot add a list of
income sources or skip irrelevant branches; calculated values also appear
under **Calculated facts**, rather than as a primary amount or in read-aloud
results. The full built-in test remains separate. No personal documents
are collected or parsed by this workspace.

Sources: [MLRI's October 2026 worksheet and workbook](https://www.masslegalservices.org/content/massachusetts-snap-calculators),
[Massachusetts DTA calculation walkthrough](https://www.mass.gov/info-details/how-to-calculate-snap-benefits),
and [federal contribution rounding rule](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.10).
