import json

import httpx
import pytest
from test_chat_tools import public_chat, setup_chat

from asklit.hosted import service_finders as finders


@pytest.fixture(autouse=True)
def clean_cache(monkeypatch):
    finders._catalog.cache_clear()
    monkeypatch.setattr(finders, "_fetch", lambda url: pytest.fail("Unexpected external request"))
    monkeypatch.setattr(finders.connecticut_211, "_search", lambda params: [])
    yield
    finders._catalog.cache_clear()


@pytest.mark.parametrize("state,site", [
    ("Massachusetts", "https://helpsteps.com/"), ("ct", "https://www.211ct.org/search"),
    ("New Jersey", "https://search.nj211.org/"), ("PA", "https://search.pa211.org/"),
])
def test_public_directories_do_not_send_chat_or_build_urls_from_it(state, site):
    result = finders.community({"state": state, "need": "food and paying rent for Jane Doe"})
    assert result["resources"][-1]["url"] == site
    assert len(result["resources"]) == (4 if state == "Massachusetts" else 3)
    assert "Jane" not in str(result)
    for resource in result["resources"]:
        assert resource["url"].startswith("https://")
    assert len(finders.community({"state": state, "need": "electric bill"})["resources"]) == 2
    assert len(finders.community({"state": state, "need": "child care"})["resources"]) == 1


def test_national_fallback_and_invalid_inputs():
    result = finders.community({"state": "Oregon", "need": "rent"})
    assert result["resources"][0]["url"] == finders.NATIONAL
    assert result["status"] == "no_match"
    for value in (None, True, "", "a" * 161):
        with pytest.raises(ValueError):
            finders.community({"state": value, "need": "rent"})


def test_municipal_queries_only_send_census_coordinates_and_reuse_catalog(monkeypatch):
    seen = []

    def fetch(url):
        seen.append(url)
        return [
            {"service_name": "Pothole Repair", "url": "https://untrusted.example.org"},
            {"service_name": "Pothole Repair"},
            {"service_name": "Pothole", "organization": "INTERNAL USE ONLY"},
            {"service_name": "Potholes", "extended_attributes": {"active": False}},
            {"service_name": "Street Light Out"}, {"service_name": "Missed trash pickup"},
            {"service_name": "Other"}, None,
        ]
    monkeypatch.setattr(finders, "_fetch", fetch)
    facts = {"town": "Cambridge", "state": "MA", "issue": "potholes near Jane Doe"}
    result = finders.municipal(facts)
    assert result["resources"][0]["description"] == "Possible categories: Pothole Repair"
    assert "Pothole Repair" not in result["answer"]
    assert "untrusted" not in str(result) and "Jane" not in str(result)
    for term in ("broken streetlight", "missed garbage pickup"):
        assert finders.municipal({**facts, "issue": term})["status"] == "matched"
    assert finders.municipal({**facts, "issue": "parking"})["status"] == "no_match"
    assert seen == [finders.SCF + "?lat=42.376043&long=-71.11868"]


@pytest.mark.parametrize("state,town", [
    ("New Jersey", "Jersey City"), ("PA", "Lancaster city, Lancaster County"),
    ("Connecticut", "New Haven"), ("MA", "Provincetown"),
])
def test_four_state_places_and_provider_errors(monkeypatch, state, town):
    seen = []

    def unavailable(url):
        seen.append(url)
        raise httpx.ConnectTimeout("timeout")
    monkeypatch.setattr(finders, "_fetch", unavailable)
    facts = {"state": state, "town": town, "issue": "Pothole"}
    result = finders.municipal(facts)
    assert result["status"] == "no_match" and "unavailable" in result["answer"]
    assert seen[0].startswith(finders.SCF + "?lat=")
    monkeypatch.setattr(finders, "_fetch", lambda url: [{"service_name": "Pothole"}])
    assert finders.municipal(facts)["status"] == "matched"


def test_missing_coverage_and_alternative_portals(monkeypatch):
    facts = {"town": "Lancaster", "state": "PA", "issue": "pothole"}
    with pytest.raises(finders.AmbiguousTown, match="county"):
        finders.municipal(facts)
    for state, town in [("MA", "bad input"), ("TX", "Houston")]:
        assert finders.municipal({**facts, "state": state, "town": town})["status"] == "no_match"
    seen = []
    monkeypatch.setattr(finders, "_fetch", lambda url: seen.append(url) or [])
    for town in ("Boston", "Somerville", "Philadelphia"):
        state = "PA" if town == "Philadelphia" else "MA"
        result = finders.municipal({**facts, "town": town, "state": state})
        assert result["resources"][0]["url"] == finders.PORTALS[state, town]
        assert result["status"] == "no_match"
    assert seen[0] == finders.BOSTON


def test_automatic_service_calls_in_preview_and_published_chat(hosted, monkeypatch):
    keys = [finders.COMMUNITY, finders.MUNICIPAL]
    client, runtime, bot, path = setup_chat(hosted, keys)
    seen = []
    monkeypatch.setattr(finders, "_fetch", lambda url: seen.append(url) or [{"service_name": "Pothole"}])
    facts = {"issue": "pothole", "state": "MA", "town": "Cambridge"}
    runtime.completion = lambda *_: json.dumps({"tool": finders.MUNICIPAL, "facts": facts})
    question = "Where do I report a pothole in Cambridge, MA?"
    preview = client.post(path + "/preview", json={"message": question}).json()
    send = public_chat(client, bot, path)
    for result in (preview, send(question)):
        assert result["tool_used"] == finders.MUNICIPAL
        assert result["tool_links"][0]["url"] == finders.PORTALS["MA", "Cambridge"]
    assert len(seen) == 1
    # Unquoted locations supplied by the model must never trigger an external lookup.
    guided = send("Where can I report a pothole?", "partial")["guided_check"]
    assert guided["focus"] == "state" and guided["suggestions"] == {"issue": "pothole"}
    facts.update(town="Lancaster", state="PA")
    ambiguous = send("Report a pothole in Lancaster, PA", "ambiguous")
    assert ambiguous["guided_check"]["focus"] == "town" and "county" in ambiguous["answer"]
    assert len(seen) == 1
    runtime.completion = lambda *_: json.dumps({"tool": finders.COMMUNITY,
                                                "facts": {"need": "rent", "state": "CT"}})
    result = send("I need help with rent in Hartford, CT", "help")
    assert result["tool_used"] == finders.COMMUNITY and "service_area=hartford" in result["tool_links"][0]["url"]
    assert send("I need help with rent", "missing")["guided_check"]["focus"] == "state"

def test_recover_quoted_fields_when_model_omits_them(hosted, monkeypatch):
    client, runtime, bot, path = setup_chat(hosted, [finders.COMMUNITY, finders.MUNICIPAL])
    send = public_chat(client, bot, path)
    runtime.completion = lambda *_: json.dumps({"tool": finders.COMMUNITY, "facts": {}})
    assert send("I need help with rent in Hartford, CT.")["tool_links"][1]["url"].endswith("/housing")
    assert send("I need help with groceries near 02139", "zip")["tool_links"][0]["url"].endswith("/food-security")
    assert send("I need help with rent of $02139", "money")["guided_check"]["focus"] == "state"
    runtime.completion = lambda *_: json.dumps({"tool": finders.MUNICIPAL, "facts": {}})
    guided = send("There is a broken streetlight.", "partial")["guided_check"]
    assert guided["suggestions"] == {"issue": "streetlight"} and guided["focus"] == "state"
    monkeypatch.setattr(finders, "_fetch", lambda url: [{"service_name": "Pothole Repair"}])
    result = send("I need to report a pothole in Jersey City, NJ.", "jersey")
    assert result["tool_links"][0]["description"] == "Possible categories: Pothole Repair"
    assert "Pothole Repair" not in result["answer"]


def test_live_211_is_scoped_to_topic_and_municipality(hosted, monkeypatch):
    client, runtime, bot, path = setup_chat(hosted, [finders.COMMUNITY])
    runtime.completion = lambda *_: json.dumps({"tool": finders.COMMUNITY, "facts": {}})
    seen = []
    listing = {
        "name": "Rent fund", "link": "https://www.211ct.org/search/123",
        "status": "Active", "eligibility": "Veterans only", "application_process": "Call first",
        "program_site_phones": {"phone_1": "860-555-0100", "phone_1_name": "Voice"},
    }

    def search(params):
        seen.append(params)
        return [listing, listing, None, {**listing, "link": "https://www.211ct.org.evil.com/search/1"},
                {**listing, "link": "https://www.211ct.org/search/2", "status": "Inactive"},
                {**listing, "link": "https://www.211ct.org/search/3", "name": "Rent donations"}]

    monkeypatch.setattr(finders.connecticut_211, "_search", search)
    result = public_chat(client, bot, path)("I am Jane, I need help with rent in West Hartford, CT")
    assert seen[0]["terms"] == ["rent payment assistance"]
    assert seen[0]["location"] == "West Hartford, CT" and "Jane" not in str(seen)
    assert "Rent fund" not in result["answer"]
    assert result["tool_links"][0] == {
        "title": "Rent fund", "url": listing["link"], "phone": "860-555-0100",
        "description": "Eligibility — Veterans only · How to apply — Call first",
    }
    assert len(result["tool_links"]) == 3


def test_ct_search_failure_keeps_the_targeted_link(monkeypatch):
    def timeout(params):
        assert params["location"] == "06106"
        raise httpx.ReadTimeout("unavailable")
    monkeypatch.setattr(finders.connecticut_211, "_search", timeout)
    result = finders.community({"need": "food for Chris", "state": "06106"})
    assert result["status"] == "no_match" and "unavailable" in result["answer"]
    assert "food+pantries" in result["resources"][0]["url"]
    assert "Chris" not in str(result)


def test_boston_city_only_and_ambiguous_community_followup(hosted):
    client, runtime, bot, path = setup_chat(hosted, [finders.COMMUNITY])
    runtime.completion = lambda *_: json.dumps({"tool": finders.COMMUNITY, "facts": {"need": "rent", "state": "Boston"}})
    send = public_chat(client, bot, path)
    result = send("i need help with my rent in Boston")
    assert "Boston, Massachusetts" in result["answer"]
    assert result["tool_links"][0]["phone"] == "617-635-4200"
    assert "apply-for-raft" in result["tool_links"][1]["url"]
    assert result["tool_links"][-1]["url"] == finders.DIRECTORIES["MA"]
    assert send("rent in Boston, GA", "outside")["tool_links"][0]["url"] == finders.NATIONAL
    check = send("rent in Springfield", "ambiguous")["guided_check"]
    assert check["suggestions"] == {"need": "rent"} and "Springfield" in check["clarification"]
    runtime.completion = lambda *_: json.dumps({"tool": finders.COMMUNITY, "facts": {}})
    assert "RAFT" in send("Need help with rent in Framingham", "framingham")["answer"]
    assert "Boston" not in str(send("I need help with rent in Worcester, MA", "explicit"))


@pytest.mark.parametrize("selected", ["resource_directory_v1", finders.COMMUNITY])
def test_combined_results_obey_current_directory_grant(hosted, selected):
    from asklit.hosted import resource_directory
    from asklit.hosted.models import Organization
    with hosted[1].transaction() as db:
        db.get(Organization, "school").resource_directory = resource_directory.parse_csv(
            b"town,intent,title,url,phone,description,updated\n"
            b"Boston,rental_assistance,Organization fund,https://example.org/fund,,,\n"
            b"Boston,housing,Duplicate,https://example.org/fund/,,,\n"
            b"Boston,food,Food pantry,https://example.org/food,,,\n"
        )
    client, runtime, bot, path = setup_chat(hosted, [finders.COMMUNITY, resource_directory.KEY])
    runtime.completion = lambda *_: json.dumps({"tool": selected, "facts": {}})
    send = public_chat(client, bot, path)
    message = "I'm behind on rent in Boston"
    result = send(message)
    assert result["tool_links"][0]["title"] == "Organization fund"
    assert "Duplicate" not in str(result) and "Food pantry" not in str(result)
    assert "RAFT" in result["answer"]
    hosted[0].org_tool_grants["school"] = {finders.COMMUNITY}
    runtime.completion = lambda *_: json.dumps({"tool": finders.COMMUNITY, "facts": {}})
    assert "Organization fund" not in str(send(message, "revoked"))
