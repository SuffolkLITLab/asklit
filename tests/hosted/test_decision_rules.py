import json

import pytest
from pydantic import ValidationError

from asklit.hosted.contributors import DEFAULT_ID, contributor_workspace
from asklit.hosted.models import Membership
from asklit.hosted.rules import DecisionRule, UNKNOWN, direct_screen_fact, evaluate, general_chat_answer, parse_fact, run_screen


def sample(answer="You may qualify for this example program."):
    return {
        "key": "example_screen",
        "title": "Example screening",
        "description": "Screen the fictional program based on gross pay and payment period.",
        "fields": [
            {"key": "pay", "label": "Gross pay", "type": "number", "question": "How much do you earn before taxes?"},
            {"key": "period", "label": "Pay period", "type": "text", "question": "Is that weekly or monthly?"},
        ],
        "rows": [
            {
                "conditions": [
                    {"field": "period", "op": "not_equals", "value": "weekly"},
                    {"field": "pay", "op": "less_than_or_equal", "value": 1500},
                ],
                "answer": answer,
            }
        ],
        "fallback": "This example table did not find a match. Ask about other options.",
    }


def create(client, org="school"):
    response = client.post("/api/bots", json={"org_id": org, "title": "Rules demo"})
    assert response.status_code == 200, response.text
    return response.json()


def save(client, bot, rule):
    response = client.put(
        f"/api/bots/{bot['id']}", json={"config": {**bot["config"], "rules": [rule]}, "version": bot["version"]},
    )
    assert response.status_code == 200, response.text
    return response.json()


def library(bot):
    return f"/api/bots/{bot['id']}/rules/library"


def test_required_fields_and_first_hit():
    rule = sample()
    assert evaluate(rule, {"pay": 600})["status"] == "missing"
    assert evaluate(rule, {"pay": True, "period": "monthly"})["status"] == "missing"
    assert evaluate(rule, {"pay": 1500, "period": " Monthly "})["row"] == 1
    assert evaluate(rule, {"pay": 1500.01, "period": "monthly"})["status"] == "no_match"
    assert evaluate(rule, {"pay": 600, "period": "weekly"})["status"] == "no_match"
    rule["rows"].append({"conditions": [], "answer": "Other"})
    assert evaluate(rule, {"pay": 600, "period": "monthly"})["row"] == 1
    assert evaluate(rule, {"pay": 600, "period": "weekly"})["row"] == 2


def test_invalid_condition_and_wrong_types():
    rule = sample()
    rule["rows"][0]["conditions"][0]["op"] = "less_than"
    with pytest.raises(ValidationError):
        DecisionRule.model_validate(rule)
    rule = sample()
    rule["rows"][0]["conditions"][1]["value"] = True
    with pytest.raises(ValidationError):
        DecisionRule.model_validate(rule)


def test_only_verbatim_user_facts_and_invalid_chat_routing():
    for text in ["I earn 1600 monthly.", "I earn 600.50 monthly.", "600–800", "Monthly."]:
        assert parse_fact("600", "number", [text]) is None
    rule = sample()
    assert general_chat_answer('{"rule":"other"}', [rule]) == UNKNOWN
    assert general_chat_answer("Not valid JSON.", [rule]) == UNKNOWN
    assert general_chat_answer('{"answer":"Hello"}', [rule]) == "Hello"
    answer = general_chat_answer('{"rule":"example_screen"}', [rule])
    assert "Tools and rules" in answer
    assert rule["rows"][0]["answer"] not in answer


def test_library_authorization_and_revision_snapshots(hosted):
    _, store, _, c, as_user, _ = hosted
    alice = as_user("alice")
    rule = sample()
    origin = save(alice, create(alice), rule)
    body = {"version": origin["version"], "key": rule["key"]}
    assert c.get(library(origin)).json() == {"can_publish": False, "rules": []}
    assert c.post(library(origin), json=body).status_code == 404
    as_user("owner")
    assert c.post(library(origin), json={**body, "version": 1}).status_code == 409
    assert c.post(library(origin), json=body, headers={"X-CSRF-Token": "invalid"}).status_code == 403
    assert c.post(library(origin), json=body).json() == {"can_publish": True, "rules": [rule]}

    as_user("bob")
    second = create(c)
    assert c.get(library(origin)).status_code == 404
    second = save(c, second, c.get(library(second)).json()["rules"][0])
    pub = c.post(f"/api/bots/{second['id']}/publish", json={"version": second["version"]})
    assert pub.status_code == 200, pub.text

    as_user("owner")
    origin = save(c, origin, sample("Updated rule"))
    assert c.post(library(origin), json={**body, "version": origin["version"]}).status_code == 200
    as_user("bob")
    assert c.get(library(second)).json()["rules"] == [sample("Updated rule")]
    assert c.get(f"/api/bots/{second['id']}").json()["config"]["rules"] == [rule]
    assert "rules" not in c.get(f"/api/public/bots/{second['id']}").json()
    with store.transaction() as db:
        from asklit.hosted.models import Revision
        assert db.get(Revision, pub.json()["revision_id"]).config["rules"] == [rule]

    as_user("outsider")
    assert c.get(library(second)).status_code == 404
    assert c.post(library(second), json=body).status_code == 404
    assert c.get(library(create(c, "other"))).json()["rules"] == []

    # Reject publishing even if the default workspace has an admin.
    with store.transaction() as db:
        contributor_workspace(db)
        db.add(Membership(org_id=DEFAULT_ID, user_id="owner", role="owner"))
    as_user("owner")
    default_bot = save(c, create(c, DEFAULT_ID), rule)
    assert c.get(library(default_bot)).json() == {"can_publish": False, "rules": []}
    assert c.post(library(default_bot), json={**body, "version": default_bot["version"]}).status_code == 403
    test = c.post(f"/api/bots/{default_bot['id']}/rules/test", json={"rule": rule, "facts": {"pay": 600}})
    assert test.status_code == 200 and test.json()["status"] == "missing"


def test_guided_check_stays_on_the_saved_rule_and_never_uses_model_for_results(hosted):
    _, _, runtime, c, as_user, _ = hosted
    as_user("alice")
    rule = sample()
    bot = save(c, create(c), rule)
    base = f"/api/bots/{bot['id']}"
    preview = base + "/rule-check"
    assert c.post(base + "/export").status_code == 422
    pub = c.post(base + "/publish", json={"version": bot["version"]})
    assert pub.status_code == 200, pub.text
    public = f"/api/public/bots/{bot['id']}"
    metadata = c.get(public).json()
    assert metadata["rule_checks"] == [{
        "key": rule["key"], "title": rule["title"], "fields": rule["fields"],
    }]
    assert rule["rows"][0]["answer"] not in json.dumps(metadata)
    c = as_user("outsider")
    assert c.post(preview, json={"action": "run", "key": rule["key"],
        "snapshot": str(bot["version"]), "confirmed": True, "facts": {}}).status_code == 404

    mode = {"raw": '{"facts":{"pay":"600"}}'}
    calls = []
    def completion(messages, preset):
        calls.append(messages)
        assert rule["rows"][0]["answer"] not in json.dumps(messages)
        return mode["raw"]
    runtime.completion = completion
    body = {"key": rule["key"], "snapshot": metadata["rule_snapshot"]}
    path = public + "/rule-check"
    initial = {**body, "action":"suggest", "description":"I earn $600."}
    result = c.post(path, json=initial)
    assert result.status_code == 200 and result.json() == {"facts":{"pay":600}}
    for text in ("It is not $600, it is $2000 monthly.", "Between $600 to $800.", "I earn $1600."):
        result = c.post(path, json={**initial, "description":text})
        assert result.status_code == 200 and result.json() == {"facts":{}}

    # The ordinary-answer response that previously escaped into a screening result
    # is not an accepted extraction and cannot replace a fixed table result.
    mode["raw"] = '{"answer":"You definitely qualify."}'
    assert c.post(path, json=initial).json() == {"facts":{}}
    previous_calls = len(calls)
    run = {**body, "action":"run", "confirmed":True, "facts":{"pay":1500, "period":"monthly"}}
    assert c.post(path, json={**run, "confirmed":False}).status_code == 422
    assert c.post(path, json={**run, "facts":{"pay":1500}}).status_code == 422
    assert c.post(path, json={**run, "facts":{"pay":True, "period":"monthly"}}).status_code == 422
    assert c.post(path, json={**run, "snapshot":"stale"}).status_code == 409
    assert c.post(path, json={**run, "key":"other"}).status_code == 404
    matched = c.post(path, json=run).json()
    assert matched["status"] == "matched"
    assert matched["answer"] == rule["rows"][0]["answer"]
    assert matched["rule"] == {
        "title": "Example screening", "kind": "matched",
        "groups": [[
            {"label": "Pay period", "op": "not_equals", "value": "weekly"},
            {"label": "Gross pay", "op": "less_than_or_equal", "value": 1500},
        ]],
    }
    assert c.post(path, json={**run, "facts":{"pay":1501, "period":"monthly"}}).json()["answer"] == rule["fallback"]
    assert len(calls) == previous_calls

    c = as_user("alice")
    assert c.post(preview, json={**run, "snapshot":str(bot["version"])}).json()["answer"] == rule["rows"][0]["answer"]
    assert c.post(preview, json={**run, "snapshot":str(bot["version"])},
                  headers={"X-CSRF-Token":"bad"}).status_code == 403
    assert len(calls) == previous_calls

    mode["raw"] = '{"rule":"example_screen"}'
    conversation = c.post(public + "/conversations", json={"profile":"default"}).json()
    response = c.post(
        f"/api/public/conversations/{conversation['id']}/messages",
        json={"message":"Do I qualify?", "request_id":"1"},
        headers={"Authorization":"Bearer " + conversation["token"]},
    )
    assert response.status_code == 200
    assert response.json()["answer"] == rule["fields"][0]["question"]


def test_workspace_round_trip(hosted):
    _, _, _, c, as_user, _ = hosted
    rule = sample()
    as_user("alice")
    bot = create(c)
    bot["config"]["built_in_checks"] = ["federal_poverty_guideline"]
    bot = save(c, bot, rule)
    download = c.get(f"/api/bots/{bot['id']}/workspace")
    assert download.status_code == 200
    other = create(c)
    response = c.post(f"/api/bots/{other['id']}/workspace", json={"version": other["version"], "yaml": download.text})
    assert response.status_code == 200, response.text
    config = response.json()["bot"]["config"]
    assert config["rules"] == [rule]
    assert config["built_in_checks"] == ["federal_poverty_guideline"]


def test_plain_language_add_and_edit_are_author_only_and_never_save(hosted):
    _, _, runtime, client, as_user, _ = hosted
    alice = as_user("alice")
    rule = sample("Fixed answer that must not be sent to the model.")
    bot = save(alice, create(alice), rule)
    path = f"/api/bots/{bot['id']}/rules/draft-row"
    inputs = {"description": "At most 1800 gross pay, paid monthly", "fields": rule["fields"]}
    conditions = [
        {"field": "pay", "op": "less_than_or_equal", "value": 1800},
        {"field": "period", "op": "equals", "value": "monthly"},
    ]
    seen = []

    def completion(messages, preset):
        assert preset == "default"
        assert rule["rows"][0]["answer"] not in json.dumps(messages)
        seen.append(json.loads(messages[-1]["content"]))
        return json.dumps({"status": "draft", "conditions": conditions})

    runtime.completion = completion
    assert as_user("outsider").post(path, json=inputs).status_code == 404
    assert as_user("alice").post(path, json=inputs, headers={"X-CSRF-Token": "bad"}).status_code == 403
    assert not seen
    assert alice.post(path, json=inputs).json() == {"status": "draft", "conditions": conditions}
    edit = {**inputs, "description": "Change the threshold to 1800", "current_conditions": rule["rows"][0]["conditions"]}
    assert alice.post(path, json=edit).json()["conditions"] == conditions
    assert seen[0]["current_conditions"] == []
    assert seen[1]["current_conditions"] == rule["rows"][0]["conditions"]
    stored = alice.get(f"/api/bots/{bot['id']}").json()
    assert stored["version"] == bot["version"]
    assert stored["config"]["rules"] == [rule]


def test_plain_language_rejects_invalid_model_output(hosted):
    _, _, runtime, _, as_user, _ = hosted
    alice = as_user("alice")
    bot = create(alice)
    path = f"/api/bots/{bot['id']}/rules/draft-row"
    inputs = {"description": "Review my rules", "fields": sample()["fields"]}
    for conditions in (
        [],
        [{"field": "imaginary", "op": "equals", "value": 42}],
        [{"field": "pay", "op": "equals", "value": "42"}],
        [{"field": "period", "op": "less_than", "value": "weekly"}],
    ):
        runtime.completion = lambda *_: json.dumps({"status": "draft", "conditions": conditions})
        assert alice.post(path, json=inputs).status_code == 502
    runtime.completion = lambda *_: '{"status":"draft","conditions":[],"answer":"Invented"}'
    assert alice.post(path, json=inputs).status_code == 502
    runtime.completion = lambda *_: '{"status":"clarify","question":"Which amount should I use?"}'
    response = alice.post(path, json=inputs)
    assert response.status_code == 200
    assert response.json() == {"status": "clarify", "question": "Which amount should I use?"}


def test_protected_check_uses_published_revision_and_revocable_access(hosted):
    _, _, runtime, c, as_user, calls = hosted
    as_user("alice")
    rule = sample()
    bot = save(c, create(c), rule)
    base = f"/api/bots/{bot['id']}"
    public = f"/api/public/bots/{bot['id']}"
    assert c.put(base + "/sharing", json={"slug":"rules-test", "access_mode":"password"}).status_code == 200
    password = c.post(base + "/passwords", json={"label":"Test code", "password":"fictional-code"}).json()
    assert c.post(base + "/publish", json={"version":bot["version"]}).status_code == 200
    assert "rule_checks" not in c.get(public).json()
    grant = c.post(public + "/access", json={"password":"fictional-code"}).json()
    token = {"Authorization":"Bearer " + grant["token"]}
    request = {"action":"run", "key":rule["key"], "snapshot":grant["metadata"]["rule_snapshot"],
               "confirmed":True, "facts":{"pay":600, "period":"monthly"}}
    assert c.post(public + "/rule-check", json=request).status_code == 403
    assert c.post(public + "/rule-check", json=request, headers=token).json()["answer"] == rule["rows"][0]["answer"]
    changed = save(c, bot, sample("New fixed answer."))
    assert c.post(public + "/rule-check", json=request, headers=token).json()["answer"] != "New fixed answer."
    assert c.post(base + "/publish", json={"version":changed["version"]}).status_code == 200
    assert c.post(public + "/rule-check", json=request, headers=token).status_code == 409
    assert c.patch(f"{base}/passwords/{password['id']}", json={"enabled":False}).status_code == 200
    assert c.post(public + "/rule-check", json=request, headers=token).status_code == 403
    assert not calls


def test_result_summary_explains_the_actual_first_match_even_when_answers_are_identical():
    rule = sample()
    second = {"conditions":[{"field":"period","op":"equals","value":"Monthly"}],
              "answer":rule["rows"][0]["answer"]}
    rule["rows"].append(second)
    both = {"pay":1500, "period":"monthly"}
    assert len(run_screen(rule, both)["rule"]["groups"][0]) == 2
    rule["rows"].reverse()
    result = run_screen(rule, both)
    assert result["answer"] == second["answer"]
    assert result["rule"]["groups"] == [[{"label":"Pay period","op":"equals","value":"Monthly"}]]
    miss = run_screen(rule, {"pay":1800,"period":"weekly"})
    assert miss["rule"]["kind"] == "default"
    assert len(miss["rule"]["groups"]) == 2
    assert all("answer" not in condition for group in miss["rule"]["groups"] for condition in group)
    rule["rows"].append({"conditions":[], "answer":"General result."})
    catch_all = run_screen(rule, {"pay":1800,"period":"weekly"})
    assert catch_all["rule"]["kind"] == "general"
    assert catch_all["rule"]["groups"] == miss["rule"]["groups"]
    rule["rows"] = [rule["rows"][-1]]
    assert run_screen(rule, both)["rule"] == {"title":rule["title"], "kind":"general", "groups":[]}


def test_spoken_short_answers_are_scoped_and_do_not_guess():
    rule = sample()
    assert direct_screen_fact(rule, "pay", "One thousand five hundred.") == {"pay": 1500}
    assert direct_screen_fact(rule, "pay", "twenty-one") == {"pay": 21}
    assert direct_screen_fact(rule, "pay", "$1,500.50") == {"pay": 1500.5}
    for unclear in ("not six hundred", "six hundred or eight hundred", "six hundred a week",
                    "six hundred to eight hundred", "twenty twenty"):
        assert direct_screen_fact(rule, "pay", unclear) == {}
    assert direct_screen_fact(rule, None, "six hundred") == {}
    assert parse_fact("six hundred", "number", ["I earn six hundred a month."]) == 600


def test_conversation_focus_keeps_plain_language_suggestions_separate_from_execution(hosted):
    _, _, runtime, c, as_user, calls = hosted
    as_user("alice")
    bot = save(c, create(c), sample())
    base = f"/api/bots/{bot['id']}"
    c.post(base + "/publish", json={"version": bot["version"]}).raise_for_status()
    public = f"/api/public/bots/{bot['id']}"
    snapshot = c.get(public).json()["rule_snapshot"]
    body = {"action":"suggest", "key":"example_screen", "snapshot":snapshot, "focus":"pay",
            "description":"six hundred"}
    reply = c.post(public + "/rule-check", json=body)
    assert reply.status_code == 200 and reply.json() == {"facts":{"pay":600}, "direct": True}
    assert not calls
    assert c.post(public + "/rule-check", json={**body, "focus":"other"}).status_code == 422
    def completion(messages, _):
        payload = json.loads(messages[-1]["content"])
        assert payload["focus"] == "period"
        assert "fallback" not in payload
        return '{"facts":{"period":"monthly"}}'
    runtime.completion = completion
    assert c.post(public + "/rule-check", json={**body, "focus":"period",
        "description":"My paycheck is monthly."}).json() == {"facts":{"period":"monthly"}}


def test_chapter_93a_example_import_and_multiple_damages(hosted):
    from pathlib import Path

    _, _, _, client, as_user, calls = hosted
    as_user("alice")
    bot = create(client)
    path = f"/api/bots/{bot['id']}"
    example = Path(__file__).resolve().parents[2] / "examples/ma-93a-multiple-damages.yaml"
    imported = client.post(path + "/workspace", json={"version": bot["version"], "yaml": example.read_text()})
    imported.raise_for_status()
    draft = imported.json()["bot"]
    assert draft["config"]["built_in_checks"] == []
    assert draft["config"]["registered_tools"] == []
    assert [card["key"] for card in draft["rule_checks"]] == ["ma_93a_multiple_damages"]
    for willful, refusal, knowledge, expected in [
        (False, False, False, "ordinary damages"),
        (False, True, False, "ordinary damages"),
        (False, False, True, "ordinary damages"),
        (False, True, True, "Together those findings"),
        (True, False, False, "violation alone"),
        (True, True, False, "violation alone"),
        (True, False, True, "violation alone"),
        (True, True, True, "violation alone"),
    ]:
        result = client.post(path + "/rule-check", json={
            "key": "ma_93a_multiple_damages", "action": "run", "confirmed": True,
            "snapshot": str(draft["version"]), "facts": {
                "willful_or_knowing": willful, "bad_faith_refusal": refusal, "knew_or_had_reason": knowledge,
            },
        })
        result.raise_for_status()
        assert expected in result.json()["answer"]
    assert not calls


def test_full_rule_authoring_model_access_and_review(hosted):
    settings, _, runtime, _, as_user, _ = hosted
    alice = as_user("alice")
    bot = create(alice)
    path = f"/api/bots/{bot['id']}"
    draft = path + "/rules/draft"
    terra = "gpt-6.1-terra"
    settings.models[terra] = dict(settings.models["default"])
    settings.models["private"] = dict(settings.models["default"], hidden=True)
    inputs = {"description": "Compare monthly pay to the limit."}
    rule = sample()
    rule["computed_facts"] = [{"key": "annual", "label": "Annual", "type": "number", "expression": "pay * 12"}]
    seen = []

    def completion(messages, preset):
        seen.append((preset, json.loads(messages[-1]["content"])))
        return json.dumps({"status": "draft", "rule": rule})

    runtime.completion = completion
    assert as_user("outsider").post(draft, json=inputs).status_code == 404
    alice = as_user("alice")
    for name in ["private", "unknown"]:
        assert alice.post(draft, json={**inputs, "model_preset": name}).status_code == 422
    assert not seen
    assert alice.post(draft, json=inputs).json()["rule"] == rule
    assert alice.post(draft, json={**inputs, "model_preset": "default"}).status_code == 200
    settings.models[terra]["hidden"] = True
    assert alice.post(draft, json=inputs).status_code == 200
    assert seen == [(terra, inputs), ("default", inputs), ("default", inputs)]
    stored = alice.get(path).json()
    assert stored["version"] == bot["version"]
    assert not stored["config"]["rules"]
    rule["computed_facts"][0]["expression"] = "pay * ("
    response = alice.post(draft, json=inputs)
    assert response.status_code == 502 and "FEEL" in response.json()["detail"]
    rule["rows"][0]["conditions"][0]["field"] = "missing"
    response = alice.post(draft, json=inputs)
    assert response.status_code == 502 and "validation" in response.json()["detail"]
    runtime.completion = lambda *_: '{"status":"draft","rule":'
    assert "malformed JSON" in alice.post(draft, json=inputs).json()["detail"]
    runtime.completion = lambda *_: '{"status":"clarify","question":"What is the limit?"}'
    assert alice.post(draft, json=inputs).json()["question"] == "What is the limit?"


@pytest.mark.parametrize("route", ["draft", "draft-row"])
def test_rule_drafting_keeps_clarifications_across_turns(hosted, route):
    _, _, runtime, _, as_user, _ = hosted
    alice = as_user("alice")
    bot = create(alice)
    path = f"/api/bots/{bot['id']}/rules/{route}"
    rule = sample()
    inputs = {"description": "Screen by pay."}
    proposal = {"rule": rule}
    if route == "draft-row":
        inputs["fields"] = rule["fields"]
        proposal = {"conditions": rule["rows"][0]["conditions"]}
    seen = []

    def completion(messages, preset):
        data = json.loads(messages[-1]["content"])
        seen.append(data)
        if len(seen) <= 2:
            return json.dumps({"status": "clarify", "question": ["Which period?", "What limit?"][len(seen) - 1]})
        return json.dumps({"status": "draft", **proposal})

    runtime.completion = completion
    replies = []
    for answer in ("Monthly", "1500"):
        result = alice.post(path, json={**inputs, "clarifications": replies}).json()
        replies.append({"question": result["question"], "answer": answer})
    result = alice.post(path, json={**inputs, "clarifications": replies})
    assert result.json() == {"status": "draft", **proposal}
    assert seen[-1]["description"] == inputs["description"]
    assert seen[-1]["clarifications"] == replies
    assert seen[1]["clarifications"] == replies[:1]
    replies[-1]["answer"] = " "
    assert alice.post(path, json={**inputs, "clarifications": replies}).status_code == 422
    assert len(seen) == 3


def test_full_rule_has_separate_metered_output_limit(hosted, monkeypatch):
    import boto3
    from sqlalchemy import select
    from asklit.hosted.models import UsageEvent

    settings, store, runtime, _, as_user, _ = hosted
    alice = as_user("alice")
    bot = create(alice)
    path = f"/api/bots/{bot['id']}/rules/draft"
    preset = settings.models["default"]
    preset.update(provider="bedrock", max_tokens=1500, input_usd_per_million=1, output_usd_per_million=10)
    settings.monthly_ai_budget_usd = 2
    runtime.completion = None
    limits = []

    class Provider:
        def converse(self, **kwargs):
            limit = kwargs["inferenceConfig"]["maxTokens"]
            limits.append(limit)
            return {"output": {"message": {"content": [{"text": '{"status":'}]}},
                    "stopReason": "max_tokens", "usage": {"inputTokens": 15, "outputTokens": limit}}

    monkeypatch.setattr(boto3.session.Session, "client", lambda *args, **kwargs: Provider())
    inputs = {"description": "Draft a complex rule."}
    response = alice.post(path, json=inputs)
    assert response.status_code == 502
    assert "4,000-token output limit" in response.json()["detail"]
    preset["rule_max_tokens"] = 2000
    assert "2,000-token output limit" in alice.post(path, json=inputs).json()["detail"]
    assert limits == [4000, 2000]
    assert preset["max_tokens"] == 1500
    with store.transaction() as db:
        first, second = db.scalars(select(UsageEvent).order_by(UsageEvent.created)).all()
        assert first.status == second.status == "failed"
        assert first.output_tokens == 4000
        assert first.budget_reserved_usd > second.budget_reserved_usd


@pytest.mark.parametrize("repair", ["success", "invalid", "quota"])
def test_rule_field_repair_is_bounded_and_metered(hosted, repair):
    from sqlalchemy import select
    from asklit.hosted.models import UsageEvent

    settings, store, runtime, _, as_user, _ = hosted
    alice = as_user("alice")
    bot = create(alice)
    path = f"/api/bots/{bot['id']}"
    if repair == "quota":
        settings.daily_calls = 1
    calls = []
    inputs = {"description": "Compare monthly pay.", "clarifications": [
        {"question": "What limit?", "answer": "1500"}]}

    def completion(messages, preset):
        calls.append(messages)
        rule = sample()
        if len(calls) == 1 or repair == "invalid":
            rule["fields"][0]["question"] = "long question " * 20
        return json.dumps({"status": "draft", "rule": rule})

    runtime.completion = completion
    result = alice.post(path + "/rules/draft", json=inputs)
    if repair == "quota":
        assert result.status_code == 429
        assert len(calls) == 1
    else:
        assert len(calls) == 2
        assert json.loads(calls[1][1]["content"]) == inputs
        assert calls[1][2]["role"] == "assistant"
        feedback = json.loads(calls[1][-1]["content"])["validation_feedback"]
        assert "Input field 1 question" in feedback and "200 characters" in feedback
        if repair == "success":
            assert result.json()["rule"] == sample()
        else:
            assert result.status_code == 502
            assert "200 characters" in result.json()["detail"]
            assert "long question" not in result.text
    with store.transaction() as db:
        assert len(db.scalars(select(UsageEvent)).all()) == len(calls)
    assert alice.get(path).json()["version"] == bot["version"]


def test_question_discussion_is_scoped_and_excludes_rule_logic(hosted):
    _, store, runtime, client, as_user, _ = hosted
    as_user("alice")
    rule = sample("Private outcome")
    bot = save(client, create(client), rule)
    path = f"/api/bots/{bot['id']}/rule-check"
    sent = []

    def completion(messages, preset):
        sent.append(json.loads(messages[-1]["content"]))
        return "Gross pay is pay before deductions."

    runtime.completion = completion
    body = {"action": "explain", "snapshot": str(bot["version"]), "key": rule["key"],
            "focus": "pay", "question": "What is gross pay?"}
    for changes, expected in [({"snapshot": "old"}, 409), ({"focus": "unknown"}, 422),
                              ({"facts": {"pay": 2000}}, 422), ({"key": "missing"}, 404)]:
        assert client.post(path, json={**body, **changes}).status_code == expected
    assert not sent
    first = client.post(path, json=body).json()
    assert first == {"explanation": "Gross pay is pay before deductions."}
    history = [{"question": body["question"], **first}]
    follow = {**body, "history": history, "question": "Even taxes?"}
    assert client.post(path, json=follow).json() == first
    assert sent[-1]["history"] == history
    assert sent[-1]["field"]["question"] == rule["fields"][0]["question"]
    assert "Private outcome" not in json.dumps(sent) and "1500" not in json.dumps(sent)
    assert client.post(path, json={**follow, "history": history * 5}).status_code == 422
    from sqlalchemy import select
    from asklit.hosted.models import UsageEvent
    with store.transaction() as db:
        assert db.scalars(select(UsageEvent.purpose)).all() == ["rule_field_explanation"] * 2


def test_explanations_keep_the_hosted_provider_and_region(hosted):
    from asklit.hosted.screening import explanation_preset

    settings = hosted[0]
    settings.models["gpt-6.1-terra"] = {"model": "terra", "provider": "bedrock"}
    assert explanation_preset(settings, "default") == "default"
    settings.models["default"].update(provider="bedrock", region="us-west-2")
    assert explanation_preset(settings, "default") == "default"
    settings.models["default"]["region"] = "us-east-1"
    assert explanation_preset(settings, "default") == "gpt-6.1-terra"


def test_library_lookup_example(hosted):
    from pathlib import Path

    _, _, _, client, as_user, calls = hosted
    as_user("alice")
    bot = create(client)
    path = f"/api/bots/{bot['id']}"
    example = Path(__file__).resolve().parents[2] / "examples/library-loans.yaml"
    imported = client.post(path + "/workspace", json={"version": bot["version"], "yaml": example.read_text()})
    imported.raise_for_status()
    rule, = imported.json()["bot"]["config"]["rules"]
    assert rule == client.get("/api/rules/examples").json()[0]

    def test_item(item):
        result = client.post(path + "/rules/test", json={"rule": rule, "facts": {"item_type": item}})
        result.raise_for_status()
        return result.json()["answer"]

    for item, days in [("book", 21), ("magazine", 14), ("DVD", 7)]:
        assert test_item(item) == f"You can borrow this item for {days} days."
    assert test_item("map") == rule["fallback"]
    rule["lookup_tables"][0]["rows"][2]["value"] = 10
    assert test_item("DVD") == "You can borrow this item for 10 days."
    assert not calls
