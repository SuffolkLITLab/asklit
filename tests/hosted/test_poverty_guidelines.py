import pytest

from asklit.hosted.poverty_guidelines import poverty_check_card, poverty_guideline, run_poverty_check


@pytest.mark.parametrize("zone,expected", [
    ("us", [15960, 21640, 27320, 33000, 38680, 44360, 50040, 55720, 61400]),
    ("Alaska", [19950, 27050, 34150, 41250, 48350, 55450, 62550, 69650, 76750]),
    ("Hawaii", [18360, 24890, 31420, 37950, 44480, 51010, 57540, 64070, 70600]),
])
def test_all_published_entries_and_additional_person(zone, expected):
    assert [poverty_guideline(2026, zone, n) for n in range(1, 10)] == expected


@pytest.mark.parametrize("year,zone,size", [
    (2027, "us", 1), ("2026", "us", 1), (2026, "Puerto Rico", 1),
    (2026, "Guam", 1), (2026, "us", True), (2026, "us", 0),
    (2026, "us", 1.5), (2026, "us", float("inf")),
])
def test_no_fallback_for_unsupported_or_invalid_inputs(year, zone, size):
    with pytest.raises(ValueError):
        poverty_guideline(year, zone, size)


def test_check_result_and_provenance(monkeypatch):
    monkeypatch.setattr("asklit.hosted.poverty_guidelines._fetch_api", lambda url: {})
    facts = {"year": 2026.0, "zone": " Washington, DC ", "household_size": 4.0}
    result = run_poverty_check(facts)
    assert result["annual_usd"] == 33000
    assert "$33,000 per year" in result["answer"]
    assert "100% of the guideline" in result["answer"]
    assert result["source_url"] == "https://aspe.hhs.gov/poverty-guidelines/"
    assert result["rule"]["title"] == poverty_check_card()["title"]
    with pytest.raises(ValueError):
        run_poverty_check({**facts, "income": 1234})


def test_can_use_recognized_state_names_and_abbreviations():
    for location in ("Massachusetts", "MA", "New Hampshire", "north carolina", "CA"):
        assert poverty_guideline(2026, location, 1) == 15960


def test_api_and_fallback_only_for_requested_year(monkeypatch):
    from asklit.hosted import poverty_guidelines as module

    facts = {"year": 2026, "zone": "Alaska", "household_size": 9}
    url = f"{module.API_BASE}/2026/ak/9"
    payload = {"status": 200, "data": {"year": "2026", "state": "AK", "household_size": "9", "income": 76750}}
    seen = []
    def fetch(target):
        seen.append(target)
        return payload

    monkeypatch.setattr(module, "_fetch_api", fetch)
    result = run_poverty_check(facts)
    assert (result["annual_usd"], result["source_url"], result["source_mode"]) == (76750, url, "api")
    assert seen == [url]
    for mismatch in ({"year":"2025"}, {"state":"HI"}, {"household_size":"8"}, {"income":999999999}):
        monkeypatch.setattr(module, "_fetch_api", lambda _: {**payload, "data": {**payload["data"], **mismatch}})
        result = run_poverty_check(facts)
        assert result["annual_usd"] == 76750
        assert result["source_mode"] == "published_table"
    def timeout(_):
        raise module.httpx.ConnectTimeout("timeout")
    monkeypatch.setattr(module, "_fetch_api", timeout)
    assert run_poverty_check(facts)["source_mode"] == "published_table"
    with pytest.raises(ValueError, match="guideline for .* is unavailable"):
        run_poverty_check({**facts, "year": 2027})


def test_poverty_check_is_opt_in_and_uses_confirmed_answers(hosted, monkeypatch):
    from asklit.hosted import poverty_guidelines
    from test_decision_rules import create
    _, _, runtime, c, as_user, _ = hosted
    as_user("alice")
    bot = create(c)
    base = f"/api/bots/{bot['id']}"
    public = f"/api/public/bots/{bot['id']}"
    c.post(base + "/publish", json={"version":bot["version"]}).raise_for_status()
    assert c.get(public).json()["rule_checks"] == []
    draft = c.put(base, json={"version": bot["version"],
        "config": {**bot["config"], "built_in_checks": [poverty_guidelines.KEY]}}).json()
    assert c.get(public).json()["rule_checks"] == []
    assert c.post(base + "/export").status_code == 422
    c.post(base + "/publish", json={"version":draft["version"]}).raise_for_status()
    metadata = c.get(public).json()
    assert [rule["key"] for rule in metadata["rule_checks"]] == [poverty_guidelines.KEY]
    seen = []
    def fetch(url):
        seen.append(url)
        return {"status":200, "data":{"year":"2026","state":"US","household_size":"4","income":33000}}
    monkeypatch.setattr(poverty_guidelines, "_fetch_api", fetch)
    request = {"action":"run", "key":poverty_guidelines.KEY, "snapshot":metadata["rule_snapshot"],
               "confirmed":True, "facts":{"year":2026,"zone":"Massachusetts","household_size":4}}
    assert c.post(public + "/rule-check", json={**request, "confirmed":False}).status_code == 422
    assert not seen
    result = c.post(public + "/rule-check", json=request).json()
    assert result["annual_usd"] == 33000 and result["source_mode"] == "api"
    assert seen == [poverty_guidelines.API_BASE + "/2026/us/4"]


@pytest.mark.parametrize("income,comparison", [(0, "below"), (15959.99, "below"), (15960, "equal to"), (15960.01, "above")])
def test_compare_annual_income(monkeypatch, income, comparison):
    monkeypatch.setattr("asklit.hosted.poverty_guidelines._fetch_api", lambda url: {})
    result = run_poverty_check({"year": 2026, "zone": "MA", "household_size": 1, "annual_income": income})
    assert f"is {comparison} the federal poverty guideline" in result["answer"]


def test_omitting_year_uses_clock_not_last_available_table(monkeypatch):
    from asklit.hosted import poverty_guidelines as module

    monkeypatch.setattr(module, "current_year", lambda: 2031)
    monkeypatch.setattr(module, "_fetch_api", lambda url: {})
    facts = {"zone": "MA", "household_size": 1}
    with pytest.raises(ValueError, match="2031"):
        run_poverty_check(facts)
    assert run_poverty_check({**facts, "year": 2026})["annual_usd"] == 15960


def test_typed_state_is_a_direct_answer_with_no_model_call(hosted):
    from test_decision_rules import create
    _, _, _, c, as_user, calls = hosted
    as_user("alice")
    bot = create(c)
    base = f"/api/bots/{bot['id']}"
    card = poverty_check_card()
    draft = c.put(base, json={"version": bot["version"],
        "config": {**bot["config"], "built_in_checks": [card["key"]]}}).json()
    for state in ("MA", "Massachusetts", "Alaska", "Washington, DC"):
        result = c.post(base + "/rule-check", json={
            "action": "suggest", "key": card["key"], "snapshot": str(draft["version"]),
            "focus": "zone", "description": state,
        })
        assert result.json() == {"facts": {"zone": state}, "direct": True}
    assert not calls


def test_only_omitted_area_defaults_to_contiguous_states(monkeypatch):
    monkeypatch.setattr("asklit.hosted.poverty_guidelines._fetch_api", lambda url: {})
    facts = {"year": 2026, "household_size": 1}
    assert run_poverty_check(facts)["annual_usd"] == 15960
    for zone, amount in (("lower 48", 15960), ("AK", 19950), ("HI", 18360)):
        assert run_poverty_check({**facts, "zone": zone})["annual_usd"] == amount
    for zone in (None, "", "Guam"):
        with pytest.raises(ValueError):
            run_poverty_check({**facts, "zone": zone})
