"""Versioned, deterministic HHS poverty guideline lookup (not program eligibility)."""

import json
import re
from datetime import datetime, timezone
from decimal import Decimal

import httpx

API_BASE = "https://aspe.hhs.gov/topics/poverty-economic-mobility/poverty-guidelines/api"

TITLE = "Federal poverty guideline"
KEY = "federal_poverty_guideline"
SOURCES = {2026: "https://aspe.hhs.gov/poverty-guidelines/"}
# Official 100%-of-guideline annual USD amounts for households 1–8, plus the increment.
_TABLES = {
    2026: {
        "us": ((15960, 21640, 27320, 33000, 38680, 44360, 50040, 55720), 5680),
        "ak": ((19950, 27050, 34150, 41250, 48350, 55450, 62550, 69650), 7100),
        "hi": ((18360, 24890, 31420, 37950, 44480, 51010, 57540, 64070), 6530),
    },
}
DEFAULT_AREA = "Lower 48 states and DC"
_ZONE_LABELS = {
    "us": "the 48 contiguous states and Washington, DC",
    "ak": "Alaska",
    "hi": "Hawaii",
}
_ZONE_CODES = {
    "us": "us", "ak": "ak", "hi": "hi", "alaska": "ak", "hawaii": "hi",
    "48 contiguous states and washington, dc": "us", "48 contiguous states and dc": "us",
    DEFAULT_AREA.casefold(): "us", "lower 48": "us", "lower 48 states": "us", "lower 48 and dc": "us",
    "48 contiguous states": "us", "contiguous states": "us",
    "48 contiguous states and the district of columbia": "us",
    "district of columbia": "us", "washington, dc": "us", "washington dc": "us", "dc": "us",
}

# Map only recognized US postal abbreviations and state names; never default a territory.
_ZONE_CODES.update(dict.fromkeys(
    (alias for entry in """
    al alabama|az arizona|ar arkansas|ca california|co colorado|ct connecticut|
    de delaware|fl florida|ga georgia|id idaho|il illinois|in indiana|ia iowa|
    ks kansas|ky kentucky|la louisiana|me maine|md maryland|ma massachusetts|
    mi michigan|mn minnesota|ms mississippi|mo missouri|mt montana|ne nebraska|
    nv nevada|nh new hampshire|nj new jersey|nm new mexico|ny new york|
    nc north carolina|nd north dakota|oh ohio|ok oklahoma|or oregon|pa pennsylvania|
    ri rhode island|sc south carolina|sd south dakota|tn tennessee|tx texas|
    ut utah|vt vermont|va virginia|wa washington|wv west virginia|wi wisconsin|wy wyoming
    """.split("|") for alias in entry.strip().split(" ", 1)),
    "us",
))


def _whole_number(value):
    if type(value) is int or (type(value) is float and value.is_integer()):
        return int(value)
    return None


def _zone_code(zone):
    return _ZONE_CODES.get(" ".join(zone.casefold().split()).removeprefix("the ")) if isinstance(zone, str) else None


def geographic_area(value):
    return value if _zone_code(value) else None


def area_for_question(question, quoted):
    """Resolve exceptions even when a direct chat request skips model extraction."""
    if re.search(r"\b(?:Puerto Rico|Guam|Virgin Islands|American Samoa|Northern Mariana Islands|"
                 r"(?-i:PR|GU|VI|MP)|in (?-i:AS))\b", question, re.I):
        return None
    areas = set()
    if re.search(r"\b(?:Alaska|AK)\b", question, re.I):
        areas.add("Alaska")
    # A greeting such as "Hi, what is the FPL?" supplies no location.
    if re.search(r"\b(?:Hawai['’ʻ]?i|(?:in|for|from) HI)\b", question, re.I) or re.search(
        r"(?<=\S)\s+HI\b", question
    ):
        areas.add("Hawaii")
    if areas:
        if len(areas) > 1 or re.search(r"\b(?:not|instead|rather than|except|lower 48)\b", question, re.I):
            return None
        return areas.pop()
    return quoted if quoted and quoted.casefold() != "hi" else DEFAULT_AREA


def poverty_guideline(year, zone, household_size):
    """Return the published annual 100% guideline in USD; never infer year or zone."""
    year = _whole_number(year)
    size = _whole_number(household_size)
    code = _zone_code(zone)
    if year not in _TABLES:
        raise ValueError("Only 2026 is available in the local HHS fallback table.")
    if code is None:
        raise ValueError("Choose the 48 contiguous states and Washington, DC; Alaska; or Hawaii.")
    if size is None or not 1 <= size <= 1_000_000_000_000:
        raise ValueError("Enter a positive whole household size.")
    values, increment = _TABLES[year][code]
    return values[size - 1] if size <= 8 else values[-1] + (size - 8) * increment


def current_year():
    return datetime.now(timezone.utc).year


def poverty_check_card():
    return {
        "key": KEY, "title": TITLE,
        "aliases": ["FPL", "federal poverty level", "federal poverty line", "federal poverty guidelines"],
        "fields": [
            {"key": "year", "label": "Guideline year", "type": "number", "default": current_year(),
             "question": "Which guideline year should I look up? Enter the four-digit year."},
            {"key": "zone", "label": "Geographic area", "type": "text", "format": "us_state",
             "default": DEFAULT_AREA,
             "question": "Which U.S. state or Washington, DC should I use?"},
            {"key": "household_size", "label": "Household size", "type": "number",
             "question": "How many people are in the household for this lookup?", "whole": True},
            {"key": "annual_income", "label": "Annual household income in dollars", "type": "number",
             "on_demand": True,
             "request_terms": ["earn", "make", "below", "under", "above", "over", "less than", "more than", "compare"],
             "exclude_terms": ["%", "percent"],
             "question": "What annual household income should I compare with the guideline? Enter a yearly amount in dollars."},
        ],
    }


def _api_int(value):
    if type(value) is int:
        return value
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 16:
        return int(value)
    return None


def _fetch_api(url):
    with httpx.stream("GET", url, timeout=2.0, follow_redirects=False) as response:
        response.raise_for_status()
        body = bytearray()
        for chunk in response.iter_bytes(chunk_size=1024):
            body.extend(chunk)
            if len(body) > 8192:
                raise ValueError("HHS response is too large.")
    return json.loads(body)


def _lookup(year, zone, size):
    if year is None or not 1983 <= year <= 9999:
        raise ValueError("Enter a four-digit HHS guideline year, beginning with 1983.")
    if zone not in _ZONE_LABELS:
        raise ValueError("Choose a U.S. state or Washington, DC.")
    if size is None or not 1 <= size <= 1_000_000_000_000:
        raise ValueError("Enter a positive whole household size.")
    known = poverty_guideline(year, zone, size) if year in _TABLES else None
    url = f"{API_BASE}/{year}/{zone}/{size}"
    try:
        payload = _fetch_api(url)
        data = payload.get("data") if isinstance(payload, dict) else None
        if isinstance(data, dict) and _api_int(payload.get("status")) == 200:
            amount = _api_int(data.get("income"))
            state = data.get("state")
            if (
                _api_int(data.get("year")) == year and _api_int(data.get("household_size")) == size
                and isinstance(state, str) and state.casefold() == zone
                and amount is not None and 0 < amount <= 100_000 * size
                and (known is None or amount == known)
            ):
                return amount, url, "api"
    except (httpx.HTTPError, ImportError, ValueError):
        pass
    if known is not None:
        return known, SOURCES[year], "published_table"
    raise ValueError(f"The HHS guideline for {year} is unavailable. Check the year or try again later.")


def run_poverty_check(facts):
    if set(facts) - {"year", "zone", "annual_income"} != {"household_size"}:
        raise ValueError("Provide the household size.")
    year = _whole_number(facts.get("year", current_year()))
    size = _whole_number(facts["household_size"])
    zone = _zone_code(facts.get("zone", DEFAULT_AREA))
    if "annual_income" in facts:
        income = facts["annual_income"]
        if (type(income) not in (float, int) or not 0 <= income <= 1e12
                or Decimal(str(income)).normalize().as_tuple().exponent < -2):
            raise ValueError("Enter a nonnegative annual income in dollars and cents.")
    amount, source_url, source_mode = _lookup(year, zone, size)
    answer = (f"The {year} HHS poverty guideline for a household of {size} in "
              f"{_ZONE_LABELS[zone]} is ${amount:,} per year (100% of the guideline).")
    if "annual_income" in facts:
        position = "below" if income < amount else "above" if income > amount else "equal to"
        answer = f"The annual income you entered is {position} the federal poverty guideline. " + answer
    return {
        "status": "matched",
        "answer": answer,
        "rule": {"title": TITLE, "kind": "matched", "groups": [[
            {"label": "Guideline year", "op": "equals", "value": year},
            {"label": "Geographic area", "op": "equals", "value": _ZONE_LABELS[zone]},
            {"label": "Household size", "op": "equals", "value": size},
        ]]},
        "source_url": source_url,
        "source_mode": source_mode,
        "source_label": f"HHS ASPE {year} Poverty Guidelines",
        "annual_usd": amount,
    }
