"""Expand date tokens only in author-controlled system instructions."""

import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_TODAY = re.compile(r"\{\{\s*today\s*(?::\s*([^{}]*?)\s*)?\}\}")


def _zone(match):
    name = match.group(1)
    if name is None or name == "UTC":
        return timezone.utc
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("Use an IANA time zone in the today token, such as America/New_York.") from None


def validate_date_tokens(prompt):
    for match in _TODAY.finditer(prompt):
        _zone(match)
    return prompt


def render_date_tokens(prompt, *, now=None):
    instant = now if now is not None else datetime.now(timezone.utc)

    def current_date(match):
        try:
            return instant.astimezone(_zone(match)).date().isoformat()
        except ValueError:
            # Standalone configurations may not have gone through Studio validation.
            return match.group(0)

    return _TODAY.sub(current_date, prompt)
