"""Run the importable SNAP example through the FEEL evaluator and hosted routes."""

from pathlib import Path

import pytest
import yaml

from asklit.hosted.rules import DecisionRule, evaluate


WORKSPACE = Path(__file__).resolve().parents[2] / "examples/ma-snap-feel-2026-10.yaml"
SIMPLE = WORKSPACE.with_name("ma-snap-simple-2026-10.yaml")
ZERO = dict(
    household_size=2, older_or_disabled=False, homeless=False, utilities="nonheating",
    earned=0, earned_period="monthly", other=0, other_period="monthly",
    child_support=0, dependent_care=0, rent=0, medical=0,
)
MIXED = {**ZERO, "earned": 1516.70, "other": 350, "child_support": 50, "dependent_care": 80, "rent": 500}


def load_rule(path):
    read = yaml.safe_load(path.read_text())["asklit_workspace"]["app_config"]
    return DecisionRule.model_validate(read["hosted_decision_rules"][0]).model_dump()


@pytest.fixture(scope="module")
def rule():
    return load_rule(WORKSPACE)


@pytest.fixture(scope="module")
def simple():
    return load_rule(SIMPLE)


@pytest.mark.parametrize("wages", [0, 1232, 1233, 2000, 3000, 3606, 3607, 3608])
def test_simple_matches_full_scenario(simple, rule, wages):
    short = evaluate(simple, {"fits_example": True, "wages": wages})
    full, values = calculate(rule, earned=wages, rent=1600)
    assert short["answer"].split()[0] == full["answer"].split()[0]
    assert short["calculated"][-1]["value"] == values["estimated_benefit"]
    if wages < 3607:
        assert values["shelter_deduction"] == 769
        assert short["calculated"][-2]["value"] == values["net_income"]
        assert f"${values['estimated_benefit']} per month" in short["answer"]


@pytest.mark.parametrize("fits, wages", [(False, 2000), (False, 5000), (True, -1), (True, 2000.01)])
def test_simple_explains_limits(simple, fits, wages):
    result = evaluate(simple, {"fits_example": fits, "wages": wages})
    assert result["answer"].startswith("Undetermined")
    assert result["calculated"][-1]["value"] == 0
    assert "per month" not in result["answer"]


def calculate(rule, **facts):
    result = evaluate(rule, {**ZERO, **facts})
    assert "calculated" in result, result
    return result, {field["key"]: item["value"] for field, item in
                    zip(rule["computed_facts"], result["calculated"], strict=True)}


@pytest.mark.parametrize("facts, net, amount", [
    (MIXED, 751, 336),
    ({**MIXED, "rent": 1500}, 448, 427),
    ({"other": 3606.49}, 3389, 25),
    ({"other": 1367.01}, 1150, 217),  # Round income first (106 CMR 364.500).
    ({"other": 1367.50}, 1151, 216),
    ({"other": 1368}, 1151, 216),  # Round the contribution up (7 CFR 273.10).
    # Six households previously outside the example, plus telephone-only costs.
    ({"other": 1500, "rent": 400, "household_size": 1}, 950, 25),
    ({"other": 1500, "rent": 400, "household_size": 3}, 950, 523),
    ({"other": 1500, "rent": 400, "utilities": "Heating"}, 580, 388),
    ({"other": 1500, "rent": 400, "utilities": "none"}, 1283, 177),
    ({"other": 1500, "rent": 600, "utilities": "phone"}, 1259, 184),
    ({"other": 1500, "rent": 400, "older_or_disabled": True, "medical": 100}, 717, 346),
    ({"other": 1500, "homeless": True, "utilities": "none"}, 1077, 238),
])
def test_estimates(rule, facts, net, amount):
    result, values = calculate(rule, **facts)
    assert values["net_income"] == net
    assert type(values["estimated_benefit"]) is int
    assert values["estimated_benefit"] == amount
    assert f"${amount} per month" in result["answer"]


@pytest.mark.parametrize("size, limit, maximum, deduction", [
    (1, 2660, 306, 217), (2, 3607, 562, 217), (3, 4553, 808, 217),
    (4, 5500, 1023, 229), (5, 6447, 1217, 268), (6, 7393, 1463, 308),
    (7, 8340, 1616, 308), (8, 9287, 1841, 308), (9, 10234, 2066, 308),
    (18, 18757, 3887, 308),
])
def test_household_schedule(rule, size, limit, maximum, deduction):
    _, values = calculate(rule, household_size=size)
    assert values["gross_limit"] == limit
    assert values["estimated_benefit"] == maximum
    assert values["standard_deduction"] == deduction


def test_income_periods_and_deductions(rule):
    _, values = calculate(rule, earned=500, earned_period="Weekly", other=100, other_period="biweekly")
    assert values["monthly_earned"] == 2167
    assert values["monthly_other"] == 217
    assert values["gross_income"] == 2384
    for cost, deduction in [(35, 0), (36, 155), (190, 155), (200, 165)]:
        _, values = calculate(rule, older_or_disabled=True, medical=cost, rent=2000, other=2000)
        assert values["medical_deduction"] == deduction
        assert values["shelter_deduction"] > 769
    _, values = calculate(rule, homeless=True, other=1500, rent=1500)
    assert values["shelter_deduction"] == 769


@pytest.mark.parametrize("changes, reason", [
    ({"household_size": 1.5}, "household"),
    ({"household_size": 0}, "household"),
    ({"medical": 50}, "household"),
    ({"earned": -1}, "amounts"),
    ({"rent": 1.001}, "amounts"),
    ({"child_support": 0.01}, "support"),
    ({"other_period": "sometimes"}, "periods"),
    ({"utilities": "unknown"}, "utilities"),
    ({"other": 3606.50}, "boundary"),
    ({"other": 3607}, "boundary"),
    ({"other": 3608}, "above"),
    ({"other": 3608, "older_or_disabled": True}, "assets"),
    ({"household_size": 3, "other": 4500}, "estimate"),  # no positive allotment
])
def test_abstains_without_an_estimated_amount(rule, changes, reason):
    result, values = calculate(rule, **changes)
    assert values["screening"] == reason
    assert result["answer"].startswith("Ineligible" if reason == "above" else "Undetermined")
    assert values["estimated_benefit"] == 0
    assert "$0 per month" not in result["answer"]


@pytest.mark.parametrize("workspace, key, facts, amount", [
    (WORKSPACE, "ma_snap_feel", MIXED, 336),
    (SIMPLE, "ma_snap_simple", {"fits_example": True, "wages": 2000}, 377),
])
def test_import_test_publish_and_run_anonymously(hosted, workspace, key, facts, amount):
    _, _, _, client, as_user, calls = hosted
    as_user("alice")
    bot = client.post("/api/bots", json={"org_id": "school", "title": "Empty"}).json()
    url = f"/api/bots/{bot['id']}"
    imported = client.post(url + "/workspace", json={
        "version": bot["version"], "yaml": workspace.read_text(),
    })
    imported.raise_for_status()
    bot = imported.json()["bot"]
    test = client.post(url + "/rules/test", json={"rule": bot["config"]["rules"][0], "facts": facts})
    test.raise_for_status()
    assert test.json()["calculated"][-1]["value"] == amount
    assert f"${amount} per month" in test.json()["answer"]
    client.post(url + "/publish", json={"version": bot["version"]}).raise_for_status()

    client.cookies.clear()
    public = f"/api/public/bots/{bot['id']}"
    details = client.get(public)
    details.raise_for_status()
    body = {"action": "run", "confirmed": True, "key": key,
            "snapshot": details.json()["rule_snapshot"], "facts": facts}
    assert "ceiling(" not in details.text
    assert {field["key"] for field in details.json()["rule_checks"][0]["fields"]} == set(facts)
    assert client.post(public + "/rule-check", json={**body, "confirmed": False}).status_code == 422
    assert client.post(public + "/rule-check", json={**body, "facts": {**facts, "estimated_benefit": 562}}).status_code == 422
    assert client.post(public + "/rule-check", json={**body, "facts": {**facts, next(iter(facts)): None}}).status_code == 422
    result = client.post(public + "/rule-check", json=body)
    result.raise_for_status()
    assert result.json()["answer"] == test.json()["answer"]
    assert not calls


def test_rule_examples_copy_only_the_table(hosted, rule, simple):
    _, _, _, client, as_user, calls = hosted
    assert client.get("/api/rules/examples").status_code == 401
    as_user("alice")
    examples = client.get("/api/rules/examples").json()
    assert [r["key"] for r in examples] == [
        "library_loans", "ma_93a_multiple_damages", "ma_snap_simple", "ma_snap_feel",
    ]
    assert examples[-2:] == [simple, rule]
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


@pytest.mark.parametrize("utilities, amount", [
    ("Heating", 945), ("nonheating", 575), ("phone", 66), ("none", 0), ("unknown", -1),
])
def test_utility_lookup(rule, utilities, amount):
    result, values = calculate(rule, utilities=utilities)
    assert values["utility_allowance"] == amount
    if amount < 0:
        assert result["answer"].startswith("Undetermined")
    else:
        assert values["estimated_benefit"] == 562
