import pytest

from asklit.hosted.address_zip_tool import run

OFFICE = "4600 Silver Hill Rd, Washington, DC 20233"


def no_lookup(*args):
    pytest.fail("The address must not leave AskLIT.")


def test_requires_separate_explicit_consent():
    assert run({"address": OFFICE, "consent": False}, lookup=no_lookup)["status"] == "no_match"
    for facts in ({"address": OFFICE}, {"address": OFFICE, "consent": "true"},
                  {"address": OFFICE, "consent": 1}, {"address": OFFICE, "consent": True, "notes": "private"},
                  {"address": "https://example.org", "consent": True}):
        with pytest.raises(ValueError):
            run(facts, lookup=no_lookup)


def fake_response(input_address, zips):
    return {"result": {"input": {"address": {"address": input_address}},
                       "addressMatches": [{"addressComponents": {"zip": value}} for value in zips]}}


def test_sends_only_the_reviewed_address_and_returns_all_unique_zip_candidates():
    def lookup(address):
        assert address == OFFICE
        return fake_response(address, ["02138", "02139", "02138"])
    result = run({"address": OFFICE, "consent": True}, lookup=lookup)
    assert result["zip_candidates"] == ["02138", "02139"]
    assert OFFICE not in str(result)


@pytest.mark.parametrize("response", [
    fake_response("Some other address", ["02138"]),
    fake_response(OFFICE, ["bad"]),
    fake_response(OFFICE, []),
    {"result": {}},
])
def test_no_guess_for_ambiguous_or_untrusted_response(response):
    assert run({"address": OFFICE, "consent": True}, lookup=lambda _: response)["status"] == "no_match"


def test_busy_lookup_never_sends_address(monkeypatch):
    from threading import BoundedSemaphore

    from asklit.hosted import address_zip_tool

    monkeypatch.setattr(address_zip_tool, "_LOOKUP_SLOTS", BoundedSemaphore(0))
    result = run({"address": OFFICE, "consent": True}, lookup=no_lookup)
    assert "busy" in result["answer"]
    assert OFFICE not in str(result)


def test_second_comma_is_optional_and_address_stays_as_reviewed():
    address = "120 main st, cambridge ma"
    sent = []

    def lookup(value):
        sent.append(value)
        return fake_response(value, ["00000"])

    run({"address": address, "consent": True}, lookup=lookup)
    assert sent == [address]


@pytest.mark.parametrize("question", [
    "What's the ZIP for Cambridge MA?",
    "ZIP for 120 Main St, Cambridge MA and 25 Other St, Boston MA?",
    "ZIP for 120 Main St, Cambridge MA. My case is 123",
])
def test_avoid_prefilling_incomplete_or_ambiguous_addresses(question):
    from asklit.hosted.address_zip_tool import address_from_question
    assert address_from_question(question) is None
