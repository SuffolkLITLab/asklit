"""Verify real API routing, scope and consent for the new registered tools."""

from pathlib import Path

from asklit.hosted import address_zip_tool, resource_directory
from test_approval_requests import operator
from test_decision_rules import create
from test_tool_registry import attach


def test_uploaded_resources_reach_only_the_approved_organizations_check(hosted):
    _, _, _, client, as_user, calls = hosted
    operator(hosted)
    sheet = (Path(__file__).resolve().parents[2] / "examples/ma-public-resource-directory.csv").read_bytes()
    operator_url = "/api/operator/organizations/school"
    key = resource_directory.KEY
    client.put(operator_url + f"/tool-grants/{key}", json={"approved": True}).raise_for_status()
    as_user("alice")
    bot = create(client)
    assert bot["available_tools"] == []
    assert attach(client, bot, [key]).status_code == 403

    as_user("owner")
    client.put(operator_url + "/resource-directory", content=sheet,
               headers={"Content-Type": "text/csv"}).raise_for_status()
    as_user("alice")
    bot = attach(client, bot, [key]).json()
    revision = client.post(f"/api/bots/{bot['id']}/publish", json={"version": bot["version"]})
    revision.raise_for_status()
    client.cookies.clear()
    public = f"/api/public/bots/{bot['id']}"
    body = {"action": "run", "key": key, "snapshot": revision.json()["revision_id"], "confirmed": True}
    court = client.post(public + "/rule-check", json={**body, "facts": {"town": "Cambridge", "intent": "court_help"}})
    aid = client.post(public + "/rule-check", json={**body, "facts": {"town": "Cambridge", "intent": "legal_aid"}})
    assert court.json()["resources"][0]["url"].startswith("https://www.mass.gov/")
    assert aid.json()["resources"][0]["url"] == "https://masslrf.org/"

    as_user("outsider")
    other = create(client, "other")
    assert other["available_tools"] == []
    assert attach(client, other, [key]).status_code == 403
    assert not calls


def test_external_address_requires_a_direct_confirmed_permission(hosted, monkeypatch):
    settings, _, _, client, as_user, calls = hosted
    key = address_zip_tool.KEY
    settings.org_tool_grants = {"school": {key}}
    sent = []

    def service(address):
        sent.append(address)
        return {"result": {"input": {"address": {"address": address}},
                           "addressMatches": [{"addressComponents": {"zip": "20233"}}]}}

    monkeypatch.setitem(address_zip_tool.run.__kwdefaults__, "lookup", service)
    as_user("alice")
    bot = attach(client, create(client), [key]).json()
    published = client.post(f"/api/bots/{bot['id']}/publish", json={"version": bot["version"]})
    published.raise_for_status()
    client.cookies.clear()
    public = f"/api/public/bots/{bot['id']}"
    assert client.get(public).json()["rule_checks"][0]["manual_only"] is True
    base = {"snapshot": published.json()["revision_id"], "key": key}
    address = "4600 Silver Hill Rd, Suitland, MD"  # public Census Bureau office
    assert client.post(public + "/rule-check", json={
        **base, "action": "suggest", "description": address,
    }).status_code == 422
    body = {**base, "action": "run", "confirmed": True}
    declined = client.post(public + "/rule-check", json={
        **body, "facts": {"address": address, "consent": False},
    })
    assert declined.json()["status"] == "no_match"
    assert not sent and not calls
    consented = client.post(public + "/rule-check", json={
        **body, "facts": {"address": address, "consent": True},
    })
    assert consented.json()["zip_candidates"] == ["20233"]
    assert sent == [address] and not calls
    assert address not in consented.text
