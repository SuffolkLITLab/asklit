"""Fictional coursework only: real API route, persistence, quotas and PDFs."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from io import BytesIO
import json
import re
import sys
import types
from pypdf import PdfReader
from fastapi.testclient import TestClient
from unittest.mock import patch
from asklit.hosted.models import Organization
from asklit.hosted import runtime as runtime_module
from asklit.hosted.portability import read_workspace, workspace_yaml
from scripts.convert_reflection_readings import convert, REFLECTION_RUBRIC
from test_api import new_bot, publish
import yaml


def reflection_bot(hosted):
    settings, _, runtime, client, as_user, calls = hosted
    bot = new_bot(hosted)
    config = bot["config"]
    config.update(transcript_download_enabled=True, voice_enabled=False, uploads_enabled=False, tools_enabled=False, rules_enabled=False, participant_feedback_rubric="Assess the participant’s own reflection reasoning.", title="Fictional course", multiple_prompts=True,
                  visible_profiles=["week-one", "week-two"], default_profile="week-one",
                  student_instructions="Shared participant direction: [Course](https://example.org/course)",
                  topic_details={
                      "week-one": {"question": "How should a guided interview work?",
                                   "participant_instructions": "Topic-specific participant direction.",
                                   "readings": [{"label": "Example reading", "url": "https://example.org/guide"}]},
                      "week-two": {"question": "How would you test the interview?"}
                  })
    config["profiles"] = [
        {"key": "week-one", "label": "Week one", "prompt": "Coach Week One", "knowledgebase": "week-one"},
        {"key": "week-two", "label": "Week two", "prompt": "Coach Week Two", "knowledgebase": "week-two"},
    ]

    def completion(messages, preset):
        calls.append(messages)
        if messages[0]["content"].startswith("Evaluate the participant"):
            return json.dumps({"complete": True, "confidence": .8, "rationale": "Specific evidence",
                               "suggested_followup": "What is the limitation?"})
        return "Fictional assistant reply."
    runtime.completion = completion
    saved = client.put(f"/api/bots/{bot['id']}", json={"version": bot["version"], "config": config})
    assert saved.status_code == 200, saved.text
    bot = saved.json()
    assert not bot["config"]["voice_enabled"] and not bot["config"]["uploads_enabled"]
    return bot, publish(hosted, bot)


def start(client, bot, key):
    response = client.post(f"/api/public/bots/{bot['id']}/conversations", json={"profile": key})
    assert response.status_code == 200, response.text
    return response.json()


def headers(conv):
    return {"Authorization": "Bearer " + conv["token"]}


def test_reflection_private_metadata_pdf_recovery_and_isolation(hosted):
    bot, publication = reflection_bot(hosted)
    client = hosted[3]
    meta = client.get(f"/api/public/bots/{bot['id']}").json()
    assert meta["transcript_download_enabled"] and meta["participant_feedback_enabled"]
    assert [p["key"] for p in meta["profiles"]] == ["week-one", "week-two"]
    assert "readings" not in meta["profiles"][0]["details"]
    assert "[Example reading](<https://example.org/guide>)" in meta["profiles"][0]["details"]["participant_instructions"]
    assert "Coach Week One" not in str(meta) and "model_preset" not in meta
    # Alias redirect and OAuth next link preserve topic selection.
    alias = client.get(f"/a/{bot['id']}?week=week-two", follow_redirects=False)
    assert "week=week-two" in alias.headers["location"]
    conv = start(client, bot, "week-one")
    other = start(client, bot, "week-two")
    route = f"/api/public/conversations/{conv['id']}"
    assert client.get(route + "/history", headers=headers(other)).status_code == 404
    assert client.post(route + "/transcript-pdf", json={}, headers=headers(other)).status_code == 404
    assert client.post(route + "/transcript-pdf", json={}, headers=headers(conv)).status_code == 409
    for i in range(3):
        body = {"message": f"STUDENT_{i} café & <example>", "request_id": f"turn-{i}"}
        result = client.post(route + "/messages", json=body, headers=headers(conv))
        assert result.status_code == 200, result.text
        assert result.json()["participant_feedback"]["pending"] is True
        # TestClient waits for ASGI background tasks; replay now has the final advisory result.
        replay = client.post(route + "/messages", json=body, headers=headers(conv)).json()
        assert replay["answer"] == result.json()["answer"]
        assert replay["participant_feedback"]["complete"] is True
        assert client.post(route + "/messages", json=body, headers=headers(conv)).json() == replay
    assert len(hosted[5]) == 6
    assert "Author-provided topic question or task: How should a guided interview work?" in hosted[5][0][0]["content"]
    # Participant links must not be injected into the coaching or evaluation model context.
    assert "https://example.org/guide" not in str(hosted[5])
    assert "Example reading" not in str(hosted[5])
    assert "Shared participant direction" not in str(hosted[5])
    assert "Topic-specific participant direction" not in str(hosted[5])
    assert "https://example.org/course" not in str(hosted[5])
    assert "Fictional assistant reply." not in hosted[5][3][-1]["content"]
    history = client.get(route + "/history", headers=headers(conv)).json()
    assert history["profile"] == "week-one" and len(history["messages"]) == 6
    assert history["participant_feedback"]["complete"] is True
    assert client.get(f"/api/public/conversations/{other['id']}/history", headers=headers(other)).json()["messages"] == []
    pdf = client.post(route + "/transcript-pdf", json={"student_name": "Fictional Student"}, headers=headers(conv))
    assert pdf.status_code == 200, pdf.text
    assert pdf.headers["cache-control"] == "no-store"
    text = "\n".join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
    assert re.findall(r"^(Participant|Assistant):", text, re.M) == ["Participant", "Assistant"] * 3
    assert all(text.count(f"STUDENT_{i}") == 1 for i in range(3))
    assert "Fictional Student" in text and "Week one" in text and "café & <example>" in text
    assert "Fictional Student" not in str(hosted[5])


def test_ten_concurrent_participants_three_turns_and_full_pdfs(hosted):
    bot, _ = reflection_bot(hosted)
    barrier = Barrier(10)

    def simulate(index):
        with TestClient(hosted[3].app) as client:
            conv = start(client, bot, "week-one")
            endpoint = f"/api/public/conversations/{conv['id']}"
            barrier.wait()
            for i in range(3):
                msg = f"QA{index:02d}TURN{i}"
                response = client.post(endpoint + "/messages", json={"message": msg, "request_id": f"turn-{i}"}, headers=headers(conv))
                assert response.status_code == 200, response.text
            pdf = client.post(endpoint + "/transcript-pdf", json={}, headers=headers(conv))
            assert pdf.status_code == 200
            content = "\n".join(p.extract_text() for p in PdfReader(BytesIO(pdf.content)).pages)
            assert re.findall(r"^(Participant|Assistant):", content, re.M) == ["Participant", "Assistant"] * 3
            assert all(content.count(f"QA{index:02d}TURN{i}") == 1 for i in range(3))
            assert not any(f"QA{other:02d}TURN" in content for other in range(10) if other != index)
            recovered = client.get(endpoint + "/history", headers=headers(conv)).json()
            assert len(recovered["messages"]) == 6
            return conv["id"]

    with ThreadPoolExecutor(max_workers=10) as pool:
        ids = list(pool.map(simulate, range(10)))
    assert len(set(ids)) == 10 and len(hosted[5]) == 60
    with hosted[1].transaction() as db:
        assert db.get(Organization, "school").calls == 60


def test_general_rubric_optional_and_standard_chat_unchanged(hosted):
    bot = new_bot(hosted)
    normal = publish(hosted, bot)
    client = hosted[3]
    assert "transcript_download_enabled" not in client.get(f"/api/public/bots/{bot['id']}").json()
    conv = start(client, bot, "default")
    route = f"/api/public/conversations/{conv['id']}"
    assert client.post(route + "/messages", json={"message": "Hello", "request_id": "one"}, headers=headers(conv)).status_code == 200
    assert len(hosted[5]) == 1
    pdf = client.post(route + "/transcript-pdf", json={"student_name": "Fictional Participant"}, headers=headers(conv))
    assert pdf.status_code == 200
    assert pdf.headers["cache-control"] == "no-store"
    contents = "\n".join(p.extract_text() for p in PdfReader(BytesIO(pdf.content)).pages)
    assert "Hello" in contents and "Fictional Participant" in contents
    assert "School" in contents and bot["id"] in contents
    assert client.post(route + "/transcript-pdf", json={}).status_code == 404
    bot["config"]["participant_feedback_rubric"] = "Explain each decision."
    r = client.put(f"/api/bots/{bot['id']}", json={"version": bot["version"], "config": bot["config"]})
    assert r.status_code == 200, r.text
    publish(hosted,r.json())
    conv = start(client, bot, "default")
    result = client.post(f"/api/public/conversations/{conv['id']}/messages",
                         json={"message": "Practice interview", "request_id": "one"}, headers=headers(conv))
    assert result.status_code == 200, result.text
    assert len(hosted[5]) == 3 and "Explain each decision" in hosted[5][-1][0]["content"]
    assert result.json()["participant_feedback"]["pending"] is True
    status = client.get(f"/api/public/conversations/{conv['id']}/history", headers=headers(conv)).json()["participant_feedback"]
    assert status["available"] is False and not status.get("pending")
    # Invalid evaluator output does not prevent the participant's answer.


def test_shared_embedding_initializes_once_on_concurrent_cold_miss():
    runtime_module._load_embedding_model.cache_clear()
    creates = []
    class FakeModel:
        def __init__(self, name, **kwargs):
            creates.append(name)
        def encode(self, texts, **kwargs):
            from numpy import array
            return array([[1., 0.] for _ in texts])
    fake = types.ModuleType("sentence_transformers")
    fake.SentenceTransformer = FakeModel
    barrier = Barrier(10)
    def run(_):
        barrier.wait()
        return runtime_module.embed(["fictional"], "qa-model")
    try:
        with patch.dict(sys.modules, {"sentence_transformers": fake}), ThreadPoolExecutor(max_workers=10) as pool:
            assert list(pool.map(run, range(10))) == [[[1., 0.]]] * 10
        assert creates == ["qa-model"]
    finally:
        runtime_module._load_embedding_model.cache_clear()


def test_workspace_converter_and_roundtrip(hosted,tmp_path):
    settings = hosted[0]
    for key in ("week-one","week-two"):
        folder = tmp_path / key
        folder.mkdir()
        (folder / "metadata.yaml").write_text(yaml.safe_dump({
            "title": key, "questions": ["Fictional question"], "prompt": "Coach",
            "links": [{"label":"Reading","url":"https://example.org/guide"}]
        }))
        (folder / "guide.pdf").touch()
    workspace, uploads = convert(tmp_path, ["week-one","week-two"], "Course", "default")
    assert len(uploads)==2 and uploads[0]["knowledgebase"] != uploads[1]["knowledgebase"]
    config, missing = read_workspace(yaml.safe_dump(workspace), settings)
    assert config["transcript_download_enabled"] and config["model_preset"] == "default"
    assert config["topic_details"]["week-two"]["question"] == "Fictional question"
    assert "[Reading](<https://example.org/guide>)" in config["topic_details"]["week-two"]["participant_instructions"]
    config["participant_feedback_rubric"] = "Reasoning"
    again, _ = read_workspace(workspace_yaml(config, settings, []), settings)
    assert again["transcript_download_enabled"] and again["participant_feedback_rubric"] == "Reasoning"
    assert again["topic_details"] == config["topic_details"]


def test_generic_full_history_authorized_and_no_private_fields(hosted):
    from asklit.hosted.models import Conversation
    from test_sharing import password_setup, unlock
    bot, key = password_setup(hosted)
    client = hosted[3]
    grant, conv = unlock(hosted, bot)
    path = f"/api/public/conversations/{conv['id']}"
    auth = headers(conv)
    assert client.post(path + "/messages", json={"message":"Fictional question", "request_id":"one"}, headers=auth).status_code == 200
    result = client.get(path + "/history?full=true", headers=auth)
    assert result.status_code == 200
    data = result.json()
    assert data["profile"] == "default" and not data["pending"] and not data["transcript_download_enabled"]
    assert [m["role"] for m in data["messages"]] == ["user", "assistant"]
    assert client.get(path + "/history?full=true").status_code == 404
    with hosted[1].transaction() as db:
        conversation = db.get(Conversation, conv["id"])
        conversation.messages = conversation.messages + [{"role":"assistant","content":"reply","system_prompt":"private",
            "sources":[],"tool_title":"Public tool","tool_links":[],"tool_used":"public-tool"}]
    data = client.get(path + "/history?full=true", headers=auth).json()
    assert "system_prompt" not in str(data) and data["messages"][-1]["tool_title"] == "Public tool"
    client.patch(f"/api/bots/{bot['id']}/passwords/{key['id']}", json={"enabled":False}).raise_for_status()
    assert client.get(path + "/history?full=true", headers=auth).status_code == 403
    assert client.post(path + "/transcript-pdf", json={}, headers=auth).status_code == 403


def test_pending_advisory_does_not_block_reply_pdf_or_refresh(hosted):
    bot, _ = reflection_bot(hosted)
    client, runtime = hosted[3], hosted[2]
    started, release = Event(), Event()
    conv = start(client, bot, "week-one")
    path = f"/api/public/conversations/{conv['id']}"
    body = {"message": "Fictional participant response", "request_id": "slow-advisory"}

    def completion(messages, preset):
        if messages[0]["content"].startswith("Evaluate the participant"):
            started.set()
            assert release.wait(15)
            raise TimeoutError("Synthetic unavailable evaluator")
        return "Fictional successful coach reply."

    runtime.completion = completion
    def send():
        with TestClient(client.app) as separate:
            return separate.post(path + "/messages", json=body, headers=headers(conv))

    with ThreadPoolExecutor(max_workers=1) as pool:
        reply = pool.submit(send)
        try:
            assert started.wait(10), "advisory did not start"
            # Advisory is demonstrably still blocked. Core history/export must
            # already be available and request replay must not start another call.
            saved = client.get(path + "/history", headers=headers(conv)).json()
            assert not saved["pending"] and saved["participant_feedback"]["pending"]
            assert [m["content"] for m in saved["messages"]] == [body["message"], "Fictional successful coach reply."]
            pdf = client.post(path + "/transcript-pdf", json={}, headers=headers(conv))
            assert pdf.status_code == 200
            rendered = "\n".join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
            assert rendered.count(body["message"]) == 1
            assert rendered.count("Fictional successful coach reply.") == 1
            assert client.post(path + "/messages", json=body, headers=headers(conv)).json()["answer"] == "Fictional successful coach reply."
        finally:
            release.set()
        assert reply.result(timeout=15).status_code == 200
    final = client.get(path + "/history", headers=headers(conv)).json()
    assert len(final["messages"]) == 2 and not final["participant_feedback"]["available"]
    assert not final["participant_feedback"].get("pending")
    with hosted[1].transaction() as db:
        assert db.get(Organization, "school").calls == 2


def test_one_model_call_left_keeps_core_discussion(hosted):
    bot, _ = reflection_bot(hosted)
    hosted[0].daily_calls = 1
    client = hosted[3]
    conv = start(client, bot, "week-two")
    path = f"/api/public/conversations/{conv['id']}"
    result = client.post(path + "/messages", json={"message": "Fictional reflection", "request_id": "one"}, headers=headers(conv))
    assert result.status_code == 200, result.text
    history = client.get(path + "/history", headers=headers(conv)).json()
    assert len(history["messages"]) == 2 and not history["participant_feedback"]["available"]
    assert not history["participant_feedback"].get("pending")
    assert client.post(path + "/transcript-pdf", json={}, headers=headers(conv)).status_code == 200
    assert len(hosted[5]) == 1
    with hosted[1].transaction() as db:
        assert db.get(Organization, "school").calls == 1


def test_shared_course_rubric_accepts_topic_relative_evidence():
    assert "reading passage or idea on reading weeks" in REFLECTION_RUBRIC
    assert "event or peer observations" in REFLECTION_RUBRIC
    assert "Do not require reading citations on observation weeks" in REFLECTION_RUBRIC


def test_default_pdf_keeps_tool_and_reference_details_but_not_hidden_guided_state():
    from asklit.hosted.transcript_pdf import build_transcript_pdf_bytes
    data = build_transcript_pdf_bytes("Fictional bot", [
        {"role": "user", "content": "What can I do?"},
        {"role": "assistant", "content": "Fictional result", "tool_title": "Fictional tool",
         "tool_links": [{"label": "Public resource", "url": "https://example.test/help"},
                        {"label": "Unsafe link", "url": "javascript:alert(1)"}],
         "sources": [{"title": "Reading", "page": 4, "url": "https://example.test/source"}]},
    ], None)
    content = "\n".join(page.extract_text() for page in PdfReader(BytesIO(data)).pages)
    assert all(value in content for value in ["Fictional result", "Fictional tool", "Public resource",
                                             "https://example.test/help", "Reading (p. 4)", "https://example.test/source"])
    assert "Unsafe link" not in content and "javascript:" not in content


def test_legacy_topic_readings_migrate_without_loss():
    from asklit.hosted.schemas import TopicDetails
    from asklit.hosted.management import draft_config
    from asklit.hosted.participant_feedback import topic_details_for
    legacy = {"question": "Topic task",
              "participant_instructions": "Existing topic directions",
              "readings": [{"label": "A [case]", "url": "https://example.test/case_(A)"}]}
    config = {"topic_details": {"week-one": legacy}}
    new = TopicDetails.model_validate(legacy).model_dump(mode="json")
    assert "readings" not in new
    assert new["participant_instructions"].startswith("Existing topic directions")
    assert r"[A \[case\]](<https://example.test/case_(A)>)" in new["participant_instructions"]
    assert draft_config(config)["topic_details"]["week-one"] == new
    assert topic_details_for(config, "week-one") == new
    assert TopicDetails.model_validate(new).model_dump(mode="json") == new
    assert "readings" in config["topic_details"]["week-one"]


def test_separate_topics_can_use_independent_capabilities(hosted):
    bot = new_bot(hosted)
    config = bot["config"]
    config.update(transcript_download_enabled=True, voice_enabled=True,
                  uploads_enabled=True, tools_enabled=True, rules_enabled=False,
                  multiple_prompts=True, default_profile="default",
                  visible_profiles=["default", "other"])
    config["profiles"].append({"key": "other", "label": "Other", "prompt": "Other prompt", "knowledgebase": "default"})
    client = hosted[3]
    saved = client.put(f"/api/bots/{bot['id']}", json={"version": bot["version"], "config": config})
    assert saved.status_code == 200, saved.text
    bot = saved.json()
    assert all(bot["config"][key] for key in ("voice_enabled", "uploads_enabled", "tools_enabled", "transcript_download_enabled"))
    publish(hosted, bot)
    meta = client.get(f"/api/public/bots/{bot['id']}").json()
    assert meta["uploads"]["enabled"] and meta["transcript_download_enabled"]
    first, second = start(client, bot, "default"), start(client, bot, "other")
    one = f"/api/public/conversations/{first['id']}"
    two = f"/api/public/conversations/{second['id']}"
    upload = client.post(one + "/attachments", files={"file": ("fictional.txt", b"Topic one source")}, headers=headers(first))
    assert upload.status_code == 200, upload.text
    assert client.get(two + "/attachments", headers=headers(second)).json() == []
    assert client.post(one + "/messages", json={"message": "First topic", "request_id": "one"}, headers=headers(first)).status_code == 200
    assert client.post(two + "/messages", json={"message": "Second topic", "request_id": "two"}, headers=headers(second)).status_code == 200
    for route, conv, key, answer in ((one, first, "default", "First topic"), (two, second, "other", "Second topic")):
        data = client.get(route + "/history?full=true", headers=headers(conv)).json()
        assert data["profile"] == key and data["messages"][0]["content"] == answer
    assert client.get(one + "/history?full=true", headers=headers(second)).status_code == 404


def test_multilingual_transcript_embeds_font_or_offers_print(hosted):
    bot, _ = reflection_bot(hosted)
    client = hosted[3]
    conv = start(client, bot, "week-one")
    route = f"/api/public/conversations/{conv['id']}"
    response = client.post(route + "/messages", headers=headers(conv),
                           json={"message": "¿Cómo verificar la información?", "request_id": "first"})
    assert response.status_code == 200

    def export(name):
        return client.post(route + "/transcript-pdf", headers=headers(conv), json={"student_name": name})

    from asklit.hosted.transcript_pdf import _transcript_font
    name = "Zoë Nguyễn Δίκη Ольга"
    if "Noto" not in str(_transcript_font().face.name):
        assert export(name).status_code == 422
        name = "Zoë García"
    pdf = export(name)
    assert pdf.status_code == 200
    page = PdfReader(BytesIO(pdf.content)).pages[0]
    text = page.extract_text()
    assert name in text and "¿Cómo verificar la información?" in text
    fonts = [f.get_object() for f in page["/Resources"]["/Font"].values()]
    assert any("/ToUnicode" in f and "/FontFile2" in f["/FontDescriptor"] for f in fonts)
    unsupported = export("李明 مرحبا")
    assert unsupported.status_code == 422 and "print preview" in unsupported.json()["detail"]
    assert name not in client.get(route + "/history", headers=headers(conv)).text
    assert name not in str(hosted[5])

    # Dynamic titles use the embedded body font even in the metadata table.
    from asklit.hosted.transcript_pdf import build_transcript_pdf_bytes, UnsupportedTranscriptText
    import pytest
    title = "Discussion — " + name
    document = build_transcript_pdf_bytes(title, [{"role": "user", "content": "<b>café</b>"}], {})
    extracted = PdfReader(BytesIO(document)).pages[0].extract_text()
    assert title in extracted and "<b>café</b>" in extracted
    with pytest.raises(UnsupportedTranscriptText):
        build_transcript_pdf_bytes(title, [{"role": "assistant", "content": "Try this 🧑‍⚖️"}], {})
