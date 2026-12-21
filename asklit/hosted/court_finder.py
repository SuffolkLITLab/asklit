"""Local MA and VT court matching."""

import re
from functools import lru_cache

import macourts
import vtcourts

from .basic_tools import field, guided

DEPARTMENTS = {
    "MA": [
        "District Court",
        "Housing Court",
        "Boston Municipal Court",
        "Juvenile Court",
        "Probate and Family Court",
        "Superior Court",
        "Land Court",
        "Appeals Court",
        "Supreme Judicial Court",
    ],
    "VT": ["Civil", "Criminal", "Family", "Probate"],
}


@lru_cache(maxsize=2)
def finder(state):
    return (macourts if state == "MA" else vtcourts).build_default_finder()


def find(state, place, **answers):
    department = answers[state.lower() + "_department"]
    location = macourts.Location if state == "MA" else vtcourts.Location
    if re.fullmatch("[0-9]{5}", place):
        where = location(postal_code=place)
    elif place.lower().endswith(" county"):
        where = location(county=place)
    elif place.lower().endswith(", boston"):
        where = location(city="Boston", street_address=place.rsplit(",", 1)[0])
    else:
        where = location(city=place)
    matches = [m for m in finder(state).find(where) if m.department == department]
    lines = []
    links = []
    multiple_sites = False
    for match in matches:
        reason = match.reasons[0].detail if match.reasons else ""
        sites = set()
        for record in match.records:
            raw = record.raw
            address = (raw.get("address") or {}).get("orig_address")
            site = (address, raw.get("phone"))
            if site not in sites:
                sites.add(site)
                lines.append(" · ".join(filter(None, [match.name, *site, reason])))
            url = raw.get("url")
            if (
                isinstance(url, str)
                and url.startswith("https://")
                and not any(link["url"] == url for link in links)
            ):
                links.append({"title": match.name + (f" — {address}" if address else ""), "url": url})
        if not sites:
            lines.append(" · ".join(filter(None, [match.name, reason])))
        multiple_sites |= len(sites) > 1
    if not links:
        links.append(
            {
                "title": "Court directory",
                "url": "https://www.mass.gov/courthouse-locator"
                if state == "MA"
                else "https://www.vermontjudiciary.org/court-locations",
            }
        )
    note = (
        "Multiple possible courts. Confirm the municipality and division."
        if len(matches) > 1
        else "Confirm venue and filing location with the clerk."
    )
    if multiple_sites:
        note = "Several locations are listed. Confirm the filing location with the clerk before traveling."
    if not lines and department == "Boston Municipal Court":
        note = "Enter the street address followed by , Boston to check the division."
    return {
        "answer": ("\n".join(lines) if lines else "No local match for this division.") + "\n" + note,
        "resources": links,
    }


TOOL = guided(
    "court_finder_v1",
    "Find a court",
    "Find a Massachusetts or Vermont court by location and division using local records.",
    [
        field("state", "State", choices={"MA": "Massachusetts", "VT": "Vermont"}),
        field(
            "place",
            "City, county or ZIP",
            question="Enter a town, county (include County), ZIP or Boston street followed by , Boston. This lookup runs locally.",
        ),
        *[
            field(
                state.lower() + "_department",
                "Court division",
                choices={d: d for d in depts},
                when={"state": [state]},
            )
            for state, depts in DEPARTMENTS.items()
        ],
    ],
    find,
    manual_only=True,
)
