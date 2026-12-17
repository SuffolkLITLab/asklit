"""Private, bounded intake adapter for the Massachusetts SNAP test calculator.

This adapter aggregates only income the participant identifies as countable.
It does not infer household membership, countability, or program eligibility.
"""

import re
from decimal import Decimal, ROUND_HALF_UP

from .snap_estimate import snap_estimate

KEY = "massachusetts_snap_estimate"
TITLE = "Massachusetts SNAP benefit estimate (test)"
CENT = Decimal("0.01")
MULTIPLIERS = {
    "weekly": Decimal("4.333"),
    "every two weeks": Decimal("2.167"),
    "twice monthly": Decimal("2"),
    "monthly": Decimal("1"),
}
FREQUENCIES = {
    "weekly": "weekly", "per week": "weekly", "every week": "weekly",
    "biweekly": "every two weeks", "bi-weekly": "every two weeks",
    "every 2 weeks": "every two weeks", "every two weeks": "every two weeks",
    "every other week": "every two weeks",
    "semimonthly": "twice monthly", "semi-monthly": "twice monthly",
    "twice monthly": "twice monthly", "twice a month": "twice monthly",
    "monthly": "monthly", "per month": "monthly", "every month": "monthly",
}
AMOUNT = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,8})(?:\.[0-9]{1,2})?"
INCOME_LINE = re.compile(rf"(earned|unearned)\s+\$?({AMOUNT})\s+([a-z0-9 -]+)", re.I)
SOURCE = "https://www.masslegalservices.org/content/massachusetts-snap-calculators"


def income_sources(text):
    """Return the exact confirmed streams and normalized monthly totals."""
    if not isinstance(text, str) or len(text) > 800:
        raise ValueError("Enter up to twelve income sources, or enter none.")
    text = text.strip().rstrip(".!?").strip().lower()
    if text in {"none", "no income", "zero"}:
        return [], {"earned": Decimal(0), "unearned": Decimal(0)}
    lines = re.split(r"\s*(?:;|\n|\s+and\s+(?=earned\b|unearned\b))\s*", text)
    if not 1 <= len(lines) <= 12:
        raise ValueError("Enter up to twelve income sources, or enter none.")
    totals = {"earned": Decimal(0), "unearned": Decimal(0)}
    sources = []
    for line in lines:
        match = INCOME_LINE.fullmatch(line.strip())
        if not match or match[3] not in FREQUENCIES:
            raise ValueError("For each source, enter earned or unearned, its amount, and how often it is paid.")
        kind = match[1]
        amount = Decimal(match[2].replace(",", ""))
        if amount > 1_000_000:
            raise ValueError("Check the income amount. A single payment cannot exceed $1,000,000 here.")
        frequency = FREQUENCIES[match[3]]
        totals[kind] += amount * MULTIPLIERS[frequency]
        sources.append((kind, amount, frequency))
    return sources, {k: value.quantize(CENT, rounding=ROUND_HALF_UP) for k, value in totals.items()}


def canonical_income(text):
    sources, _ = income_sources(text)
    return "; ".join(f"{kind} {amount:f} {frequency}" for kind, amount, frequency in sources) or "none"


def asset_answer(raw):
    if raw.casefold() in {"not sure", "unknown", "i don't know"}:
        return "not sure"
    if raw.casefold() in {"none", "zero"}:
        return "0"
    return raw if re.fullmatch(r"[$]?[0-9][0-9,.]*", raw) else None


def snap_check_card():
    scope = {"ma": True, "countable_known": True}
    clear_ipv = {**scope, "ipv": ["yes", "no"]}
    start = {**clear_ipv, "special_case": False}

    def field(key, label, question, field_type, *, when=start, **metadata):
        result = {"key": key, "label": label, "question": question, "type": field_type, **metadata}
        if when:
            result["when"] = when
        return result

    return {"key": KEY, "title": TITLE, "fields": [
        field("ma", "Massachusetts residence", "Do you live in Massachusetts?", "boolean", when={}),
        field("countable_known", "SNAP household and income known",
              "Do you know which people and income SNAP counts for your household? If not, we’ll point you to help.",
              "boolean", when={"ma": True}),
        field("household_size", "SNAP household size", "How many people are in your SNAP household?", "number", whole=True, when=scope),
        field("older_or_disabled", "Older or disabled household member",
              "Does your SNAP household include someone age 60 or older, or someone SNAP counts as disabled?", "boolean", when=scope),
        field("ipv", "Intentional program violation",
              "Is anyone currently disqualified from SNAP for an intentional program violation?", "text", when=scope,
              choices=[["no", "No"], ["yes", "Yes"], ["not sure", "Not sure"]]),
        field("special_case", "Special household situation",
              "Is your SNAP household size or countable income still uncertain, for example because someone is disqualified or not applying, or because you have self-employment costs?",
              "boolean", when=clear_ipv),
        field("benefit_month", "Month to estimate", "Which month do you want to estimate? This test covers October through December 2026.", "text",
              choices=[["2026-10", "October 2026"], ["2026-11", "November 2026"], ["2026-12", "December 2026"]]),
        field("income_sources", "Countable income sources",
              "What income does your household get before taxes? Add each countable source and how often it’s paid.",
              "text", format="income_sources", max_length=800,
              hint="For example, earned 600 weekly; unearned 200 monthly. Say “none” if you have no countable income."),
        field("monthly_child_support_paid", "Monthly child support paid",
              "How much legally required child support do you pay each month to someone outside your SNAP household? Enter 0 if none.", "number"),
        field("monthly_dependent_care", "Monthly dependent care",
              "How much do you pay each month for dependent care needed for work, training, or education? Enter 0 if none.", "number"),
        field("monthly_medical", "Monthly unreimbursed medical expenses",
              "How much do qualifying older or disabled members pay each month in unreimbursed medical costs? Enter 0 if none.",
              "number", when={**start, "older_or_disabled": True}),
        field("homeless_deduction", "Homeless shelter deduction applies",
              "Does your household qualify for the homeless shelter deduction? If yes, we’ll compare it with your actual shelter deduction.", "boolean"),
        field("monthly_shelter", "Monthly shelter costs",
              "How much does your household pay each month in allowable shelter costs, excluding utilities? Enter 0 if none.",
              "number"),
        field("utilities", "Utility allowance",
              "Which best describes your household’s separate utilities? Choose the highest that applies.", "text",
              aliases={"heat": "heating", "heat or ac": "heating", "other": "nonheating", "phone only": "phone"},
              choices=[["heating", "Heating, cooling, or qualifying fuel assistance"], ["nonheating", "Other qualifying utilities"],
                       ["phone", "Phone only"], ["none", "None"], ["not sure", "Not sure"]]),
        field("countable_assets", "Countable assets (optional)",
              "What’s your household’s total in SNAP-countable assets? If you’re not sure, say “not sure.” Some households don’t need this test.",
              "text", when=start, when_any={"older_or_disabled": True, "ipv": "yes"}, on_demand=True, format="amount_or_unknown"),
    ]}


def required_snap_fields(facts):
    def matches(key, wanted):
        value = facts.get(key)
        return value in wanted if isinstance(wanted, list) else value == wanted

    return [
        field["key"] for field in snap_check_card()["fields"]
        if not field.get("on_demand") and all(matches(key, value) for key, value in field.get("when", {}).items()) and
        (not field.get("when_any") or any(matches(key, value) for key, value in field["when_any"].items()))
    ]


def money(facts, key, default=0):
    value = facts.get(key, default)
    if type(value) not in (int, float):
        raise ValueError("Use a number for each monthly expense.")
    amount = Decimal(str(value))
    if not amount.is_finite() or not 0 <= amount <= 1_000_000 or amount.as_tuple().exponent < -2:
        raise ValueError("Enter nonnegative monthly dollar amounts with no more than two decimal places.")
    return amount


def _review(answer):
    return {
        "status": "review", "answer": answer,
        "source_url": SOURCE, "source_label": "MLRI’s Massachusetts SNAP calculator and worksheet",
        "rule": {"title": TITLE, "kind": "calculated", "groups": []},
    }


def run_snap_check(facts):
    allowed = {f["key"] for f in snap_check_card()["fields"]}
    if facts.keys() - allowed:
        raise ValueError("An unknown answer was supplied.")
    if set(required_snap_fields(facts)) - facts.keys():
        raise ValueError("Answer the applicable questions before running the estimate.")
    if type(facts.get("ma")) is not bool:
        raise ValueError("Confirm whether you live in Massachusetts.")
    if not facts["ma"]:
        return _review("This estimate uses Massachusetts rules only. It can’t tell you whether you qualify elsewhere.")
    if type(facts.get("countable_known")) is not bool:
        raise ValueError("Confirm whether you know your SNAP household and countable income.")
    if not facts["countable_known"]:
        return _review("We don’t have enough information to estimate benefits. Check who and what income SNAP counts before using a calculator.")
    if facts["ipv"] not in ("yes", "no", "not sure"):
        raise ValueError("Choose yes, no, or not sure for the disqualification question.")
    if facts["ipv"] == "not sure":
        return _review("A disqualification can change both whose income counts and which tests apply. Confirm that before estimating benefits.")
    if type(facts["special_case"]) is not bool:
        raise ValueError("Confirm whether household size or income needs a separate calculation.")
    if facts["special_case"]:
        return _review("A separate calculation may be needed to work out who and what income to count. A benefits advocate or Massachusetts DTA can help.")
    for key in ("older_or_disabled", "homeless_deduction"):
        if type(facts[key]) is not bool:
            raise ValueError("Answer yes or no to each applicable question.")
    sources, totals = income_sources(facts["income_sources"])
    homeless = facts["homeless_deduction"]
    utilities = facts["utilities"]
    if utilities not in ("none", "phone", "nonheating", "heating", "not sure"):
        raise ValueError("Choose a listed utility allowance.")
    if utilities == "not sure":
        return _review("The utility allowance can change the result. Verify which allowance applies before using this estimate.")
    assets = facts.get("countable_assets", "not sure")
    if isinstance(assets, str) and assets != "not sure":
        if not re.fullmatch(rf"\$?{AMOUNT}", assets):
            raise ValueError("Enter countable assets as a dollar amount, or say not sure.")
        assets = Decimal(assets.lstrip("$").replace(",", ""))
    if assets == "not sure":
        assets = None
    inputs = {
        "ma": True, "ipv": facts["ipv"] == "yes", "household_size": facts["household_size"],
        "older_or_disabled": facts["older_or_disabled"], "homeless_deduction": homeless,
        "monthly_earned": totals["earned"], "monthly_unearned": totals["unearned"],
        "monthly_child_support_paid": money(facts, "monthly_child_support_paid"),
        "monthly_dependent_care": money(facts, "monthly_dependent_care"),
        "monthly_medical": money(facts, "monthly_medical") if facts["older_or_disabled"] else 0,
        "monthly_shelter": money(facts, "monthly_shelter"),
        "utilities": utilities, "benefit_month": facts["benefit_month"],
    }
    if assets is not None:
        inputs["countable_assets"] = assets
    result = _snap_result(snap_estimate(inputs), sources)
    if result["reason"] == "assets_needed" and "countable_assets" not in facts:
        result["requires_field"] = "countable_assets"
        result["follow_up"] = "This estimate also needs to check countable assets."
    return result


_CALC_LABELS = {
    "gross_monthly": "Monthly gross income for the screen",
    "gross_limit": "Gross limit for this calculation",
    "standard_deduction": "Standard deduction",
    "earned_income_deduction": "Earned-income deduction",
    "medical_deduction": "Medical deduction",
    "dependent_care_deduction": "Dependent-care deduction",
    "child_support_exclusion": "Child support paid",
    "shelter_deduction": "Shelter deduction",
    "homeless_deduction": "Standard homeless shelter deduction",
    "net_monthly": "Estimated countable net income",
    "maximum_allotment": "Maximum for this household size",
    "household_contribution": "Household contribution",
}


def _snap_result(result, sources):
    estimate = result["status"] == "estimate"
    response = _review(result["explanation"] + " " + result["notice"])
    response["status"] = result["status"]
    response["monthly_benefit"] = result["monthly_benefit"]
    response["benefit_month"] = result["benefit_month"]
    response["reason"] = result.get("reason")
    response["source_url"] = result["source_url"]
    if estimate:
        calculated = result["calculation"]
        response["calculation"] = [
            {"label": label, "value": f"${Decimal(str(calculated[key])):,.2f}"}
            for key, label in _CALC_LABELS.items()
        ]
        response["calculation"].insert(0, {"label": "Month estimated", "value": result["benefit_month"]})
        response["calculation"].insert(1, {"label": "Countable income sources", "value": len(sources)})
    return response
