# Massachusetts SNAP decision table example

This exercise estimates one month of benefits for a fictional Massachusetts household of two in October 2026. It assumes the non-heating utility allowance, both members under 60, no disability, and no additional deductions or special eligibility rules. Massachusetts DTA decides actual eligibility and benefits.

In **Instructions (prompts)** turn on **Use rules**. In **Rules → Start with an example**, select **Massachusetts SNAP estimate (example)**. You can also import the [example workspace](ma-snap-feel-2026-10.yaml) into an empty AskLit through **Settings → Import workspace**.

## Why the table has three condition columns

Six questions supply the household description and monthly amounts. Six FEEL calculations check the amounts and calculate countable gross income, adjusted income, the shelter deduction, net income and the benefit. Only three values determine which row matches.

- Does the household fit the example?
- Are the amounts valid?
- Where does countable gross income fall relative to the limits?

The FEEL expression returns a number. The answer uses `${{estimated_benefit}} per month` to display the dollar sign and payment period. In **Calculated facts**, zero means the case falls outside the calculation. Those rows explain the outcome without quoting a benefit amount.

## Test the three outcomes

Enter these fictional monthly totals in **Test this rule**.

| Question | Answer |
| --- | ---: |
| Fits the example household | Yes |
| Monthly wages | $1,516.70 |
| Other monthly income | $350 |
| Monthly child support paid | $50 |
| Monthly dependent care | $80 |
| Monthly shelter cost | $500 |

1. **Estimated benefit.** These inputs give $1,816.70 in countable gross income, $749.54 in net income and an estimated **$337 per month**.
2. **Ineligible under the example’s income test.** Change monthly wages to $5,000. Countable gross income exceeds $3,607.
3. **Undetermined.** Change the first answer to No. The household falls outside the example, so the income test no longer decides the result.

See the [Massachusetts eligibility chart](https://www.mass.gov/how-to/supplemental-nutrition-assistance-program-snap-formerly-known-as-food-stamps), [DTA calculation walkthrough](https://www.mass.gov/info-details/how-to-calculate-snap-benefits), [MLRI worksheet and workbook](https://www.masslegalservices.org/content/massachusetts-snap-calculators) and [federal contribution rounding rule](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.10).
