"""Synthetic checks for the versioned Massachusetts SNAP estimate."""

from decimal import Decimal

import pytest

from asklit.hosted.snap_estimate import snap_estimate


def facts(**changes):
    return {
        "ma": True, "older_or_disabled": False, "ipv": False, "homeless_deduction": False,
        "household_size": 1, "monthly_earned": Decimal("1000"), "monthly_unearned": 0,
        "monthly_child_support_paid": 0, "monthly_dependent_care": 0, "monthly_medical": 0,
        "monthly_shelter": 300, "utilities": "none",
        **changes,
    }


def test_worksheet_line_items_and_federal_rounding():
    result = snap_estimate(facts())
    assert result["monthly_benefit"] == 133  # workbook unrounded: 306 - 172.35
    calc = result["calculation"]
    assert Decimal(calc["earned_income_deduction"]) == 200
    assert Decimal(calc["shelter_deduction"]) == Decimal("8.5")
    assert Decimal(calc["net_monthly"]) == Decimal("574.5")
    assert calc["household_contribution"] == 173


def test_elderly_household_above_gross_guideline_gets_asset_and_net_path():
    case = facts(older_or_disabled=True, monthly_earned=2000, monthly_unearned=1000,
                 monthly_medical=200, monthly_shelter=1500, utilities="heating")
    assert snap_estimate(case)["reason"] == "assets_needed"
    assert snap_estimate({**case, "countable_assets": 4751})["reason"] == "above_asset_guideline"
    result = snap_estimate({**case, "countable_assets": 4750})
    assert result["monthly_benefit"] == 41
    assert Decimal(result["calculation"]["shelter_deduction"]) == 1336


def test_homeless_amount_and_no_stacking():
    result = snap_estimate(facts(homeless_deduction=True, monthly_shelter=0))
    assert Decimal(result["calculation"]["homeless_deduction"]) == 206
    assert Decimal(result["calculation"]["shelter_deduction"]) == 0
    with_actual = snap_estimate(facts(homeless_deduction=True, monthly_shelter=600))
    assert Decimal(with_actual["calculation"]["homeless_deduction"]) == 0
    assert Decimal(with_actual["calculation"]["shelter_deduction"]) == Decimal("308.5")


@pytest.mark.parametrize("size, income", [(3, 4554), (6, 7394)])
def test_versioned_source_conflicts_are_not_denials(size, income):
    result = snap_estimate(facts(household_size=size, monthly_earned=income))
    assert result["reason"] == "source_cutoff_disagreement"
    assert result["monthly_benefit"] is None


def test_medical_thresholds_incremental_household_and_minimum():
    assert snap_estimate(facts(older_or_disabled=True, monthly_medical=35))["calculation"]["medical_deduction"] == "0"
    for amount, deduction in [(34, 0), (36, 155), (190, 155), (200, 165)]:
        result = snap_estimate(facts(older_or_disabled=True, monthly_medical=amount))
        assert Decimal(result["calculation"]["medical_deduction"]) == deduction
    assert snap_estimate(facts(household_size=9, monthly_earned=0))["monthly_benefit"] == 2066
    assert snap_estimate(facts(monthly_earned=2600, monthly_shelter=0))["monthly_benefit"] == 25


def test_invalid_amounts_and_edition_are_not_treated_as_zero():
    for amount in [None, float("inf"), -1, True]:
        with pytest.raises(ValueError):
            snap_estimate(facts(monthly_earned=amount))
    assert snap_estimate(facts(benefit_month="2027-01"))["reason"] == "unsupported_month"
    assert snap_estimate(facts(ipv=True, monthly_earned=1800))["reason"] == "above_gross_guideline"


def test_large_household_cap_and_minimum_conflict():
    large = snap_estimate(facts(household_size=18, monthly_earned=0))
    assert large["monthly_benefit"] == 3887
    result = snap_estimate(facts(older_or_disabled=True, monthly_earned=0, monthly_unearned=2700,
                                 monthly_shelter="1779.50", utilities="heating", countable_assets=4000))
    # Workbook B112 shows $25, but its own arithmetic gives $6 and
    # its notes say the minimum may not apply to this path.
    assert result["reason"] == "minimum_benefit_disagreement"
    assert result["monthly_benefit"] is None


@pytest.mark.parametrize("inputs, dollars", [
    ({"monthly_earned": 0, "monthly_shelter": 0}, 306),
    ({"monthly_earned": "2383.15", "monthly_shelter": 300, "utilities": "nonheating"}, 25),
    ({"household_size": 3, "monthly_earned": 0, "monthly_unearned": 2850, "monthly_shelter": 0}, 18),
    ({"monthly_earned": 0, "monthly_unearned": 800, "monthly_shelter": 0, "homeless_deduction": True}, 192),
    ({"monthly_earned": 0, "monthly_unearned": 800, "monthly_shelter": 0,
      "older_or_disabled": True, "monthly_medical": "190.01"}, 177),
    ({"household_size": 9, "monthly_earned": 3000, "monthly_shelter": 2000, "utilities": "heating"}, 1669),
    ({"monthly_earned": 0, "monthly_unearned": 800, "monthly_shelter": 0, "utilities": "phone"}, 131),
])
def test_cases_recalculated_in_october_workbook(inputs, dollars):
    assert snap_estimate(facts(**inputs))["monthly_benefit"] == dollars
