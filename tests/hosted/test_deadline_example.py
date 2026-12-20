import pytest

from asklit.hosted.deadline_example import KEY, deadline_check_card, run_deadline_check


@pytest.mark.parametrize("event,check,cutoff,position,within", [
    ("2024-02-29", "2026-02-27", "2026-02-28", "before", True),
    ("2024-02-29", "2026-02-28", "2026-02-28", "on", True),
    ("2024-02-29", "2026-03-01", "2026-02-28", "after", False),
    ("2022-12-31", "2024-12-31", "2024-12-31", "on", True),
    ("2096-02-29", "2098-02-28", "2098-02-28", "on", True),
    ("2024-07-04", "2026-07-05", "2026-07-04", "after", False),
    ("9997-02-28", "9999-02-28", "9999-02-28", "on", True),
])
def test_fictional_anniversary_and_inclusive_cutoff(event, check, cutoff, position, within):
    result = run_deadline_check({"event_date": event, "as_of_date": check})
    assert (result["cutoff_date"], result["position"], result["within_example_window"]) == (cutoff, position, within)
    assert "fictional cutoff date" in result["answer"]
    assert result["rule"]["title"] == deadline_check_card()["title"]
    assert deadline_check_card()["key"] == KEY


@pytest.mark.parametrize("event,check", [
    ("20240229", "2026-01-01"), ("2024-2-29", "2026-01-01"),
    ("2023-02-29", "2026-01-01"), ("0000-01-01", "2026-01-01"),
    ("9998-01-01", "9998-01-01"), ("2024-01-01", "2023-12-31"),
    ("2024-01-01", "2026-01-01T00:00:00Z"), (True, "2026-01-01"),
])
def test_invalid_dates_never_get_a_fake_deadline(event, check):
    with pytest.raises(ValueError):
        run_deadline_check({"event_date": event, "as_of_date": check})


def test_studio_retires_demo_and_feel_guide_handles_leap_day():
    from asklit.hosted.feel_calculations import run_feel
    from asklit.hosted.management import draft_config
    from asklit.hosted.rules import rule_cards
    from asklit.hosted.schemas import BotConfig

    legacy = {"built_in_checks": [KEY]}
    assert BotConfig.model_validate(legacy).built_in_checks == []
    assert rule_cards(draft_config(legacy)) == []
    assert rule_cards(legacy)[0]["key"] == KEY
    for check, expected in [("2026-02-28", True), ("2026-03-01", False)]:
        result = run_feel([
            {"key": "anniversary", "type": "date", "expression": 'event_date + duration("P2Y")'},
            {"key": "within", "type": "boolean", "expression": "check_date between event_date and anniversary"},
        ], {"event_date": "2024-02-29", "check_date": check}, {"event_date": "date", "check_date": "date"})
        assert result == {"anniversary": "2026-02-28", "within": expected}
