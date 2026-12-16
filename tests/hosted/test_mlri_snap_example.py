import json
from pathlib import Path

import pytest

from asklit.hosted.rules import DecisionRule, evaluate, run_screen


RULE = DecisionRule.model_validate_json(
    (Path(__file__).resolve().parents[2] / "examples/ma-snap-gross-income-2026-02.json").read_text()
).model_dump()
FACTS = {"ma": True, "older_or_disabled": False, "household_size": 2, "monthly_gross": 3607}


@pytest.mark.parametrize("size,limit", list(enumerate([2660, 3607, 4553, 5500, 6447, 7393, 8340, 9287], 1)))
def test_published_gross_income_cutoff(size, limit):
    facts = {**FACTS, "household_size": size, "monthly_gross": limit}
    match = run_screen(RULE, facts)
    assert "meet the gross-income guideline" in match["answer"]
    assert {"label": "Monthly gross countable household income in dollars",
            "op": "less_than_or_equal", "value": limit} in match["rule"]["groups"][0]
    facts["monthly_gross"] += 0.01
    assert "above the standard" in run_screen(RULE, facts)["answer"]
    assert "not a denial" in run_screen(RULE, facts)["answer"]


def test_exception_and_invalid_or_missing_data_do_not_trigger_a_denial():
    assert "Different rules" in run_screen(RULE, {**FACTS, "older_or_disabled": True, "monthly_gross": 8000})["answer"]
    assert "only checks a Massachusetts guideline" in run_screen(RULE, {**FACTS, "ma": False})["answer"]
    for changed in [{"household_size": 9}, {"household_size": 2.5}, {"monthly_gross": -1}]:
        assert run_screen(RULE, {**FACTS, **changed})["status"] == "no_match"
    missing = {k: v for k, v in FACTS.items() if k != "monthly_gross"}
    assert evaluate(RULE, missing)["status"] == "missing"
    with pytest.raises(ValueError):
        run_screen(RULE, missing)
