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
    assert KEY in calls[0][0]["content"] and "address_zip_v1" not in calls[0][0]["content"]
    send = public_chat(client, bot, path)
    assert send(text) == result == send(text)
    assert len(calls) == 2

    def revoke(messages, preset):
        hosted[0].org_tool_grants.clear()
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
                "built_in_checks": ["massachusetts_snap_estimate"],
                "rules": [sample()],
            },
        },
    ).json()
    send = public_chat(c, bot, path)
    for name in (key, "massachusetts_snap_estimate", "example_screen"):
        runtime.completion = lambda *_, name=name: json.dumps(
            {"tool": name, "facts": {"address": "123 Main St, Boston, MA", "consent": True, "pay": 100}}
        )
        result = send("123 Main St, Boston, MA. Yes", name)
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
        assert "Which guideline year" in result["answer"]
    seen = []
    monkeypatch.setattr(poverty_guidelines, "_fetch_api", lambda url: seen.append(url))
    result = c.post("/api/public/bots/" + bot["id"] + "/rule-check", json={
        "action": "run", "confirmed": True, "key": poverty_guidelines.KEY,
        "snapshot": public["guided_check"]["snapshot"],
        "facts": {"year": 2026, "household_size": 1, "zone": "MA", "annual_income": 12345},
    })
    assert "below" in result.json()["answer"]
    assert seen == [poverty_guidelines.API_BASE + "/2026/us/1"]
