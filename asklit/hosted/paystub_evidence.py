"""One-shot, high-precision pay-stub suggestions; never create attachments."""

import re
from decimal import Decimal
from fastapi import HTTPException
from .snap_intake import KEY
from .uploads import convert_upload, reserve_upload

MAX_PDF = 1024 * 1024
GROSS = re.compile(
    r" *(?:(?:current|this period) gross (?:pay|earnings)|gross (?:pay|earnings) (?:this period|current))"
    r" *: *\$?((?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,7})\.[0-9]{2}) *",
    re.I,
)
PERIOD = re.compile(
    r" *pay (?:frequency|schedule) *: *(weekly|biweekly|every two weeks|semimonthly|twice monthly|monthly) *",
    re.I,
)
FREQUENCIES = {"biweekly": "every two weeks", "semimonthly": "twice monthly"}


def enabled(config):
    return config.get("tools_enabled") is not False and config.get("snap_paystub_suggestions") and KEY in config.get("built_in_checks", [])


def extract(pages):
    amounts, periods = [], []
    for page in pages:
        for line in page["text"].splitlines():
            if len(line) > 120:
                continue
            for pattern, matches in [(GROSS, amounts), (PERIOD, periods)]:
                match = pattern.fullmatch(line)
                if match:
                    matches.append((match[1], {"quote": line.strip(), "page": page["page_number"]}))
    if len(amounts) != 1 or len(periods) > 1:
        return {"suggestion": None}
    value, evidence = amounts[0]
    value = Decimal(value.replace(",", ""))
    if not 0 < value <= 1_000_000:
        return {"suggestion": None}
    result = {"amount": str(value), "gross_evidence": evidence}
    if periods:
        text, quote = periods[0]
        key = text.lower()
        result.update(frequency=FREQUENCIES.get(key, key), frequency_evidence=quote)
    return {"suggestion": result}


def suggest_paystub(store, settings, request, snapshot, file, sample, authorize):
    with store.transaction() as db:
        bot, config, version = authorize(db)
        if not enabled(config):
            raise HTTPException(404, "Pay stub suggestions are not available.")
        if snapshot != str(version):
            raise HTTPException(409, "This check changed. Reload and start again.")
        reserve_upload(db, request, settings, bot.org_id, "paystub:" + bot.id)
    if (file is None) == (sample is None):
        raise HTTPException(422, "Choose a PDF or paste up to two labeled lines.")
    if sample is not None:
        lines = sample.strip().splitlines()
        if len(sample) > 240 or not 1 <= len(lines) <= 2 or any(
            not (GROSS.fullmatch(line) or PERIOD.fullmatch(line)) for line in lines
        ):
            raise HTTPException(422, "Paste only the lines for current gross pay and pay frequency.")
        converted = {"pages": [{"text": sample, "page_number": None}]}
    else:
        data = file.file.read(MAX_PDF + 1)
        if len(data) > MAX_PDF:
            raise HTTPException(413, "Choose a PDF no larger than 1 MB.")
        if not data.startswith(b"%PDF-"):
            raise HTTPException(422, "Choose a text-based PDF pay stub.")
        try:
            converted = convert_upload(data, "paystub.pdf", max_bytes=MAX_PDF, max_chars=8000, max_pages=2)
        except HTTPException as error:
            if error.status_code in (429, 503):
                raise HTTPException(error.status_code, "The pay stub reader is unavailable. Enter your answers instead.") from None
            raise HTTPException(422, "Couldn’t read the pay stub. Enter your answers instead.") from None
    with store.transaction() as db:
        _, config, version = authorize(db)
        if snapshot != str(version) or not enabled(config):
            raise HTTPException(409, "This check changed. Reload and start again.")
    return extract(converted["pages"])
