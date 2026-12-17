from pathlib import Path

import pytest

from asklit.hosted.models import Organization
from asklit.hosted.resource_directory import parse_csv, run
from test_approval_requests import operator

SAMPLE = (Path(__file__).resolve().parents[2] / "examples/ma-public-resource-directory.csv").read_bytes()


def test_directory_matches_exact_town_and_purpose_without_inventing_a_resource():
    rows = parse_csv(SAMPLE)
    result = run({"town": " CAMBRIDGE  ", "intent": "court_help"}, rows)
    assert len(result["resources"]) == 1
    assert result["resources"][0]["url"].startswith("https://www.mass.gov/")
    result = run({"town": "Cambridge", "intent": "legal_aid"}, rows)
    assert result["resources"][0]["url"] == "https://masslrf.org/"
    assert not run({"town": "02139", "intent": "legal_aid"}, rows)["resources"]


@pytest.mark.parametrize("old,new", [
    (b"Cambridge,", b"=1,"),
    (b"https://masslrf.org/", b"javascript:alert(1)"),
    (b"https://masslrf.org/", b"https://user@masslrf.org/"),
    (b"https://masslrf.org/", b"https://localhost/"),
    (b"questionnaire to find civil legal help.,", b"questionnaire.,2026-02-30"),
    (b"town,intent,", b"city,intent,"),
])
def test_rejects_bad_csv(old, new):
    with pytest.raises(ValueError):
        parse_csv(SAMPLE.replace(old, new))


def test_dashboard_upload_requires_platform_operator_and_does_not_write_partially(hosted):
    _, store, _, c, as_user, _ = hosted
    s = "/api/operator/organizations/school/resource-directory"
    headers = {"Content-Type": "text/csv"}
    as_user("owner")
    assert c.put(s, headers=headers, content=SAMPLE).status_code == 403
    operator(hosted)
    assert c.put(s, headers={**headers, "X-CSRF-Token": "bad"}, content=SAMPLE).status_code == 403
    assert c.put(s, headers=headers, content=SAMPLE).json() == {
        "count": 2, "categories": [["court_help", "Court help"], ["legal_aid", "Legal aid"]],
    }
    assert c.put(s, headers=headers, content=SAMPLE.replace(b"town,", b"bad,")).status_code == 422
    assert c.get(s).json() == {"count": 2}
    from asklit.hosted.contributors import DEFAULT_ID
    assert c.put(f"/api/operator/organizations/{DEFAULT_ID}/resource-directory", headers=headers, content=SAMPLE).status_code == 404
    with store.transaction() as db:
        assert db.get(Organization, "other").resource_directory is None


def test_local_categories_and_open311_csv_round_trip():
    from asklit.hosted.resource_directory import card, export_csv

    sheet = b"""town,intent,title,url,phone,description,updated,service_code
Cambridge,Pothole repair,Report pothole,https://example.org/road,,,,001
Boston,Food assistance,Food pantry,https://example.org/food,,,,001
Cambridge,food_assistance,Community meals,https://example.org/meals,,,,
"""
    rows = parse_csv(sheet)
    assert parse_csv(export_csv(rows).encode()) == rows
    assert card(rows)["fields"][1]["choices"] == [
        ("food_assistance", "Food assistance"), ("pothole_repair", "Pothole repair")]
    assert run({"town": "Cambridge", "intent": "Food assistance"}, rows)["resources"] == [
        {"title": "Community meals", "url": "https://example.org/meals"}]
    assert run({"town": "Boston", "intent": "pothole_repair"}, rows)["status"] == "no_match"
    with pytest.raises(ValueError, match="category"):
        run({"town": "Boston", "intent": "legal_aid"}, rows)
    for invalid in [b"", b"=formula", b"---"]:
        with pytest.raises(ValueError):
            parse_csv(sheet.replace(b"Pothole repair", invalid))


def test_category_variants_share_duplicate_and_listing_limits():
    sheet = b"town,intent,title,url,phone,description,updated\n"
    first = b"Cambridge,FOOD assistance,Meals,https://example.org/meals,,,\n"
    with pytest.raises(ValueError, match="already listed"):
        parse_csv(sheet + first + first.replace(b"FOOD assistance", b"food_assistance"))


def test_open311_import_preserves_source_and_limits_public_fields(hosted):
    _, store, _, c, as_user, _ = hosted
    path = "/api/operator/organizations/school/resource-directory"
    params = {"town": "Cambridge", "website": "https://example.org/311"}
    services = [{
        "service_code": "001", "service_name": "Street repair",
        "description": "Report damage.\n" + "A" * 500,
        "group": "Roads", "metadata": True, "extension": {"values": ["one", "two"]},
        "url": "javascript:ignored",
    }]
    as_user("owner")
    assert c.put(path, params=params, json=services).status_code == 403
    operator(hosted)
    assert c.put(path, params=params, json=services).json() == {
        "count": 1, "categories": [["street_repair", "Street repair"]],
    }
    with store.transaction() as db:
        rows = db.get(Organization, "school").resource_directory
        assert rows[0]["open311"] == services[0]
        assert run({"town": "Cambridge", "intent": "street repair"}, rows)["resources"] == [{
            "title": "Street repair", "url": params["website"], "description": "Report damage. " + "A" * 235,
        }]
    assert parse_csv(c.get(path + ".csv").content)[0]["service_code"] == "001"
    for bad in ([], {}, [None], services + [{}], [{**services[0], "service_code": "=1"}]):
        assert c.put(path, params=params, json=bad).status_code == 422
    assert c.put(path, json=services).status_code == 422
    assert c.put(path, params={**params, "website": "javascript:bad"}, json=services).status_code == 422
    assert c.get(path + ".json").json() == services
    as_user("alice")
    assert c.get(path + ".json").status_code == 403
    operator(hosted)
    c.put(path, headers={"Content-Type": "text/csv"}, content=SAMPLE).raise_for_status()
    assert c.get(path + ".json").status_code == 404
