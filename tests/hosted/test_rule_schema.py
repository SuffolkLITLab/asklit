"""Provider requests for structured rule drafting."""

import json
import re
import sys
from types import SimpleNamespace

import pytest
from test_decision_rules import create, sample

from asklit.hosted.rules import draft_schema
from asklit.hosted.runtime import supports_draft_schema


@pytest.mark.parametrize("whole", [True, False])
def test_converse_rule_schema(hosted, monkeypatch, whole):
    import boto3

    settings, _, runtime, _, as_user, _ = hosted
    alice = as_user("alice")
    bot = create(alice)
    runtime.completion = None
    model = settings.models["default"]
    model.update(model="us.openai.gpt-6.1-terra", provider="bedrock")
    requests = []

    class Provider:
        def converse(self, **kwargs):
            requests.append(kwargs)
            result = {"status": "clarify", "question": "Which amount?"}
            if "outputConfig" in kwargs:
                result = {"result": result}
            return {"output": {"message": {"content": [{"text": json.dumps(result)}]}}}

    monkeypatch.setattr(boto3.session.Session, "client", lambda *a, **kw: Provider())
    route = "draft" if whole else "draft-row"
    path = f"/api/bots/{bot['id']}/rules/{route}"
    inputs = {"description": "Compare pay."}
    if not whole:
        inputs["fields"] = sample()["fields"]
    expected = {"status": "clarify", "question": "Which amount?"}
    assert alice.post(path, json=inputs).json() == expected
    text = requests[0]["outputConfig"]["textFormat"]
    assert text["type"] == "json_schema"
    schema = json.loads(text["structure"]["jsonSchema"]["schema"])
    assert schema == draft_schema(whole=whole)
    assert len(schema["properties"]["result"]["anyOf"]) == 2
    assert ("DecisionRule" in schema["$defs"]) == whole
    for obj in [schema, *schema["$defs"].values()]:
        assert obj["additionalProperties"] is False
        assert set(obj["required"]) == set(obj["properties"])
    if whole:
        question = schema["$defs"]["RuleField"]["properties"]["question"]
        assert re.fullmatch(question["pattern"], "a" * 200)
        assert not re.fullmatch(question["pattern"], "a" * 201)
    model["structured_outputs"] = False
    assert alice.post(path, json=inputs).json() == expected
    assert "outputConfig" not in requests[-1]
    assert "budget_extra_input_tokens" not in model


def test_litellm_native_draft_and_ordinary_chat(hosted, monkeypatch):
    settings, _, runtime, _, as_user, _ = hosted
    alice = as_user("alice")
    bot = create(alice)
    runtime.completion = None
    model = settings.models["default"]
    model.update(provider="google", model="test-flash", api_key_env="TEST_DRAFT_KEY")
    monkeypatch.setenv("TEST_DRAFT_KEY", "test")
    requests = []

    def completion(**kwargs):
        requests.append(kwargs)
        rule = {**sample(), "computed_facts": []}
        answer = json.dumps({"result": {"status": "draft", "rule": rule}})
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=answer))])

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(
        completion=completion,
        supports_response_schema=lambda model, custom_llm_provider: custom_llm_provider == "gemini",
    ))
    path = f"/api/bots/{bot['id']}/rules/draft"
    assert alice.post(path, json={"description": "Compare pay."}).json()["rule"] == sample()
    fmt = requests[0]["response_format"]
    assert fmt["type"] == "json_schema" and fmt["json_schema"]["strict"]
    assert fmt["json_schema"]["schema"] == draft_schema(whole=True)
    runtime.call([{"role": "user", "content": "Hello"}], "default")
    assert "response_format" not in requests[-1]
    assert not supports_draft_schema({**model, "base_url": "https://example.org"})
    assert not supports_draft_schema({"provider": "bedrock", "model": "unknown"})
