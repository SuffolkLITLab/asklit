"""Search the public Connecticut 211 site for a fixed topic and a validated locality."""
import json
import re
from threading import BoundedSemaphore
from time import monotonic
from urllib.parse import urlencode

import httpx
from bs4 import BeautifulSoup

SEARCH = "https://www.211ct.org/search"
_SLOTS = BoundedSemaphore(3)
# Only these terms and a Census locality enter the search. The second expression
# checks relevance because the site's results can include unrelated programs.
_TOPICS = (
    (r"evict\w*", "eviction prevention", r"evict\w*"),
    (r"rent\w* (?:deposit|security)|security deposit", "rental deposit assistance", r"deposit"),
    (r"rent|rental|arrears", "rent payment assistance", r"rent|rental|arrears"),
    (r"food|groceries|hungry|pantr\w*", "food pantries", r"food|pantr\w*|groceries"),
    (r"electric\w*|power bill", "electric service payment assistance", r"electric\w*|eversource"),
    (r"heat\w*|energy bill", "heating fuel payment assistance", r"heat\w*|fuel|energy"),
    (r"shelters?|homeless\w*", "homeless shelter", r"shelter|homeless\w*"),
    (r"child care|childcare|daycare", "child care", r"child care|childcare|day care"),
    (r"legal aid|legal help", "legal aid", r"legal|attorney"),
)


def _request(client, method, deadline, **kwargs):
    with client.stream(method, SEARCH, **kwargs) as response:
        response.raise_for_status()
        body = bytearray()
        for chunk in response.iter_bytes(chunk_size=8192):
            if len(body) + len(chunk) > 750_000 or monotonic() > deadline:
                raise ValueError("Search exceeded limits")
            body.extend(chunk)
    return body


def _search(params):
    # The public search form uses a session and form token. Each search gets
    # its own session. No visitor cookies, login credentials or conversation.
    deadline = monotonic() + 10
    with httpx.Client(timeout=5, follow_redirects=False) as client:
        html = _request(client, "GET", deadline)
        token = BeautifulSoup(bytes(html), "html.parser").select_one('meta[name="csrf-token"]')
        if not token or not token.get("content"):
            raise ValueError("Search form unavailable")
        headers = {"X-CSRF-Token": token["content"], "Accept": "application/json"}
        data = json.loads(_request(client, "POST", deadline, headers=headers, json=params))
        if not isinstance(data, dict) or not isinstance(data.get("results"), list):
            raise TypeError("Unexpected search response")
        return data["results"]


def _plain(value, limit):
    if isinstance(value, str) and len(value) <= limit and value.isprintable() and not re.search(r"[<>]|https?://", value):
        return value.strip()
    return ""


def _listing(row, relevant):
    if not isinstance(row, dict) or row.get("status") != "Active":
        return None
    name = _plain(row.get("name"), 140)
    link = row.get("link")
    if not name or not isinstance(link, str) or not re.fullmatch(r"https://www\.211ct\.org/search/[0-9]+", link):
        return None
    eligibility = _plain(row.get("eligibility"), 180)
    description = str(row.get("description", ""))[:2500]
    if re.search(r"\b(?:donor|donation\w*|volunteer\w*|collections?)\b", name, re.IGNORECASE):
        return None
    if not re.search(rf"\b(?:{relevant})\b", name + " " + description, re.IGNORECASE):
        return None
    if re.search(r"\b(?:temporarily closed|no longer accepting|funds exhausted|program suspended)\b",
                 description, re.IGNORECASE):
        return None
    notes = [f"Eligibility — {eligibility}" if eligibility else "Check eligibility with the program."]
    application = _plain(row.get("application_process"), 110)
    if application and "www." not in application:
        notes.append(f"How to apply — {application}")
    item = {"title": name, "url": link, "description": " · ".join(notes)}
    for field in ("program_site_phones", "program_phones"):
        phones = row.get(field)
        if isinstance(phones, dict) and phones.get("phone_1_name") == "Voice":
            phone = _plain(phones.get("phone_1"), 24)
            if re.fullmatch(r"\d{3}-\d{3}-\d{4}", phone):
                item["phone"] = phone
                break
    return item


def lookup(need, locality, point):
    topic = next(((term, relevant) for pattern, term, relevant in _TOPICS
                  if re.search(rf"\b(?:{pattern})\b", need, re.IGNORECASE)), None)
    if not topic:
        return None
    term, relevant = topic
    params = {"location": f"{locality}, CT" if point else locality, "service_area": locality.lower(), "page": 1}
    link = SEARCH + "?" + urlencode({"terms": term, **params})
    if point:
        params["coords"] = {"lat": float(point["latitude"]), "lng": float(point["longitude"])}
    if not _SLOTS.acquire(blocking=False):
        return link, None
    try:
        rows = _search({**params, "terms": [term], "per_page": 10})
        listings = {}
        candidates = rows[:10]
        if point:
            candidates = sorted(candidates, key=lambda r: not isinstance(r, dict) or r.get("city") != locality)
        for row in candidates:
            listing = _listing(row, relevant)
            if listing:
                listings.setdefault(listing["url"], listing)
        return link, list(listings.values())[:4]
    except (httpx.HTTPError, TypeError, ValueError, RecursionError):
        return link, None
    finally:
        _SLOTS.release()
