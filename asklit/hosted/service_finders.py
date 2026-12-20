"""Read-only 211 directory referrals and municipal Open311 service discovery."""
import csv
import json
import re
from functools import lru_cache
from pathlib import Path
from threading import BoundedSemaphore
from time import monotonic

import httpx

from . import connecticut_211, resource_directory
from .us_states import STATE_CODES

COMMUNITY = "community_211_v1"
MUNICIPAL = "municipal_311_v1"
STATES = {"MA": "Massachusetts", "CT": "Connecticut", "NJ": "New Jersey", "PA": "Pennsylvania"}

# Public search pages. No API key or disclosure of the participant's question.
DIRECTORIES = {
    "MA": "https://helpsteps.com/",
    "CT": "https://www.211ct.org/search",
    "NJ": "https://search.nj211.org/",
    "PA": "https://search.pa211.org/",
}
NATIONAL = "https://211.org/about-us/your-local-211"
TOPICS = {
    "housing": (r"evict\w*|rent\w*|housing|homeless\w*|shelter\w*", {
        "MA": "https://www.mass211.org/housing-shelter",
        "CT": "https://www.211ct.org/topic_pages/housing",
        "NJ": "https://nj211.org/housing-assistance-for-renters",
        "PA": "https://www.pa211.org/affordable-housing-resources/",
    }),
    "food": (r"food|groceries|hungry|pantr\w*|meals?", {
        "MA": "https://www.mass211.org/food-security",
        "CT": "https://uwc.211ct.org/categorysearch/food/",
        "NJ": "https://nj211.org/food-pantries-and-soup-kitchens",
        "PA": "https://www.pa211.org/food-resources/",
    }),
    "utility assistance": (r"electric\w*|utilit\w*|heat\w*|power|gas|water bill", {
        "MA": "https://www.mass211.org/utility-assistance",
        "CT": "https://uwc.211ct.org/get-help/informationlibrary/energy_assistance_utilities/",
        "NJ": "https://nj211.org/get-help",
        "PA": "https://www.pa211.org/utilities-resources/",
    }),
}
# Reviewed public resources supplement directory results at each geographic level.
RENT_HELP = {
    ("MA", "Boston"): {
        "title": "Boston Office of Housing Stability",
        "url": "https://www.boston.gov/departments/housing/office-housing-stability",
        "phone": "617-635-4200",
        "description": "Call for help staying in your home if you’re behind on rent or facing eviction.",
    },
    ("MA", None): {
        "title": "Apply for Residential Assistance for Families in Transition (RAFT)",
        "url": "https://www.mass.gov/how-to/apply-for-raft-emergency-help-for-housing-costs",
        "description": "Massachusetts offers short-term help with housing emergencies. Check income and housing crisis requirements and apply online.",
    },
}
SCF = "https://seeclickfix.com/open311/v2/services.json"
BOSTON = "https://311.boston.gov/open311/v2/services.json"
REPORT = "https://seeclickfix.com/issues/new"
PORTALS = {
    ("MA", "Boston"): "https://www.boston.gov/departments/boston-311",
    ("MA", "Cambridge"): "https://www.cambridgema.gov/seeclickfix",
    ("MA", "Somerville"): "https://www.somervillema.gov/departments/constituent-services/311-service-center",
    ("PA", "Philadelphia"): "https://www.phila.gov/services/streets-sidewalks-alleys/"
                             "report-a-problem-on-a-city-street-sidewalk-or-alley/submit-a-service-request-with-311/",
}
_SLOTS = BoundedSemaphore(4)


def community_card():
    return {
        "key": COMMUNITY, "title": "Find community help through 211", "manual_only": True,
        "description": "Find help with rent, food and other needs. Combine local and statewide resources, "
                       "Connecticut 211 search results and directory links. Include the city when known.",
        "aliases": ["211", "2-1-1"],
        "fields": [
            {"key": "need", "label": "Kind of help", "type": "text",
             "question": "What help do you need? For example, food or help paying rent."},
            {"key": "state", "label": "City and state or ZIP code", "type": "text",
             "question": "Where do you need help? Enter a city and state or ZIP code. Connecticut 211 receives the topic and locality for a program search."},
        ],
    }


def municipal_card():
    return {
        "key": MUNICIPAL, "title": "Find municipal services through 311", "manual_only": True,
        "description": "Look up non-emergency city services such as potholes or missed trash pickup in MA, CT, "
                       "NJ and PA. Checks public Open311 catalogs where available and links to reporting sites.",
        "aliases": ["311", "3-1-1", "Open311"],
        "fields": [
            {"key": "issue", "label": "Municipal issue", "type": "text",
             "question": "What would you like to report? For example, a broken streetlight."},
            {"key": "state", "label": "State or ZIP code", "type": "text",
             "question": "What state or ZIP code is the issue in?"},
            {"key": "town", "label": "City or town", "type": "text",
             "question": "Which city or town is the issue in? Use the municipality name."},
        ],
    }


def _inputs(facts, *keys):
    if set(facts) != set(keys) or any(
        not isinstance(v, str) or not v.isprintable() or not 0 < len(v.strip()) <= 160 for v in facts.values()
    ):
        raise ValueError("Enter a short answer for each question.")
    return tuple(facts[key].strip() for key in keys)


@lru_cache(maxsize=1)
def _zip_states():
    result = {}
    with Path(__file__).with_name("service_zip_states.txt").open(encoding="utf-8") as source:
        for line in source:
            state, *codes = line.split()
            result.update(dict.fromkeys(codes, state))
    return result


def _state(value):
    if value.isdigit():
        return _zip_states().get(value)
    return next((code for code, name in STATES.items() if value.casefold() in (name.casefold(), code.lower())), None)


def community_topic(text):
    for label, (pattern, _) in TOPICS.items():
        if re.search(rf"\b(?:{pattern})\b", text, re.IGNORECASE):
            return label
    return None


def _town_states(town):
    if town.casefold() in STATE_CODES:
        return []
    return [code for code in STATES if (code, town.casefold()) in _places()]


def _city_in_question(question):
    # Accept an entire location phrase, never just a suffix such as Boston in South Boston.
    match = re.search(r"\b(?:in|near|around|for)\s+([\w.'’ -]{1,80}?)(?:\s+please)?[.?!]*$",
                      question.strip(), re.IGNORECASE)
    if match:
        for part in reversed(re.split(r"\s+(?:in|near|around|for)\s+", match[1], flags=re.IGNORECASE)):
            if _town_states(part):
                return part
    return None


def complete_inputs(key, facts, question):
    """Recover verbatim spans when a model selects a finder but omits or paraphrases inputs."""
    if re.search(r"\b(?:not|instead|actually|correction|rather than)\b", question, re.IGNORECASE):
        return
    states = list(re.finditer(r"\b(?:" + "|".join([*STATES, *STATES.values()]) + r")\b", question, re.IGNORECASE))
    if not states and "state" not in facts:
        states = list(re.finditer(r"(?<![\w$.,])\d{5}(?!\w|[.,]\d)", question))
        states = [m for m in states if re.search(
            r"\b(?:in|near|around|at|zip(?: code)?(?: is)?)\s*$", question[:m.start()], re.IGNORECASE
        )]
    if len(states) == 1:
        state = states[0]
        facts["state"] = state[0]
        if key == MUNICIPAL or not state[0].isdigit():
            # Longest exact municipality immediately preceding the state, including multiword names.
            before = question[:state.start()].rstrip(" ,")
            for word in list(re.finditer(r"\S+", before))[-8:]:
                town = before[word.start():]
                if (_state(state[0]), town.casefold()) in _places():
                    if key == MUNICIPAL:
                        facts["town"] = town
                    else:
                        facts["state"] = question[word.start():state.end()]
                    break
    elif len(states) > 1:
        facts.pop("state", None)
    else:
        town = _city_in_question(question) or facts.get("town" if key == MUNICIPAL else "state", "")
        codes = _town_states(town)
        if codes and key == COMMUNITY:
            # A state outside the index must take precedence over a same-name city.
            explicit = re.search(rf"\b{re.escape(town)}, +([A-Za-z ]+)\b", question, re.IGNORECASE)
            facts["state"] = explicit[0] if explicit and explicit[1].casefold() in STATE_CODES else town
        elif len(codes) == 1 and key == MUNICIPAL and "state" not in facts:
            facts.update(town=town, state=codes[0])
    if key == COMMUNITY:
        for pattern, _ in TOPICS.values():
            if match := re.search(rf"\b(?:{pattern})\b", question, re.IGNORECASE):
                facts.setdefault("need", match[0])
                break
    elif match := re.search(
        r"\b(?:pot[ -]?holes?|street[ -]?lights?|graffiti|missed (?:trash|garbage|recycling) pickup|"
        r"illegal dumping|sidewalks?|abandoned (?:car|vehicle)s?|traffic signals?)\b", question, re.IGNORECASE
    ):
        facts.setdefault("issue", match[0])


def _result(card, answer, resources, matched=True):
    return {"status": "matched" if matched else "no_match", "answer": answer,
            "rule": {"title": card["title"], "kind": "calculated", "groups": []},
            "resources": [{"title": title, "url": url} for title, url in resources]}


class AmbiguousLocation(ValueError):
    """Ask which state the participant means without dropping their need."""


def _location(value):
    region = re.search(r"(?:^|[, ]+)(" + "|".join([*STATES, *STATES.values()]) + r")$",
                       value, re.IGNORECASE)
    if region:
        return _state(region[1]), value[:region.start()].strip()
    if value.isdigit():
        return _state(value), ""
    codes = _town_states(value)
    if len(codes) > 1:
        raise AmbiguousLocation(f"Which state is {value} in? Enter the city and state or a ZIP code.")
    return (codes[0] if codes else None), value


def _local_matches(directory, town, code, need, rental):
    if not directory or not town:
        return []
    towns = {town.casefold()}
    if code:
        towns.update(f"{town}, {region}".casefold() for region in (code, STATES[code]))
    categories = {resource_directory.category_key(need)}
    topic = community_topic(need)
    if topic:
        categories.add(resource_directory.category_key(topic))
    if rental:
        categories.update({"rent", "rent_help", "rental_assistance", "rent_assistance", "rent_payment_assistance"})
    elif topic == "food":
        categories.update({"food_assistance", "food_pantry", "food_pantries"})
    return [{k: row[k] for k in ("title", "url", "description", "phone", "updated") if row.get(k)}
            for row in directory if row["town"].casefold() in towns
            and resource_directory.category_key(row["intent"]) in categories][:4]


def community(facts, directory=()):
    need, state = _inputs(facts, "need", "state")
    code, town = _location(state)
    places = _places().get((code, town.casefold()), [])
    point = places[0] if len(places) == 1 else None
    if point:
        town = point["name"]
    rental = bool(re.search(r"\b(?:rent|rental|arrears|eviction)\b", need, re.IGNORECASE))
    specific = _local_matches(directory, town, code, need, rental)
    if rental and code:
        for area in (town if point else "", None):
            if entry := RENT_HELP.get((code, area)):
                specific.append(entry)
    result = _referrals(need, state, code, point)
    if specific:
        # Preserve the first, most specific entry and reserve room for wider coverage.
        combined = {}
        for item in specific + result["resources"]:
            combined.setdefault(item["url"].rstrip("/"), item)
        items = list(combined.values())
        result["resources"] = items if len(items) <= 8 else [*items[:7], items[-1]]
        result["status"] = "matched"
        location = f"{town}, {STATES[code]}" if point else STATES.get(code, "your area")
        result["answer"] = f"Here are resources for {location}. Check eligibility and availability with each program."
        if rental and code == "MA":
            result["answer"] = (f"If you’re at risk of losing your home in {location}, "
                                "check whether RAFT can help with your rent.")
            if office := RENT_HELP.get((code, town)):
                result["answer"] += f" You can also call the {office['title']} at {office['phone']}."
    return result


def _referrals(need, state, code, point):
    if not code:
        return _result(community_card(), "Enter your ZIP code in the national locator to find your local "
                       "211 directory, or dial 211.", [("Find your local 211", NATIONAL)], False)
    name = STATES[code]
    links = [(f"{name} 211 — {label}", pages[code]) for label, (pattern, pages) in TOPICS.items()
             if re.search(rf"\b(?:{pattern})\b", need, re.IGNORECASE)]
    links.append((f"Search {name} 211", DIRECTORIES[code]))
    if code == "CT" and (point or state.isdigit()):
        locality = point["name"] if point else state
        search = connecticut_211.lookup(need, locality, point)
        if search:
            link, listings = search
            if listings:
                answer = (f"Connecticut 211 returned these possible matches for {locality}. "
                          "Check eligibility and availability with each program.")
            elif listings is None:
                answer = "The live search is unavailable. Try the same search on Connecticut 211 or dial 211."
            else:
                answer = "I found no clear program match. Try the full Connecticut 211 search or dial 211."
            result = _result(community_card(), answer, [(f"Full Connecticut 211 search for {locality}", link),
                                                      *links[:-1]], bool(listings))
            result["resources"] = (listings or []) + result["resources"]
            return result
    return _result(community_card(), f"Open {name} 211 and enter your ZIP code to find nearby programs. "
                   "You can also dial 211 and describe the help you need.", links)


@lru_cache(maxsize=1)
def _places():
    """Preserve ambiguous names. Township and county qualifiers can narrow a match."""
    index = {}
    with Path(__file__).with_name("service_places.tsv").open(encoding="utf-8") as source:
        for row in csv.DictReader(source, delimiter="\t"):
            full = row["municipality"]
            short = re.sub(r" (?:city|town|township|borough|village|municipality)$", "", full)
            row["name"] = short
            for name in {short, full}:
                for label in (name, f"{name}, {row['county']}"):
                    index.setdefault((row["state"], label.casefold()), []).append(row)
    return index


def _fetch(url):
    # Only fixed providers and Census coordinates enter the request.
    if not _SLOTS.acquire(blocking=False):
        raise ValueError("Busy")
    try:
        deadline = monotonic() + 5
        with httpx.stream("GET", url, timeout=3, follow_redirects=False) as response:
            response.raise_for_status()
            body = bytearray()
            for chunk in response.iter_bytes(chunk_size=8192):
                if len(body) + len(chunk) > 512_000 or monotonic() > deadline:
                    raise ValueError("Catalog exceeded limits")
                body.extend(chunk)
        return json.loads(body)
    finally:
        _SLOTS.release()


@lru_cache(maxsize=256)
def _catalog(url, hour):
    services = _fetch(url)
    if not isinstance(services, list) or len(services) > 2000:
        raise ValueError("Invalid catalog")
    names = []
    for service in services:
        if not isinstance(service, dict):
            continue
        name = service.get("service_name")
        if not isinstance(name, str) or not 0 < len(name) <= 120 or not name.isprintable():
            continue
        if re.search(r"\b(?:internal|test|staff only)\b", f"{name} {service.get('organization', '')}", re.IGNORECASE):
            continue
        extra = service.get("extended_attributes")
        if isinstance(extra, dict) and extra.get("active") is False:
            continue
        names.append(name.strip())
    return tuple(dict.fromkeys(names))


def _terms(text):
    text = re.sub(r"\b(street|pot)[ -]+(lights?|holes?)\b", r"\1\2", text.casefold())
    aliases = {"rubbish": "trash", "garbage": "trash", "refuse": "trash", "waste": "trash"}
    words = {word.removesuffix("s") for word in re.findall(r"[a-z]{3,}", text)}
    return {aliases.get(word, word) for word in words} - {
        "the", "and", "for", "how", "can", "where", "report", "issue", "request", "problem", "with",
        "broken", "repair", "fix", "out", "need", "city", "please", "service", "help", "that", "thi",
    }


class AmbiguousTown(ValueError):
    """The town input needs a county or municipality type."""


def municipal(facts):
    issue, state, town = _inputs(facts, "issue", "state", "town")
    code = _state(state)
    fallback = [("Massachusetts city and town websites", "https://www.mass.gov/lists/massachusetts-city-and-town-websites")
                if code == "MA" else ("Local government directory", "https://www.usa.gov/local-governments")]
    if not code:
        return _result(municipal_card(), "Live 311 lookup covers MA, CT, NJ and PA. "
                       "Find your local government to check how to report this issue.", fallback, False)
    places = _places().get((code, town.casefold()), [])
    if len(places) > 1:
        examples = " or ".join(f"{p['municipality']}, {p['county']}" for p in places[:2])
        raise AmbiguousTown(f"Several municipalities share this name. Include the type and county, such as {examples}.")
    if not places:
        return _result(municipal_card(), f"I couldn't identify that municipality in {STATES[code]}. "
                       "Check the city or town name or use the local directory.", fallback, False)
    place = places[0]
    name = place["name"]
    key = (code, name)
    url = BOSTON if key == ("MA", "Boston") else f"{SCF}?lat={place['latitude']}&long={place['longitude']}"
    portal = PORTALS.get(key)
    links = [(f"{name} municipal service requests", portal)] if portal else fallback
    try:
        services = _catalog(url, int(monotonic() // 3600))
    except (httpx.HTTPError, ValueError, RecursionError):
        return _result(municipal_card(), f"The live catalog for {name}, {code} is unavailable. "
                       "Check the local reporting options here.", links, False)
    if not services:
        return _result(municipal_card(), f"The public catalog returned no services for {name}, {code}. "
                       "Check the local reporting options here.", links, False)
    query = _terms(issue)
    scored = []
    for service in services:
        terms = _terms(service)
        if overlap := query & terms:
            scored.append((-len(overlap), len(terms), service))
    matches = [s for _, _, s in sorted(scored)[:3]]
    if not portal:
        links = [("Check your location and report on SeeClickFix", REPORT), *fallback]
    answer = (f"The public catalog lists possible categories for {name}, {code}."
              if matches else f"I couldn't match that issue to a category in the {name}, {code} catalog.")
    result = _result(municipal_card(), answer + " Confirm the exact location on the reporting site and submit there.",
                     links, bool(matches))
    if matches:
        # Provider text is rendered as plain link detail and stays out of model history.
        result["resources"][0]["description"] = "Possible categories: " + ", ".join(matches)
    return result
