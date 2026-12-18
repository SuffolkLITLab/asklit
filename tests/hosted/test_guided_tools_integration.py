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
    assert bot["resource_directory"]["count"] == 0
    export = operator_url + "/resource-directory.csv"
    assert client.get(export).status_code == 403
    assert attach(client, bot, [key]).status_code == 403

    as_user("owner")
    client.put(operator_url + "/resource-directory", content=sheet,
               headers={"Content-Type": "text/csv"}).raise_for_status()
    download = client.get(export)
    assert "attachment" in download.headers["content-disposition"]
    assert resource_directory.parse_csv(download.content) == resource_directory.parse_csv(sheet)
    as_user("alice")
    bot = attach(client, bot, [key]).json()
    assert bot["resource_directory"]["count"] == 2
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
    assert other["resource_directory"] is None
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


def test_live_resource_directory_replacement_is_atomic_and_org_scoped(hosted):
    _, _, _, client, as_user, calls = hosted
    operator(hosted)
    key = resource_directory.KEY
    payload = {"town": "Cambridge", "intent": "legal_aid"}

    def sheet(title, url):
        return f"{','.join(resource_directory.HEADERS)}\nCambridge,legal_aid,{title},{url},,,\n"

    def upload(org, csv_data):
        as_user("owner")
        return client.put(
            f"/api/operator/organizations/{org}/resource-directory",
            content=csv_data,
            headers={"Content-Type": "text/csv"},
        )

    def approve(org, approved):
        as_user("owner")
        return client.put(
            f"/api/operator/organizations/{org}/tool-grants/{key}",
            json={"approved": approved},
        )

    def publish(org, author):
        as_user(author)
        attached = attach(client, create(client, org), [key])
        attached.raise_for_status()
        bot = attached.json()
        revision = client.post(f"/api/bots/{bot['id']}/publish", json={"version": bot["version"]})
        revision.raise_for_status()
        return f"/api/public/bots/{bot['id']}", revision.json()["revision_id"]

    def check(publication):
        client.cookies.clear()
        public, snapshot = publication
        return client.post(public + "/rule-check", json={
            "action": "run", "key": key, "snapshot": snapshot, "confirmed": True, "facts": payload,
        })

    def titles(publication):
        result = check(publication)
        result.raise_for_status()
        return [row["title"] for row in result.json()["resources"]]

    original = sheet("Original directory", "https://example.org/original")
    replacement = sheet("Replacement directory", "https://example.org/replacement")
    for org, data in [("school", original), ("other", sheet("Other organization", "https://example.org/other"))]:
        upload(org, data).raise_for_status()
        approve(org, True).raise_for_status()

    first = publish("school", "alice")
    second = publish("other", "outsider")
    assert titles(first) == ["Original directory"]
    assert titles(second) == ["Other organization"]

    as_user("outsider")
    denied = client.put(
        "/api/operator/organizations/school/resource-directory",
        content=replacement,
        headers={"Content-Type": "text/csv"},
    )
    assert denied.status_code == 403
    assert titles(first) == ["Original directory"]

    # The first row is valid and the second is not. Neither should be committed.
    rejected = upload("school", replacement + "Cambridge,,Bad row,https://example.org/bad,,,\n")
    assert rejected.status_code == 422
    assert "Row 3" in rejected.text
    assert titles(first) == ["Original directory"]
    assert titles(second) == ["Other organization"]

    # Reusing the original published ID verifies this applies without republishing.
    upload("school", replacement).raise_for_status()
    assert titles(first) == ["Replacement directory"]
    assert titles(second) == ["Other organization"]

    approve("school", False).raise_for_status()
    assert check(first).status_code == 404
    assert titles(second) == ["Other organization"]
    approve("school", True).raise_for_status()
    assert titles(first) == ["Replacement directory"]
    assert not calls


def test_public_question_about_consent_does_not_run_geocoder(hosted, monkeypatch):
    settings, _, runtime, client, as_user, _ = hosted
    key = address_zip_tool.KEY
    settings.org_tool_grants = {"school": {key}}
    sent = []
    monkeypatch.setitem(address_zip_tool.run.__kwdefaults__, "lookup", sent.append)
    as_user("alice")
    bot = attach(client, create(client), [key]).json()
    published = client.post(f"/api/bots/{bot['id']}/publish", json={"version": bot["version"]})
    client.cookies.clear()
    path = f"/api/public/bots/{bot['id']}/rule-check"
    body = {"action": "explain", "snapshot": published.json()["revision_id"], "key": key,
            "focus": "consent", "question": "Who gets the address?"}
    runtime.completion = lambda *_: "The U.S. Census Bureau."
    assert client.post(path, json=body).json() == {"explanation": "The U.S. Census Bureau."}
    assert not sent
