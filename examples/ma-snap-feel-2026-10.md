# Massachusetts SNAP estimate (full)

For a two-question walkthrough, start with the [simple example](ma-snap-simple-2026-10.md). Compare either version with [MLRI’s SNAP interview on GitHub](https://github.com/MassLegalHelp/docassemble-SNAP/blob/main/docassemble/SNAP/data/questions/SnapCalculator-logic.yml).

Use fictional households to estimate one ongoing month of Massachusetts SNAP in October 2026. Massachusetts DTA determines actual eligibility and benefits.

In **Instructions (prompts)** turn on **Use rules**. In **Rules → Start with an example**, select **Massachusetts SNAP estimate (full)**. Studio copies the rule into your draft. You can also import the [example workspace](ma-snap-feel-2026-10.yaml) into an empty AskLit through **Settings → Import workspace**.

## Try the rule

Enter these answers in **Test this rule**. Use the same monthly expenses for all income schedules.

| Question | Answer |
| --- | ---: |
| Household size | 2 |
| Older or disabled member | No |
| Gross wages | $1,516.70 |
| Wage frequency | monthly |
| Other income | $350 |
| Other income frequency | monthly |
| Monthly child support paid | $50 |
| Monthly dependent care | $80 |
| Monthly medical expenses | $0 |
| Homeless shelter deduction | No |
| Monthly shelter cost | $500 |
| Utility allowance | nonheating |

- **Estimated benefit.** Countable gross income is $1,817. The rule counts $1,214 of wages after the earned income deduction. Other income and deductions bring adjusted income to $1,217. Subtracting $466.50 in excess shelter costs gives $750.50, rounded to $751. The contribution rounds up to $226, giving **$336 per month**.
- **Ineligible under the example’s income test.** Change wages to $5,000. Gross income exceeds the two-person guideline.
- **Undetermined.** Keep wages at $5,000 and change older or disabled member to Yes. This household needs a separate asset and net income review.

## Edit the schedules

In **Lookup tables**, select **utilities** to see how the monthly utility allowance is chosen. The formula `lookup("utilities", lower case(utilities), -1)` matches the household’s answer to one row.

| Match | Allowance |
| --- | ---: |
| heating | $945 |
| nonheating | $575 |
| phone | $66 |
| none | $0 |

An unknown category returns −1 so the decision table asks for a recognized category. The other three tables hold pay frequency multipliers, standard deductions and maximum allotments. Edit a row and choose **Apply** to test a different amount in your draft.

## How the table works

The first column uses `screening` to identify input errors, income limits and cases for review. The second checks whether `estimated_benefit` is positive. The answer uses `${{estimated_benefit}} per month` to format the numeric result. Zero sends the household to a review or income-test answer.

- Enter each income as `weekly`, `biweekly` (every two weeks) or `monthly`. The rule converts weekly amounts by multiplying by 4.333 and biweekly amounts by 2.17. Combine mixed schedules into monthly totals first.
- Choose the highest applicable utility allowance from `heating` (including AC), `nonheating`, `phone` or `none`. For a household qualifying for the homeless shelter deduction, the rule takes the larger of $206 and the applicable excess shelter deduction.
- Older or disabled members can qualify for medical deductions and an uncapped shelter deduction. Include only eligible unreimbursed medical expenses.
- For households of one through eight, `decimal(fpl(household_size, 2026, "MA") * 2 / 12, 0)` doubles the annual poverty guideline, converts it to a monthly amount and rounds to whole dollars. For two people, $21,640 becomes $3,607 per month. This uses the FPL tool’s local table. The year stays fixed when you rerun the rule.
- The example accepts household sizes 1 through 100. It uses the October schedule through eight people, adds $947 to the income guideline per additional person, and caps the maximum allotment at $3,887 for 18 or more.
- Rounded income exactly at the published guideline triggers review because the [MLRI calculator](https://www.masslegalservices.org/content/massachusetts-snap-calculators) uses a strict comparison. Refer initial-month benefits, special eligibility rules and cases requiring an asset test to DTA.

## Sources and rounding

The [DTA income and benefit chart](https://www.mass.gov/how-to/supplemental-nutrition-assistance-program-snap-formerly-known-as-food-stamps) and [calculation walkthrough](https://www.mass.gov/info-details/how-to-calculate-snap-benefits) give the schedule and deductions. The example follows [106 CMR 364.500](https://www.law.cornell.edu/regulations/massachusetts/106-CMR-364-500) for intermediate income rounding and [7 CFR 273.10(e)(2)(ii)(A)](https://www.law.cornell.edu/cfr/text/7/273.10) for rounding the 30% contribution upward. MLRI rounds that contribution to the nearest dollar, so estimates can differ by a dollar.
