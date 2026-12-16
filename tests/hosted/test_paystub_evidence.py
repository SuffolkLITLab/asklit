"""A pay stub can suggest a fact but never become a stored attachment or a check."""

import pytest

from asklit.hosted import paystub_evidence
from asklit.hosted.snap_intake import KEY


@pytest.mark.parametrize("lines", [
    "Gross Pay: $800.00\nNet Pay: $650.00\nYTD Gross: $5000.00",
    "Current Gross Pay: 800.00 5000.00",
    "Current Gross Pay: 800.00\nCurrent Gross Pay: 900.00",
    "Current Gross Pay: 800.00\nPay frequency: Weekly\nPay schedule: Monthly",
])
def test_unclear_or_unlabelled_facts_are_not_guessed(lines):
    assert paystub_evidence.extract([{"text": lines, "page_number": 1}]) == {"suggestion": None}


def test_extraction_returns_a_narrow_verbatim_quote_and_optional_explicit_frequency():
    page = {"text": "Private Person\nCurrent Gross Pay: $1,204.37\nPay frequency: Biweekly",
            "page_number": 2}
    result = paystub_evidence.extract([page])["suggestion"]
    assert result == {
        "amount": "1204.37", "frequency": "every two weeks",
        "gross_evidence": {"quote": "Current Gross Pay: $1,204.37", "page": 2},
        "frequency_evidence": {"quote": "Pay frequency: Biweekly", "page": 2},
    }
    assert "frequency" not in paystub_evidence.extract([
        {"text": "Gross earnings this period: 9.34", "page_number": 1},
    ])["suggestion"]


def test_public_and_preview_opt_in_access_and_no_storage(hosted, monkeypatch):
    _, store, _, client, as_user, calls = hosted
    as_user("alice")
    bot = client.post("/api/bots", json={"org_id": "school", "title": "Pay stub test"}).json()
    studio = f"/api/bots/{bot['id']}"
    public = f"/api/public/bots/{bot['id']}"
    parsed = []
    def converter(data, filename, **limits):
        parsed.append((filename, limits))
        return {"pages": [{"text": "Current Gross Pay: 99.00\nPay schedule: Monthly\nDo not store me", "page_number": 1}]}
    monkeypatch.setattr(paystub_evidence, "convert_upload", converter)
    def upload(path, revision, body=b"%PDF- pretend"):
        return client.post(f"{path}/snap-evidence/{revision}", files={"file": ("private.pdf",body,"application/pdf")})
    assert upload(studio, bot["version"]).status_code == 404
    response = client.put(studio, json={"version":bot["version"], "config":{
        **bot["config"], "built_in_checks":[KEY], "snap_paystub_suggestions":True,
    }})
    response.raise_for_status()
    bot = response.json()
    assert bot["rule_checks"][0]["paystub"] is True
    assert upload(studio, 1).status_code == 409
    assert upload(studio, bot["version"], b"not PDF").status_code == 422
    assert upload(studio, bot["version"]).json()["suggestion"]["amount"] == "99.00"
    published = client.post(studio+"/publish",json={"version":bot["version"]})
    published.raise_for_status()
    client.cookies.clear()
    rev = published.json()["revision_id"]
    assert upload(public, "old").status_code == 409
    result=upload(public,rev)
    assert result.json()["suggestion"]["frequency"] == "monthly"
    assert "Do not store me" not in result.text
    assert not calls and len(parsed)==2
    with store.transaction() as db:
        from sqlalchemy import select
        from asklit.hosted.models import Attachment
        assert not list(db.scalars(select(Attachment)))


def test_paste_fallback_and_pdf_unavailability(hosted, monkeypatch):
    from fastapi import HTTPException
    _, _, _, client, as_user, calls = hosted
    as_user("alice")
    bot = client.post("/api/bots", json={"org_id": "school", "title": "Synthetic example"}).json()
    base = f"/api/bots/{bot['id']}"
    enabled = client.put(base, json={"version": bot["version"], "config":{
        **bot["config"], "built_in_checks":[KEY], "snap_paystub_suggestions":True,
    }})
    enabled.raise_for_status()
    route = f"{base}/snap-evidence/{enabled.json()['version']}"
    def unavailable(*args, **kwargs):
        raise HTTPException(503, "Host details must not be shown.")
    monkeypatch.setattr(paystub_evidence, "convert_upload", unavailable)
    failed = client.post(route, files={"file": ("stub.pdf", b"%PDF- test")})
    assert failed.status_code == 503 and "Host details" not in failed.text
    invalid = client.post(route, data={"sample":"Private Person\nCurrent Gross Pay: $200.00"})
    assert invalid.status_code == 422 and "Private Person" not in invalid.text
    pasted = client.post(route, data={"sample":"Current Gross Pay: $200.00\nPay frequency: Weekly"})
    assert pasted.status_code == 200, pasted.text
    assert pasted.json()["suggestion"]["gross_evidence"] == {
        "quote": "Current Gross Pay: $200.00", "page": None,
    }
    assert not calls
