"""Hosted boundary tests use fake completions/embeddings, never provider credentials."""

from asklit.hosted.auth import resolve_identity, valid_microsoft_issuer
from asklit.hosted.worker import run_one


def new_bot(hosted, user="alice"):
    client = hosted[4](user)
    r = client.post(
        "/api/bots", json={"org_id": "school", "title": "Housing assistant"}
    )
    assert r.status_code == 200, r.text
    return r.json()


def publish(hosted, bot):
    c = hosted[4]("alice")
    r = c.post(f"/api/bots/{bot['id']}/publish", json={"version": bot["version"]})
    assert r.status_code == 200, r.text
    return r.json()


def test_creator_admin_and_cross_tenant_boundaries(hosted):
    bot = new_bot(hosted)
    for user, status in [
        ("alice", 200),
        ("owner", 200),
        ("bob", 404),
        ("outsider", 404),
    ]:
        c = hosted[4](user)
        for suffix in ["", "/documents", "/jobs", "/revisions", "/workspace"]:
            assert c.get(f"/api/bots/{bot['id']}{suffix}").status_code == status
        assert bool(c.get("/api/bots").json()) == (status == 200)
    c = hosted[4]("outsider")
    assert (
        c.post("/api/bots", json={"org_id": "school", "title": "Bad"}).status_code
        == 404
    )
    assert c.delete(f"/api/bots/{bot['id']}").status_code == 404


def test_csrf_and_stale_drafts(hosted):
    bot = new_bot(hosted)
    c = hosted[3]
    body = {"version": bot["version"], "config": bot["config"]}
    c.headers.pop("x-csrf-token")
    assert c.put(f"/api/bots/{bot['id']}", json=body).status_code == 403
    c.headers["x-csrf-token"] = "csrf"
    assert c.put(f"/api/bots/{bot['id']}", json=body).status_code == 200
    assert c.put(f"/api/bots/{bot['id']}", json=body).status_code == 409
    body["config"]["base_url"] = "https://attacker.invalid"
    assert c.put(f"/api/bots/{bot['id']}", json=body).status_code == 422


def test_immutable_publication_capability_and_idempotency(hosted):
    bot = new_bot(hosted)
    published = publish(hosted, bot)
    c = hosted[3]
    public = f"/api/public/bots/{bot['id']}"
    meta = c.get(public).json()
    assert "prompt" not in str(meta) and "model_preset" not in meta
    config = bot["config"]
    config["profiles"][0]["prompt"] = "Edited unpublished system prompt"
    assert (
        c.put(
            f"/api/bots/{bot['id']}", json={"version": 1, "config": config}
        ).status_code
        == 200
    )
    conv = c.post(public + "/conversations", json={"profile": "default"}).json()
    assert conv["revision_id"] == published["revision_id"]
    endpoint = f"/api/public/conversations/{conv['id']}/messages"
    body = {"message": "Help me", "request_id": "one"}
    assert c.get(endpoint).status_code == 405
    assert c.post(endpoint, json=body).status_code == 404
    headers = {"Authorization": "Bearer " + conv["token"]}
    first = c.post(endpoint, json=body, headers=headers)
    assert first.status_code == 200, first.text
    assert c.post(endpoint, json=body, headers=headers).json() == first.json()
    assert len(hosted[5]) == 1
    assert "Edited unpublished" not in hosted[5][0][0]["content"]
    c.post(f"/api/bots/{bot['id']}/unpublish")
    assert (
        c.post(
            endpoint, json={**body, "request_id": "two"}, headers=headers
        ).status_code
        == 404
    )


def test_upload_worker_snapshot_and_removal(hosted):
    bot = new_bot(hosted)
    c = hosted[3]
    r = c.post(
        f"/api/bots/{bot['id']}/documents",
        data={"knowledgebase": "default"},
        files={
            "file": (
                "guide.txt",
                b"Useful guidance for the person seeking housing help. " * 20,
            )
        },
    )
    assert r.status_code == 200, r.text
    bot = c.get(f"/api/bots/{bot['id']}").json()
    assert (
        c.post(
            f"/api/bots/{bot['id']}/publish", json={"version": bot["version"]}
        ).status_code
        == 409
    )
    assert run_one(hosted[1], hosted[0], hosted[2])
    publish(hosted, bot)
    doc_id = r.json()["document_id"]
    assert c.delete(f"/api/bots/{bot['id']}/documents/{doc_id}").status_code == 200
    conv = c.post(f"/api/public/bots/{bot['id']}/conversations", json={}).json()
    result = c.post(
        f"/api/public/conversations/{conv['id']}/messages",
        json={"message": "housing", "request_id": "x"},
        headers={"Authorization": "Bearer " + conv["token"]},
    )
    assert result.status_code == 200, result.text
    assert result.json()["sources"][0]["filename"] == "guide.txt"


def test_invitation_role_escalation_last_owner_and_revocation(hosted):
    c = hosted[4]("alice")
    assert (
        c.post(
            "/api/organizations/school/invitations", json={"role": "admin"}
        ).status_code
        == 404
    )
    c = hosted[4]("owner")
    assert (
        c.patch(
            "/api/organizations/school/members/owner", json={"role": "member"}
        ).status_code
        == 409
    )
    invite = (
        c.post("/api/organizations/school/invitations", json={"role": "member"})
        .json()["url"]
        .split("invite=")[1]
    )
    c = hosted[4]("outsider")
    assert c.post("/api/invitations/accept", json={"token": invite}).status_code == 200
    assert c.post("/api/invitations/accept", json={"token": invite}).status_code == 404
    c = hosted[4]("owner")
    assert c.delete("/api/organizations/school/members/alice").status_code == 200
    c = hosted[4]("alice")
    assert (
        c.post("/api/bots", json={"org_id": "school", "title": "No"}).status_code == 404
    )


def test_identity_never_links_by_email(hosted):
    with hosted[1].transaction() as db:
        a = resolve_identity(
            db,
            {
                "iss": "https://accounts.google.com",
                "sub": "abc",
                "email": "same@example.org",
            },
        )
        b = resolve_identity(
            db,
            {
                "iss": "https://login.microsoftonline.com/tenant/v2.0",
                "sub": "xyz",
                "email": "same@example.org",
            },
        )
        assert a.id != b.id
        db.flush()
        assert (
            resolve_identity(db, {"iss": "accounts.google.com", "sub": "abc"}).id
            == a.id
        )
    tid = "11111111-2222-3333-4444-555555555555"
    assert valid_microsoft_issuer(
        {"tid": tid}, f"https://login.microsoftonline.com/{tid}/v2.0"
    )
    assert not valid_microsoft_issuer({"tid": tid}, "https://attacker.invalid")


def test_budget_failure_is_not_replayed(hosted):
    bot = new_bot(hosted)
    publish(hosted, bot)
    c = hosted[3]
    hosted[0].daily_calls = 1
    conv = c.post(f"/api/public/bots/{bot['id']}/conversations", json={}).json()
    url = f"/api/public/conversations/{conv['id']}/messages"
    headers = {"Authorization": "Bearer " + conv["token"]}
    assert (
        c.post(
            url, json={"message": "a", "request_id": "a"}, headers=headers
        ).status_code
        == 200
    )
    assert (
        c.post(
            url, json={"message": "b", "request_id": "b"}, headers=headers
        ).status_code
        == 429
    )
    assert len(hosted[5]) == 1


def test_workspace_and_evaluation(hosted):
    bot = new_bot(hosted)
    c = hosted[3]
    config = bot["config"]
    config["scenarios"] = [{"input": "Question", "expected": "contains:answer"}]
    saved = c.put(f"/api/bots/{bot['id']}", json={"version": 1, "config": config})
    assert saved.status_code == 200
    job = c.post(f"/api/bots/{bot['id']}/evaluate")
    assert job.status_code == 200, job.text
    run_one(hosted[1], hosted[0], hosted[2])
    results = c.get(f"/api/bots/{bot['id']}/jobs").json()
    assert results[0]["status"] == "succeeded", results
    assert results[0]["result"]["rows"][0]["passed"] is True
    exported = c.get(f"/api/bots/{bot['id']}/workspace")
    assert exported.status_code == 200, exported.text
    other = new_bot(hosted)
    imported = c.post(
        f"/api/bots/{other['id']}/workspace", json={"version": 1, "yaml": exported.text}
    )
    assert imported.status_code == 200, imported.text
    restored = imported.json()["bot"]["config"]["scenarios"][0]
    assert restored["input"] == "Question"
    assert restored["expected"] == "contains:answer"
    assert restored["description"] == "Scenario 1"


def test_body_limits_cors_and_editor(hosted):
    c = hosted[3]
    assert c.get("/").status_code == 200
    assert c.get("/static/studio.js").status_code == 200
    r = c.options(
        "/api/public/bots/a",
        headers={
            "origin": "http://localhost:3000",
            "access-control-request-method": "POST",
        },
    )
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "access-control-allow-credentials" not in r.headers
    r = c.post("/api/bots", content=b"x" * (12 * 1024 * 1024))
    assert r.status_code == 413


def test_failed_index_is_not_publishable_and_can_be_removed(hosted):
    bot = new_bot(hosted)
    c = hosted[3]
    r = c.post(
        f"/api/bots/{bot['id']}/documents", files={"file": ("empty.txt", b"   ")}
    )
    assert r.status_code == 200
    run_one(hosted[1], hosted[0], hosted[2])
    docs = c.get(f"/api/bots/{bot['id']}/documents").json()
    assert docs[0]["status"] == "failed"
    updated = c.get(f"/api/bots/{bot['id']}").json()
    assert (
        c.post(
            f"/api/bots/{bot['id']}/publish", json={"version": updated["version"]}
        ).status_code
        == 409
    )
    assert (
        c.delete(f"/api/bots/{bot['id']}/documents/{docs[0]['id']}").status_code == 200
    )


def test_streamlit_bundle_has_sources_but_no_hosted_accounts(hosted):
    import io
    import zipfile

    bot = new_bot(hosted)
    c = hosted[3]
    uploaded = c.post(
        f"/api/bots/{bot['id']}/documents",
        files={"file": ("guide.txt", b"The source guide has useful material. " * 30)},
    )
    assert uploaded.status_code == 200
    run_one(hosted[1], hosted[0], hosted[2])
    job = c.post(f"/api/bots/{bot['id']}/export")
    assert job.status_code == 200
    run_one(hosted[1], hosted[0], hosted[2])
    response = c.get(f"/api/bots/{bot['id']}/jobs/{job.json()['id']}/download")
    assert response.status_code == 200, c.get(f"/api/bots/{bot['id']}/jobs").text
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = archive.namelist()
        assert "app.py" in names and "prompts/default.yml" in names
        assert "data/app.sqlite3" in names
        assert any(n.startswith("data/uploads/") for n in names)
        assert not any("hosted" in n for n in names)
        export_dir = hosted[0].storage / "verified-export"
        archive.extractall(export_dir)
        import sqlite3
        import chromadb

        with sqlite3.connect(export_dir / "data" / "app.sqlite3") as db:
            assert db.execute("SELECT count(*) FROM users").fetchone()[0] == 0
            assert db.execute("SELECT count(*) FROM documents").fetchone()[0] == 1
        collection = chromadb.PersistentClient(
            path=str(export_dir / "data" / "chroma")
        ).get_collection("asklit_docs")
        assert collection.count() > 0


def test_outsiders_cannot_mutate_or_retrieve_jobs(hosted):
    bot = new_bot(hosted)
    c = hosted[4]("bob")
    prefix = f"/api/bots/{bot['id']}"
    for path, body in [
        ("/publish", {"version": 1}),
        ("/unpublish", None),
        ("/evaluate", None),
        ("/export", None),
        ("/owner", {"owner_id": "bob"}),
        ("/preview", {"message": "x"}),
        ("/revisions/any/activate", None),
    ]:
        assert c.post(prefix + path, json=body).status_code == 404, path
    assert c.delete(prefix + "/documents/any").status_code == 404
    assert c.get(prefix + "/jobs/any/download").status_code == 404
    assert (
        c.post(prefix + "/documents", files={"file": ("x.txt", b"x")}).status_code
        == 404
    )


def test_public_creation_rate_limit_and_no_secrets_in_metadata(hosted):
    bot = new_bot(hosted)
    publish(hosted, bot)
    c = hosted[3]
    url = f"/api/public/bots/{bot['id']}"
    assert c.get(url).status_code == 200
    for _ in range(30):
        assert c.post(url + "/conversations", json={}).status_code == 200
    assert c.post(url + "/conversations", json={}).status_code == 429


def test_failed_model_turn_never_replays_same_request(hosted):
    bot = new_bot(hosted)
    publish(hosted, bot)
    c = hosted[3]

    def fail(*args):
        raise RuntimeError("secret credential must never appear")

    hosted[2].completion = fail
    conv = c.post(f"/api/public/bots/{bot['id']}/conversations", json={}).json()
    endpoint = f"/api/public/conversations/{conv['id']}/messages"
    headers = {"Authorization": "Bearer " + conv["token"]}
    body = {"message": "Hi", "request_id": "same"}
    first = c.post(endpoint, json=body, headers=headers)
    assert first.status_code == 502 and "secret credential" not in first.text
    assert c.post(endpoint, json=body, headers=headers).status_code == 410


def test_rubric_aliases_reserve_judge_calls_and_enforce_cap(hosted):
    hosted[0].evaluation_max_calls = 60
    from asklit.hosted.models import Organization

    bot = new_bot(hosted)
    client = hosted[3]
    config = bot["config"]
    config["scenarios"] = [
        {"input": "Question", "expected": "Model-Rubric: Is accurate"}
    ]
    saved = client.put(
        f"/api/bots/{bot['id']}", json={"version": 1, "config": config}
    ).json()
    assert client.post(f"/api/bots/{bot['id']}/evaluate").status_code == 200
    with hosted[1].transaction() as db:
        assert db.get(Organization, "school").calls == 2
    config["scenarios"] *= 31
    client.put(
        f"/api/bots/{bot['id']}", json={"version": saved["version"], "config": config}
    )
    assert client.post(f"/api/bots/{bot['id']}/evaluate").status_code == 422


def test_authoring_budget_does_not_exhaust_public_budget(hosted):
    bot = new_bot(hosted)
    publish(hosted, bot)
    client = hosted[3]
    hosted[0].global_daily_calls = 1
    assert (
        client.post(
            f"/api/bots/{bot['id']}/preview", json={"message": "Hello"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/bots/{bot['id']}/preview", json={"message": "Again"}
        ).status_code
        == 429
    )
    conv = client.post(f"/api/public/bots/{bot['id']}/conversations", json={}).json()
    assert (
        client.post(
            f"/api/public/conversations/{conv['id']}/messages",
            json={"message": "Public question", "request_id": "one"},
            headers={"Authorization": "Bearer " + conv["token"]},
        ).status_code
        == 200
    )


def test_late_answer_commits_failed_state_and_releases_lease(hosted):
    from asklit.hosted.models import Conversation, Turn

    bot = new_bot(hosted)
    publish(hosted, bot)
    client = hosted[3]
    conv = client.post(f"/api/public/bots/{bot['id']}/conversations", json={}).json()

    def delayed(*args):
        with hosted[1].transaction() as db:
            db.get(Conversation, conv["id"]).busy_until = 0
        return "Late answer"

    hosted[2].completion = delayed
    result = client.post(
        f"/api/public/conversations/{conv['id']}/messages",
        json={"message": "Question", "request_id": "late"},
        headers={"Authorization": "Bearer " + conv["token"]},
    )
    assert result.status_code == 410
    with hosted[1].transaction() as db:
        assert db.get(Turn, (conv["id"], "late")).status == "failed"
        assert db.get(Conversation, conv["id"]).busy_until == 0


def test_invalid_preview_does_not_spend_and_yaml_requires_login(hosted, monkeypatch):
    from asklit.hosted.models import Organization
    from asklit.hosted import portability

    bot = new_bot(hosted)
    client = hosted[3]
    assert (
        client.post(
            f"/api/bots/{bot['id']}/preview",
            json={"message": "Hello", "profile": "missing"},
        ).status_code
        == 404
    )
    with hosted[1].transaction() as db:
        assert db.get(Organization, "school").calls == 0

    def should_not_parse(*args):
        raise AssertionError("Unauthenticated YAML was parsed")

    monkeypatch.setattr(portability, "read_workspace", should_not_parse)
    client.cookies.clear()
    assert (
        client.post(
            f"/api/bots/{bot['id']}/workspace", json={"version": 1, "yaml": "bad"}
        ).status_code
        == 401
    )


def test_multiple_uploads_can_queue_before_indexing(hosted):
    bot = new_bot(hosted)
    client = hosted[3]
    for name in ["first", "second"]:
        result = client.post(
            f"/api/bots/{bot['id']}/documents",
            files={"file": (name + ".txt", (name + " source text").encode())},
        )
        assert result.status_code == 200
    assert len(client.get(f"/api/bots/{bot['id']}/jobs").json()) == 2


def test_oidc_disabled_or_invalid_callbacks_do_not_create_sessions(hosted):
    c = hosted[3]
    c.cookies.clear()
    assert c.get("/auth/google/login").status_code == 404
    assert c.get("/auth/evil/callback?code=x&state=x").status_code == 404
    assert c.get("/api/me").status_code == 401


def test_renaming_knowledgebase_preserves_published_sources(hosted):
    from asklit.hosted.models import Document, Revision

    bot = new_bot(hosted)
    client = hosted[3]
    client.post(
        f"/api/bots/{bot['id']}/documents",
        files={"file": ("guide.txt", b"Source content about housing. " * 30)},
    )
    run_one(hosted[1], hosted[0], hosted[2])
    bot = client.get(f"/api/bots/{bot['id']}").json()
    published = publish(hosted, bot)
    renamed = client.post(
        f"/api/bots/{bot['id']}/knowledgebases/rename",
        json={"version": bot["version"], "old_name": "default", "new_name": "housing"},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["config"]["profiles"][0]["knowledgebase"] == "housing"
    with hosted[1].transaction() as db:
        revision = db.get(Revision, published["revision_id"])
        old = db.get(Document, revision.document_ids[0])
        assert old.knowledgebase == "default" and not old.active
    docs = client.get(f"/api/bots/{bot['id']}/documents").json()
    assert docs[0]["knowledgebase"] == "housing" and docs[0]["status"] == "ready"


def test_conversation_can_be_deleted_after_unpublishing(hosted):
    bot = new_bot(hosted)
    publish(hosted, bot)
    client = hosted[3]
    conversation = client.post(
        f"/api/public/bots/{bot['id']}/conversations", json={}
    ).json()
    client.post(f"/api/bots/{bot['id']}/unpublish")
    result = client.delete(
        f"/api/public/conversations/{conversation['id']}",
        headers={"Authorization": "Bearer " + conversation["token"]},
    )
    assert result.status_code == 200


def test_new_bot_prefers_visible_terra_and_preserves_existing_choice(hosted):
    models = hosted[0].models
    models["gpt-6.1-terra"] = {"model": "terra", "hidden": True}
    existing = new_bot(hosted)
    assert existing["config"]["model_preset"] == "default"

    models["gpt-6.1-terra"]["hidden"] = False
    assert new_bot(hosted)["config"]["model_preset"] == "gpt-6.1-terra"
    saved = hosted[4]("alice").get(f"/api/bots/{existing['id']}")
    assert saved.json()["config"]["model_preset"] == "default"


def test_new_bot_uses_configured_default_model_preset(hosted):
    hosted[0].models.update(
        {
            "gpt-6.1-terra": {"model": "terra"},
            "preferred": {"model": "preferred-model", "default": True},
        }
    )
    bot = new_bot(hosted)
    assert bot["config"]["model_preset"] == "preferred"


def test_studio_editor_tab_order_and_section_layout(hosted):
    from html.parser import HTMLParser

    class StudioParser(HTMLParser):
        def __init__(self):
            super().__init__()
            self.stack = []
            self.nav_tabs = []
            self.in_tab_nav = False
            self.current_tab_button = None
            self.tab_ids = {}
            self.voice_fieldset_ids = set()
            self.preview_voice_panel_ids = set()
            self.preview_form_ids = set()
            self.all_ids = []

        VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}

        def handle_starttag(self, tag, attrs):
            attr = dict(attrs)
            elem_id = attr.get("id")
            if elem_id:
                self.all_ids.append(elem_id)
            if tag not in self.VOID:
                self.stack.append((tag, attr))
            if tag == "nav" and "tabs" in attr.get("class", "").split():
                self.in_tab_nav = True
            elif self.in_tab_nav and tag == "button" and "data-tab" in attr:
                assert ("hidden" in attr) == (attr["data-tab"] in {"tools", "rules"})
                self.current_tab_button = []
            if elem_id:
                for parent_tag, parent_attr in self.stack:
                    pid = parent_attr.get("id", "")
                    if pid.startswith("tab-"):
                        self.tab_ids.setdefault(pid, []).append(elem_id)
                    if parent_tag == "fieldset" and "voice-settings" in parent_attr.get("class", "").split():
                        self.voice_fieldset_ids.add(elem_id)
                    if pid == "preview-voice-panel":
                        self.preview_voice_panel_ids.add(elem_id)
                    if pid == "preview":
                        self.preview_form_ids.add(elem_id)

        def handle_data(self, data):
            if self.current_tab_button is not None:
                self.current_tab_button.append(data)

        def handle_endtag(self, tag):
            if self.current_tab_button is not None and tag == "button":
                self.nav_tabs.append("".join(self.current_tab_button).strip())
                self.current_tab_button = None
            elif self.in_tab_nav and tag == "nav":
                self.in_tab_nav = False
            if self.stack:
                self.stack.pop()

    response = hosted[3].get("/")
    assert response.status_code == 200
    parser = StudioParser()
    parser.feed(response.text)

    assert len(parser.all_ids) == len(set(parser.all_ids))
    assert parser.nav_tabs == [
        "Knowledge bases",
        "Instructions (prompts)",
        "Tools",
        "Rules",
        "Appearance",
        "Preview",
        "Evaluate",
        "Settings",
    ]
    assert {"rules-heading", "rule-editor", "rule-library"} <= set(parser.tab_ids["tab-rules"])
    prompt_ids = parser.tab_ids["tab-prompt"]
    for required in ("prompt", "prompt-examples", "starters", "uploads-enabled", "upload-prompt"):
        assert required in prompt_ids
    assert {"open-tools", "open-rules", "insert-today-token"} <= set(prompt_ids)
    assert prompt_ids.index("upload-prompt") < prompt_ids.index("open-tools") < prompt_ids.index("open-rules")
    for feature in ("tools", "rules"):
        assert f'{feature}-enabled' in prompt_ids
        assert f'role="switch" id="{feature}-enabled"' in response.text
    assert 'href="https://www.omg.org/dmn/"' in response.text
    assert "builtin-deadline" not in parser.all_ids
    assert {"builtin-snap", "snap-paystub"}.isdisjoint(parser.all_ids)
    tools = {"builtin-poverty", "approved-tool-choices"}
    assert tools <= set(parser.tab_ids["tab-tools"])
    assert tools.isdisjoint(prompt_ids + parser.tab_ids["tab-rules"])
    assert "preview-rule-check" in parser.tab_ids["tab-chat"]
    assert "prompt-examples-dialog" in parser.all_ids
    assert "student-instructions" not in prompt_ids
    assert "welcome" not in prompt_ids

    appearance_ids = parser.tab_ids["tab-appearance"]
    for required in (
        "title",
        "description",
        "default-profile",
        "multiple-prompts",
        "visible-profiles",
        "student-instructions",
        "welcome",
        "show-citations",
        "footer",
        "instructor-notes",
        "instructor-shared",
        "instructor-password",
    ):
        assert required in appearance_ids

    export_ids = parser.tab_ids["tab-export"]
    assert export_ids.index("model") < export_ids.index("sharing-mode")
    assert export_ids.index("voice-model") < export_ids.index("sharing-mode")
    assert export_ids.index("voice-model") < export_ids.index("voice-funding")
    assert "clear-voice-cache" in export_ids
    assert "clear-voice-cache" in parser.voice_fieldset_ids
    assert "More settings" not in response.text
    assert "Advanced knowledgebase settings" in response.text

    chat_ids = parser.tab_ids["tab-chat"]
    assert "preview-model" in chat_ids
    assert "preview-voice-mode" in chat_ids
    assert chat_ids.index("preview-voice-panel") < chat_ids.index("preview-model")
    assert chat_ids.index("preview-voice-panel") < chat_ids.index("preview-voice-mode")
    assert "preview-model" not in parser.preview_voice_panel_ids
    assert "preview-voice-mode" not in parser.preview_voice_panel_ids
    assert "preview-voice-toggle" in parser.preview_form_ids
    assert "preview-voice-toggle" not in parser.preview_voice_panel_ids
    assert "Speak naturally" not in response.text
    assert "Speech may be processed" not in response.text

    from pathlib import Path
    public_html = Path("asklit/hosted/templates/public_chat.html").read_text()
    assert "Speak naturally" not in public_html
    assert "Speech may be processed" not in public_html
    assert '<div class="composer-actions"><button id="chat-voice-toggle"' in public_html
    assert 'id="chat-submit"' in public_html.split('<div class="composer-actions">', 1)[1].split("</div>", 1)[0]


def test_default_prompt_and_visible_prompt_selection(hosted):
    from asklit.hosted.runtime import public_profiles

    bot = new_bot(hosted)
    c = hosted[3]
    profiles = [
        {
            "key": "old",
            "label": "Abandoned prompt",
            "knowledgebase": "default",
            "prompt": "OLD_SYSTEM_PROMPT",
            "conversation_starters": [],
            "connected_files": [],
        },
        {
            "key": "live",
            "label": "Live prompt",
            "knowledgebase": "default",
            "prompt": "LIVE_SYSTEM_PROMPT",
            "conversation_starters": [],
            "connected_files": [],
        },
        {
            "key": "extra",
            "label": "Extra option",
            "knowledgebase": "default",
            "prompt": "EXTRA_SYSTEM_PROMPT",
            "conversation_starters": [],
            "connected_files": [],
        },
    ]

    # Invalid default_profile or visible_profiles are rejected.
    bad_default = {**bot["config"], "profiles": profiles, "default_profile": "missing"}
    assert c.put(f"/api/bots/{bot['id']}", json={"version": bot["version"], "config": bad_default}).status_code == 422
    bad_visible = {**bot["config"], "profiles": profiles, "visible_profiles": ["missing"]}
    assert c.put(f"/api/bots/{bot['id']}", json={"version": bot["version"], "config": bad_visible}).status_code == 422

    # 1. Single default prompt: only "live" is exposed publicly; "old" stays previewable.
    config = {
        **bot["config"],
        "profiles": profiles,
        "default_profile": "live",
        "multiple_prompts": False,
        "visible_profiles": ["extra", "live"],
    }
    saved = c.put(f"/api/bots/{bot['id']}", json={"version": bot["version"], "config": config})
    assert saved.status_code == 200, saved.text
    bot = saved.json()
    publish(hosted, bot)

    meta = c.get(f"/api/public/bots/{bot['id']}").json()
    assert [p["key"] for p in meta["profiles"]] == ["live"]

    default_conv = c.post(f"/api/public/bots/{bot['id']}/conversations", json={})
    assert default_conv.status_code == 200, default_conv.text
    conv_data = default_conv.json()
    reply = c.post(
        f"/api/public/conversations/{conv_data['id']}/messages",
        json={"message": "Hi", "request_id": "one"},
        headers={"Authorization": "Bearer " + conv_data["token"]},
    )
    assert reply.status_code == 200
    assert "LIVE_SYSTEM_PROMPT" in hosted[5][-1][0]["content"]

    assert c.post(f"/api/public/bots/{bot['id']}/conversations", json={"profile": "old"}).status_code == 404
    assert c.post(f"/api/public/bots/{bot['id']}/conversations", json={"profile": "extra"}).status_code == 404
    assert c.post(f"/api/bots/{bot['id']}/preview", json={"message": "Hi", "profile": "old"}).status_code == 200

    # 2. Multiple prompts enabled: default prompt comes first, hidden prompt stays 404.
    bot["config"]["multiple_prompts"] = True
    saved = c.put(f"/api/bots/{bot['id']}", json={"version": bot["version"], "config": bot["config"]})
    assert saved.status_code == 200, saved.text
    bot = saved.json()
    publish(hosted, bot)

    meta = c.get(f"/api/public/bots/{bot['id']}").json()
    assert [p["key"] for p in meta["profiles"]] == ["live", "extra"]
    assert c.post(f"/api/public/bots/{bot['id']}/conversations", json={"profile": "live"}).status_code == 200
    assert c.post(f"/api/public/bots/{bot['id']}/conversations", json={"profile": "extra"}).status_code == 200
    assert c.post(f"/api/public/bots/{bot['id']}/conversations", json={"profile": "old"}).status_code == 404

    # 3. YAML export + import preserves all prompts and visibility settings.
    exported = c.get(f"/api/bots/{bot['id']}/workspace")
    assert exported.status_code == 200
    other = new_bot(hosted)
    imported = c.post(
        f"/api/bots/{other['id']}/workspace",
        json={"version": other["version"], "yaml": exported.text},
    )
    assert imported.status_code == 200, imported.text
    restored = imported.json()["bot"]["config"]
    assert [p["key"] for p in restored["profiles"]] == ["old", "live", "extra"]
    assert restored["default_profile"] == "live"
    assert restored["multiple_prompts"] is True
    assert restored["visible_profiles"] == ["extra", "live"]

    # 4. Legacy revisions saved before multiple_prompts existed keep exposing all profiles.
    legacy = {"profiles": profiles[:2]}
    assert [p["key"] for p in public_profiles(legacy)] == ["old", "live"]

    # 5. Exporting/importing a legacy multi-prompt config or YAML without multiple_prompts preserves all prompts.
    from asklit.hosted.portability import read_workspace, workspace_yaml
    no_flag_config = {
        k: v
        for k, v in bot["config"].items()
        if k not in ("multiple_prompts", "visible_profiles", "default_profile")
    }
    no_flag_config["profiles"] = profiles[:2]
    exported_legacy = workspace_yaml(no_flag_config, hosted[0], [])
    assert "multiple_prompts: true" in exported_legacy.lower()
    stripped_yaml = "\n".join(
        line for line in exported_legacy.splitlines() if "multiple_prompts" not in line
    )
    imported_legacy, _ = read_workspace(stripped_yaml, hosted[0])
    assert imported_legacy["multiple_prompts"] is True


def test_screen_context_is_transient_and_history_requires_capability(hosted):
    bot = new_bot(hosted)
    publish(hosted, bot)
    client = hosted[3]
    conv = client.post(f"/api/public/bots/{bot['id']}/conversations", json={}).json()
    path = f"/api/public/conversations/{conv['id']}"
    headers = {"Authorization": "Bearer " + conv["token"]}
    context = {"question": "Choose a trustee", "answers": {"guardian": "Jim"}}
    body = {"message": "What does this mean?", "request_id": "one", "context": context}

    def send():
        return client.post(path + "/messages", json=body, headers=headers)

    assert send().status_code == 200
    assert send().status_code == 200
    assert len(hosted[5]) == 1
    messages = hosted[5][0]
    assert "short, conversational reply" in messages[0]["content"]
    assert "Jim" in messages[-1]["content"] and "Jim" not in messages[0]["content"]
    assert client.get(path + "/history").status_code == 404
    history = client.get(path + "/history", headers=headers)
    assert history.headers["cache-control"] == "no-store"
    assert history.json()["messages"][0]["content"] == body["message"]
    assert "Jim" not in history.text
    context["answers"]["guardian"] = "Pat"
    assert send().status_code == 409
    body["request_id"] = "two"
    assert send().status_code == 200
    assert "Jim" not in str(hosted[5][-1]) and "Pat" in str(hosted[5][-1])
    screen, latest = hosted[5][-1][-1]["content"].split("Latest submitted answers after all edits")
    assert "Choose a trustee" in screen and "Pat" not in screen
    assert '"guardian": "Pat"' in latest and latest.endswith(body["message"])
    context["answers"]["guardian"] = "x" * 501
    assert send().status_code == 422
    context["answers"] = {str(i): "x" * 500 for i in range(25)}
    assert send().status_code == 422
    body["context"] = {"fields": [{"label": "Password", "value": "secret"}]}
    assert send().status_code == 422
    client.delete(path, headers=headers)
    assert client.get(path + "/history", headers=headers).status_code == 404


def test_embedded_history_checks_access_expiry_and_message_fields(hosted):
    from asklit.hosted.models import Conversation

    bot = new_bot(hosted)
    publish(hosted, bot)
    client = hosted[3]

    def start():
        return client.post(f"/api/public/bots/{bot['id']}/conversations", json={}).json()

    first, second = start(), start()
    path = f"/api/public/conversations/{first['id']}/history"
    headers = {"Authorization": "Bearer " + first["token"]}
    other = {"Authorization": "Bearer " + second["token"]}
    assert client.get(path, headers=other).status_code == 404
    with hosted[1].transaction() as db:
        conversation = db.get(Conversation, first["id"])
        conversation.messages = [
            {"role": "system", "content": "hidden"},
            {"role": "user", "content": "hello", "extra": "hidden"},
        ]
    assert client.get(path, headers=headers).json()["messages"] == [{"role": "user", "content": "hello"}]
    with hosted[1].transaction() as db:
        db.get(Conversation, first["id"]).turns = 12
    limit = client.post(
        f"/api/public/conversations/{first['id']}/messages",
        headers=headers,
        json={"message": "One more", "request_id": "extra"},
    )
    assert limit.status_code == 429
    assert limit.json()["code"] == "turn_limit"
    with hosted[1].transaction() as db:
        db.get(Conversation, first["id"]).expires = 0
    assert client.get(path, headers=headers).status_code == 404
    client.post(f"/api/bots/{bot['id']}/unpublish").raise_for_status()
    assert client.get(f"/api/public/conversations/{second['id']}/history", headers=other).status_code == 404
    assert client.delete(f"/api/public/conversations/{second['id']}", headers=other).status_code == 200
