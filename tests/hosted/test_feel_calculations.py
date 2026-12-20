"""Integration coverage using the pinned real FEEL evaluator, not a mock."""

import copy

import pytest

from asklit.hosted.feel_calculations import FeelError, run_feel
from asklit.hosted.rules import DecisionRule, evaluate, run_screen
from test_decision_rules import create, save


def example():
    return {
        "key": "fictional_screen",
        "title": "Fictional screening",
        "description": "A made-up example of a monthly-screen rule.",
        "fields": [
            {"key": "weekly_pay", "label": "Weekly gross pay", "type": "number", "question": "What is your weekly gross pay?"},
            {"key": "other", "label": "Other monthly income", "type": "number", "question": "What is your other monthly income?"},
        ],
        "computed_facts": [
            {"key": "normalized_pay", "label": "Monthly gross pay", "type": "number",
             "expression": "decimal(weekly_pay * 4.333, 2)"},
            {"key": "monthly_total", "label": "Total monthly income", "type": "number",
             "expression": "sum([normalized_pay, other])"},
        ],
        "rows": [
            {"conditions": [{"field": "monthly_total", "op": "less_than_or_equal", "value": 2600}],
             "answer": "You meet the income guideline for this fictional example."}
        ],
        "fallback": "This fictional income guideline did not match.",
    }


def expression(text, result_type="number"):
    return {"key": "derived_value", "label": "Derived value", "type": result_type, "expression": text}


def test_actual_feel_numbers_order_and_explicit_rounding():
    calc = run_feel([expression("decimal(0.1 + 0.2, 2)")], {}, {})
    assert calc == {"derived_value": 0.3}
    rule = DecisionRule.model_validate(example()).model_dump()
    result = run_screen(rule, {"weekly_pay": 600, "other": 0.20})
    assert result["status"] == "matched"
    assert result["calculated"] == [
        {"label": "Monthly gross pay", "value": 2599.8},
        {"label": "Total monthly income", "value": 2600},
    ]
    assert run_screen(rule, {"weekly_pay": 600, "other": .21})["status"] == "no_match"
    assert evaluate(rule, {"weekly_pay": 600})["status"] == "missing"
    with pytest.raises(ValueError, match="unknown answer"):
        run_screen(rule, {"weekly_pay": 600, "other": 100, "monthly_total": 0})


def test_feel_leap_day_supplies_a_date_condition():
    rule = example()
    rule["fields"] = [{"key":"event_date", "label":"Event date", "type":"date", "question":"When?"}]
    rule["computed_facts"] = [expression('event_date + duration("P2Y")', "date")]
    rule["rows"][0]["conditions"] = [{"field":"derived_value", "op":"less_than_or_equal", "value":"2026-02-28"}]
    validated = DecisionRule.model_validate(rule).model_dump()
    result = run_screen(validated, {"event_date": "2024-02-29"})
    assert result["status"] == "matched"
    assert result["calculated"][0]["value"] == "2026-02-28"
    assert evaluate(validated, {"event_date": "2023-02-29"})["status"] == "missing"


@pytest.mark.parametrize("formula", [
    "today()", "now()", "today ()", "today/**/()", "unknown_field + other",
    "monthly_total + 1", "for x in [1, 2] return x", "1e309", "null", "2 ** 1000000",
    'replace("abc", "b", "z")', "constructor", 'get value({x:1},"x")',
])
def test_rejects_out_of_scope_feel_and_unknown_or_forward_references(formula):
    rule = example()
    rule["computed_facts"][0]["expression"] = formula
    with pytest.raises(ValueError):
        DecisionRule.model_validate(rule).validate_calculations()


@pytest.mark.parametrize("formula", ["weekly_pay / 0", '"not a number"', 'if weekly_pay > 0 then "text" else 3'])
def test_runtime_errors_never_fall_through_to_an_answer(formula):
    rule = example()
    rule["computed_facts"][0]["expression"] = formula
    rule = DecisionRule.model_validate(rule).model_dump()
    inputs = {"weekly_pay": 600, "other": 0}
    assert evaluate(rule, inputs)["status"] == "calculation_unavailable"
    public = run_screen(rule, inputs)
    assert public["status"] == "calculation_unavailable"
    assert "Check your answers and try again" in public["answer"]
    assert "issue" not in public
    assert rule["fallback"] not in public["answer"]


def test_formulas_survive_save_export_and_publish_but_are_not_public_metadata(hosted):
    _, _, _, c, as_user, calls = hosted
    as_user("alice")
    rule = example()
    bot = save(c, create(c), copy.deepcopy(rule))
    api = f"/api/bots/{bot['id']}"
    published = f"/api/public/bots/{bot['id']}"
    assert "decimal(weekly_pay * 4.333, 2)" in c.get(api + "/workspace").text
    test = c.post(api + "/rules/test", json={"rule": rule, "facts": {"weekly_pay": 600, "other": 0}})
    assert test.json()["calculated"][-1]["value"] == 2599.8
    c.post(api + "/publish", json={"version": bot["version"]}).raise_for_status()
    metadata = c.get(published).json()
    assert metadata["rule_checks"][0]["fields"] == rule["fields"]
    assert "decimal(" not in str(metadata)
    response = c.post(published + "/rule-check", json={
        "action": "run", "key": rule["key"], "snapshot": metadata["rule_snapshot"],
        "confirmed": True, "facts": {"weekly_pay": 600, "other": 0},
    })
    assert response.status_code == 200, response.text
    assert response.json()["calculated"][-1] == {"label": "Total monthly income", "value": 2599.8}
    assert not calls


def test_rejects_privileged_and_duplicate_field_names():
    rule = example()
    rule["fields"][0]["key"] = "constructor"
    with pytest.raises(ValueError):
        DecisionRule.model_validate(rule).validate_calculations()
    with pytest.raises(FeelError):
        run_feel([expression("1 + 1")], {"constructor":1}, {})


def test_intermediate_failure_is_not_hidden_by_a_comparison_or_if():
    facts = {"a": 1, "b": 0}
    with pytest.raises(FeelError):
        run_feel([expression("a / b = 2", "boolean")], facts, {})
    with pytest.raises(FeelError):
        run_feel([expression("if a / b > 2 then 1 else 0")], facts, {})
    with pytest.raises(FeelError):
        run_feel([expression("if a then 1 else 2")], facts, {})
    assert run_feel([expression("if b = 0 then 0 else a / b")], facts, {}) == {"derived_value": 0}
    assert run_feel([expression("false and (a / b = 1)", "boolean")], facts, {}) == {"derived_value": False}


def test_calculated_dates_outside_the_date_domain_fail_closed():
    with pytest.raises(FeelError):
        run_feel([expression('date("0001-01-01") - duration("P1Y")', "date")], {}, {})


def test_authorize_before_feel_validation_and_validate_once_per_save(hosted, monkeypatch):
    _, _, _, client, as_user, _ = hosted
    as_user("alice")
    bot = create(client)
    path = f"/api/bots/{bot['id']}"
    rule = example()
    payload = {"version": bot["version"], "config": {**bot["config"], "rules": [rule]}}
    trial = {"rule": rule, "facts": {}}
    calls = []

    def track(*args, **kwargs):
        calls.append(kwargs.get("syntax_only"))
        return run_feel(*args, **kwargs)

    monkeypatch.setattr("asklit.hosted.rules.run_feel", track)
    client.cookies.clear()
    for user, status in [(None, 401), ("outsider", 404)]:
        if user:
            as_user(user)
        assert client.put(path, json=payload).status_code == status
        assert client.post(path + "/rules/test", json=trial).status_code == status
    as_user("alice")
    assert client.put(path, json=payload, headers={"x-csrf-token": "bad"}).status_code == 403
    assert calls == []
    response = client.put(path, json=payload)
    response.raise_for_status()
    assert calls == [True]
    payload["version"] = response.json()["version"]
    rule["computed_facts"][0]["expression"] = "unknown_field + 1"
    assert client.put(path, json=payload).status_code == 422
    assert client.post(path + "/rules/test", json=trial).status_code == 422
    assert client.get(path).json()["version"] == payload["version"]


def test_structured_calculations_feed_a_decision_table():
    rule = example()
    rule["computed_facts"] = [
        dict(expression("[weekly_pay, other]", "list"), key="amounts"),
        dict(expression("{total: sum(amounts), first: amounts[1]}", "context"), key="details"),
        dict(expression("[10..100]", "range"), key="limits"),
        expression("(details.total in limits) and (details.first between 1 and 10)", "boolean"),
    ]
    rule["rows"][0]["conditions"] = [{"field": "derived_value", "op": "equals", "value": True}]
    validated = DecisionRule.model_validate(rule)
    validated.validate_calculations()
    assert evaluate(validated.model_dump(), {"weekly_pay": 10, "other": 90})["status"] == "matched"
    assert evaluate(validated.model_dump(), {"weekly_pay": 10, "other": 91})["status"] == "no_match"
    rule["rows"][0]["conditions"][0]["field"] = "details"
    with pytest.raises(ValueError, match="Use this fact in a formula"):
        DecisionRule.model_validate(rule)


def test_temporal_values_retain_their_feel_types_between_calculations():
    calculations = [
        dict(expression('time("09:00:00")', "time"), key="opening"),
        dict(expression('date and time(day_input, opening)', "date_time"), key="start_at"),
        dict(expression('duration("PT90M")', "days_time_duration"), key="length"),
        dict(expression('duration("P1M")', "years_months_duration"), key="period"),
        expression("start_at + length + period", "date_time"),
    ]
    result = run_feel(calculations, {"day_input": "2024-01-31"}, {"day_input": "date"})
    assert result["derived_value"] == "2024-02-29T10:30:00"
    with pytest.raises(FeelError):
        run_feel([expression('duration("P1M")', "days_time_duration")], {}, {})


@pytest.mark.parametrize("formula", [
    "{constructor: 3}", "{item: 3}.prototype", "[1, 2][true]", "x.unknown",
    "contains(\"text\", \"t\").constructor",
])
def test_invalid_paths_and_filters_are_rejected(formula):
    with pytest.raises(FeelError):
        run_feel([expression(formula)], {}, {}, syntax_only=True)


def test_nested_results_are_bounded():
    calculations = [dict(expression("[1, 2, 3]", "list"), key="items")]
    for i in range(6):
        previous = calculations[-1]["key"]
        calculations.append(dict(expression(f"[{previous}, {previous}, {previous}]", "list"), key=f"x{i}"))
    with pytest.raises(FeelError, match="smaller list"):
        run_feel(calculations, {}, {})


def test_text_and_list_functions_and_calendar_components():
    calculations = [
        dict(expression('lower case("Open")', "text"), key="state"),
        dict(expression('distinct values([state, state, "closed"])', "list"), key="states"),
        dict(expression('list contains(states, "open") and starts with(state, "op")', "boolean"),
             key="available"),
        dict(expression('years and months duration(date("2025-01-01"), date("2026-03-01"))',
                        "years_months_duration"), key="interval_value"),
        expression('if available then interval_value.months + count(states) else 0'),
    ]
    assert run_feel(calculations, {}, {})["derived_value"] == 4

def test_answer_variables_use_original_values_and_verified_calculations():
    rule = example()
    rule["rows"][0]["answer"] = "Total ${{monthly_total}} from pay of ${{weekly_pay}} a week."
    rule["fallback"] = "Over the limit at ${{monthly_total}}."
    rule = DecisionRule.model_validate(rule).model_dump()
    assert run_screen(rule, {"weekly_pay": 600.0, "other": .20})["answer"] == "Total $2600 from pay of $600 a week."
    assert run_screen(rule, {"weekly_pay": 600, "other": .21})["answer"] == "Over the limit at $2600.01."


def test_answer_values_are_plain_text_and_substituted_once():
    rule = example()
    rule["fields"] = [{"key": "name", "type": "text", "label": "Name", "question": "Your name?"},
                      {"key": "ready", "type": "boolean", "label": "Ready", "question": "Ready?"}]
    rule["computed_facts"] = []
    rule["rows"] = [{"conditions": [], "answer": "{{name}} · {{ready}}"}]
    values = {"name": "McKay {{ready}}", "ready": False}
    assert run_screen(DecisionRule.model_validate(rule).model_dump(), values)["answer"] == "McKay {{ready}} · No"


@pytest.mark.parametrize("token", ["{{absent}}", "{{weekly_pay + 1}}", "{{other", "{{}}"])
def test_invalid_answer_reference_rejected(token):
    rule = example()
    rule["fallback"] = token
    with pytest.raises(ValueError, match="variable"):
        DecisionRule.model_validate(rule)


def test_fpl_reuses_local_tool_without_external_calls(monkeypatch):
    from asklit.hosted import poverty_guidelines

    calls = []
    lookup = poverty_guidelines.poverty_guideline

    def track(year, state, size):
        calls.append((year, state, size))
        return lookup(year, state, size)

    monkeypatch.setattr(poverty_guidelines, "poverty_guideline", track)
    monkeypatch.setattr(poverty_guidelines, "current_year", lambda: 2026)
    monkeypatch.setattr(poverty_guidelines, "_fetch_api", lambda url: pytest.fail("unexpected HHS request"))
    formulas = [
        {**expression("adults + 1"), "key": "size"},
        {**expression("fpl(size)"), "key": "annual"},
        expression('if annual = fpl(size) then fpl(size, 2026, area) else 0'),
    ]
    facts = {"adults": 1, "area": "Alaska"}
    assert run_feel(formulas, facts, {}, syntax_only=True) == {}
    assert not calls
    assert run_feel(formulas, facts, {}) == {"size": 2, "annual": 21640, "derived_value": 27050}
    assert calls == [(2026, poverty_guidelines.DEFAULT_AREA, 2), (2026, "Alaska", 2)]


def test_fpl_pinned_year_and_conditional_evaluation(monkeypatch):
    monkeypatch.setattr("asklit.hosted.poverty_guidelines.current_year", lambda: 2027)
    formula = 'if fpl(9, 2026, "HI") = 70600 then fpl(2, 2026) else fpl(0)'
    assert run_feel([expression(formula)], {}, {})["derived_value"] == 21640
    with pytest.raises(FeelError, match="2026") as error:
        run_feel([expression("fpl(2)")], {}, {})
    assert error.value.key == "derived_value"
    assert run_feel([expression("fpl + 1")], {"fpl": 99}, {})["derived_value"] == 100


@pytest.mark.parametrize("formula", [
    "fpl()", 'fpl(1, 2026, "CA", 2)', "fpl", "fpl(0)", "fpl(2.5)",
    'fpl(1, 2026, "Guam")', 'fpl(1, "2026")', "fpl(true)", "fpl(1, 2026, 1)",
    "fpl(1, 2026) + fpl(2, 2026) + fpl(3, 2026) + fpl(4, 2026) + fpl(5, 2026)",
])
def test_fpl_rejects_invalid_or_excessive_requests(formula):
    with pytest.raises(FeelError):
        run_feel([expression(formula)], {}, {})


def test_rule_lookup_tables_survive_publishing_and_stay_private(hosted):
    _, _, _, client, as_user, _ = hosted
    as_user("alice")
    rule = example()
    rule["lookup_tables"] = [{"key": "fees", "rows": [
        {"match": "0", "value": 0}, {"match": "2", "value": 49.5},
    ]}]
    rule["computed_facts"][0]["expression"] = 'lookup("fees", weekly_pay)'
    bot = save(client, create(client), rule)
    path = f"/api/bots/{bot['id']}"
    assert "lookup_tables" in client.get(path + "/workspace").text
    client.post(path + "/publish", json={"version": bot["version"]}).raise_for_status()
    public = f"/api/public/bots/{bot['id']}"
    details = client.get(public).json()
    assert "lookup_tables" not in str(details)
    body = {"action": "run", "confirmed": True, "snapshot": details["rule_snapshot"], "key": rule["key"]}
    for num, amount in [(0, 0), (2, 49.5), (3, None)]:
        result = client.post(public + "/rule-check", json={
            **body, "facts": {"weekly_pay": num, "other": 0},
        }).json()
        if amount is None:
            assert result["status"] == "calculation_unavailable"
            assert "issue" not in result
        else:
            assert result["calculated"][-1]["value"] == amount


def test_lookup_table_text_result_defaults_and_literal_names():
    tables = [{"key": "labels", "rows": [{"match": "a", "value": "First"}]}]
    formula = expression('lookup("labels", lower case(code), "Other")', "text")
    for code, expected in [("A", "First"), ("B", "Other")]:
        assert run_feel([formula], {"code": code}, {}, tables=tables)["derived_value"] == expected
    for text in ['lookup(code, "a")', 'lookup("absent", code)', 'lookup("labels")']:
        with pytest.raises(FeelError):
            run_feel([expression(text)], {"code": "labels"}, {}, tables=tables, syntax_only=True)


def test_lookup_table_keys_and_result_types_are_unambiguous():
    table = {"key": "cost", "rows": [{"match": "a", "value": 23}]}
    for other in [{"match": " a ", "value": 45}, {"match": "b", "value": "text"}]:
        with pytest.raises(ValueError):
            DecisionRule.model_validate({**example(), "lookup_tables": [
                {**table, "rows": [*table["rows"], other]},
            ]})
    with pytest.raises(ValueError):
        DecisionRule.model_validate({**example(), "lookup_tables": [table, table]})
