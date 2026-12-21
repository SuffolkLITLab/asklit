import pytest
from test_chat_tools import public_chat, setup_chat

from asklit.hosted import form_finder, legal_search
from asklit.hosted.basic_tools import DOCUMENT
from asklit.hosted.tool_registry import REGISTRY


def run(key, **facts):
    return REGISTRY[key + "_v1"].run(facts)["answer"]


def test_money():
    assert "12.5%" in run("arithmetic", first=80, operation="change", second=90)
    with pytest.raises(ValueError):
        run("arithmetic", first=4, operation="divide", second=0)
    assert "1,083.33" in run("income_conversion", amount=500, frequency="biweekly", target="monthly")
    assert "1,000.00" in run("income_conversion", amount=500, frequency="semimonthly", target="monthly")
    assert "40,000.00" in run(
        "income_conversion", amount=20, frequency="hourly", target="annual", source_units=40, source_weeks=50
    )
    with pytest.raises(ValueError):
        run("income_conversion", amount=20, frequency="hourly", target="annual")
    assert "2,800.00" in run(
        "damages",
        principal=2500,
        losses=350,
        credits=200,
        multiplier=1,
        interest="yes",
        rate=6,
        start="2025-01-01",
        end="2026-01-01",
        basis="365",
    )
    assert "205.00" in run("fees", flat=5, hours=2, hourly=75, percent=10, base=500)
    for bad in [True, float("inf"), -1, 0.001]:
        with pytest.raises(ValueError):
            run("fees", flat=bad, hours=2, hourly=75, percent=10, base=500)


def test_business_days():
    args = {"mode": "business", "start": "2026-04-17", "days": 1, "direction": "after", "include": "no"}
    assert "2026-04-21" in run("business_days", state="MA", **args)
    assert "2026-04-20" in run("business_days", state="VT", **args)
    assert "2026-04-17" in run("business_days", state="MA", **{**args, "include": "yes"})
    assert "2026-04-21" in run("business_days", state="MA", **{**args, "mode": "roll"})
    assert "2025-12-31" in run(
        "business_days", state="MA", **{**args, "direction": "before", "start": "2026-01-02"}
    )
    assert "1 business" in run(
        "business_days", state="MA", direction="count", mode="business", start="2026-04-17", end="2026-04-21"
    )
    assert "2024-02-29" in run(
        "business_days", mode="calendar", direction="after", include="no", days=1, start="2024-02-28"
    )
    with pytest.raises(ValueError):
        run("business_days", state="MA", **{**args, "days": 1.1})


def test_local_court_lookup():
    assert "Eastern Housing Court" in run(
        "court_finder", state="MA", place="Somerville", ma_department="Housing Court"
    )
    assert "Central Division" in run(
        "court_finder", state="MA", place="24 Beacon Street, Boston", ma_department="Boston Municipal Court"
    )
    result = run("court_finder", state="VT", place="05487", vt_department="Family")
    assert "Addison" in result and "Chittenden" in result and "Multiple" in result
    with pytest.raises(ValueError):
        run("court_finder", state="IL", place="Chicago")


def test_statutes_and_opinions(monkeypatch):
    monkeypatch.delenv("COURTLISTENER_API_TOKEN", raising=False)
    assert set(legal_search.DIRECTORIES) == set(legal_search.STATES) | {"US"}
    monkeypatch.setattr(legal_search, "section_text", lambda *_: "")
    assert (
        "Chapter239/Section8A"
        in legal_search.statute("MA", "section", chapter="239", section="8A")["resources"][0]["url"]
    )
    assert "09/137/04451" in legal_search.statute("VT", "section", "9", "137", "4451")["resources"][0]["url"]
    assert "Could not verify" in run("statute", state="US", lookup="section", title="42", section="1983")
    with pytest.raises(ValueError):
        run("statute", state="VT", lookup="section", title="9", chapter="137", section="../4451")
    assert "q=due+process" in legal_search.opinions("due process", True)["resources"][0]["url"]
    monkeypatch.setenv("COURTLISTENER_API_TOKEN", "test")

    def request(url, params, headers, timeout):
        assert headers["Authorization"] == "Token test"
        assert params == {"q": "due process", "type": "o"}
        import httpx

        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            json={
                "results": [
                    {"caseName": "Example", "absolute_url": "/opinion/42/example/", "citation": ["1 A. 2"]}
                ]
            },
        )

    monkeypatch.setattr(legal_search.httpx, "get", request)
    assert "canceled" in run("opinions", query="private", consent=False)
    assert legal_search.opinions("due process", True)["resources"][0]["title"] == "Example"


def test_form_search_and_review(hosted, monkeypatch):
    c, runtime, bot, path = setup_chat(hosted, [form_finder.KEY])
    paths = []
    url = form_finder.ORIGIN + "/ma/forms/answer"

    def catalog(p):
        paths.append(p)
        if p.endswith("index.json"):
            return {"jurisdictions": {"ma": "Massachusetts"}, "topics": {"HO-00-00-00-00": {}}}
        if p.endswith(".json"):
            return {
                "partial": True,
                "resources": [
                    {
                        "title": "Eviction defense",
                        "url": url,
                        "jurisdiction": "ma",
                        "eligibility": "For tenants",
                    }
                ],
            }
        assert p == "/ma/forms/answer"
        return "Gather the summons."

    monkeypatch.setattr(form_finder, "read", catalog)

    def model(messages, preset):
        assert "Gather the summons." in messages[-1]["content"]
        assert "For tenants" in messages[-1]["content"]
        return "Are you a tenant?"

    runtime.completion = model
    params = {"snapshot": str(bot["version"]), "key": form_finder.KEY}
    result = c.post(
        path + "/rule-check",
        json={
            **params,
            "action": "run",
            "confirmed": True,
            "facts": {"state": "MA", "goal": "eviction defense"},
        },
    ).json()
    assert result["resources"][0]["url"] == url and "incomplete" in result["answer"]
    assert paths == ["/api/v1/index.json", "/api/v1/ma/HO-00-00-00-00.json"]
    from asklit.hosted.models import Organization

    def calls():
        with hosted[1].transaction() as db:
            return db.get(Organization, "school").calls

    before = calls()
    details = c.post(path + "/rule-check", json={**params, "action": "form_details", "form_url": url})
    assert details.json() == {"preparation": "Gather the summons.", "eligibility": "For tenants"}
    assert calls() == before
    body = {**params, "action": "explain", "focus": "goal", "form_url": url, "question": "Is this for me?"}
    assert c.post(path + "/rule-check", json=body).json()["explanation"] == "Are you a tenant?"
    assert c.post(path + "/rule-check", json={**body, "form_url": "https://example.org/"}).status_code == 422
    assert calls() == before + 1
    hosted[0].org_tool_grants["school"] = frozenset()
    assert c.post(path + "/rule-check", json=body).status_code == 404


def test_raw_markdown_in_public_chat(hosted):
    c, runtime, bot, path = setup_chat(hosted, [DOCUMENT])
    draft = "# Next steps\n\n- [ ] Gather documents"
    runtime.completion = lambda *_: draft
    result = public_chat(c, bot, path)("Please make a checklist")
    assert result["answer"] == draft and result["tool_used"] == DOCUMENT


def test_form_search_runs_immediately_in_preview_and_public_chat(hosted, monkeypatch):
    c, runtime, bot, path = setup_chat(hosted, [form_finder.KEY])
    runtime.completion = lambda *_: (
        '{"tool":"court_forms_v1","facts":{"state":"Massachusetts","goal":"eviction defense"}}'
    )
    url = form_finder.ORIGIN + "/ma/forms/answer"
    listing = {"title": "Eviction defense", "url": url, "jurisdiction": "ma"}

    def read(resource):
        if resource.endswith("index.json"):
            return {"jurisdictions": {"ma": "Massachusetts"}, "topics": {}}
        assert resource == "/api/v1/ma/all.json"
        return {"resources": [listing]}

    monkeypatch.setattr(form_finder, "read", read)
    message = "Find Massachusetts eviction defense forms"
    result = c.post(path + "/preview", json={"message": message}).json()
    assert result["tool_used"] == form_finder.KEY and "guided_check" not in result
    assert result["tool_inputs"] == {"state": "MA", "goal": "eviction defense"}
    assert result["tool_links"][0]["url"] == url
    assert result["answer"].count("Eviction defense") == 1
    send = public_chat(c, bot, path)
    assert send(message) == result
    missing = send("Find eviction defense forms", "no-state")
    assert missing["guided_check"]["focus"] == "state"
    assert missing["guided_check"]["suggestions"] == {"goal": "eviction defense"}
    missing = send("Find forms in Massachusetts", "no-goal")
    assert missing["guided_check"]["focus"] == "goal"
    runtime.completion = lambda *_: '{"tool":"court_forms_v1","facts":{"state":"IN","goal":"eviction"}}'
    assert send("I need help in an eviction", "word")["guided_check"]["focus"] == "state"


def test_checklist_uses_chat_history_for_followup(hosted):
    c, runtime, bot, path = setup_chat(hosted, [DOCUMENT])
    send = public_chat(c, bot, path)
    question = "What are you preparing for?"
    draft = "# Prepare for the hearing\n\n- [ ] Gather the hearing notice."

    def model(messages, preset):
        assert "ask one short question at a time" in messages[0]["content"]
        if messages[-1]["content"] == "Make a checklist for me":
            return '{"answer":"What are you preparing for?"}'
        assert [m["content"] for m in messages[-3:]] == ["Make a checklist for me", question, "A hearing."]
        return draft

    runtime.completion = model
    first = send("Make a checklist for me")
    assert first["answer"] == question and "tool_used" not in first
    result = send("A hearing.", "second")
    assert result["answer"] == draft and result["tool_used"] == DOCUMENT


def test_ambiguous_arithmetic_is_never_automatic(hosted):
    import json

    c, runtime, bot, path = setup_chat(hosted, ["arithmetic_v1"])
    send = public_chat(c, bot, path)
    for operation in ("of", "percent"):
        runtime.completion = lambda *_, op=operation: json.dumps(
            {"tool": "arithmetic_v1", "facts": {"first": "20", "operation": op, "second": "80"}}
        )
        result = send("What is 20 percent of 80?", operation)
        assert result["guided_check"]["suggestions"]["operation"] == operation
        assert "tool_used" not in result


def test_deadline_rolling_and_range():
    args = {
        "mode": "roll",
        "direction": "before",
        "state": "MA",
        "days": 1,
        "include": "no",
        "start": "2026-04-21",
    }
    with pytest.raises(ValueError, match="direction"):
        run("business_days", **args)
    with pytest.raises(ValueError, match="direction"):
        run("business_days", direction="count", mode="roll", start="2026-06-01", end="2026-06-10", state="MA")
    assert "2026-04-17" in run("business_days", **{**args, "mode": "previous"})
    with pytest.raises(ValueError, match="2099"):
        run(
            "business_days",
            **{**args, "start": "2090-01-01", "mode": "business", "days": 3660, "direction": "after"},
        )


def test_court_lists_every_site():
    result = run("court_finder", state="MA", place="New Bedford", ma_department="Superior Court")
    assert all(x in result for x in ("New Bedford", "Taunton", "Fall River", "Several locations"))


def test_catalog_outage_and_opposite_goals(monkeypatch):
    def read(path):
        if path.endswith("index.json"):
            return {"jurisdictions": {"ma": "Massachusetts"}, "topics": {"HO-00-00-00-00": {}}}
        if not path.endswith("/all.json"):
            raise ValueError("Unavailable")
        return {
            "resources": [
                {"title": name, "jurisdiction": "ma", "url": form_finder.ORIGIN + "/ma/forms/" + str(i)}
                for i, name in enumerate(
                    (
                        "Ask to see a sealed eviction record",
                        "Petition to Seal Eviction",
                        "Objection to petition to seal an eviction record",
                        "File a court motion",
                    )
                )
            ]
        }

    monkeypatch.setattr(form_finder, "read", read)
    result = form_finder.find("MA", "seal eviction record")
    assert [r["title"] for r in result["resources"]] == ["Petition to Seal Eviction"]
    assert "incomplete" in result["answer"]
    assert "No keyword match" in form_finder.find("MA", "file for divorce")["answer"]


def test_case_text_checks_the_whole_citation(monkeypatch):
    import httpx

    def page(url, timeout):
        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            text="<h1>12 U.S. Code § 1983 - other</h1><div class='section'>Another title</div>",
        )

    monkeypatch.setattr(legal_search.httpx, "get", page)
    assert "Could not verify" in run("statute", state="US", lookup="section", title="42", section="1983")
    assert "Another title" in run("statute", state="US", lookup="section", title="12", section="1983")
    assert (
        "09/137/04456a" in legal_search.statute("VT", "section", "9", "137", "4456a")["resources"][0]["url"]
    )
    assert "09A/001/00101" in legal_search.statute("VT", "section", "9A", "1", "1-101")["resources"][0]["url"]


def test_excess_credits_and_partial_payments():
    args = {"principal": 500, "losses": 0, "credits": 800, "multiplier": 1, "interest": "no"}
    assert "exceed estimated damages by $300.00" in run("damages", **args)
    result = run(
        "damages",
        **{**args, "interest": "yes", "start": "2026-01-01", "end": "2026-02-01", "basis": "365", "rate": 6},
    )
    assert "too high" in result


def test_ma_form_recommendation_requires_a_unique_clear_match(monkeypatch):
    title = "MADE: Massachusetts Defense for Eviction"
    titles = [title, "Appeal or Stay Your Eviction"]

    def catalog(path):
        if path.endswith("index.json"):
            return {"jurisdictions": {"ma": "Massachusetts"}, "topics": {"HO-00-00-00-00": {}}}
        return {
            "resources": [
                {"jurisdiction": "ma", "title": name, "url": f"{form_finder.ORIGIN}/ma/forms/{i}"}
                for i, name in enumerate(titles)
            ]
        }

    monkeypatch.setattr(form_finder, "read", catalog)
    result = REGISTRY[form_finder.KEY].run({"state": "MA", "goal": "eviction defense"})
    assert f"I suggest reviewing “{title}”" in result["answer"]
    assert result["resources"][0]["url"] == form_finder.ORIGIN + "/ma/forms/0"
    assert "suggest reviewing" not in form_finder.find("MA", "eviction")["answer"]
    titles.append("Another eviction defense interview")
    assert "suggest reviewing" not in form_finder.find("MA", "eviction defense")["answer"]
