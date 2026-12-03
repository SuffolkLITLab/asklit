import base64

from sqlalchemy import select

from asklit.hosted import speech, voice_pilots
from asklit.hosted.models import Conversation, Organization, VoiceOpening
from test_api import new_bot, publish
from test_voice_pilots import save


def test_opening_is_shared_by_preview_and_public_and_can_be_cleared(hosted, monkeypatch):
    _, store, _, client, user, _ = hosted
    with store.transaction() as db:
        db.get(Organization, "school").paid_voice_enabled = True
    bot = save(hosted, new_bot(hosted), voice_model=voice_pilots.NOVA, welcome="Are you ready?")
    publish(hosted, bot)
    public = f"/api/public/bots/{bot['id']}/voice/opening"
    preview = f"/api/bots/{bot['id']}/preview/voice/opening"
    clear = f"/api/bots/{bot['id']}/voice/cache"
    calls = []

    def generate(settings, selection, messages, persona):
        assert client.post(public).status_code == 202
        calls.append((selection[0], messages[-1]["content"], persona))
        return {"voice_audio": base64.b64encode(f"greeting {len(calls)}".encode()).decode()}

    monkeypatch.setattr(voice_pilots, "answer", generate)
    first = client.post(public)
    assert first.status_code == 200 and first.headers["cache-control"] == "no-store"
    assert user("alice").post(preview).content == first.content == b"greeting 1"
    assert user("bob").delete(clear).status_code == 404
    assert client.post(public).content == first.content
    assert user("alice").delete(clear).status_code == 204
    assert client.post(public).content == b"greeting 2"
    assert calls == [(voice_pilots.NOVA_ID, "Are you ready?", "neutral")] * 2
    with store.transaction() as db:
        assert db.scalar(select(Conversation.id)) is None
        db.get(Organization, "school").disabled_voice_pilots = [voice_pilots.NOVA]
    assert client.post(public).status_code == 403


def test_opening_tracks_draft_publication_and_discards_cleared_generation(hosted, monkeypatch):
    _, store, _, client, user, _ = hosted
    with store.transaction() as db:
        db.get(Organization, "school").paid_voice_enabled = True
    bot = save(hosted, new_bot(hosted), voice_model=voice_pilots.NOVA, welcome="Hello")
    publish(hosted, bot)
    public = f"/api/public/bots/{bot['id']}/voice/opening"
    preview = f"/api/bots/{bot['id']}/preview/voice/opening"
    clear = f"/api/bots/{bot['id']}/voice/cache"
    def clear_during_call(*args):
        assert user("alice").delete(clear).status_code == 204
        return {"voice_audio": "YQ=="}
    monkeypatch.setattr(voice_pilots, "answer", clear_during_call)
    assert client.post(public).status_code == 409
    with store.transaction() as db:
        assert db.scalar(select(VoiceOpening.bot_id)) is None

    calls = []
    def record(settings, selection, messages, persona):
        calls.append(messages[-1]["content"] + " " + persona)
        return {"voice_audio": base64.b64encode(calls[-1].encode()).decode()}
    monkeypatch.setattr(voice_pilots, "answer", record)
    assert client.post(public).content == b"Hello neutral"
    bot = save(hosted, user("alice").get(f"/api/bots/{bot['id']}").json(), welcome="Welcome", voice_persona="masculine")
    assert user("alice").post(preview).content == b"Welcome masculine"
    assert client.post(public).content == b"Hello neutral"
    publish(hosted, bot)
    assert client.post(public).content == b"Welcome masculine"
    assert calls == ["Hello neutral", "Welcome masculine"]


def test_cached_pipeline_opening_respects_paid_voice_and_uses_selected_voice(hosted, monkeypatch):
    settings, store, _, client, user, _ = hosted
    settings.speech_api_key = "test"
    settings.speech_tts_model = "test-tts"
    with store.transaction() as db:
        db.get(Organization, "school").paid_voice_enabled = True
    bot = save(hosted, new_bot(hosted), voice_mode="stt-llm-tts", welcome="Good morning.", voice_persona="feminine")
    publish(hosted, bot)
    path = f"/api/public/bots/{bot['id']}/voice/opening"
    calls = []
    def generate(config, kind, text):
        calls.append((config.speech_voice, kind, text))
        return b"mp3"
    monkeypatch.setattr(speech, "provider_request", generate)
    assert client.post(path).headers["content-type"] == "audio/mpeg"
    assert client.post(path).content == b"mp3"
    assert calls == [(settings.speech_voice_feminine, "speak", "Good morning.")]
    with store.transaction() as db:
        db.get(Organization, "school").paid_voice_enabled = False
    assert client.post(path).status_code == 403


def test_protected_opening_requires_access_even_when_already_cached(hosted, monkeypatch):
    from asklit.hosted.models import Bot

    _, store, _, client, _, _ = hosted
    with store.transaction() as db:
        db.get(Organization, "school").paid_voice_enabled = True
    bot = save(hosted, new_bot(hosted), voice_model=voice_pilots.NOVA)
    publish(hosted, bot)
    monkeypatch.setattr(voice_pilots, "answer", lambda *args: {"voice_audio": "d2F2"})
    path = f"/api/public/bots/{bot['id']}/voice/opening"
    assert client.post(path).content == b"wav"
    with store.transaction() as db:
        db.get(Bot, bot["id"]).access_mode = "password"
    assert client.post(path).status_code == 403
