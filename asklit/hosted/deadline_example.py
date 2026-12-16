"""A fictional date-only calculation; not tied to a law or jurisdiction."""

import re
from datetime import date

KEY = "fictional_two_year_deadline"
TITLE = "Fictional two-year deadline"


def deadline_check_card():
    return {
        "key": KEY, "title": TITLE,
        "fields": [
            {"key": "event_date", "label": "Event date", "type": "text", "format": "date",
             "question": "What is the fictional event date? Enter YYYY-MM-DD, for example 2024-02-29."},
            {"key": "as_of_date", "label": "Date to check", "type": "text", "format": "date",
             "question": "What date should we check? Enter YYYY-MM-DD."},
        ],
    }


def _date(value, label):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise ValueError(f"Enter a valid {label} as YYYY-MM-DD.")


def run_deadline_check(facts):
    if set(facts) != {"event_date", "as_of_date"}:
        raise ValueError("Provide the fictional event date and the date to check.")
    event = _date(facts["event_date"], "event date")
    as_of = _date(facts["as_of_date"], "date to check")
    if event.year > 9997:
        raise ValueError("Use an event year no later than 9997 for this two-year example.")
    if as_of < event:
        raise ValueError("The date to check cannot be before the fictional event date.")
    # A two-year anniversary of February 29 is always in a non-leap year.
    day = 28 if (event.month, event.day) == (2, 29) else event.day
    cutoff = event.replace(year=event.year + 2, day=day)
    position = "before" if as_of < cutoff else "on" if as_of == cutoff else "after"
    included = as_of <= cutoff
    return {
        "status": "matched", "position": position, "cutoff_date": cutoff.isoformat(),
        "within_example_window": included,
        "answer": (
            f"The fictional cutoff date is {cutoff.isoformat()}. Your date is {position} the cutoff. "
            + ("It is within this example’s window. " if included else "It is outside this example’s window. ")
            + "The example uses two calendar years, includes the cutoff day, and moves a February 29 anniversary to February 28. "
              "It ignores weekends, holidays, delayed discovery, and pauses or extensions. This is not a legal deadline."
        ),
        "rule": {"title": TITLE, "kind": "calculated", "groups": [[
            {"label": "Fictional event date", "op": "equals", "value": event.isoformat()},
            {"label": "Date checked", "op": "equals", "value": as_of.isoformat()},
            {"label": "Fictional cutoff", "op": "equals", "value": cutoff.isoformat()},
        ]]},
    }
