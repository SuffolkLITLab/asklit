from fastapi.testclient import TestClient
from asklit.hosted.models import Membership, Organization
from test_approval_requests import operator
from test_registration import signup


def test_contributor_gallery_and_owner_review(hosted):
    owner = hosted[4]("owner")
    settings = {"slug": "school", "accepts_requests": True}
    with TestClient(hosted[3].app) as client:
        assert signup(client).is_success
        me = client.get("/api/me").json()
        (workspace,) = me["organizations"]
        assert workspace["name"] == "default" and workspace["gallery_enabled"]
        assert workspace["gallery_url"].endswith("/contributed")
        client.headers["x-csrf-token"] = me["csrf"]
        bot = client.post(
            "/api/bots", json={"org_id": workspace["id"], "title": "Housing help"}
        ).json()
        sharing = client.get(f"/api/bots/{bot['id']}/sharing").json()
        assert sharing["url"].endswith("/contributed/housing-help")
        assert client.get("/api/account/organizations?q=school").json() == []
        assert (
            client.post("/api/account/organizations/school/request").status_code == 404
        )
        assert owner.put("/api/organizations/school/sharing", json=settings).is_success
        assert (
            client.get("/api/account/organizations?q=school").json()[0]["id"]
            == "school"
        )
        for _ in range(2):
            assert client.post("/api/account/organizations/school/request").is_success
    with hosted[1].transaction() as db:
        assert db.get(Membership, ("school", me["id"])) is None
    path = "/api/organizations/school/requests"
    review = f"{path}/{me['id']}?approve=true"
    assert hosted[4]("alice").post(review).status_code in (403, 404)
    owner = hosted[4]("owner")
    pending = owner.get(path)
    assert pending.is_success, pending.text
    assert pending.json()[0]["id"] == me["id"]
    assert owner.post(review).is_success
    assert owner.post(review).status_code == 404
    with hosted[1].transaction() as db:
        assert db.get(Membership, ("school", me["id"])).role == "member"
        assert db.get(Membership, (workspace["id"], me["id"]))
    assert owner.delete(f"/api/organizations/school/members/{me['id']}").is_success
    with hosted[1].transaction() as db:
        assert db.get(Membership, ("school", me["id"])) is None
        assert db.get(Membership, (workspace["id"], me["id"]))


def test_operator_gallery_aliases_and_member_transfer(hosted):
    client = operator(hosted)
    path = "/api/operator/organizations/other/gallery"
    body = {"name": "Teaching resources", "slug": "resources", "gallery_enabled": True}
    assert client.put(path, json=body).is_success
    assert client.put(path, json={**body, "slug": "law-school"}).is_success
    assert client.get("/resources", follow_redirects=False).status_code == 308
    assert "Teaching resources" in client.get("/law-school").text
    assert client.put(path, json={**body, "slug": "contributed"}).status_code == 422
    move = "/api/operator/organizations/school/members/alice/move/other"
    assert client.post(move.replace("alice", "owner")).status_code == 409
    assert client.post(move).is_success
    assert hosted[4]("alice").post(move).status_code == 403
    assert hosted[4]("alice").put(path, json=body).status_code == 403
    (workspace,) = hosted[4]("alice").get("/api/me").json()["organizations"]
    assert workspace["id"] == "other" and workspace["gallery_url"].endswith(
        "/law-school"
    )
    with hosted[1].transaction() as db:
        assert db.get(Organization, "other").name == "Other"


def test_signin_match_and_request_do_not_grant_hosting(hosted, monkeypatch):
    from asklit.hosted.models import Identity

    settings, store, _, _, as_user, _ = hosted
    operator(hosted)
    settings.require_author_approval = True
    with store.transaction() as db:
        db.get(Organization, "school").accepts_requests = True
        db.get(Organization, "school").allowed_domains = ["example.edu"]
        db.add(
            Identity(
                issuer="https://accounts.google.com",
                subject="example",
                user_id="outsider",
                email_verified=True,
                hosted_domain="example.edu",
            )
        )
    client = as_user("outsider")
    assert client.get("/api/account/organizations?q=School").json()[0]["matches_signin"]
    path = "/api/account/organizations/school/request"
    client.headers.pop("x-csrf-token")
    assert client.post(path).status_code == 403
    for approve in (False, True):
        if approve:
            applicant = as_user("outsider")
            assert applicant.post(path).status_code == 429
            (result,) = applicant.get("/api/account/organizations?q=School").json()
            assert result["retry_after"] and not result["pending"]
            assert (
                as_user("owner").get("/api/organizations/school/requests").json() == []
            )
            monkeypatch.setattr(
                "asklit.hosted.membership_requests.current_time",
                lambda: result["retry_after"] + 1,
            )
        assert as_user("outsider").post(path).is_success
        decision = as_user("owner").post(
            "/api/organizations/school/requests/outsider",
            params={"approve": approve},
        )
        assert decision.is_success
        with store.transaction() as db:
            assert bool(db.get(Membership, ("school", "outsider"))) == approve
    assert as_user("outsider").get("/api/bots").status_code == 403


def test_removed_member_returns_to_default_only_after_losing_last_membership(hosted):
    _, store, _, _, as_user, _ = hosted
    assert as_user("owner").delete("/api/organizations/school/members/alice").is_success
    client = as_user("alice")
    workspace, = client.get("/api/me").json()["organizations"]
    assert workspace["name"] == "default" and workspace["role"] == "member"
    assert client.get("/api/me").json()["organizations"] == [workspace]
    with store.transaction() as db:
        db.get(Organization, "other").archived = True
    archived = as_user("outsider").get("/api/me").json()
    assert archived["organizations"] == [] and archived["archived_organizations"] == ["Other"]


def test_move_contributor_with_draft_and_publication(hosted):
    admin = operator(hosted)
    gallery = {"name": "School", "slug": "school", "gallery_enabled": True}
    assert admin.put("/api/operator/organizations/school/gallery", json=gallery).is_success
    with TestClient(hosted[3].app) as author:
        assert signup(author).is_success
        me = author.get("/api/me").json()
        author.headers["x-csrf-token"] = me["csrf"]
        source = me["organizations"][0]["id"]
        published, draft = [
            author.post("/api/bots", json={"org_id": source, "title": title}).json()
            for title in ("Published", "Draft")
        ]
        path = f"/api/bots/{published['id']}"
        sharing = {"slug": "custom-link", "access_mode": "public"}
        assert author.put(path + "/sharing", json=sharing).is_success
        revision = author.post(path + "/publish", json={"version": published["version"]}).json()
        collision = admin.post("/api/bots", json={"org_id": "school", "title": "Custom link"}).json()
        move = f"/api/operator/organizations/{source}/members/{me['id']}/move/school"
        assert admin.post(move).json()["moved_asklits"] == 2
        assert admin.post(move).status_code == 404
        moved = author.get(path).json()
        assert moved["org_id"] == "school" and moved["published_id"] == revision["revision_id"]
        moved_draft = author.get(f"/api/bots/{draft['id']}").json()
        assert moved_draft["org_id"] == "school" and moved_draft["published_id"] is None
        assert admin.get(f"/api/bots/{collision['id']}/sharing").json()["slug"] == "custom-link"
        old = author.get("/contributed/custom-link", follow_redirects=False)
        assert old.is_redirect and old.headers["location"] == "/school/custom-link-2"
        assert author.get(old.headers["location"]).is_success
        items = author.get("/api/public/gallery?organization=school").json()["items"]
        assert [item["id"] for item in items] == [published["id"]]
        assert [org["id"] for org in author.get("/api/me").json()["organizations"]] == ["school"]
