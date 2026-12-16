# Massachusetts SNAP: MLRI comparison fixture

This importable `DecisionRule` JSON is a **test fixture**, not a replacement for the Massachusetts Law Reform Institute's [online calculator](https://www.masslegalservices.org/content/online-snap-calculator) or a DTA determination. To use it in a Studio workspace fixture, put the JSON object under the workspace's `hosted_decision_rules` list without adding source metadata to the object. Do not publish or use with real client data without a policy review.

The [Massachusetts DTA categorical gross monthly income table](https://www.mass.gov/doc/gross-monthly-categorical-eligibility-income-standards-as-referenced-at-106-cmr-364976/download) is effective February 1, 2026. The sample covers household sizes 1–8 and uses an inclusive upper bound. Above that bound, the result describes the guideline, not whether the person qualifies. It gives an out-of-scope result for households with a member age 60+ or receiving disability benefits; [different rules may apply](https://www.mass.gov/info-details/how-to-calculate-snap-benefits). The thresholds are static and must be checked before reuse. MLRI's benefit estimator is a different calculation, currently effective October 1, 2026.

The draft also offers the **Massachusetts SNAP benefit estimate (test)**
under Instructions → Built-in checks. Unlike this minimal decision table,
it collects typed, countable income streams and deductions, calculates
monthly facts, and checks them against the October 2026 edition. See
[the estimator notes](ma-snap-estimate-2026-10.md).

## What this original table does not model

- **Computed facts:** Accepts the already-known monthly gross countable total. The rule cannot safely infer weekly/biweekly/monthly frequency, average irregular pay, add income streams, distinguish countable income, compute an additional-member limit, or apply deductions and SNAP allotment formulas.
- **Conditional intake:** Cannot collect a household roster, determine mandatory household members, or ask or skip follow-ups based on membership and prior answers. All declared inputs are required even when an early branch would suffice. No eligibility finding for categorical exceptions, net-income standards, asset rules, nonfinancial rules, or expedited SNAP. The example supports only the particular gross guideline shown.
- **Evidence:** A pay stub can support an individual gross payment and pay-period dates, not certify a household's monthly total. Extract fields with page/source excerpts; distinguish gross/net and current/YTD; flag duplicates, missing periods, conflicts and OCR ambiguity; get confirmation before deterministic frequency conversion or totaling. Household composition, disability status, and deductions may need separate evidence or user confirmation. Do not assume a missing or unreadable document means zero income. See [DTA's verification guidance](https://www.mass.gov/info-details/program-verifications-what-information-you-need-to-provide).
- **Versioning and output:** A real version needs effective-date dispatch, trusted schedules and benefit math, source citations, an exception flow, and independent parity testing against the MLRI worksheet. One fixed answer per row does not itself produce a dynamic benefit estimate.
