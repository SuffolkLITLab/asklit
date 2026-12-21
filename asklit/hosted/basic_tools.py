"""Small deterministic tools for hosted guided checks."""

from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext
from functools import lru_cache

import holidays

from .deadline_example import _date
from .us_states import STATE_CODES

STATES = {code: name.title() for name, code in STATE_CODES.items() if len(name) > 2}
CENT = Decimal("0.01")


def field(key, label, kind="text", choices=None, **options):
    item = dict(key=key, label=label, type=kind, question=options.pop("question", label + "?"), **options)
    if choices:
        item["choices"] = list(choices.items())
    return item


def date_field(key, label, **options):
    return field(key, label, format="date", question=label + " (YYYY-MM-DD)?", **options)


def number(key, label, **options):
    return field(key, label, "number", **options)


def guided(key, title, description, fields, calculate, **options):
    """Validate the same conditional fields as the guided form, including direct API calls."""

    def card():
        return dict(key=key, title=title, description=description, fields=fields, **options)

    def run(facts):
        active = [f for f in fields if all(facts.get(k) in values for k, values in f.get("when", {}).items())]
        if set(facts) != {f["key"] for f in active}:
            raise ValueError("Answer all applicable questions.")
        inputs = {}
        for f in active:
            name = f["key"]
            value = facts[name]
            if f["type"] == "number":
                if type(value) not in (int, float) or not f.get("minimum", 0) <= value <= f.get(
                    "maximum", 1e10
                ):
                    raise ValueError("Check the range for " + f["label"])
                value = Decimal(str(value))
                if value.as_tuple().exponent < -f.get("precision", 2) and value != value.quantize(
                    Decimal(1).scaleb(-f.get("precision", 2))
                ):
                    raise ValueError("Too many decimal places for " + f["label"])
            elif f["type"] == "boolean":
                if type(value) is not bool:
                    raise ValueError("Choose yes or no.")
            elif not isinstance(value, str) or not value.strip() or len(value) > f.get("max_length", 160):
                raise ValueError("Check " + f["label"])
            elif f.get("choices") and value not in dict(f["choices"]):
                raise ValueError("Choose a listed option for " + f["label"])
            elif any(facts.get(k) != v for k, v in f.get("choice_when", {}).get(value, {}).items()):
                raise ValueError("Choose a day type that matches the calculation direction.")
            elif f.get("format") == "date":
                value = _date(value, f["label"])
            else:
                value = value.strip()
            inputs[name] = value
        with localcontext() as ctx:
            ctx.prec = 48
            ctx.rounding = ROUND_HALF_UP
            result = calculate(**inputs)
        if isinstance(result, str):
            result = {"answer": result}
        return {"status": "matched", "rule": {"title": title, "kind": "general", "groups": []}, **result}

    return card, run


OPS = {
    "add": "Add",
    "subtract": "Subtract",
    "multiply": "Multiply",
    "divide": "Divide",
    "percent": "First number as a percent of the second",
    "of": "First percent of second number",
    "change": "Percentage change from first to second",
}


def arithmetic(first, operation, second):
    if (operation in ("divide", "percent") and not second) or (operation == "change" and not first):
        raise ValueError("Cannot divide by zero.")
    result = {
        "add": lambda: first + second,
        "subtract": lambda: first - second,
        "multiply": lambda: first * second,
        "divide": lambda: first / second,
        "percent": lambda: first * 100 / second,
        "of": lambda: first * second / 100,
        "change": lambda: (second - first) * 100 / abs(first),
    }[operation]()
    suffix = "%" if operation in ("percent", "change") else ""
    rounded = result.quantize(Decimal("0.00000001")).normalize() or Decimal(0)
    return f"{OPS[operation]} ({first}, {second}) = {rounded:f}{suffix} (up to 8 decimal places)."


PERIODS = {
    "hourly": "Hourly",
    "daily": "Daily",
    "weekly": "Weekly",
    "biweekly": "Every two weeks",
    "semimonthly": "Twice a month",
    "monthly": "Monthly",
    "annual": "Annual",
}


def income(amount, frequency, target, **schedule):
    factors = {"weekly": 52, "biweekly": 26, "semimonthly": 24, "monthly": 12, "annual": 1}
    for side, period in (("source", frequency), ("target", target)):
        if period in ("hourly", "daily"):
            factors[period] = schedule[side + "_units"] * schedule[side + "_weeks"]
    if any(
        period == "daily" and schedule[side + "_units"] > 7
        for side, period in (("source", frequency), ("target", target))
    ):
        raise ValueError("Enter at most seven workdays per week.")
    if frequency == target:
        raise ValueError("Choose two different frequencies.")
    result = amount * factors[frequency] / factors[target]
    return (
        f"{PERIODS[target]} average: ${result:,.2f} "
        f"(${amount:,.2f} × {factors[frequency]} ÷ {factors[target]})."
    )


def schedule(side, selector):
    when = {selector: ["hourly", "daily"]}
    return [
        number(
            side + "_units",
            "Hours per week if hourly, days per week if daily",
            minimum=0.01,
            maximum=168,
            when=when,
        ),
        number(side + "_weeks", "Working weeks per year", minimum=0.01, maximum=52, when=when),
    ]


@lru_cache(maxsize=256)
def holiday_dates(state, year):
    # Same US subdivision and MA exception as ALToolbox.business_days.standard_holidays.
    dates = holidays.country_holidays("US", subdiv=state, years=year, expand=False)
    return frozenset(day for day, name in dates.items() if state != "MA" or "Evacuation Day" not in name)


MODES = {
    "calendar": "Calendar days",
    "weekdays": "Weekdays",
    "business": "Business days",
    "roll": "Calendar days, then roll forward to a business day",
    "previous": "Calendar days, then roll back to a business day",
}


def deadline(start, mode, direction, days=None, end=None, state=None, include=None):
    rolling = mode in ("roll", "previous")

    def counts(day):
        if state and not 1900 <= day.year <= 2099:
            raise ValueError("The holiday calendar supports dates from 1900 through 2099.")
        return mode == "calendar" or (
            day.weekday() < 5 and (mode == "weekdays" or day not in holiday_dates(state, day.year))
        )

    caveat = f" Using {state} public holidays. Verify court closures and counting rules." if state else ""
    if state and not (1900 <= start.year <= 2099 and (not end or end.year <= 2099)):
        raise ValueError("Choose a modern date supported by the holiday calendar (1900–2099).")
    if end:
        if rolling:
            raise ValueError("Select calendar days, weekdays or business days for an elapsed count.")
        if end < start or (end - start).days > 3660:
            raise ValueError("Choose an end date within 3,660 days after the start.")
        total = sum(counts(start + timedelta(days=i)) for i in range(1, (end - start).days + 1))
        return f"{total} {MODES[mode].lower()} after {start} through {end}.{caveat}"
    step = timedelta(days=1 if direction == "after" else -1)
    day = start
    remaining = int(days)
    try:
        if remaining and include == "yes" and (rolling or counts(day)):
            remaining -= 1
        while remaining:
            day += step
            if rolling or counts(day):
                remaining -= 1
        raw = day
        while rolling and not counts(day):
            day += timedelta(days=1 if mode == "roll" else -1)
    except OverflowError:
        raise ValueError("Date outside the supported calendar.") from None
    if rolling and raw != day:
        shift = "forward" if mode == "roll" else "back"
        crossed = (direction == "before" and day >= start) or (direction == "after" and day <= start)
        warning = (
            " This adjustment reaches or crosses the starting date. Verify the required direction."
            if crossed
            else ""
        )
        return f"Calendar result: {raw}. Rolled {shift} to {day:%A, %Y-%m-%d}.{warning}{caveat}"
    return (
        f"{day:%A, %Y-%m-%d}. {int(days)} {'day' if days == 1 else 'days'} {direction} {start}, {MODES[mode].lower()}, "
        f"start {'included if countable' if include == 'yes' else 'excluded'}.{caveat}"
    )


def damages(principal, losses, credits, multiplier, interest, rate=None, start=None, end=None, basis=None):
    amount = Decimal(0)
    detail = ""
    if interest == "yes":
        if end < start:
            raise ValueError("End date must be on or after the start.")
        days = (end - start).days
        amount = (principal * rate / 100 * days / int(basis)).quantize(CENT)
        detail = f" Simple interest on principal only: ${amount:,.2f} ({rate}% × {days}/{basis} days)."
    total = (principal * multiplier + losses - credits + amount).quantize(CENT)
    if credits and (interest == "yes" or multiplier != 1):
        detail += (
            " Credits were deducted after multiplication and interest. If payments reduced the "
            "principal earlier, this estimate may be too high. Verify the amounts and dates."
        )
    summary = (
        f"Credits exceed estimated damages by ${-total:,.2f}."
        if total < 0
        else f"Estimated total ${total:,.2f}."
    )
    return (
        f"{summary} Principal ${principal:,.2f} × {multiplier}, "
        f"plus losses ${losses:,.2f}, minus credits ${credits:,.2f}.{detail} Verify entitlement and rates."
    )


def fees(flat, hours, hourly, percent, base):
    time = (hours * hourly).quantize(CENT)
    share = (percent * base / 100).quantize(CENT)
    return (
        f"Estimated fees: ${flat + time + share:,.2f}. Flat ${flat:,.2f} + "
        f"{hours} hours × ${hourly:,.2f} + {percent}% of ${base:,.2f}."
    )


YES_NO = {"yes": "Yes", "no": "No"}
OFFSET = {"direction": ["after", "before"]}
INTEREST = {"interest": ["yes"]}
TOOLS = [
    guided(
        "arithmetic_v1",
        "Basic calculator",
        "Calculate two numbers or percentages.",
        [
            number("first", "First number", minimum=-1e10, precision=8),
            field(
                "operation",
                "Operation",
                choices=OPS,
                aliases={
                    "plus": "add",
                    "minus": "subtract",
                    "times": "multiply",
                    "divided by": "divide",
                    "multiplied by": "multiply",
                },
            ),
            number("second", "Second number", minimum=-1e10, precision=8),
        ],
        arithmetic,
    ),
    guided(
        "income_conversion_v1",
        "Convert pay between periods",
        "Convert hourly through annual pay using a regular schedule.",
        [
            number("amount", "Pay per period in USD"),
            field("frequency", "Current frequency", choices=PERIODS),
            *schedule("source", "frequency"),
            field("target", "Desired frequency", choices=PERIODS),
            *schedule("target", "target"),
        ],
        income,
    ),
    guided(
        "business_days_v1",
        "Calculate a deadline or count days",
        "Add, subtract or count calendar days, weekdays or business days using US holidays.",
        [
            date_field("start", "Starting date"),
            field(
                "direction",
                "Calculation",
                choices={"after": "Add days", "before": "Subtract days", "count": "Count days between dates"},
            ),
            field(
                "mode",
                "Day type",
                choices=MODES,
                choice_when={"roll": {"direction": "after"}, "previous": {"direction": "before"}},
            ),
            field(
                "state", "Holiday calendar", choices=STATES, when={"mode": ["business", "roll", "previous"]}
            ),
            number("days", "Whole days (0–3660)", precision=0, maximum=3660, when=OFFSET),
            field("include", "Count the starting date as day one", choices=YES_NO, when=OFFSET),
            date_field("end", "Ending date", when={"direction": ["count"]}),
        ],
        deadline,
        aliases=["business days"],
    ),
    guided(
        "damages_v1",
        "Estimate damages",
        "Calculate damages with credits, a multiplier and optional simple interest.",
        [
            number("principal", "Principal in USD"),
            number("multiplier", "Principal multiplier (1 for none)", minimum=1, maximum=100),
            number("losses", "Other losses (0 for none)"),
            number("credits", "Credits or payments (0 for none)"),
            field("interest", "Include simple interest on original principal", choices=YES_NO),
            number("rate", "Annual interest percent", precision=5, maximum=1000, when=INTEREST),
            date_field("start", "Interest start, excluded", when=INTEREST),
            date_field("end", "Interest end, included", when=INTEREST),
            field(
                "basis",
                "Days per interest year",
                choices={"365": "365", "360": "360", "366": "366"},
                when=INTEREST,
            ),
        ],
        damages,
    ),
    guided(
        "fees_v1",
        "Estimate fees",
        "Combine flat, hourly and percentage charges. Enter zero for unused amounts.",
        [
            number("flat", "Flat fee (0 if none)"),
            number("hours", "Hours (0 if none)"),
            number("hourly", "Hourly rate (0 if none)"),
            number("percent", "Percentage fee (0 if none)", maximum=100),
            number("base", "Amount subject to percentage (0 if none)"),
        ],
        fees,
    ),
]

DOCUMENT = "markdown_document_v1"
TOOLS.append(
    guided(
        DOCUMENT,
        "Create a printable document",
        "Draft next steps, a checklist or a letter in chat, or paste Markdown to preview and print.",
        [
            field(
                "markdown",
                "Markdown",
                max_length=3000,
                question="Paste Markdown to preview, or cancel and ask in chat for a draft.",
            )
        ],
        lambda markdown: markdown,
        manual_only=True,
    )
)
