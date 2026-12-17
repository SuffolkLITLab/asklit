"""Validate and search a deliberately public, organization-owned directory."""

import csv
from datetime import date
import io
import json
import re
import unicodedata
from urllib.parse import urlsplit

KEY = "resource_directory_v1"
TITLE = "Find local resources"
DESCRIPTION = "Find local services by city or town and type of help, including community resources and municipal 311 services."
HEADERS = ("town", "intent", "title", "url", "phone", "description", "updated")
CODE_HEADERS = (*HEADERS, "service_code")
DIRECTORY_BYTES = 2 * 1024 * 1024
MAX_ROWS = 5000
MAX_MATCHES = 8


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).split()).casefold()


def category_key(value):
    # Keep existing intent IDs usable alongside ordinary spreadsheet labels.
    return normalize(value.replace("_", " ")).replace(" ", "_")


def categories(rows):
    choices = {}
    for row in rows:
        value = row["intent"]
        label = " ".join(value.replace("_", " ").split())
        choices.setdefault(category_key(value), label[:1].upper() + label[1:])
    return sorted(choices.items(), key=lambda item: item[1].casefold())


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
    headers = CODE_HEADERS if any("service_code" in row for row in rows) else HEADERS
    writer = csv.DictWriter(output, fieldnames=headers, lineterminator="\n")
    writer.writeheader()
    writer.writerows({key: row[key] for key in headers} for row in rows)
    return output.getvalue()


def parse_csv(raw):
    """Reject the whole upload if a row fails, preserving the previous directory."""
    if not raw or len(raw) > DIRECTORY_BYTES:
        raise ValueError("Choose a nonempty CSV file up to 2 MB.")
    try:
        records = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        headers = tuple(next(records, ()))
        if headers not in (HEADERS, CODE_HEADERS):
            raise ValueError("Use headers: " + ",".join(HEADERS) + ".")
        return _validate_rows(headers, records, start=2)
    except (csv.Error, UnicodeDecodeError):
        raise ValueError("Choose a valid UTF-8 CSV exported from your spreadsheet.") from None


def _validate_rows(headers, records, start):
    rows, buckets, seen = [], {}, set()
    for line, fields in enumerate(records, start):
        if not fields or all(not value.strip() for value in fields):
            continue
        if len(rows) >= MAX_ROWS:
            raise ValueError("Use no more than 5,000 resource rows.")
        if len(fields) != len(headers) or any(
            not all(c.isprintable() for c in value) for value in fields
        ):
            raise ValueError(f"Row {line}: expected {len(headers)} single-line fields.")
        cells = [unicodedata.normalize("NFKC", value).strip() for value in fields]
        row = dict(zip(headers, cells))
        if any(len(value) > bound for value, bound in zip(cells, (80, 120, 120, 1000, 40, 250, 10, 100))):
            raise ValueError(f"Row {line}: a field is too long.")
        if any(value.startswith(("=", "+", "-", "@")) for key, value in row.items() if key != "phone"):
            raise ValueError(f"Row {line}: enter each value as plain text.")
        if not row["town"] or not any(c.isalnum() for c in row["intent"]) or not row["title"] or not public_url(row["url"]):
            raise ValueError(f"Row {line}: a city or town, a service category, a title, and a public HTTPS link are required.")
        if row["phone"] and not re.fullmatch(r"\+?[0-9(). -]{6,39}(?:[xX][0-9]{1,5})?", row["phone"]):
            raise ValueError(f"Row {line}: enter a public phone number or leave it blank.")
        if row["updated"]:
            try:
                if date.fromisoformat(row["updated"]).isoformat() != row["updated"]:
                    raise ValueError
            except ValueError:
                raise ValueError(f"Row {line}: use YYYY-MM-DD for the update date.") from None
        bucket = (normalize(row["town"]), category_key(row["intent"]))
        marker = (*bucket, normalize(row["title"]), row["url"])
        if marker in seen:
            raise ValueError(f"Row {line}: this resource is already listed for the city and purpose.")
        seen.add(marker)
        buckets[bucket] = buckets.get(bucket, 0) + 1
        if buckets[bucket] > MAX_MATCHES:
            raise ValueError(f"Row {line}: use at most eight resources for one city and purpose.")
        rows.append(row)
    if not rows:
        raise ValueError("Add at least one public resource.")
    return rows


def _unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Use unique keys within each JSON object.")
    return obj


def parse_open311(raw, town, website):
    """Keep the full service alongside a validated, public lookup entry."""
    if not raw or len(raw) > DIRECTORY_BYTES:
        raise ValueError("Choose a nonempty JSON file up to 2 MB.")
    try:
        services = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_object)
        # Reject non-finite numbers and invalid Unicode before writing the JSON column.
        json.dumps(services, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, RecursionError):
        raise ValueError("Choose a valid UTF-8 JSON service list with unique keys.") from None
    if not isinstance(services, list) or not 1 <= len(services) <= MAX_ROWS:
        raise ValueError("Choose an Open311 list of 1 to 5,000 services.")

    def entries():
        for index, service in enumerate(services, 1):
            if not isinstance(service, dict):
                raise ValueError(f"Service {index} must be a JSON object.")
            name, code = service.get("service_name"), service.get("service_code")
            if (not isinstance(name, str) or not name.strip()
                    or type(code) not in (int, str) or not str(code).strip()):
                raise ValueError(f"Service {index} needs a service_name and service_code.")
            description = service.get("description")
            summary = " ".join(description.split())[:250] if isinstance(description, str) else ""
            yield town, name, name, website, "", summary, "", str(code)

    rows = _validate_rows(CODE_HEADERS, entries(), start=1)
    for row, service in zip(rows, services, strict=True):
        row["open311"] = service
    return rows


def has_open311(rows):
    return bool(rows and "open311" in rows[0])


def card(directory=()):
    return {"key": KEY, "title": TITLE, "manual_only": True, "aliases": ["local resources", "311 services"], "fields": [
        {"key": "town", "label": "City or town", "type": "text",
         "question": "What city or town are you looking in? Enter the full name."},
        {"key": "intent", "label": "Kind of help", "type": "text",
         "choices": categories(directory), "question": "What kind of help are you looking for?"},
    ]}


def run(facts, directory):
    if (set(facts) != {"town", "intent"} or not isinstance(facts["town"], str)
            or not 0 < len(facts["town"].strip()) <= 80 or not isinstance(facts["intent"], str)):
        raise ValueError("Enter a city or town and select a service category.")
    town = normalize(facts["town"])
    category = category_key(facts["intent"])
    matching = [row for row in directory if category_key(row["intent"]) == category]
    if not matching:
        raise ValueError("Select a category in the current directory. Refresh the page to see updated choices.")
    resources = [
        {key: row[key] for key in ("title", "url", "phone", "description", "updated") if row[key]}
        for row in matching if normalize(row["town"]) == town
    ]
    return {
        "status": "matched" if resources else "no_match",
        "answer": ("These public resources match the city and kind of help you chose. "
                   "Follow the links for current information.")
                  if resources else "No exact match in this directory. Check the city or town name and try again.",
        "rule": {"title": TITLE, "kind": "calculated", "groups": []},
        "resources": resources,
    }
