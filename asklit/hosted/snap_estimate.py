"""Massachusetts SNAP benefit estimate, pinned to October 2026 source data."""

import re
from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_DOWN

from .rule_engine import first_match

SOURCE_URL = "https://www.masslegalservices.org/content/massachusetts-snap-calculators"
# MLRI October worksheet and linked workbook; see result notes for discrepancies.
GROSS = (2660, 3607, 4553, 5500, 6447, 7393, 8340, 9287)
IPV_GROSS = (1729, 2345, 2960, 3575, 4191, 4806, 5421, 6037)
NET = (1330, 1804, 2277, 2750, 3224, 3697, 4170, 4644)
MAXIMUM = (306, 562, 808, 1023, 1217, 1463, 1616, 1841)
STANDARD = (217, 217, 217, 229, 268, 308)
UTILITY = {"none": 0, "phone": 66, "nonheating": 575, "heating": 945}
ZERO = Decimal(0)


# These rows consume computed facts, not raw chat or executable expressions.
# Keep precedence visible: a conflicting source boundary is not a denial.
def _review_rows(*reasons):
    return [
        {"conditions": [{"field": reason, "op": "equals", "value": True}], "answer": reason}
        for reason in reasons
    ]


_GROSS_GATE = _review_rows("source_cutoff_disagreement", "above_gross_guideline",
                          "assets_needed", "above_asset_guideline")
_NET_GATE = _review_rows("above_net_guideline", "minimum_benefit_disagreement", "no_positive_estimate")


def decision_gate(rows, facts):
    result = first_match(rows, facts)
    return result[1]["answer"] if result else None


def money(facts, key, *, optional=False):
    raw = facts.get(key)
    if optional and raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (str, int, float, Decimal)):
        raise ValueError(f"Provide a known amount for {key}.")
    try:
        value = Decimal(str(raw))
    except InvalidOperation:
        raise ValueError(f"Provide a valid amount for {key}.") from None
    if not value.is_finite() or not 0 <= value <= 100_000_000:
        raise ValueError(f"Provide a nonnegative amount for {key}.")
    return value


def scale(table, add, size):
    return table[size - 1] if size <= len(table) else table[-1] + (size - len(table)) * add


def snap_estimate(facts):
    """Estimate an ongoing month; never issue an eligibility finding or a denial."""
    month = facts.get("benefit_month", "2026-10")
    base = {
        "source_url": SOURCE_URL, "effective_date": "2026-10-01",
        "benefit_month": month, "monthly_benefit": None,
        "notice": "This is an estimate, not a decision about eligibility. Massachusetts DTA makes the final decision.",
    }

    def review(code, explanation, **details):
        return {**base, "status": "review", "reason": code, "explanation": explanation, **details}

    # Only the tested reference edition is supported. A new year's or month's
    # applicability should not be inferred from the current date.
    if not isinstance(month, str) or not re.fullmatch(r"2026-(10|11|12)", month):
        return review("unsupported_month", "This example uses October–December 2026 figures only.")
    for field in ("ma", "older_or_disabled", "ipv", "homeless_deduction"):
        if type(facts.get(field)) is not bool:
            raise ValueError(f"Provide a yes or no answer for {field}.")
    if not facts["ma"]:
        return review("outside_massachusetts", "This estimate only covers Massachusetts.")
    size = facts.get("household_size")
    if isinstance(size, (Decimal, float)) and not isinstance(size, bool):
        if Decimal(str(size)).is_finite() and size == int(size):
            size = int(size)
    if type(size) is not int or not 1 <= size <= 100:
        raise ValueError("Provide a whole household size from 1 to 100.")
    earned = money(facts, "monthly_earned")
    unearned = money(facts, "monthly_unearned")
    child = money(facts, "monthly_child_support_paid")
    care = money(facts, "monthly_dependent_care")
    old = facts["older_or_disabled"]
    medical = money(facts, "monthly_medical", optional=not old) or ZERO
    homeless = facts["homeless_deduction"]
    shelter = money(facts, "monthly_shelter", optional=homeless) or ZERO
    utilities = facts.get("utilities", "none" if homeless else None)
    if not isinstance(utilities, str) or utilities not in UTILITY:
        raise ValueError("Select a utility category.")
    if child > earned + unearned:
        return review("child_support_exceeds_income", "Check the income and child-support amounts before estimating.")
    if facts.get("special_case"):
        return review("special_case", "This household may require a separate calculation; ask DTA or a benefits advocate.")
    gross = earned + unearned - child
    gross_limit = scale(GROSS, 947, size)
    gross_test = scale(IPV_GROSS, 616, size) if facts["ipv"] else gross_limit
    extra_test = facts["ipv"] or (old and gross > gross_limit)
    asset_limit = 4750 if old else 3000
    assets = money(facts, "countable_assets", optional=True) if extra_test else None
    gate = decision_gate(_GROSS_GATE, {
        "source_cutoff_disagreement": not facts["ipv"] and size in (3, 6) and gross_limit < gross <= gross_limit + 1,
        "above_gross_guideline": gross > gross_test and (facts["ipv"] or not old),
        "assets_needed": extra_test and assets is None,
        "above_asset_guideline": extra_test and assets is not None and assets > asset_limit,
    })
    if gate == "source_cutoff_disagreement":
        return review(gate, "The public worksheet and workbook differ at this income boundary.",
                      gross_monthly=str(gross), guideline_gross_limit=gross_limit)
    if gate == "above_gross_guideline":
        return review(gate, "Income is above the gross guideline used for this path. This is not a denial.",
                      gross_monthly=str(gross), guideline_gross_limit=gross_test)
    if gate == "assets_needed":
        return review(gate, "This path needs a countable-asset and net-income check.", asset_limit=asset_limit)
    if gate == "above_asset_guideline":
        return review(gate, "Countable assets are above this path’s guideline. This is not a denial.", asset_limit=asset_limit)
    medical_deduction = (medical - 35 if medical > 190 else Decimal(155)) if old and medical > 35 else ZERO
    earned_deduction = earned * Decimal(".2")
    standard_deduction = STANDARD[min(size, 6) - 1]
    adjusted = max(ZERO, gross - earned_deduction - standard_deduction - medical_deduction - care)
    shelter_deduction = max(ZERO, shelter + UTILITY[utilities] - adjusted / 2)
    if not old:
        shelter_deduction = min(shelter_deduction, Decimal(769))
    # DTA uses the larger applicable amount, not both.
    homeless_deduction = Decimal(206) if homeless and shelter_deduction < 206 else ZERO
    if homeless_deduction:
        shelter_deduction = ZERO
    net = max(ZERO, adjusted - shelter_deduction - homeless_deduction)
    net_limit = scale(NET, 474, size)
    # DTA's Oct. 2026 issuance table caps the 18+ allotment at $3,887.
    maximum = 3887 if size >= 18 else scale(MAXIMUM, 225, size)
    raw_contribution = net * Decimal(".3")
    if size >= 9:
        raw_contribution = raw_contribution.quantize(Decimal(".01"), rounding=ROUND_DOWN)
    contribution = int(raw_contribution.to_integral_value(rounding=ROUND_CEILING))
    amount = max(25 if size <= 2 else 0, maximum - contribution)
    gate = decision_gate(_NET_GATE, {
        "above_net_guideline": extra_test and net > net_limit,
        "minimum_benefit_disagreement": old and gross > gross_limit and size <= 2 and maximum - contribution < 25,
        "no_positive_estimate": not amount,
    })
    if gate == "above_net_guideline":
        return review(gate, "Income is above the net guideline for this path. This is not a denial.",
                      net_monthly=str(net), net_limit=net_limit)
    if gate == "minimum_benefit_disagreement":
        return review(gate, "The published calculator flags a disagreement about the minimum benefit on this path.",
                      net_monthly=str(net), net_limit=net_limit)
    if gate == "no_positive_estimate":
        return review(gate, "This calculation did not produce a positive estimate. This is not a denial.", net_monthly=str(net))
    return {
        **base, "status": "estimate", "monthly_benefit": amount,
        "explanation": f"Estimated ongoing monthly SNAP benefit: ${amount:,}.",
        "calculation": {
            "gross_monthly": str(gross), "gross_limit": gross_test,
            "standard_deduction": standard_deduction, "earned_income_deduction": str(earned_deduction),
            "medical_deduction": str(medical_deduction), "dependent_care_deduction": str(care),
            "child_support_exclusion": str(child), "shelter_deduction": str(shelter_deduction),
            "homeless_deduction": str(homeless_deduction), "net_monthly": str(net),
            "maximum_allotment": maximum, "household_contribution": contribution,
        },
    }
