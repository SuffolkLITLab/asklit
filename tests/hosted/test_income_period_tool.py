import pytest

from asklit.hosted.income_period_tool import card, run


@pytest.mark.parametrize("frequency, expected", [
    ("weekly", "2166.67"), ("biweekly", "1083.33"),
    ("semimonthly", "1000.00"), ("monthly", "500.00"),
])
def test_monthly_average(frequency, expected):
    facts = {"amount": 500, "frequency": frequency}
    assert [field["key"] for field in card()["fields"]] == ["amount", "frequency"]
    result = run(facts)
    assert result["monthly_amount"] == expected
    assert "average" in result["answer"]
    assert run({**facts, "method": "calendar_average"}) == result


@pytest.mark.parametrize("amount", [True, "500", -1, 10.001, float("inf"), float("nan"), 100_000_001])
def test_refuses_invalid_amount(amount):
    with pytest.raises(ValueError):
        run({"amount": amount, "frequency": "biweekly"})


@pytest.mark.parametrize("facts", [
    {"amount": 500},
    {"method": "ma_snap", "amount": 500, "frequency": "weekly"},
    {"amount": 500, "frequency": "bi-monthly"},
])
def test_refuses_unsupported_method_or_frequency(facts):
    with pytest.raises(ValueError):
        run(facts)
