"""Synthesized AskLIT scenarios, not eligibility determinations."""

from decimal import Decimal

import pytest

from asklit.hosted.rules import direct_screen_fact
from asklit.hosted.snap_intake import KEY, income_sources, run_snap_check, snap_check_card
from test_decision_rules import create


def facts(**overrides):
    return {
        "ma": True, "countable_known": True, "household_size": 2,
        "older_or_disabled": False, "ipv": "no", "special_case": False,
        "benefit_month": "2026-10",
        "income_sources": "earned 200 weekly; earned 300 every two weeks; unearned 125 twice monthly; unearned 100 monthly",
        "monthly_child_support_paid": 50, "monthly_dependent_care": 80,
        "homeless_deduction": False, "monthly_shelter": 500, "utilities": "nonheating",
        **overrides,
    }


def test_normalizes_multiple_frequencies_and_deductions():
    supplied = facts()
    items, totals = income_sources(supplied["income_sources"])
    assert len(items) == 4
    assert totals == {"earned": Decimal("1516.70"), "unearned": Decimal("350.00")}
    result = run_snap_check(supplied)
    assert result["monthly_benefit"] == 337
    breakdown = {item["label"]: item["value"] for item in result["calculation"]}
    assert breakdown["Monthly gross income for the screen"] == "$1,816.70"
    assert breakdown["Estimated countable net income"] == "$749.54"
    assert breakdown["Child support paid"] == "$50.00"


@pytest.mark.parametrize("text", ["", "earned 200", "200 weekly", "earned 200 weekly; unknown",
                                 "earned 200-400 weekly", "unearned -200 monthly", "earned 200 yearly"])
def test_does_not_guess_amount_frequency_or_income_type(text):
    with pytest.raises(ValueError):
        income_sources(text)


def test_missing_active_amounts_never_get_a_benefit():
    supplied = facts()
    del supplied["monthly_shelter"]
    with pytest.raises(ValueError, match="applicable"):
        run_snap_check(supplied)
    assert run_snap_check({"ma": False})["status"] == "review"
    assert run_snap_check({"ma": True, "countable_known": False})["status"] == "review"


def test_asset_question_only_appears_when_needed_and_can_be_declined():
    older = facts(household_size=1, older_or_disabled=True, monthly_medical=200, monthly_shelter=1500,
                  utilities="heating", income_sources="earned 2000 monthly; unearned 1000 monthly",
                  monthly_child_support_paid=0, monthly_dependent_care=0)
    result = run_snap_check(older)
    assert result["requires_field"] == "countable_assets" and result["monthly_benefit"] is None
    not_sure = run_snap_check({**older, "countable_assets": "not sure"})
    assert not_sure["status"] == "review" and "requires_field" not in not_sure
    assert run_snap_check({**older, "countable_assets": "4750"})["monthly_benefit"] == 41
    assert "requires_field" not in run_snap_check({**older, "income_sources": "none"})


def test_confirmed_income_list_is_never_delegated_to_model():
    definition = snap_check_card()
    parsed = direct_screen_fact(definition, "income_sources", "Earned $600 weekly; unearned 125 twice a month.")
    assert parsed == {"income_sources": "earned 600 weekly; unearned 125 twice monthly"}
    assert direct_screen_fact(definition, "monthly_shelter", "Earned $600 weekly") == {}


def test_published_opt_in_check_runs_without_model_for_confirmed_answers(hosted):
    _, _, _, c, as_user, calls = hosted
    as_user("alice")
    bot = create(c)
    base = f"/api/bots/{bot['id']}"
    public = f"/api/public/bots/{bot['id']}"
    c.post(base + "/publish", json={"version": bot["version"]}).raise_for_status()
    old = c.get(public).json()
    assert old["rule_checks"] == []
    saved = c.put(base, json={"version": bot["version"],
                            "config": {**bot["config"], "built_in_checks": [KEY]}}).json()
    c.post(base + "/publish", json={"version": saved["version"]}).raise_for_status()
    metadata = c.get(public).json()
    assert metadata["rule_checks"][0]["key"] == KEY
    response = c.post(public + "/rule-check", json={
        "key": KEY, "action": "run", "snapshot": metadata["rule_snapshot"],
        "confirmed": True, "facts": facts(),
    })
    assert response.status_code == 200, response.text
    assert response.json()["monthly_benefit"] == 337
    assert not calls
