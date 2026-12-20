# Massachusetts SNAP decision table example

This hosted AskLIT Studio example reproduces the October 2026 mixed-income comparison for a
two-person Massachusetts household with the non-heating utility allowance.
It assumes no elderly/disabled member, special eligibility path, other
countable income, or other deductions. Use fictional data only.

In **Instructions (prompts)** turn on **Use rules**. In **Rules**, select
**Start with an example** and add the Massachusetts SNAP example. Edit the
expressions under **Calculated facts (FEEL)** and choose **Test this rule**.
Save to keep the copy. You can also import the [example workspace](ma-snap-feel-2026-10.yaml)
into an empty AskLit through **Settings → Import workspace**.

Try these fictional answers in **Test this rule**.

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

The example returns **$749.54** in net monthly income and an estimated
monthly benefit of **$337**. The original MLRI workbook returned
$337.138 before the federal whole-dollar contribution round-up. Changing the
monthly unearned income to $2,000 produces an above-guideline message.
An out-of-scope answer directs the tester to the sample household.

FEEL calculates every derived amount in this workspace. The tests compare it with the independent Decimal
implementation, including a one-cent rounding boundary, the shelter cap,
the minimum allotment, and missing/invalid/out-of-scope answers. The example uses a fixed set
of individual amounts. It displays results under **Calculated facts**.

Sources:Sources: [MLRI's October 2026 worksheet and workbook](https://www.masslegalservices.org/content/massachusetts-snap-calculators),
[Massachusetts DTA calculation walkthrough](https://www.mass.gov/info-details/how-to-calculate-snap-benefits),
and [federal contribution rounding rule](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.10).
