"""Validate and search a deliberately public, organization-owned directory."""

import csv
from datetime import date
import io
import re
import unicodedata
from urllib.parse import urlsplit

KEY = "resource_directory_v1"
TITLE = "Find local legal resources"
DESCRIPTION = "Look up public legal aid or court-help resources by city or town."
HEADERS = ("town", "intent", "title", "url", "phone", "description", "updated")
INTENTS = {"court_help": "Court help", "legal_aid": "Legal aid"}
CSV_BYTES = 2 * 1024 * 1024
MAX_ROWS = 5000
MAX_MATCHES = 8


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).split()).casefold()


def public_url(value):
    try:
        parts = urlsplit(value)
        return (parts.scheme == "https" and not parts.username and not parts.password
                and not parts.port and bool(parts.hostname)
                and re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}", parts.hostname)
                and not parts.hostname.endswith((".local", ".localhost", ".internal", ".test", ".invalid"))
                and not any(c.isspace() or c in "\\<>\"'" for c in value))
    except ValueError:
        return False


def export_csv(rows):
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=HEADERS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue()


def parse_csv(raw):
    """Reject the whole upload if a row fails, preserving the previous directory."""
    if not raw or len(raw) > CSV_BYTES:
        raise ValueError("Choose a nonempty CSV file up to 2 MB.")
    try:
        records = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        if tuple(next(records, ())) != HEADERS:
            raise ValueError("Use headers: " + ",".join(HEADERS) + ".")
        rows, buckets, seen = [], {}, set()
        for line, fields in enumerate(records, 2):
            if not fields or all(not value.strip() for value in fields):
                continue
            if len(rows) >= MAX_ROWS:
                raise ValueError("Use no more than 5,000 resource rows.")
            if len(fields) != len(HEADERS) or any(
                not all(c.isprintable() for c in value) for value in fields
            ):
                raise ValueError(f"Row {line}: expected seven single-line fields.")
            cells = [unicodedata.normalize("NFKC", value).strip() for value in fields]
            row = dict(zip(HEADERS, cells))
            if any(len(value) > bound for value, bound in zip(cells, (80, 16, 120, 1000, 40, 250, 10))):
                raise ValueError(f"Row {line}: a field is too long.")
            if any(value.startswith(("=", "+", "-", "@")) for key, value in row.items() if key != "phone"):
                raise ValueError(f"Row {line}: use plain text, not spreadsheet formulas.")
            if not row["town"] or row["intent"] not in INTENTS or not row["title"] or not public_url(row["url"]):
                raise ValueError(f"Row {line}: city/town, court_help or legal_aid, a title, and a public HTTPS link are required.")
            if row["phone"] and not re.fullmatch(r"\+?[0-9(). -]{6,39}(?:[xX][0-9]{1,5})?", row["phone"]):
                raise ValueError(f"Row {line}: enter a public phone number or leave it blank.")
            if row["updated"]:
                try:
                    if date.fromisoformat(row["updated"]).isoformat() != row["updated"]:
                        raise ValueError
                except ValueError:
                    raise ValueError(f"Row {line}: use YYYY-MM-DD for the update date.") from None
            bucket = (normalize(row["town"]), row["intent"])
            marker = (*bucket, normalize(row["title"]), row["url"])
            if marker in seen:
                raise ValueError(f"Row {line}: this resource is already listed for the city and purpose.")
            seen.add(marker)
            buckets[bucket] = buckets.get(bucket, 0) + 1
            if buckets[bucket] > MAX_MATCHES:
                raise ValueError(f"Row {line}: use at most eight resources for one city and purpose.")
            rows.append(row)
    except (csv.Error, UnicodeDecodeError):
        raise ValueError("Choose a valid UTF-8 CSV exported from your spreadsheet.") from None
    if not rows:
        raise ValueError("Add at least one public resource.")
    return rows


def card():
    return {"key": KEY, "title": TITLE, "manual_only": True, "fields": [
        {"key": "town", "label": "City or town", "type": "text",
         "question": "What city or town are you looking in? Use its full name, not a ZIP code."},
        {"key": "intent", "label": "Kind of help", "type": "text",
         "choices": list(INTENTS.items()), "question": "Are you looking for court help or legal aid?"},
    ]}


def run(facts, directory):
    if set(facts) != {"town", "intent"} or not isinstance(facts["town"], str) or not 0 < len(facts["town"]) <= 80 or not isinstance(facts["intent"], str) or facts["intent"] not in INTENTS:
        raise ValueError("Enter a city or town and choose court help or legal aid.")
    town = normalize(facts["town"])
    resources = [
        {key: row[key] for key in ("title", "url", "phone", "description", "updated") if row[key]}
        for row in directory if normalize(row["town"]) == town and row["intent"] == facts["intent"]
    ]
    return {
        "status": "matched" if resources else "no_match",
        "answer": ("These public resources match the city and kind of help you chose. "
                   "Check the source for current information; this is not a decision about eligibility or where to file.")
                  if resources else "No exact match in this directory. Check the city or town name and try again.",
        "rule": {"title": TITLE, "kind": "calculated", "groups": []},
        "resources": resources,
    }
