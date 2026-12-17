"""Convert one known recurring USD income source to a 12-month average."""

from decimal import Decimal, ROUND_HALF_UP, localcontext

KEY = "income_period_v1"
TITLE = "Convert income to a monthly amount"
DESCRIPTION = "Find the average monthly income from a regular payment and how often it arrives."
FREQUENCIES = {
    "weekly": ("Every week", 52),
    "biweekly": ("Every two weeks", 26),
    "semimonthly": ("Twice a month", 24),
    "monthly": ("Once a month", 12),
}


def card():
    return {"key": KEY, "title": TITLE, "aliases": ["monthly income", "income converter"], "fields": [
        {"key": "amount", "label": "Amount per payment (USD)", "type": "number",
         "question": "How much is one regular payment before taxes? Enter dollars and cents."},
        {"key": "frequency", "label": "Payment frequency", "type": "text",
         "aliases": {"per week": "weekly", "a week": "weekly", "every other week": "biweekly",
                     "every 2 weeks": "biweekly", "bi-weekly": "biweekly", "semi-monthly": "semimonthly",
                     "twice monthly": "semimonthly", "per month": "monthly"},
         "choices": [(key, parts[0]) for key, parts in FREQUENCIES.items()],
         "question": "How often is this amount paid?"},
    ]}


def run(facts):
    # Accept older clients only when they explicitly chose the same average.
    if facts.get("method") == "calendar_average":
        facts = {k: v for k, v in facts.items() if k != "method"}
    if set(facts) != {"amount", "frequency"}:
        raise ValueError("Provide a payment amount and frequency for a 12-month average.")
    amount, frequency = facts["amount"], facts["frequency"]
    if type(frequency) is not str or frequency not in FREQUENCIES:
        raise ValueError("Choose how often the payment is received.")
    if type(amount) not in (int, float) or not 0 <= amount <= 100_000_000:
        raise ValueError("Enter a nonnegative payment amount in dollars and cents.")

    label, payments = FREQUENCIES[frequency]
    with localcontext() as context:
        context.prec = 36
        payment = Decimal(str(amount))
        if payment != payment.quantize(Decimal(".01")):
            raise ValueError("Enter an amount with no more than two decimal places.")
        monthly = payment * payments / 12
        explanation = f"${payment:,.2f} × {payments} ÷ 12"
        display = monthly.quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    return {
        "status": "matched",
        "answer": f"${display:,.2f} per month on average ({explanation}, rounded to the nearest cent).",
        "monthly_amount": format(display, ".2f"),
        "rule": {"title": TITLE, "kind": "calculated", "groups": [[
            {"label": "Amount per payment", "op": "equals", "value": amount},
            {"label": "Payment frequency", "op": "equals", "value": label},
        ]]},
    }
