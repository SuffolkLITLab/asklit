"""Convert one known recurring USD income source using an explicit method."""

from decimal import Decimal, ROUND_HALF_UP, localcontext

KEY = "income_period_v1"
TITLE = "Convert income to a monthly amount"
DESCRIPTION = "Convert one recurring payment. Choose a general average or Massachusetts SNAP’s method."
DTA_SOURCE = "https://www.mass.gov/doc/chapter-364-determining-household-eligibility-and-benefit-level-0/download#page=7"

METHODS = {
    "calendar_average": "General 12-month average",
    "ma_snap": "Massachusetts SNAP (full month)",
}
FREQUENCIES = {
    "weekly": ("Every week", 52, "4.333"),
    "biweekly": ("Every two weeks", 26, "2.167"),
    "semimonthly": ("Twice a month", 24, "2"),
    "monthly": ("Once a month", 12, "1"),
}


def card():
    return {"key": KEY, "title": TITLE, "fields": [
        {"key": "method", "label": "Conversion method", "type": "text",
         "choices": list(METHODS.items()), "question": "Which conversion method do you want to use?"},
        {"key": "amount", "label": "Amount per payment (USD)", "type": "number",
         "question": "How much is one regular payment before taxes? Enter dollars and cents."},
        {"key": "frequency", "label": "Payment frequency", "type": "text",
         "choices": [(key, parts[0]) for key, parts in FREQUENCIES.items()],
         "question": "How often is this amount paid?"},
    ]}


def run(facts):
    if set(facts) != {"method", "amount", "frequency"}:
        raise ValueError("Provide a method, a payment amount, and a frequency.")
    method, amount, frequency = facts["method"], facts["amount"], facts["frequency"]
    if type(method) is not str or method not in METHODS:
        raise ValueError("Choose a listed conversion method.")
    if type(frequency) is not str or frequency not in FREQUENCIES:
        raise ValueError("Choose how often the payment is received.")
    if type(amount) not in (int, float) or not 0 <= amount <= 100_000_000:
        raise ValueError("Enter a nonnegative payment amount in dollars and cents.")

    label, payments, factor = FREQUENCIES[frequency]
    with localcontext() as context:
        context.prec = 36
        payment = Decimal(str(amount))
        if payment != payment.quantize(Decimal(".01")):
            raise ValueError("Enter an amount with no more than two decimal places.")
        snap = method == "ma_snap"
        if snap:
            monthly = payment * Decimal(factor)
            explanation = f"${payment:,.2f} × {factor}"
        else:
            monthly = payment * payments / 12
            explanation = f"${payment:,.2f} × {payments} ÷ 12"
        display = monthly.quantize(Decimal(".01"), rounding=ROUND_HALF_UP)
    details = {"source_url": DTA_SOURCE, "source_label": "Massachusetts DTA, 106 CMR 364.340"} if snap else {}
    return {
        "status": "matched",
        "answer": f"${display:,.2f} per month for this payment ({explanation}, shown to the nearest cent). This does not determine eligibility.",
        "monthly_amount": format(display, ".2f"),
        **({"unrounded_monthly_amount": format(monthly, "f")} if snap else {}),
        "rule": {"title": TITLE, "kind": "calculated", "groups": [[
            {"label": "Conversion method", "op": "equals", "value": METHODS[method]},
            {"label": "Payment frequency", "op": "equals", "value": label},
        ]]},
        **details,
    }
