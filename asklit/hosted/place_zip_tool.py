"""Resolve supported Massachusetts place names without calling a model or geocoder."""
import re
from types import MappingProxyType

KEY = "place_zip_v1"
TITLE = "Find ZIP codes for a place"
DESCRIPTION = "Find possible ZIP codes from supported Massachusetts city or town names. No street address needed."
USPS_LOOKUP = "https://tools.usps.com/zip-code-lookup.htm"

# Geographic candidates, not an address database. Keep leading zeros.
PLACES = MappingProxyType({
    "cambridge": (
        "Cambridge", ("02138", "02139", "02140", "02141", "02142"),
        "https://www.cambridgema.gov/gis/gisdatadictionary/boundary/boundary_zipcodes",
    ),
    "brookline": (
        "Brookline", ("02135", "02215", "02445", "02446", "02467"),
        "https://www.brooklinema.gov/Broadband",
    ),
})
PREFIX = re.compile(r"^(?:i (?:am|live|stay) in|i['’]m in|i['’]m staying in|my town is|my city is|the (?:city|town) of) ")


def card():
    return {
        "key": KEY, "title": TITLE, "manual_only": True,
        "fields": [{
            "key": "place", "label": "City or town", "type": "text",
            "question": "What city or town are you in? For example, “I live in Cambridge, MA.” Skip your street address.",
        }],
    }


def _place_name(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 160 or any(ch.isdigit() for ch in value):
        return None
    text = " ".join(value.split()).casefold().rstrip(".!?")
    text = PREFIX.sub("", text)
    text = re.sub(r"(?:\s*,\s*|\s+)(?:massachusetts|m\.?a\.?)$", "", text).strip()
    return text or None


def run(facts):
    if set(facts) != {"place"}:
        raise ValueError("Provide the city or town name.")
    match = PLACES.get(_place_name(facts["place"]))
    rule = {"title": TITLE, "kind": "calculated", "groups": []}
    if not match:
        return {
            "status": "no_match", "rule": rule,
            "answer": "This pilot covers Cambridge and Brookline, Massachusetts. Enter just the city or town, or use USPS ZIP Code Lookup for an exact mailing address.",
            "source_url": USPS_LOOKUP, "source_label": "USPS ZIP Code Lookup",
        }
    city, zips, source = match
    return {
        "status": "matched", "rule": rule,
        "answer": (
            f"Possible ZIP codes for {city}, Massachusetts: {', '.join(zips)}. "
            "Choose only if you know your ZIP. For a mailing address, use USPS ZIP Code Lookup."
        ),
        "zip_candidates": list(zips),
        "source_url": source, "source_label": f"Town or city source: {city}",
        "resources": [{"title": "USPS ZIP Code Lookup", "url": USPS_LOOKUP}],
    }
