from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from asklit.experiments import build_experiment_messages
from asklit.hosted.schemas import Profile
from asklit.prompt_dates import render_date_tokens


def test_date_token_resolves_at_request_time_in_specified_zone():
    now = datetime(2026, 12, 16, 1, 30, tzinfo=timezone.utc)
    prompt = "UTC {{today}}; local {{today:America/New_York}}."
    assert render_date_tokens(prompt, now=now) == "UTC 2026-12-16; local 2026-12-15."
    assert render_date_tokens("unchanged", now=now) == "unchanged"


def test_invalid_zone_is_not_guessed():
    with pytest.raises(ValidationError, match="IANA time zone"):
        Profile(prompt="{{today:Neverland/City}}")
    assert render_date_tokens("{{today:Neverland/City}}") == "{{today:Neverland/City}}"


def test_only_the_authors_prompt_receives_interpolation():
    raw = "{{today:UTC}}"
    messages = build_experiment_messages("Author date: " + raw, raw, [{"content": raw}])
    assert messages[0]["content"].startswith("Author date: " + datetime.now(timezone.utc).date().isoformat())
    assert messages[0]["content"].count(raw) == 1
    assert messages[-1] == {"role": "user", "content": raw}
