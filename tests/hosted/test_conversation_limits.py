"""Hosted turn limits are operator-approved, project-specific and server-enforced."""
from fastapi.testclient import TestClient
from sqlalchemy import select

from asklit.hosted.models import Audit, Conversation, Organization, Membership
from asklit.hosted.contributors import DEFAULT_ID
from test_api import new_bot, publish
from test_approval_requests import operator


def approve(hosted, turns=100, org="school"):
    client = operator(hosted)
    return client.put(f"/api/operator/organizations/{org}/conversation-limit", json={"turns": turns})


def set_bot_limit(client, bot, turns):
    return client.put(f"/api/bots/{bot['id']}/conversation-limit", json={"turns": turns})


def test_turn_limit_approval_and_project_permissions(hosted):
    bot = new_bot(hosted)
    other = hosted[4]("outsider").post("/api/bots", json={"org_id": "other", "title": "Other"}).json()
    path = "/api/operator/organizations/school/conversation-limit"
    alice = hosted[4]("alice")
    assert alice.get(path).status_code == 403
    assert alice.put(path, json={"turns": 100}).status_code == 403
    owner = hosted[4]("owner")
    # An organization owner is not automatically a global operator.
    assert owner.put(path, json={"turns": 100}).status_code == 403
    assert set_bot_limit(owner, bot, 100).status_code == 422
    client = operator(hosted)
    assert client.get(path).json() == {"turns": 12, "can_change": True}
    for invalid in (0, 11, 101, 12.5, "100", True, None):
        assert client.put(path, json={"turns": invalid}).status_code == 422
    assert client.put(path, json={"turns": 100, "admin": True}).status_code == 422
    client.headers.pop("x-csrf-token")
    assert client.put(path, json={"turns": 100}).status_code == 403
    assert approve(hosted).json() == {"turns": 100, "can_change": True}
    with hosted[1].transaction() as db:
        db.add(Organization(id=DEFAULT_ID, name="Shared Contributors"))
    assert operator(hosted).put(f"/api/operator/organizations/{DEFAULT_ID}/conversation-limit",
                               json={"turns": 100}).status_code == 422
    assert hosted[4]("owner").get(f"/api/bots/{bot['id']}").json()["conversation_turn_limit"] == 12
    assert set_bot_limit(hosted[4]("alice"), bot, 100).status_code in (403, 404)
    assert set_bot_limit(hosted[4]("outsider"), bot, 100).status_code == 404
    assert set_bot_limit(hosted[4]("outsider"), other, 100).status_code == 422
    # An organization admin need not be a platform operator.
    with hosted[1].transaction() as db:
        db.get(Membership, ("school", "bob")).role = "admin"
    admin = hosted[4]("bob")
    assert set_bot_limit(admin, bot, 100).json() == {
        "conversation_turn_limit": 100, "conversation_turn_ceiling": 100
    }
    assert set_bot_limit(admin, other, 100).status_code == 404
    admin.headers.pop("x-csrf-token")
    assert set_bot_limit(admin, bot, 12).status_code == 403
    with hosted[1].transaction() as db:
        assert db.scalar(select(Audit).where(Audit.action == "organization.conversation_limit",
                                             Audit.target == "school"))
        assert db.scalar(select(Audit).where(Audit.action == "bot.conversation_limit",
                                             Audit.target == bot["id"]))
        assert db.get(Organization, "other").conversation_turn_ceiling == 12
        db.get(Organization, "school").archived = True
    assert approve(hosted).status_code == 404
    assert set_bot_limit(operator(hosted), bot, 12).status_code == 404


def test_live_public_limit_change_is_scoped_and_idempotent(hosted):
    bot = new_bot(hosted)
    unrelated = new_bot(hosted)
    publish(hosted, bot)
    publish(hosted, unrelated)

    with TestClient(hosted[3].app) as public:
        def start(item):
            response = public.post(f"/api/public/bots/{item['id']}/conversations", json={})
            assert response.is_success, response.text
            value = response.json()
            return f"/api/public/conversations/{value['id']}/messages", {"Authorization": f"Bearer {value['token']}"}

        def send(path, headers, n):
            return public.post(path, json={"message": f"Question {n}", "request_id": f"q{n}"}, headers=headers)

        path, headers = start(bot)
        other_path, other_headers = start(unrelated)
        for i in range(1, 13):
            assert send(path, headers, i).is_success
        blocked = send(path, headers, 13)
        assert blocked.status_code == 429 and blocked.json()["code"] == "turn_limit"
        assert "12-question" in blocked.json()["detail"]
        assert len(hosted[5]) == 12
        assert send(path, headers, 12).is_success
        assert len(hosted[5]) == 12  # Replaying an old successful request costs no more and works at the cap.
        assert approve(hosted).is_success
        assert send(path, headers, 13).status_code == 429  # Approval alone leaves projects unchanged.
        assert set_bot_limit(operator(hosted), bot, 100).is_success
        for i in range(13, 101):
            result = send(path, headers, i)
            assert result.is_success, result.text
        assert send(path, headers, 100).is_success
        blocked = send(path, headers, 101)
        assert blocked.status_code == 429 and blocked.json()["code"] == "turn_limit"
        assert "100-question" in blocked.json()["detail"]
        assert len(hosted[5]) == 100
        for i in range(1, 13):
            assert send(other_path, other_headers, i).is_success
        assert send(other_path, other_headers, 13).status_code == 429
        assert len(hosted[5]) == 112
        # Change the policy on an already-open conversation, without republishing.
        another_path, another_headers = start(bot)
        for i in range(1, 13):
            assert send(another_path, another_headers, i).is_success
        assert approve(hosted, 12).is_success
        assert send(another_path, another_headers, 13).status_code == 429
        assert send(path, headers, 100).is_success
        assert len(hosted[5]) == 124
        assert approve(hosted).is_success
        assert send(another_path, another_headers, 13).is_success
        assert set_bot_limit(operator(hosted), bot, 12).is_success
        assert send(another_path, another_headers, 14).status_code == 429


def test_longer_conversation_retains_daily_quota_and_preview_cap(hosted):
    bot = new_bot(hosted)
    publish(hosted, bot)
    assert approve(hosted).is_success
    assert set_bot_limit(operator(hosted), bot, 100).is_success
    author = hosted[4]("alice")
    endpoint = f"/api/bots/{bot['id']}/preview"
    def history(turns):
        return [{"role": role, "content": "Fictional"} for _ in range(turns)
                for role in ("user", "assistant")]
    result = author.post(endpoint, json={"message": "Next", "history": history(99)})
    assert result.is_success, result.text
    for malformed in ([{"content": "Missing role"}], [{"role": "system", "content": "Hidden"}], [{"role": "user", "content": 123}]):
        assert author.post(endpoint, json={"message": "Next", "history": malformed}).status_code == 422
    assert author.post(endpoint, json={"message": "Next", "history": history(100)}).status_code == 429
    assert author.post(endpoint, json={"message": "Next", "history": history(101)}).status_code == 422
    assert approve(hosted, 12).is_success
    assert author.post(endpoint, json={"message": "Next", "history": history(12)}).status_code == 429
    assert approve(hosted).is_success
    hosted[0].daily_calls = 2  # Preview was already one reserved call.
    with TestClient(hosted[3].app) as public:
        convo = public.post(f"/api/public/bots/{bot['id']}/conversations", json={}).json()
        path = f"/api/public/conversations/{convo['id']}/messages"
        headers = {"Authorization": "Bearer " + convo["token"]}
        assert public.post(path, headers=headers, json={"message": "First", "request_id": "one"}).is_success
        blocked = public.post(path, headers=headers, json={"message": "Second", "request_id": "two"})
        assert blocked.status_code == 429
        assert "daily model-call allowance" in blocked.json()["detail"]
    with hosted[1].transaction() as db:
        assert db.get(Conversation, convo["id"]).turns == 1


def test_migration_preserves_existing_rows(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text
    from pathlib import Path

    url = f"sqlite:///{tmp_path}/hosted.sqlite"
    monkeypatch.setenv("ASKLIT_DEV_MODE", "true")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ASKLIT_DATABASE_URL", url)
    monkeypatch.setenv("ASKLIT_SECRET_KEY", "x" * 40)
    root = Path(__file__).resolve().parents[2]
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "asklit/hosted/migrations"))
    command.upgrade(config, "f156a67da860")
    engine = create_engine(url)
    with engine.begin() as db:
        db.execute(text("INSERT INTO hosted_users (id,email,name,author_approved,platform_admin,approval_deleted) VALUES ('u','test@example.org','Fictional',0,0,0)"))
        db.execute(text("INSERT INTO hosted_organizations (id,name,allowed_domains,microsoft_tenants,quota_day,calls,accepts_requests,gallery_enabled,local_accounts_enabled,archived,paid_voice_enabled,paid_voice_daily_calls,organization_voice_billing) VALUES ('o','Fictional','[]','[]','2026-12-31',7,0,0,0,0,0,100,0)"))
        db.execute(text("INSERT INTO hosted_bots (id,org_id,owner_id,title,draft,version,archived,access_mode,access_version,instructor_notes,instructor_password_hash) VALUES ('b','o','u','Fictional bot','{}',3,0,'unlisted',1,'','')"))
    command.upgrade(config, "head")
    with engine.begin() as db:
        assert db.execute(text("SELECT name,calls,conversation_turn_ceiling FROM hosted_organizations WHERE id='o'")).one() == ("Fictional", 7, 12)
        assert db.execute(text("SELECT title,version,conversation_turn_limit FROM hosted_bots WHERE id='b'")).one() == ("Fictional bot", 3, 12)
    engine.dispose()
