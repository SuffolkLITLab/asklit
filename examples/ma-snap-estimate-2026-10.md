# Massachusetts SNAP benefit estimate test (October 2026 edition)

Enable **Massachusetts SNAP benefit estimate (test)** in Studio
under **Tools → Benefits**, then save and choose it in Preview. Use only
fictional cases for development. This estimates one ongoing month under
the October–December 2026 reference figures; Massachusetts DTA determines
eligibility.

## Facts, expressions, decisions

1. Confirm the countable household and its income. Enter each source's
   amount, type, and frequency separately. Cards offer repeatable fields;
   a conversational answer can be `earned 200 weekly; unearned 100 monthly`.
   Confirm missing or unreadable amounts before continuing.
2. Normalize countable weekly payments using 4.333, every-two-weeks using
   2.167, twice-monthly using 2, and monthly using 1, then total earned and
   unearned separately. Compute standard, earned, child-support,
   dependent-care, medical, shelter and utility amounts using decimal
   arithmetic. Choose the larger of the applicable homeless standard and actual shelter deduction. The qualifying elderly/disabled route
   can use uncapped shelter costs, and the extra asset/net tests ask for
   countable assets only when needed.
3. Feed the computed values into ordered review gates using the existing
   first-match decision engine. The model suggests input facts. The participant confirms
   which income counts. Python calculates the amounts and returns the result.

## Source and conflict handling

- [MLRI's October 2026 calculator and worksheet](https://www.masslegalservices.org/content/massachusetts-snap-calculators)
  are the comparison references. The archived Docassemble repository did
  not have a complete license notice, so no upstream code was copied.
- [DTA household eligibility and monthly conversion rules](https://www.mass.gov/doc/106-cmr-364-supplemental-nutrition-assistance-program-determining-household-eligibility-and-benefit-level/download)
  and the [DTA calculation walkthrough](https://www.mass.gov/info-details/how-to-calculate-snap-benefits)
  provide the inputs and formulas. The estimator uses the [federal
  whole-dollar rounding rule](https://www.ecfr.gov/current/title-7/subtitle-B/chapter-II/subchapter-C/part-273/subpart-D/section-273.10)
  for the 30% contribution. The MLRI workbook sometimes shows a fractional
  dollar result.
- If the published worksheet and workbook disagree at a borderline gross
  threshold, medical deduction, or minimum benefit, the tool routes to
  review. An inability to verify which household members,
  assets, utilities, or income count also routes to review.
- The estimator requires confirmed countable inputs. Review nonfinancial
  eligibility, household composition, disqualified-member income,
  self-employment costs, Bay State CAP, expedited processing and supporting
  documents separately.

### What a future authoring surface could expose

A general-purpose version would let authors define a named, typed expression
such as `monthlyEarned = sum(for source in earnedSources return source.amount *
factor(source.frequency))` and reference `monthlyEarned` in rows. This pseudocode illustrates a proposed extension to Studio. Publish a
versioned dependency graph and show the calculation in the result. Only
allow bounded decimal/date/list functions, reject cycles and unknown or
incompatible units, and propagate missing or unconfirmed facts. Store the
source version alongside the calculation and require author approval and
test vectors before the expression can run in a public check.

### Workbook comparison

Fifteen fictional cases were recalculated in LibreOffice using the original
MLRI October 2026 workbook. In the four-source case, the workbook's net
income was $749.54 and its raw benefit was $337.138; the test estimator
returns $337 using federal rounding. It also matches the workbook after
rounding on selected no-income, homeless-deduction, medical, phone-only,
and nine-person examples. One intentional difference: in a verified
three-person example the workbook displays $0 where its own calculation
implies $18, a range its notes warn may display incorrectly. The estimate
preserves a positive ongoing-month benefit under the cited rounding rule.
We did not redistribute the workbook or copy its formulas as code.
