import pytest

from asklit.hosted.place_zip_tool import USPS_LOOKUP, run


@pytest.mark.parametrize("place", [
    "Cambridge", "I live in Cambridge, MA.", "I'm in Cambridge, Massachusetts",
    "I’m staying in Cambridge MA", "the city of CAMBRIDGE, M.A.",
])
def test_resolves_clear_town_and_returns_all_candidates(place):
    result = run({"place": place})
    assert result["zip_candidates"] == ["02138", "02139", "02140", "02141", "02142"]
    assert result["resources"] == [{"title": "USPS ZIP Code Lookup", "url": USPS_LOOKUP}]


@pytest.mark.parametrize("place", [
    "I live in 123 Fiction Street, Cambridge, MA", "Cambridge, UK", "Cambridge or Brookline",
    "near Central Square in Cambridge", "Boston", "https://cambridge.example", "Cambridge, 02138",
])
def test_never_guesses_from_addresses_neighborhoods_or_alternative_towns(place):
    result = run({"place": place})
    assert result["status"] == "no_match"
    assert result["source_url"] == USPS_LOOKUP
    assert "zip_candidates" not in result and place not in result["answer"]


def test_brookline_and_no_extra_fields():
    assert run({"place": "Brookline"})["zip_candidates"] == ["02135", "02215", "02445", "02446", "02467"]
    with pytest.raises(ValueError):
        run({"place": "Brookline", "address": "private"})
