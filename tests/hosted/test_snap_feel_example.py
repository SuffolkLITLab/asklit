"""Run the importable SNAP pilot through the real FEEL evaluator and hosted routes."""

from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from asklit.hosted.rules import DecisionRule, evaluate
from snap_reference import snap_estimate


WORKSPACE = Path(__file__).resolve().parents[2] / "examples/ma-snap-feel-2026-10.yaml"
MIXED = dict(
    standard_case=True, monthly_earned=1516.70, monthly_other=350, child_support=50, dependent_care=80, rent=500,
)
ZERO = {key: (0 if key != "standard_case" else True) for key in MIXED}


@pytest.fixture(scope="module")
def rule():
    read = yaml.safe_load(WORKSPACE.read_text())["asklit_workspace"]["app_config"]
    return DecisionRule.model_validate(read["hosted_decision_rules"][0]).model_dump()


def python_estimate(facts):
    def amount(key):
        return Decimal(str(facts[key]))

    return snap_estimate(dict(
        ma=True, older_or_disabled=False, ipv=False, homeless_deduction=False,
        household_size=2, utilities="nonheating",
        monthly_earned=amount("monthly_earned"), monthly_unearned=amount("monthly_other"),
        monthly_child_support_paid=facts["child_support"],
        monthly_dependent_care=facts["dependent_care"], monthly_shelter=facts["rent"],
    ))


@pytest.mark.parametrize("facts, amount, net", [
    (MIXED, 337, 749.54),  # MLRI workbook raw $337.138; round the contribution upward.
    (ZERO, 562, 0),
    ({**MIXED, "rent": 1500}, 427, 447.36),  # capped shelter deduction
    ({**ZERO, "monthly_other": 3607}, 25, 3390),
    ({**ZERO, "monthly_other": 1367}, 217, 1150),  # 30% already a whole dollar
    ({**ZERO, "monthly_other": 1367.01}, 216, 1150.01),
    ({**ZERO, "monthly_earned": 1545.37, "rent": 500}, None, None),
])
def test_feel_matches_decimal_calculator(rule, facts, amount, net):
    result = evaluate(rule, facts)
    assert result["row"] == 5, result
    oracle = python_estimate(facts)
    assert oracle["status"] == "estimate"
    figures = [row["value"] for row in result["calculated"]]
    assert figures[-2] == float(oracle["calculation"]["net_monthly"])
    assert type(figures[-1]) is int
    assert figures[-1] == oracle["monthly_benefit"]
    assert f"${figures[-1]} per month" in result["answer"]
    if amount is not None:
        assert figures[-2:] == [net, amount]


@pytest.mark.parametrize("changes, row", [
    ({"standard_case": False}, 1),
    ({"monthly_earned": -1}, 2),
    ({"rent": 1.001}, 2),
    ({"child_support": 2000}, 3),
    ({"monthly_other": 3607.01}, 4),
])
def test_abstains_without_an_estimated_amount(rule, changes, row):
    result = evaluate(rule, {**ZERO, **changes})
    assert result.get("row") == row, result
    assert result["answer"].startswith("Ineligible" if row == 4 else "Undetermined")
    assert "per month" not in result["answer"] or row == 4
    assert result["calculated"][-1]["value"] == 0
    assert "$0 per month" not in result["answer"]


def test_import_test_publish_and_run_anonymously(hosted):
    _, _, _, client, as_user, calls = hosted
    as_user("alice")
    bot = client.post("/api/bots", json={"org_id": "school", "title": "Empty"}).json()
    url = f"/api/bots/{bot['id']}"
    imported = client.post(url + "/workspace", json={
        "version": bot["version"], "yaml": WORKSPACE.read_text(),
    })
    imported.raise_for_status()
    bot = imported.json()["bot"]
    test = client.post(url + "/rules/test", json={"rule": bot["config"]["rules"][0], "facts": MIXED})
    test.raise_for_status()
    assert test.json()["calculated"][-1]["value"] == 337
    assert "$337 per month" in test.json()["answer"]
    client.post(url + "/publish", json={"version": bot["version"]}).raise_for_status()

    client.cookies.clear()
    public = f"/api/public/bots/{bot['id']}"
    details = client.get(public)
    details.raise_for_status()
    body = {"action": "run", "confirmed": True, "key": "ma_snap_feel",
            "snapshot": details.json()["rule_snapshot"], "facts": MIXED}
    assert "ceiling(" not in details.text
    assert {field["key"] for field in details.json()["rule_checks"][0]["fields"]} == set(MIXED)
    assert client.post(public + "/rule-check", json={**body, "confirmed": False}).status_code == 422
    assert client.post(public + "/rule-check", json={**body, "facts": {**MIXED, "estimated_benefit": 562}}).status_code == 422
    assert client.post(public + "/rule-check", json={**body, "facts": {**MIXED, "monthly_other": None}}).status_code == 422
    result = client.post(public + "/rule-check", json=body)
    result.raise_for_status()
    assert result.json()["answer"] == test.json()["answer"]
    assert not calls


def test_rule_examples_copy_only_the_table(hosted, rule):
    _, _, _, client, as_user, calls = hosted
    assert client.get("/api/rules/examples").status_code == 401
    as_user("alice")
    examples = client.get("/api/rules/examples").json()
    assert [r["key"] for r in examples] == ["ma_93a_multiple_damages", "ma_snap_feel"]
    assert examples[1] == rule
    bot = client.post("/api/bots", json={"org_id": "school", "title": "Existing draft"}).json()
    path = f"/api/bots/{bot['id']}"
    # Earlier drafts saved the upload flag even for AskLits without tools.
    config = {**bot["config"], "rules_enabled": True, "rules": examples, "snap_paystub_suggestions": False}
    response = client.put(path, json={"version": bot["version"], "config": config})
    response.raise_for_status()
    draft = response.json()
    assert draft["config"]["profiles"] == bot["config"]["profiles"]
    assert draft["config"]["built_in_checks"] == []
    assert draft["config"]["rules"] == examples
    assert "snap_paystub_suggestions" not in draft["config"]
    assert client.put(path, json={
        "version": draft["version"], "config": {**config, "built_in_checks": ["massachusetts_snap_estimate"]},
    }).status_code == 422
    assert not calls
