
import pytest

from asklit.hosted.contributors import DEFAULT_ID, contributor_workspace
from asklit.hosted.models import Membership
from asklit.hosted.tool_registry import KEY, REGISTRY, read_grants
from test_decision_rules import create, library, sample, save


def attach(client, bot, keys):
    return client.put(f"/api/bots/{bot['id']}", json={
        "version": bot["version"], "config": {**bot["config"], "registered_tools": keys},
    })


def test_grant_controls_preview_public_restore_and_export(hosted):
    settings, _, _, c, as_user, calls = hosted
    settings.org_tool_grants = {"school": {KEY}}
    as_user("alice")
    bot = create(c)
    assert bot["available_tools"] == [REGISTRY[KEY].summary()]
    route = f"/api/bots/{bot['id']}"
    public = f"/api/public/bots/{bot['id']}"
    assert attach(c, bot, ["unregistered_v1"]).status_code == 422
    assert attach(c, bot, [KEY, KEY]).status_code == 422
    assert KEY not in str(bot["rule_checks"])
    attached = attach(c, bot, [KEY])
    assert attached.status_code == 200, attached.text
    bot = attached.json()
    assert [card["key"] for card in bot["rule_checks"]] == [KEY]
    body = {"action": "run", "confirmed": True, "key": KEY, "snapshot": str(bot["version"]),
            "facts": {"start_date": "2024-02-28", "days": 1}}
    result = c.post(route + "/rule-check", json=body)
    assert result.status_code == 200, result.text
    assert "2024-02-29" in result.json()["answer"]
    assert KEY not in c.get(route + "/workspace").text
    assert c.post(route + "/export").status_code == 422
    published = c.post(route + "/publish", json={"version": bot["version"]})
    assert published.status_code == 200, published.text
    rev = published.json()["revision_id"]
    c.cookies.clear()
    assert [card["key"] for card in c.get(public).json()["rule_checks"]] == [KEY]
    body["snapshot"] = rev
    assert c.post(public + "/rule-check", json={**body, "confirmed": False}).status_code == 422
    result = c.post(public + "/rule-check", json=body)
    assert result.status_code == 200, result.text
    assert "2024-02-29" in result.json()["answer"]
    assert not calls

    settings.org_tool_grants["school"] = frozenset()
    assert c.get(public).json()["rule_checks"] == []
    assert c.post(public + "/rule-check", json=body).status_code == 404
    as_user("alice")
    assert c.get(route).json()["available_tools"] == []
    assert c.post(route + "/rule-check", json={**body, "snapshot": str(bot["version"])}).status_code == 404
    assert c.post(route + "/publish", json={"version": bot["version"]}).status_code == 403
    assert c.post(route + f"/revisions/{rev}/activate").status_code == 403
    assert attach(c, bot, [KEY]).status_code == 403
    assert attach(c, bot, []).status_code == 200


def test_explicit_restrictions_are_scoped_and_contributors_can_use_tools(hosted):
    settings, store, _, c, as_user, _ = hosted
    settings.org_tool_grants = {"school": {KEY}, "other": set()}
    with store.transaction() as db:
        contributor_workspace(db)
        db.add(Membership(org_id=DEFAULT_ID, user_id="alice", role="member"))
    as_user("outsider")
    other = create(c, "other")
    assert other["available_tools"] == []
    assert attach(c, other, [KEY]).status_code == 403
    as_user("alice")
    default = create(c, DEFAULT_ID)
    assert default["supports_tool_grants"]
    assert default["rule_checks"] == []
    assert {tool["key"] for tool in default["available_tools"]} == {
        key for key, tool in REGISTRY.items() if not tool.requires_directory
    }
    assert attach(c, default, [KEY]).status_code == 200
    settings.org_feel_publishers = {DEFAULT_ID: {"alice"}}
    assert c.get(library(default)).json() == {"can_publish": False, "rules": []}


def test_approved_author_can_create_but_not_replace_a_library_rule(hosted):
    settings, _, _, c, as_user, _ = hosted
    settings.org_feel_publishers = {"school": {"alice", "outsider"}}
    as_user("alice")
    author_rule = sample()
    bot = save(c, create(c), author_rule)
    path = library(bot)
    params = {"version": bot["version"], "key": author_rule["key"]}
    assert c.get(path).json()["can_publish"] is True
    assert c.post(path, json=params).status_code == 200
    assert c.post(path, json=params).status_code == 409
    as_user("owner")
    assert c.post(path, json=params).status_code == 200
    as_user("bob")
    assert c.get(path).status_code == 404
    bob_bot = create(c)
    assert c.get(library(bob_bot)).json() == {"can_publish": False, "rules": [author_rule]}
    as_user("outsider")
    assert c.get(library(create(c, "other"))).json() == {"can_publish": True, "rules": []}
    as_user("alice")
    settings.org_feel_publishers.clear()
    assert c.post(path, json=params).status_code == 404


@pytest.mark.parametrize("bad", ["[]", '{"school":true}', '{"school":["unknown_v1"]}',
    '{"school":["calendar_days_v1","calendar_days_v1"]}', '{"school":[],"school":[]}'])
def test_bad_tool_grant_configuration_fails_closed(bad):
    with pytest.raises(ValueError, match="TEST_GRANTS"):
        read_grants(bad, "TEST_GRANTS", REGISTRY)


@pytest.mark.parametrize("facts", [
    {"start_date": "2023-02-29", "days": 1}, {"start_date": "2024-02-28", "days": True},
    {"start_date": "2024-02-28", "days": 1.5}, {"start_date": "9999-12-31", "days": 1},
])
def test_calendar_rejects_invalid_inputs(facts):
    with pytest.raises(ValueError):
        REGISTRY[KEY].run(facts)


def test_retired_place_lookup_cannot_enable_address_sharing(hosted):
    from asklit.hosted.models import Bot

    settings, store, _, client, as_user, _ = hosted
    old = "place_zip_v1"
    assert old not in REGISTRY
    settings.org_tool_grants = read_grants('{"school":["place_zip_v1","calendar_days_v1"]}', "tools", REGISTRY)
    assert settings.org_tool_grants["school"] == {KEY}
    as_user("alice")
    bot = create(client)
    path = f"/api/bots/{bot['id']}"
    with store.transaction() as db:
        saved = db.get(Bot, bot["id"])
        saved.draft = {**saved.draft, "registered_tools": [old, KEY]}
    assert [item["key"] for item in client.get(path).json()["rule_checks"]] == [KEY]
    client.post(path + "/publish", json={"version": bot["version"]}).raise_for_status()
    assert attach(client, bot, [old, KEY]).json()["config"]["registered_tools"] == [KEY]


def test_feature_switches_pause_checks_independently_and_preserve_configuration(hosted):
    settings, _, _, c, as_user, _ = hosted
    settings.org_tool_grants = {"school": {KEY}}
    as_user("alice")
    bot = create(c)
    route = f"/api/bots/{bot['id']}"
    rule = sample()
    poverty = "federal_poverty_guideline"
    config = {**bot["config"], "rules": [rule], "registered_tools": [KEY], "built_in_checks": [poverty]}
    for tools, rules, expected in [
        (False, True, {rule["key"]}),
        (True, False, {KEY, poverty}),
        (False, False, set()),
        (True, True, {KEY, poverty, rule["key"]}),
    ]:
        config.update(tools_enabled=tools, rules_enabled=rules)
        response = c.put(route, json={"version": bot["version"], "config": config})
        assert response.status_code == 200, response.text
        bot = c.get(route).json()
        config = bot["config"]
        assert {card["key"] for card in bot["rule_checks"]} == expected
        if not expected:
            c.post(route + "/export").raise_for_status()
            for key in (KEY, poverty, rule["key"]):
                assert c.post(route + "/rule-check", json={
                    "action": "run", "confirmed": True, "snapshot": str(bot["version"]), "key": key, "facts": {},
                }).status_code == 404
            assert c.post(route + "/publish", json={"version": bot["version"]}).status_code == 200
            assert c.get(f"/api/public/bots/{bot['id']}").json()["rule_checks"] == []
            other = create(c)
            response = c.post(f"/api/bots/{other['id']}/workspace", json={
                "version": other["version"], "yaml": c.get(route + "/workspace").text,
            })
            assert response.status_code == 200, response.text
            imported = response.json()["bot"]
            assert imported["config"]["rules"][0]["key"] == rule["key"]
            assert imported["config"]["built_in_checks"] == [poverty]
            assert imported["rule_checks"] == []
