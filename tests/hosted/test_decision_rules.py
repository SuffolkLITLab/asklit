import json

import pytest
from pydantic import ValidationError

from asklit.hosted.contributors import DEFAULT_ID, contributor_workspace
from asklit.hosted.models import Membership
from asklit.hosted.rules import DecisionRule, UNKNOWN, evaluate, invocation_answer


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


def test_only_verbatim_user_facts_and_invalid_invocations():
    rule = sample()
    raw = json.dumps({"rule": rule["key"], "facts": {"pay": "600", "period": "monthly"}})
    for question in ["I earn 1600 monthly.", "I earn 600.50 monthly.", "Monthly."]:
        assert invocation_answer(raw, [rule], question, []) == "How much do you earn before taxes?"
    assert invocation_answer(raw, [rule], "Monthly.", [{"role": "assistant", "content": "Is it 600?"}]) == "How much do you earn before taxes?"
    history = [{"role": "user", "content": "I earn $600."}]
    recap = invocation_answer(raw, [rule], "Monthly.", history)
    assert recap.startswith("For Example screening, I have:")
    assert invocation_answer(raw, [rule], "yes", history + [
        {"role": "user", "content": "Monthly."}, {"role": "assistant", "content": recap},
    ]) == rule["rows"][0]["answer"]
    assert invocation_answer('{"rule":"other","facts":{}}', [rule], "Hi", []) == UNKNOWN
    assert invocation_answer("Not an invocation.", [rule], "Hi", []) == UNKNOWN
    assert invocation_answer('{"answer":"Hello"}', [rule], "Hi", []) == "Hello"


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


def test_preview_and_public_conversation_run_the_saved_rule(hosted):
    _, _, runtime, c, as_user, _ = hosted
    rule = sample()
    calls = []

    def selected_tool(messages, preset):
        calls.append(messages)
        assert "Decision-rule protocol" in messages[0]["content"]
        assert rule["rows"][0]["answer"] not in messages[0]["content"]
        facts = {"pay": "600"}
        if messages[-1]["content"] in {"Monthly.", "Yes."}:
            facts["period"] = "Monthly"
        return json.dumps({"rule": rule["key"], "facts": facts})

    runtime.completion = selected_tool
    as_user("alice")
    bot = save(c, create(c), rule)
    base = f"/api/bots/{bot['id']}"
    preview = c.post(base + "/preview", json={"message": "I earn $600.", "profile": "default"})
    assert preview.status_code == 200, preview.text
    assert preview.json()["answer"] == "Is that weekly or monthly?"
    assert c.post(base + "/export").status_code == 422
    pub = c.post(base + "/publish", json={"version": bot["version"]})
    assert pub.status_code == 200, pub.text
    public = f"/api/public/bots/{bot['id']}"
    conversation = c.post(public + "/conversations", json={"profile": "default"}).json()
    url = f"/api/public/conversations/{conversation['id']}/messages"
    headers = {"Authorization": "Bearer " + conversation["token"]}
    first = c.post(url, json={"message": "I earn $600.", "request_id": "1"}, headers=headers)
    assert first.status_code == 200 and first.json()["answer"] == "Is that weekly or monthly?", first.text
    second = c.post(url, json={"message": "Monthly.", "request_id": "2"}, headers=headers)
    assert second.status_code == 200, second.text
    assert "Pay period: Monthly" in second.json()["answer"]
    assert rule["rows"][0]["answer"] not in second.json()["answer"]
    third = c.post(url, json={"message": "Yes.", "request_id": "3"}, headers=headers)
    assert third.status_code == 200, third.text
    assert third.json()["answer"] == rule["rows"][0]["answer"]
    assert len(calls) == 4


def test_workspace_round_trip(hosted):
    _, _, _, c, as_user, _ = hosted
    rule = sample()
    as_user("alice")
    bot = save(c, create(c), rule)
    download = c.get(f"/api/bots/{bot['id']}/workspace")
    assert download.status_code == 200
    other = create(c)
    response = c.post(f"/api/bots/{other['id']}/workspace", json={"version": other["version"], "yaml": download.text})
    assert response.status_code == 200, response.text
    assert response.json()["bot"]["config"]["rules"] == [rule]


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
