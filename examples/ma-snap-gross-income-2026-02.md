# Massachusetts SNAP: MLRI comparison fixture

Use this importable `DecisionRule` JSON to test the Massachusetts gross-income
guideline in Studio. Put the JSON object under the workspace’s
`hosted_decision_rules` list and keep source metadata separately. Use
fictional cases until a policy review is complete. Massachusetts DTA makes
eligibility decisions. For a benefit estimate, see the Massachusetts Law
Reform Institute’s [online calculator](https://www.masslegalservices.org/content/online-snap-calculator).

The [Massachusetts DTA categorical gross monthly income table](https://www.mass.gov/doc/gross-monthly-categorical-eligibility-income-standards-as-referenced-at-106-cmr-364976/download) is effective February 1, 2026. The sample covers household sizes 1–8 and uses an inclusive upper bound. Above that bound, the result explains how to request a DTA review. It gives an out-of-scope result for households with a member age 60+ or receiving disability benefits; [different rules may apply](https://www.mass.gov/info-details/how-to-calculate-snap-benefits). The thresholds are static and must be checked before reuse. MLRI's benefit estimator is a different calculation, currently effective October 1, 2026.

The draft also offers the **Massachusetts SNAP benefit estimate (test)**
under **Tools → Benefits**. It collects typed, countable income streams and deductions, calculates
monthly facts, and checks them against the October 2026 edition. See
[the estimator notes](ma-snap-estimate-2026-10.md).

## Using the sample

- Enter a confirmed monthly total for countable gross income. Convert payment frequencies and combine income sources before running the rule.
- Supply all requested answers. Review household membership, exceptions, assets, net income, deductions, nonfinancial criteria and expedited processing separately.
- Use a pay stub to confirm an individual payment and its dates. Check for duplicates, missing periods and ambiguous amounts. Confirm the current gross pay and frequency before converting it. See [DTA's verification guidance](https://www.mass.gov/info-details/program-verifications-what-information-you-need-to-provide).
- Before reuse, verify the effective dates, thresholds and source citations. Test any benefit calculation independently against the MLRI worksheet and provide a way to review exceptional cases.
