import pytest

from asklit.hosted.income_period_tool import card, run


@pytest.mark.parametrize("method, frequency, expected, exact", [
    ("ma_snap", "weekly", "2166.50", "2166.500"),
    ("ma_snap", "biweekly", "1083.50", "1083.500"),
    ("ma_snap", "semimonthly", "1000.00", "1000"),
    ("ma_snap", "monthly", "500.00", "500"),
    ("calendar_average", "weekly", "2166.67", None),
    ("calendar_average", "biweekly", "1083.33", None),
    ("calendar_average", "semimonthly", "1000.00", None),
    ("calendar_average", "monthly", "500.00", None),
])
def test_supported_conversions(method, frequency, expected, exact):
    result = run({"method": method, "amount": 500, "frequency": frequency})
    assert result["monthly_amount"] == expected
    assert result.get("unrounded_monthly_amount") == exact
    assert bool(result.get("source_url")) == (method == "ma_snap")
    assert "does not determine eligibility" in result["answer"]


@pytest.mark.parametrize("amount", [True, "500", -1, 10.001, float("inf"), float("nan"), 100_000_001])
def test_refuses_invalid_amount(amount):
    with pytest.raises(ValueError):
        run({"method": "ma_snap", "amount": amount, "frequency": "biweekly"})


@pytest.mark.parametrize("facts", [
    {"amount": 500, "frequency": "weekly"},
    {"method": "unknown", "amount": 500, "frequency": "weekly"},
    {"method": "ma_snap", "amount": 500, "frequency": "bi-monthly"},
])
def test_refuses_to_infer_method_or_frequency(facts):
    with pytest.raises(ValueError):
        run(facts)


def test_cent_display_does_not_replace_exact_snap_value():
    result = run({"method": "ma_snap", "amount": 0.05, "frequency": "biweekly"})
    assert result["monthly_amount"] == "0.11"
    assert result["unrounded_monthly_amount"] == "0.10835"
    assert "× 2.167" in result["answer"]
    assert next(field for field in card()["fields"] if field["key"] == "method")["choices"]
