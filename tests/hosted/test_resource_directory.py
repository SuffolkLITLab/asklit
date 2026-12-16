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
    assert c.put(s, headers=headers, content=SAMPLE).json() == {"count": 2}
    assert c.put(s, headers=headers, content=SAMPLE.replace(b"town,", b"bad,")).status_code == 422
    assert c.get(s).json() == {"count": 2}
    from asklit.hosted.contributors import DEFAULT_ID
    assert c.put(f"/api/operator/organizations/{DEFAULT_ID}/resource-directory", headers=headers, content=SAMPLE).status_code == 404
    with store.transaction() as db:
        assert db.get(Organization, "other").resource_directory is None
