"""Public code directories, citation lookups and optional CourtListener search."""

import os
import re
from urllib.parse import urlencode

import httpx
from bs4 import BeautifulSoup

from .basic_tools import STATES, field, guided

DIRECTORIES = {
    "AL": "alison.legislature.state.al.us/code-of-alabama",
    "AK": "www.akleg.gov/basis/statutes.asp",
    "AZ": "www.azleg.gov/arstitle/",
    "AR": "www.arkleg.state.ar.us/ArkansasLaw",
    "CA": "leginfo.legislature.ca.gov/faces/codes.xhtml",
    "CO": "leg.colorado.gov/colorado-revised-statutes",
    "CT": "www.cga.ct.gov/current/pub/titles.htm",
    "DC": "code.dccouncil.gov/",
    "DE": "delcode.delaware.gov/",
    "FL": "www.leg.state.fl.us/statutes/",
    "GA": "www.legis.ga.gov/legislation/georgia-code",
    "HI": "www.capitol.hawaii.gov/hrscurrent/",
    "ID": "legislature.idaho.gov/statutesrules/idstat/",
    "IL": "www.ilga.gov/legislation/ilcs/ilcs.asp",
    "IN": "iga.in.gov/laws",
    "IA": "www.legis.iowa.gov/law/iowaCode",
    "KS": "www.ksrevisor.gov/ksa.html",
    "KY": "apps.legislature.ky.gov/law/statutes/",
    "LA": "www.legis.la.gov/legis/LawSearch.aspx",
    "ME": "legislature.maine.gov/statutes/",
    "MD": "mgaleg.maryland.gov/mgawebsite/Laws/Statutes",
    "MA": "malegislature.gov/Laws/GeneralLaws",
    "MI": "www.legislature.mi.gov/Laws/MCL",
    "MN": "www.revisor.mn.gov/statutes/",
    "MS": "www.legislature.ms.gov/",
    "MO": "revisor.mo.gov/main/",
    "MT": "archive.legmt.gov/bills/mca/index.html",
    "NE": "nebraskalegislature.gov/laws/browse-statutes.php",
    "NV": "www.leg.state.nv.us/NRS/",
    "NH": "gc.nh.gov/rsa/html/nhtoc.htm",
    "NJ": "www.njleg.state.nj.us/",
    "NM": "nmonesource.com/nmos/nmsa/en/nav.do",
    "NY": "www.nysenate.gov/legislation/laws/CONSOLIDATED",
    "NC": "www.ncleg.gov/Laws/GeneralStatutes",
    "ND": "ndlegis.gov/general-information/north-dakota-century-code",
    "OH": "codes.ohio.gov/ohio-revised-code",
    "OK": "www.oklegislature.gov/osstatuestitle.html",
    "OR": "www.oregonlegislature.gov/bills_laws/Pages/ORS.aspx",
    "PA": "www.palegis.us/statutes",
    "RI": "webserver.rilegislature.gov/Statutes/",
    "SC": "www.scstatehouse.gov/code/statmast.php",
    "SD": "sdlegislature.gov/Statutes",
    "TN": "www.capitol.tn.gov/legislation/",
    "TX": "statutes.capitol.texas.gov/",
    "UT": "le.utah.gov/xcode/code.html",
    "VT": "legislature.vermont.gov/statutes/",
    "VA": "law.lis.virginia.gov/vacode/",
    "WA": "app.leg.wa.gov/rcw/",
    "WV": "code.wvlegislature.gov/",
    "WI": "docs.legis.wisconsin.gov/statutes/statutes",
    "WY": "wyoleg.gov/StateStatutes/StatutesConstitution",
    "US": "uscode.house.gov/",
}


def vt_component(value, width):
    """Vermont pads only the numeric portion of title, chapter and section IDs."""
    digits = re.match(r"[0-9]+", value)[0]
    suffix = value[len(digits) :]
    return digits.zfill(width) + (suffix.lower() if width == 5 else suffix.upper())


def section_text(state, url, section):
    parent, leaf = url.rsplit("/", 1)
    title_or_chapter = parent.rsplit("/", 1)[1]
    section_pattern = re.escape(section) + r"(?![\w-])"
    try:
        response = httpx.get(url, timeout=8)
        if state == "MA" and response.is_redirect:
            target = response.headers.get("location", "")
            if not target.casefold().endswith(f"/{title_or_chapter}/{leaf}".casefold()) or not re.fullmatch(
                r"(?:https://malegislature\.gov)?/Laws/GeneralLaws/Part[IVX]+/Title[IVX]+/Chapter\w+/Section\w+",
                target,
            ):
                return ""
            response = httpx.get(
                "https://malegislature.gov" + target.removeprefix("https://malegislature.gov"), timeout=8
            )
        response.raise_for_status()
        page = BeautifulSoup(response.content, "html.parser")
        if state == "MA":
            chapter = title_or_chapter.removeprefix("Chapter")
            if not page.title or not re.search(
                r"Chapter\s+" + re.escape(chapter) + r",\s*Section\s+" + section_pattern,
                page.title.get_text(),
                re.IGNORECASE,
            ):
                return ""
            heading = page.select_one(".genLawHeading")
            if heading and heading.get_text(strip=True).lower().startswith(f"section {section.lower()}:"):
                return " ".join(p.get_text(" ", strip=True) for p in heading.find_next_siblings("p"))
        elif state == "VT":
            chapter_path = parent.removeprefix("https://legislature.vermont.gov").replace(
                "/section/", "/chapter/"
            )
            title = parent.split("/")[-2].lstrip("0")
            if (
                not page.find("a", href=chapter_path)
                or not page.title
                or not re.match(
                    re.escape(title) + r"\s+V\.S\.A\.\s*§\s*" + section_pattern,
                    page.title.get_text(strip=True),
                    re.IGNORECASE,
                )
            ):
                return ""
            for heading in page.select("div > p > b"):
                if re.match(
                    r"§\s*" + section_pattern,
                    heading.get_text(strip=True).replace("—", "-").replace("–", "-"),
                    re.IGNORECASE,
                ):
                    return heading.parent.parent.get_text(" ", strip=True)
        elif state == "US":
            body = page.select_one(".section")
            if (
                body
                and page.h1
                and re.match(
                    re.escape(title_or_chapter) + r"\s+U\.S\. Code\s*§\s*" + section_pattern,
                    page.h1.get_text(strip=True),
                    re.IGNORECASE,
                )
            ):
                return body.get_text(" ", strip=True)
    except httpx.HTTPError:
        pass
    return ""


def statute(state, lookup="directory", title=None, chapter=None, section=None):
    name = "United States" if state == "US" else STATES[state]
    url = "https://" + DIRECTORIES[state]
    resources = [{"title": name + " laws", "url": url}]
    if lookup == "directory":
        return {
            "answer": "Browse the jurisdiction’s law directory. Verify the edition and effective date.",
            "resources": resources,
        }
    if state == "VT" and title.upper() == "9A":
        match = re.fullmatch(r"([0-9]+[A-Za-z]?)-([0-9]{3}[A-Za-z]?)", section)
        if not match or match[1].upper() != chapter.upper():
            raise ValueError("Use an article and matching section, for example article 1 and section 1-101.")
        section_id = match[2]
    else:
        section_id = section
    for value in (chapter, title, section_id):
        if value is not None and not re.fullmatch(r"[0-9]{1,6}[A-Za-z]{0,3}", value):
            raise ValueError("Use a number with optional letter suffix.")
    if state == "MA":
        url += f"/Chapter{chapter.upper()}/Section{section.upper()}"
        label = f"M.G.L. c. {chapter}, § {section}"
    elif state == "VT":
        url += f"section/{vt_component(title, 2)}/{vt_component(chapter, 3)}/{vt_component(section_id, 5)}"
        label = f"{title} V.S.A. § {section}"
    else:
        url = f"https://www.law.cornell.edu/uscode/text/{title}/{section}"
        label = f"{title} U.S.C. § {section} (Cornell LII)"
    text = section_text(state, url, section)
    resources.insert(0, {"title": label, "url": url})
    answer = (
        "Excerpt (verify the complete current section):\n" + text[:1800] + ("…" if len(text) > 1800 else "")
        if text
        else "Could not verify the text. Check the requested section and edition at the source."
    )
    return {"answer": answer, "resources": resources}


def opinions(query, consent):
    if not consent:
        return "Search canceled."
    params = {"q": query, "type": "o"}
    token = os.getenv("COURTLISTENER_API_TOKEN", "").strip()
    fallback = {
        "answer": "Open this search on CourtListener to review opinions.",
        "resources": [
            {"title": "Search CourtListener", "url": "https://www.courtlistener.com/?" + urlencode(params)}
        ],
    }
    if not token:
        return fallback
    try:
        response = httpx.get(
            "https://www.courtlistener.com/api/rest/v4/search/",
            params=params,
            headers={"Authorization": "Token " + token},
            timeout=8,
        )
        response.raise_for_status()
        results = response.json()["results"]
        resources = []
        for row in results[:8]:
            path = row.get("absolute_url", "")
            if re.fullmatch(r"/opinion/[0-9]+/[\w-]*/?", path):
                resources.append(
                    {
                        "title": row["caseName"],
                        "url": "https://www.courtlistener.com" + path,
                        "description": " · ".join(
                            filter(
                                None,
                                [
                                    row.get("court"),
                                    row.get("dateFiled"),
                                    ", ".join(row.get("citation") or []),
                                ],
                            )
                        ),
                    }
                )
        if resources:
            return {"answer": "Read the opinions before relying on them.", "resources": resources}
        if not results:
            return "No opinions found. Try other search terms."
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return fallback


TOOLS = [
    guided(
        "statute_v1",
        "Look up statutes",
        "Find US state law directories or look up a Massachusetts, Vermont or federal section.",
        [
            field("state", "Jurisdiction", choices={**STATES, "US": "United States"}),
            field(
                "lookup",
                "Lookup",
                choices={"directory": "Browse laws", "section": "Look up a section"},
                when={"state": ["MA", "VT", "US"]},
            ),
            field("title", "Title number", when={"state": ["VT", "US"], "lookup": ["section"]}),
            field("chapter", "Chapter number", when={"state": ["MA", "VT"], "lookup": ["section"]}),
            field("section", "Section number", when={"lookup": ["section"]}),
        ],
        statute,
        manual_only=True,
    ),
    guided(
        "opinions_v1",
        "Find court opinions",
        "Search CourtListener by case name, citation or keywords.",
        [
            field(
                "query",
                "Public search terms",
                question="Enter public search terms for CourtListener. Leave out private details.",
            ),
            field("consent", "Send these terms to CourtListener", "boolean"),
        ],
        opinions,
        manual_only=True,
        external_provider="CourtListener",
    ),
]
