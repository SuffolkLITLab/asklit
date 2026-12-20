"""Consent-gated ZIP suggestions from the Census Bureau's address ranges."""
import json
import re
from time import monotonic
from threading import BoundedSemaphore
from urllib.error import URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

USPS_LOOKUP = "https://tools.usps.com/zip-code-lookup.htm"

KEY = "address_zip_v1"
TITLE = "Look up a ZIP code by address"
DESCRIPTION = "With your permission, send only the address you enter to the U.S. Census Bureau for a ZIP suggestion."
ENDPOINT = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"
SOURCE = "https://www.census.gov/programs-surveys/geography/technical-documentation/complete-technical-documentation/census-geocoder.html"
BENCHMARK = "Public_AR_Current"
MAX_BYTES = 128_000
_LOOKUP_SLOTS = BoundedSemaphore(4)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def card():
    return {
        "key": KEY, "title": TITLE, "manual_only": True, "aliases": ["ZIP code", "ZIP lookup", "ZIP"],
        "external_provider": "U.S. Census Bureau",
        "fields": [
            {"key": "address", "label": "Street address, city, and state", "type": "text",
             "question": "Enter the U.S. street address, city, and two-letter state abbreviation. For example, 120 Main St, Cambridge MA."},
            {"key": "consent", "label": "Send this address to the U.S. Census Bureau", "type": "boolean",
             "question": "May we send only this address to the U.S. Census Bureau to look up a ZIP code?"},
        ],
    }


def _address(raw):
    if not isinstance(raw, str) or not 1 <= len(raw) <= 160 or not raw.isprintable():
        raise ValueError("Enter only a street address, city, and state.")
    address = raw.strip()
    # Deliberately require separate street/city/state. No URLs, lines, case notes or recipient names.
    if not re.fullmatch(r"[0-9]+[A-Za-z-]* [\w .#'’/-]+, *[^\W\d_][\w .'’-]*(?:, *| )[A-Za-z]{2}(?: +[0-9]{5}(?:-[0-9]{4})?)?", address):
        raise ValueError("Separate the street and city with a comma and use a two-letter state, as in 120 Main St, Cambridge MA.")
    if "www." in address.lower() or "/" in address:
        raise ValueError("Enter the street address as plain text.")
    return address


def address_from_question(question):
    """Suggest only a complete address from the participant's own words."""
    text = question.strip().rstrip("?.!")
    # Avoid selecting one of several addresses or including unrelated numbers.
    start = re.search(r"(?<!\S)[0-9]+[a-zA-Z-]* +", text)
    if not start:
        return None
    candidate = text[start.start():]
    try:
        return _address(candidate)
    except ValueError:
        return None


def _lookup(address):
    params = urlencode({"address": address, "benchmark": BENCHMARK, "format": "json"}, quote_via=quote)
    request = Request(ENDPOINT + "?" + params, headers={"Accept": "application/json"})
    deadline = monotonic() + 8
    with build_opener(_NoRedirect()).open(request, timeout=5) as response:
        if response.status != 200 or response.headers.get_content_type() != "application/json":
            raise ValueError("Unexpected response.")
        buffer = bytearray()
        while len(buffer) <= MAX_BYTES:
            if monotonic() > deadline:
                raise TimeoutError
            chunk = response.read1(min(8192, MAX_BYTES + 1 - len(buffer)))
            if not chunk:
                return json.loads(buffer)
            buffer.extend(chunk)
        raise ValueError("Response too large.")


def run(facts, *, lookup=_lookup):
    if set(facts) != {"address", "consent"} or type(facts["consent"]) is not bool:
        raise ValueError("Confirm whether to send the address.")
    rule = {"title": TITLE, "kind": "calculated", "groups": []}
    fallback = {"source_url": USPS_LOOKUP, "source_label": "USPS ZIP Code Lookup", "rule": rule}
    if not facts["consent"]:
        return {**fallback, "status": "no_match", "answer": "No address was sent. You can look it up yourself with USPS."}
    address = _address(facts["address"])
    if not _LOOKUP_SLOTS.acquire(blocking=False):
        return {**fallback, "status": "no_match", "answer": "ZIP lookup is busy. Try again or look it up with USPS."}
    try:
        result = lookup(address)["result"]
        if result["input"]["address"]["address"] != address:
            raise ValueError("Unverified match.")
        matches = result["addressMatches"]
        if not isinstance(matches, list) or len(matches) > 20:
            raise ValueError("Unexpected matches.")
        zips = set()
        for match in matches:
            zip_code = match["addressComponents"].get("zip", "")
            if not isinstance(zip_code, str) or not re.fullmatch(r"[0-9]{5}", zip_code):
                raise ValueError("Unverified ZIP.")
            zips.add(zip_code)
    except (URLError, OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return {**fallback, "status": "no_match", "answer": "The Census lookup could not verify a ZIP. Try USPS ZIP Code Lookup."}
    finally:
        _LOOKUP_SLOTS.release()
    if not zips:
        return {**fallback, "status": "no_match", "answer": "Census found no matching address. Try USPS ZIP Code Lookup."}
    candidates = sorted(zips)
    return {
        "status": "matched", "rule": rule, "zip_candidates": candidates,
        "answer": "Census ZIP suggestions: " + ", ".join(candidates) + ". Confirm the mailing ZIP with USPS.",
        "source_url": SOURCE, "source_label": "U.S. Census Bureau Geocoder",
        "resources": [{"title": "USPS ZIP Code Lookup", "url": USPS_LOOKUP}],
    }
