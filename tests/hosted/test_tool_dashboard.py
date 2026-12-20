from sqlalchemy import select

from asklit.hosted.contributors import DEFAULT_ID, contributor_workspace
from asklit.hosted.models import Audit, Membership
from asklit.hosted.tool_registry import KEY, REGISTRY
from test_approval_requests import operator
from test_decision_rules import create, library, sample, save
from test_tool_registry import attach


def test_operator_tool_revoke_applies_to_an_existing_publication(hosted):
    settings, store, _, c, as_user, _ = hosted
    settings.org_tool_grants = {"school": {KEY}}
    path = "/api/operator/organizations/school/tool-grants"
    as_user("alice")
    bot = create(c)
    route = f"/api/bots/{bot['id']}"
    bot = attach(c, bot, [KEY]).json()
    rev = c.post(route + "/publish", json={"version": bot["version"]}).json()["revision_id"]
    public = f"/api/public/bots/{bot['id']}"
    check = {"action": "run", "confirmed": True, "key": KEY, "snapshot": rev,
             "facts": {"start_date": "2024-02-28", "days": 1}}
    assert c.get(path).status_code == 403
    assert c.put(path + "/" + KEY, json={"approved": False}).status_code == 403
    assert c.post(public + "/rule-check", json=check).status_code == 200
    as_user("owner")  # Ordinary organization owner; not yet operator.
    assert c.get(path).status_code == 403

    operator(hosted)

    def calendar_approved(response):
        response.raise_for_status()
        return next(tool["approved"] for tool in response.json() if tool["key"] == KEY)

    assert calendar_approved(c.get(path)) is True
    assert c.put(path + "/" + KEY, json={"approved": False}, headers={"x-csrf-token": "bad"}).status_code == 403
    assert c.put(path + "/unknown_tool", json={"approved": False}).status_code == 404
    revoked = c.put(path + "/" + KEY, json={"approved": False})
    assert calendar_approved(revoked) is False
    assert settings.org_tool_grants["school"] == {KEY}  # Still overridden.
    assert c.get(public).json()["rule_checks"] == []
    assert c.post(public + "/rule-check", json=check).status_code == 404
    assert c.get(route).json()["available_tools"] == []
    assert c.post(route + f"/revisions/{rev}/activate").status_code == 403
    assert calendar_approved(c.put(path + "/" + KEY, json={"approved": True})) is True
    assert c.post(public + "/rule-check", json=check).status_code == 200
    with store.transaction() as db:
        operations = [(a.action, a.target) for a in db.scalars(select(Audit).where(Audit.action.in_(("tool.approve", "tool.revoke"))))]
    assert set(operations) == {("tool.revoke", KEY), ("tool.approve", KEY)}


def test_rule_sharing_approval_is_scoped_and_revocable(hosted):
    settings, store, _, c, as_user, _ = hosted
    with store.transaction() as db:
        contributor_workspace(db)
        db.add(Membership(org_id=DEFAULT_ID, user_id="alice", role="member"))
    operator(hosted)
    base = "/api/operator/organizations"
    path = base + "/school/members/alice/rule-publishing"
    assert c.put(base + "/school/members/outsider/rule-publishing", json={"approved": True}).status_code == 404
    assert c.put(base + f"/{DEFAULT_ID}/members/alice/rule-publishing", json={"approved": True}).status_code == 404
    assert c.put(path, json={"approved": True}).json() == {"approved": True}
    settings.org_feel_publishers = {"school": {"alice"}}
    roster = c.get(base + "/school/members").json()
    assert next(m for m in roster if m["id"] == "alice")["rule_publishing_approved"] is True
    as_user("alice")
    rule = sample()
    bot = save(c, create(c), rule)
    params = {"version": bot["version"], "key": rule["key"]}
    assert c.get(library(bot)).json()["can_publish"] is True
    assert c.post(library(bot), json=params).status_code == 200

    as_user("owner")
    assert c.put(path, json={"approved": False}).json() == {"approved": False}
    as_user("alice")
    assert c.get(library(bot)).json() == {"can_publish": False, "rules": [rule]}
    assert c.post(library(bot), json=params).status_code == 404


def test_operator_can_restrict_default_tools_without_changing_other_workspaces(hosted):
    _, store, _, client, _, _ = hosted
    with store.transaction() as db:
        contributor_workspace(db)
    operator(hosted)
    base = "/api/operator/organizations"
    orgs = {org["id"]: org for org in client.get(base).json()["organizations"]}
    assert orgs[DEFAULT_ID]["can_manage_tools"]
    assert not orgs[DEFAULT_ID]["can_manage_rule_sharing"]
    assert orgs["school"]["can_manage_rule_sharing"]

    def approved(org):
        response = client.get(f"{base}/{org}/tool-grants")
        response.raise_for_status()
        return {tool["key"] for tool in response.json() if tool["approved"]}

    assert approved(DEFAULT_ID) == set(REGISTRY)
    client.put(f"{base}/{DEFAULT_ID}/tool-grants/{KEY}", json={"approved": False}).raise_for_status()
    assert approved(DEFAULT_ID) == set(REGISTRY) - {KEY}
    assert approved("school") == set(REGISTRY)
