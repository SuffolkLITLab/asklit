import json

import pytest
from test_decision_rules import create, sample
from test_tool_registry import attach

from asklit.hosted import address_zip_tool, poverty_guidelines, resource_directory
from asklit.hosted.models import Organization
from asklit.hosted.tool_registry import KEY


def setup_chat(hosted, keys):
    settings, _, runtime, client, as_user, _ = hosted
    as_user("alice")
    settings.org_tool_grants = {"school": set(keys)}
    bot = attach(client, create(client), keys).json()
    return client, runtime, bot, "/api/bots/" + bot["id"]


def public_chat(client, bot, path):
    client.post(path + "/publish", json={"version": bot["version"]}).raise_for_status()
    client.cookies.clear()
    chat = client.post(f"/api/public/bots/{bot['id']}/conversations", json={"profile": "default"}).json()

    def send(message, rid="first"):
        result = client.post(
            f"/api/public/conversations/{chat['id']}/messages",
            headers={"Authorization": "Bearer " + chat["token"]},
            json={"message": message, "request_id": rid},
        )
        result.raise_for_status()
        return result.json()

    return send


def test_chat_tool_preview_public_replay_and_revocation(hosted):
    client, runtime, bot, path = setup_chat(hosted, [KEY])
    calls = []

    def model(messages, preset):
        calls.append(messages)
        return json.dumps({"tool": KEY, "facts": {"days": "3", "start_date": "2026-12-30"}})

    runtime.completion = model
    text = "Add 3 days to 2026-12-30."
    result = client.post(path + "/preview", json={"message": text}).json()
    assert result["tool_used"] == KEY and "2027-01-02" in result["answer"]
    assert result["tool_inputs"] == {"days": 3, "start_date": "2026-12-30"}
    assert KEY in calls[0][0]["content"] and "address_zip_v1" not in calls[0][0]["content"]
    send = public_chat(client, bot, path)
    assert send(text) == result == send(text)
    assert len(calls) == 2

    def revoke(messages, preset):
        hosted[0].org_tool_grants["school"] = frozenset()
        return model(messages, preset)

    runtime.completion = revoke
    assert "no longer available" in send(text, "second")["answer"]


def test_income_inputs_must_be_present_in_current_message(hosted):
    key = "income_period_v1"
    c, runtime, bot, path = setup_chat(hosted, [key])
    runtime.completion = lambda *_: json.dumps(
        {"tool": key, "facts": {"frequency": "weekly", "amount": "$500"}}
    )

    def ask(text):
        return c.post(path + "/preview", json={"message": text}).json()

    assert "2,166.67" in ask("I earn $500 weekly. How much is that a month?")["answer"]
    result = ask("I get paid weekly. What is that per month?")
    assert result["guided_check"]["suggestions"] == {"frequency": "weekly"}
    assert result["guided_check"]["snapshot"] == str(bot["version"])
    assert "tool_used" not in ask("Actually I earn $600, not $500 weekly.")
    runtime.completion = lambda *_: '{"answer":"Hello!"}'
    assert ask("Hi") == {"answer": "Hello!", "sources": []}
    runtime.completion = lambda *_: json.dumps({"tool": KEY})
    assert "guided_check" not in ask("Add days")


def test_directory_returns_only_matching_links_without_second_completion(hosted):
    with hosted[1].transaction() as db:
        db.get(Organization, "school").resource_directory = resource_directory.parse_csv(
            b"town,intent,title,url,phone,description,updated\nCambridge,legal_aid,Help,https://example.org/,,Test,\n"
        )
    key = resource_directory.KEY
    c, runtime, bot, path = setup_chat(hosted, [key])
    calls = []

    def model(messages, preset):
        calls.append(messages)
        return json.dumps({"tool": key, "facts": {"town": "Cambridge", "intent": "legal aid"}})

    runtime.completion = model
    send = public_chat(c, bot, path)
    result = send("Where can I find legal aid in Cambridge?")
    assert result["tool_links"][0]["url"] == "https://example.org/"
    assert "example.org" not in str(calls)
    assert len(calls) == 1


def test_address_consent_screening_and_rules_are_always_guided(hosted, monkeypatch):
    key = address_zip_tool.KEY
    c, runtime, bot, path = setup_chat(hosted, [key])
    monkeypatch.setitem(address_zip_tool.run.__kwdefaults__, "lookup", lambda _: pytest.fail("address sent"))
    bot = c.put(
        path,
        json={
            "version": bot["version"],
            "config": {
                **bot["config"],
                "rules": [sample()],
            },
        },
    ).json()
    send = public_chat(c, bot, path)
    for name in (key, "example_screen"):
        runtime.completion = lambda *_, name=name: json.dumps(
            {"tool": name, "facts": {"address": "123 Main St, Boston, MA", "consent": True, "pay": 100}}
        )
        result = send("123 Main St, Boston, MA. Yes", name)
        if name == "example_screen":
            # A malformed tool call naming an unrelated rule must not start it.
            assert "guided_check" not in result
            runtime.completion = lambda *_: '{"rule":"example_screen"}'
            result = send("Can you check if I qualify?", "requested-screen")
        assert result["guided_check"]["key"] == name
        assert result["guided_check"]["suggestions"] == {}
        assert "tool_used" not in result


def test_guideline_lookup_and_contact(hosted, monkeypatch):
    c, runtime, bot, path = setup_chat(hosted, [])
    assert "mailto:litlab@suffolk.edu?subject=AskLit%20tool" in c.get("/").text
    hosted[0].tool_request_email = "support@example.org"
    assert "mailto:support@example.org?subject=AskLit%20tool" in c.get("/").text
    c.put(
        path,
        json={
            "version": bot["version"],
            "config": {**bot["config"], "built_in_checks": [poverty_guidelines.KEY]},
        },
    ).raise_for_status()
    monkeypatch.setattr(poverty_guidelines, "_lookup", lambda *args: (12345, "https://example.org/", "api"))
    runtime.completion = lambda *_: json.dumps(
        {
            "tool": poverty_guidelines.KEY,
            "facts": {"year": "2026", "zone": "Massachusetts", "household_size": "three"},
        }
    )
    result = c.post(path + "/preview", json={"message": "2026 guideline for three in Massachusetts?"}).json()
    assert "12,345" in result["answer"]
    assert result["tool_links"][0]["url"] == "https://example.org/"


def test_changed_draft_during_routing_cannot_run_old_tool(hosted):
    c, runtime, bot, path = setup_chat(hosted, [KEY])

    def model(messages, preset):
        attach(c, bot, []).raise_for_status()
        return json.dumps({"tool": KEY, "facts": {"days": "3", "start_date": "2026-12-30"}})

    runtime.completion = model
    result = c.post(path + "/preview", json={"message": "Add 3 days to 2026-12-30."}).json()
    assert "changed" in result["answer"]
    assert "tool_used" not in result and "guided_check" not in result


def test_tool_request_email_override(monkeypatch):
    from asklit.hosted.settings import Settings

    monkeypatch.setattr("dotenv.load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.setenv("ASKLIT_DEV_MODE", "true")
    monkeypatch.setenv("ASKLIT_SECRET_KEY", "x" * 40)
    monkeypatch.setenv("ASKLIT_DATABASE_URL", "sqlite:///example.sqlite3")
    monkeypatch.setenv("ASKLIT_BASE_URL", "http://localhost:8000")
    monkeypatch.setenv("ASKLIT_TOOL_REQUEST_EMAIL", "tools@example.org")
    assert Settings.from_env().tool_request_email == "tools@example.org"
    monkeypatch.setenv("ASKLIT_TOOL_REQUEST_EMAIL", "tools@example.org?cc=other@example.org")
    with pytest.raises(ValueError, match="ASKLIT_TOOL_REQUEST_EMAIL"):
        Settings.from_env()


@pytest.mark.parametrize(
    "message, proposed, expected",
    [
        ("paid twice monthly", "monthly", None),
        ("paid twice monthly", "semimonthly", "semimonthly"),
        ("paid bi-weekly", "weekly", None),
        ("paid every other week", "biweekly", "biweekly"),
        ("paid hourly", "weekly", None),
    ],
)
def test_frequency_must_match_a_whole_choice(message, proposed, expected):
    from asklit.hosted.chat_tools import quoted_choice
    from asklit.hosted.income_period_tool import card

    assert quoted_choice(card()["fields"][1], proposed, message) == expected


def test_fpl_comparison_collects_missing_inputs_in_preview_and_public(hosted, monkeypatch):
    c, runtime, bot, path = setup_chat(hosted, [])
    runtime.completion = lambda *_: pytest.fail("Explicit FPL comparisons should open the form directly")
    bot = c.put(path, json={"version": bot["version"], "config": {
        **bot["config"], "built_in_checks": [poverty_guidelines.KEY],
    }}).json()
    message = "Do i earn below the FPL?"
    preview = c.post(path + "/preview", json={"message": message}).json()
    public = public_chat(c, bot, path)(message)
    for result in (preview, public):
        assert result["guided_check"]["key"] == poverty_guidelines.KEY
        assert result["guided_check"]["requested"] == ["annual_income"]
        assert result["guided_check"]["suggestions"] == {
            "year": poverty_guidelines.current_year(), "zone": poverty_guidelines.DEFAULT_AREA,
        }
        assert result["guided_check"]["focus"] == "household_size"
        assert "How many people" in result["answer"]
        assert poverty_guidelines.DEFAULT_AREA in result["answer"]
    seen = []
    monkeypatch.setattr(poverty_guidelines, "_fetch_api", lambda url: seen.append(url))
    result = c.post("/api/public/bots/" + bot["id"] + "/rule-check", json={
        "action": "run", "confirmed": True, "key": poverty_guidelines.KEY,
        "snapshot": public["guided_check"]["snapshot"],
        "facts": {"year": 2026, "household_size": 1, "zone": "MA", "annual_income": 12345},
    })
    assert "below" in result.json()["answer"]
    assert seen == [poverty_guidelines.API_BASE + "/2026/us/1"]


def test_shared_recovery_for_rules_tools_and_ambiguous_intent(hosted, monkeypatch):
    income = "income_period_v1"
    zip_key = address_zip_tool.KEY
    c, runtime, bot, path = setup_chat(hosted, [KEY, income, zip_key])
    bot = c.put(path, json={"version": bot["version"], "config": {
        **bot["config"], "rules": [sample()],
    }}).json()
    monkeypatch.setitem(address_zip_tool.run.__kwdefaults__, "lookup", lambda *_: pytest.fail("address sent"))
    runtime.completion = lambda *_: "Invalid model output"
    send = public_chat(c, bot, path)
    for text, expected in [
        ("Could you convert income to a monthly amount for me?", income),
        ("Can you find my ZIP code?", zip_key),
        ("Help with the example screening please", "example_screen"),
        ("How do I add calendar days?", KEY),
    ]:
        result = send(text, expected)
        assert result["guided_check"]["key"] == expected
        assert result["guided_check"]["suggestions"] == {}
        assert "tool_used" not in result
    result = send("Help with my ZIP code or my monthly income", "ambiguous")
    assert result["tool_picker"]
    assert "guided_check" not in result and "tool_used" not in result
    runtime.completion = lambda *_: "What would you like help with?"
    assert send("I need some help", "general") == {"answer": "What would you like help with?", "sources": []}


def test_partial_facts_focus_first_missing_question_and_ignore_model_prose(hosted):
    key = "income_period_v1"
    c, runtime, bot, path = setup_chat(hosted, [key])
    send = public_chat(c, bot, path)
    runtime.completion = lambda *_: json.dumps({"tool": key, "facts": {"amount": "$500"}})
    response = send("Convert my $500 payment to monthly income")
    assert response["guided_check"]["focus"] == "frequency"
    assert response["guided_check"]["suggestions"] == {"amount": 500}
    assert "How often" in response["answer"]
    runtime.completion = lambda *_: json.dumps({"tool": key, "answer": "fabricated", "facts": {"amount": 500, "frequency": "weekly"}})
    response = send("Convert $500 weekly", "second")
    assert response["guided_check"]["focus"] == "amount"
    assert "fabricated" not in response["answer"] and "tool_used" not in response


def test_uploaded_custom_service_is_available_to_preview_public_and_chat(hosted):
    with hosted[1].transaction() as db:
        db.get(Organization, "school").resource_directory = resource_directory.parse_csv(
            b"town,intent,title,url,phone,description,updated,service_code\nCambridge,Pothole repair,Streets,https://example.org/roads,,Roads,,001\n"
        )
    key = resource_directory.KEY
    c, runtime, bot, path = setup_chat(hosted, [key])
    choices = [["pothole_repair", "Pothole repair"]]
    assert bot["rule_checks"][0]["fields"][1]["choices"] == choices

    def model(messages, preset):
        assert "Pothole repair" in messages[0]["content"]
        assert "example.org" not in str(messages)
        return json.dumps({"tool": key, "facts": {"town": "Cambridge", "intent": "pothole repair"}})
    runtime.completion = model
    send = public_chat(c, bot, path)
    meta = c.get("/api/public/bots/" + bot["id"]).json()
    assert meta["rule_checks"][0]["fields"][1]["choices"] == choices
    result = send("Where do I request pothole repair in Cambridge?")
    assert result["tool_links"][0]["url"] == "https://example.org/roads"


def test_fpl_current_year_and_explicit_year_in_chat(hosted, monkeypatch):
    c, runtime, bot, path = setup_chat(hosted, [])
    monkeypatch.setattr(poverty_guidelines, "current_year", lambda: 2031)
    bot = c.put(path, json={"version": bot["version"], "config": {
        **bot["config"], "built_in_checks": [poverty_guidelines.KEY],
    }}).json()
    assert bot["rule_checks"][0]["fields"][0]["default"] == 2031
    seen = []

    def lookup(year, zone, size):
        seen.append((year, zone, size))
        return 12345, "https://example.org", "api"

    monkeypatch.setattr(poverty_guidelines, "_lookup", lookup)
    runtime.completion = lambda *_: json.dumps({"tool": poverty_guidelines.KEY, "facts": {
        "zone": "MA", "household_size": "three",
    }})
    send = public_chat(c, bot, path)
    assert "2031" in send("What is the FPL in MA for three?")["answer"]
    assert "2024" in send("What was the 2024 FPL in MA for three?", "prior")["answer"]
    assert seen == [(2031, "us", 3), (2024, "us", 3)]
    assert send("Do I earn below the FPL for 2025?", "compare")["guided_check"]["suggestions"] == {
        "year": 2025, "zone": poverty_guidelines.DEFAULT_AREA,
    }
    for location, expected in (("Alaska", "Alaska"), ("HI", "Hawaii"), ("Hawaii", "Hawaii")):
        check = send(f"Do I earn below the FPL in {location}?", location.replace(" ", "-"))["guided_check"]
        assert check["suggestions"]["zone"] == expected
        assert check["focus"] == "household_size"
    for location in ("Puerto Rico", "Alaska or Hawaii"):
        check = send(f"Do I earn below the FPL in {location}?", location.replace(" ", "-"))["guided_check"]
        assert check["focus"] == "zone"
        assert "zone" not in check["suggestions"]
    assert send("Was I below the FPL last year?", "relative")["guided_check"]["focus"] == "year"


def test_zip_chat_prefills_address_but_waits_for_consent(hosted, monkeypatch):
    key = address_zip_tool.KEY
    client, runtime, bot, path = setup_chat(hosted, [key])
    runtime.completion = lambda *_: pytest.fail("Explicit ZIP lookup should skip the model")
    monkeypatch.setitem(address_zip_tool.run.__kwdefaults__, "lookup", lambda _: pytest.fail("address sent"))
    question = "what's the zip for 120 main st, cambridge ma?"
    preview = client.post(path + "/preview", json={"message": question}).json()
    public = public_chat(client, bot, path)(question)
    for result in (preview, public):
        check = result["guided_check"]
        assert check["key"] == key and check["focus"] == "consent"
        assert check["suggestions"] == {"address": "120 main st, cambridge ma"}
        assert "120 main" not in result["answer"]
        assert "tool_used" not in result


def test_authored_rule_allows_ordinary_chat_in_preview_and_public(hosted):
    client, runtime, bot, path = setup_chat(hosted, [])
    bot = client.put(path, json={"version": bot["version"], "config": {
        **bot["config"], "rules": [sample()],
    }}).json()
    prompts = []

    def reply(messages, preset):
        prompts.append(messages[0]["content"])
        return "Here is a general explanation."

    runtime.completion = reply
    for text in ["What does example screening mean?", "Please explain the example screening.",
                 "Don't run the example screening. Define pay."]:
        result = client.post(path + "/preview", json={"message": text}).json()
        assert result == {"answer": "Here is a general explanation.", "sources": []}
        assert "example_screen" not in prompts[-1]

    send = public_chat(client, bot, path)
    for i, text in enumerate(["Hello", "When is the office open?", "Who designed the example screening?"]):
        assert send(text, str(i)) == {"answer": "Here is a general explanation.", "sources": []}
        assert "example_screen" in prompts[-1]
    runtime.completion = lambda *_: '{"rule":"example_screen","answer":"Gross pay means pay before deductions."}'
    assert send("What is gross pay?", "mixed")["answer"] == "Gross pay means pay before deductions."
    runtime.completion = lambda *_: '{"rule":"example_screen"}'
    assert send("Do I qualify?", "screen")["guided_check"]["key"] == "example_screen"
    runtime.completion = lambda *_: pytest.fail("Explicit command should route directly")
    assert send("Run the example screening", "direct")["guided_check"]["key"] == "example_screen"


def test_unrelated_question_can_pause_a_rule_without_exposing_answers(hosted):
    client, runtime, bot, path = setup_chat(hosted, [])
    bot = client.put(path, json={"version": bot["version"], "config": {
        **bot["config"], "rules": [sample()],
    }}).json()
    question = "Where is your office?"
    check = {"key": "example_screen", "action": "explain", "focus": "pay",
             "snapshot": str(bot["version"]), "question": question}
    runtime.completion = lambda *_: "CHAT"
    assert client.post(path + "/rule-check", json=check).json() == {"continue_chat": True}

    def reply(messages, preset):
        assert "example_screen" not in messages[0]["content"]
        return "See our contact page."

    runtime.completion = reply
    body = {"message": question, "paused_rule": "example_screen"}
    assert client.post(path + "/preview", json=body).json()["answer"] == "See our contact page."
    client.post(path + "/publish", json={"version": bot["version"]}).raise_for_status()
    client.cookies.clear()
    chat = client.post(f"/api/public/bots/{bot['id']}/conversations", json={"profile": "default"}).json()
    url = f"/api/public/conversations/{chat['id']}/messages"
    headers = {"Authorization": "Bearer " + chat["token"]}
    assert client.post(url, headers=headers, json={**body, "request_id": "a"}).json()["answer"] == "See our contact page."
    assert client.post(url, headers=headers, json={"message": question, "request_id": "a"}).status_code == 409


def test_direct_tools_do_not_consume_model_quota(hosted):
    client, runtime, bot, path = setup_chat(hosted, [KEY])
    hosted[0].daily_calls = 0
    runtime.completion = lambda *_: pytest.fail("Direct commands should skip inference")
    command = "Run Add calendar days"
    preview = client.post(path + "/preview", json={"message": command})
    assert preview.json()["guided_check"]["key"] == KEY
    assert client.post(path + "/preview", json={"message": "Hello"}).status_code == 429
    send = public_chat(client, bot, path)
    assert send(command)["guided_check"]["key"] == KEY
    with hosted[1].transaction() as db:
        assert db.get(Organization, "school").calls == 0
