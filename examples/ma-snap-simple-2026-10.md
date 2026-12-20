# Massachusetts SNAP estimate (simple)

Choose **Rules → Start with an example → Massachusetts SNAP estimate (simple)** or import the [simple workspace](ma-snap-simple-2026-10.yaml). This exercise shows how a decision table uses a calculated number in its answer.

## Try it

Use a fictional Massachusetts household in October 2026. Two people under 60 without disabilities receive wages only, pay $1,600 rent, qualify for the nonheating utility allowance and have no extra deductions. The example covers an ongoing month.

In **Test this rule**, answer **Yes** and enter **2000** for monthly wages. The estimate is **$377 per month**.

1. The rule checks that wages are zero or more in whole dollars.
2. It counts 80% of wages, rounded to the nearest dollar. Subtracting the $217 standard deduction and $769 shelter deduction from $1,600 leaves $614 in net income.
3. The rule rounds 30% of $614 up to $185 and subtracts it from the $562 maximum. The monthly minimum is $25.

**Why is the shelter deduction fixed?** Rent plus the $575 utility allowance totals $2,175. Even at $3,606 in wages, subtracting half of adjusted income leaves $841. That exceeds the $769 cap, so the same deduction applies throughout this example’s estimate range.

Try **3607** to see the income boundary referred for review, **3608** to see the example’s income test fail, or **No** to see how it handles a different household. For other rents, pay schedules, household sizes or deductions, use the [full example](ma-snap-feel-2026-10.md).

Compare the formulas with [MLRI’s SNAP interview on GitHub](https://github.com/MassLegalHelp/docassemble-SNAP/blob/main/docassemble/SNAP/data/questions/SnapCalculator-logic.yml) and [Massachusetts DTA’s calculation walkthrough](https://www.mass.gov/info-details/how-to-calculate-snap-benefits). DTA determines actual eligibility and benefits.
