"""Paid pilot routing, creator consent, funding boundaries, and provider wire contracts."""
import asyncio
import base64
import json

import pytest
from sqlalchemy import select

from asklit.hosted import voice_pilots as pilots
from asklit.hosted.budget import committed_cost, month_start
from asklit.hosted.models import Organization, UsageEvent, User
from test_api import new_bot, publish
from test_speech import recording as wav_recording


def microphone_turn():
    return {"voice": True, "voice_input": base64.b64encode(wav_recording()).decode()}


def save(hosted, bot, **changes):
    result = hosted[4]("alice").put("/api/bots/" + bot["id"], json={
        "version": bot["version"], "config": {**bot["config"], **changes}})
    assert result.status_code == 200, result.text
    return result.json()


def enable_paid_voice(store, org_id="school"):
    with store.transaction() as db:
        db.get(Organization, org_id).paid_voice_enabled = True


def conversation(hosted, bot):
    public = "/api/public/bots/" + bot["id"]
    conv = hosted[3].post(public + "/conversations", json={}).json()
    return "/api/public/conversations/" + conv["id"], {"Authorization": "Bearer " + conv["token"]}


def test_voice_billing_permissions_and_secrets(hosted):
    settings, store, _, _, user, _ = hosted
    school = "/api/organizations/school/voice-pilots"
    assert user("owner").get(school).json() == {"disabled_voice_pilots": [], "organization_voice_billing": False}
    assert user("outsider").get(school).status_code == 404
    assert user("alice").put(school, json={"disabled_voice_pilots": [pilots.GEMINI]}).status_code == 404
    assert user("alice").put("/api/voice-keys/school/google", json={"api_key": "secret"}).status_code == 404
    with store.transaction() as db:
        db.get(User, "outsider").platform_admin = True
    operator = user("outsider")
    assert operator.put(school, json={"disabled_voice_pilots": [pilots.OPENAI]}).status_code == 200
    assert operator.get("/api/organizations/other/voice-pilots").json()["disabled_voice_pilots"] == []
    assert operator.put(school, json={"disabled_voice_pilots": ["arbitrary"]}).status_code == 422
    key = "synthetic-provider-secret"
    for scope in ["me", "school"]:
        path = "/api/voice-keys/" + scope
        response = user("owner").put(path + "/google", json={"api_key": key})
        assert response.json() == {"configured": ["google"]}
        assert user("owner").get(path).json() == response.json()
        assert key not in user("owner").put(path + "/google", json={"invalid": key}).text
    with store.transaction() as db:
        first = db.get(Organization, "school").voice_keys["google"]
        second = db.get(User, "owner").voice_keys["google"]
        assert first != second and key not in first and key not in second
        with pytest.raises(Exception, match="credential could not be opened"):
            pilots.Billing("creator", "owner", "google", first).unlock(settings)
    assert user("alice").get("/api/voice-keys/me").json() == {"configured": []}
    assert user("owner").delete("/api/voice-keys/me/google").json() == {"configured": []}
    client = user("owner")
    client.headers.pop("x-csrf-token")
    assert client.delete("/api/voice-keys/school/google").status_code == 403


@pytest.mark.parametrize("source", ["creator", "organization", "default"])
def test_external_voice_turn_bills_selected_account(hosted, monkeypatch, source):
    settings, store, _, client, user, calls = hosted
    settings.monthly_ai_budget_usd = 0.000001
    settings.daily_voice_budget_usd = 0.000001
    settings.gemini_api_key = "hosted-key"
    user("owner").put("/api/voice-keys/school/google", json={"api_key": "school-key"})
    user("alice").put("/api/voice-keys/me/google", json={"api_key": "personal-key"})
    if source == "default":
        user("owner").put("/api/organizations/school/voice-pilots", json={
            "organization_voice_billing": True, "disabled_voice_pilots": []})
    bot = save(hosted, new_bot(hosted), voice_model=pilots.GEMINI, voice_funding=source)
    publish(hosted, bot)
    updated = save(hosted, bot, voice_extended_thinking=True)
    seen = []
    async def provider(settings, model, messages, persona, key, recording):
        seen.append((model, key["api_key"], bool(recording.pcm)))
        return {"voice_audio": "synthetic", "answer": "The spoken answer"}
    monkeypatch.setattr(pilots, "gemini_turn", provider)
    preview = "/api/bots/" + bot["id"] + "/preview"
    assert user("alice").post(preview, json=microphone_turn()).status_code == 200
    assert seen[-1][0] == pilots.EXTENDED
    path, headers = conversation(hosted, updated)
    body = {**microphone_turn(), "request_id": "one"}
    assert client.get(path + "/voice", headers=headers).json()["voice_model"] == pilots.GEMINI
    assert client.post(path + "/messages", headers=headers, json=body).json()["voice_audio"] == "synthetic"
    assert seen[-1] == (pilots.GEMINI, "personal-key" if source == "creator" else "school-key", True)
    assert calls == []
    replay = client.post(path + "/messages", headers=headers, json=body)
    assert replay.json()["answer"] == "The spoken answer" and "voice_audio" not in replay.json()
    assert len(seen) == 2
    with store.transaction() as db:
        events = list(db.scalars(select(UsageEvent)))
        assert len(events) == 2 and all(e.status == "succeeded" for e in events)
        assert events[0].preset == "voice-pilot-" + ("creator" if source == "creator" else "organization")
        assert committed_cost(db, month_start()) == 0
    user("owner").put("/api/organizations/school/voice-pilots", json={"disabled_voice_pilots": [pilots.GEMINI]})
    assert client.get(path + "/voice", headers=headers).json()["voice_unavailable"]
    assert client.post(path + "/messages", headers=headers, json={**body, "request_id": "two"}).status_code == 403
    user("owner").put("/api/organizations/school/voice-pilots", json={"disabled_voice_pilots": []})
    scope = "me" if source == "creator" else "school"
    user("alice" if source == "creator" else "owner").delete(f"/api/voice-keys/{scope}/google")
    assert client.post(path + "/messages", headers=headers, json={**body, "request_id": "three"}).status_code == 403
    assert user("alice").post(preview, json=microphone_turn()).status_code == 403
    assert len(seen) == 2


def test_personal_voice_requires_owner_consent_after_transfer(hosted):
    _, _, _, client, user, _ = hosted
    bot = new_bot(hosted)
    config = {**bot["config"], "voice_funding": "creator", "voice_model": pilots.OPENAI}
    assert user("owner").put("/api/bots/" + bot["id"], json={"version": bot["version"], "config": config}).status_code == 403
    bot = save(hosted, bot, **config)
    user("bob").put("/api/voice-keys/me/openai", json={"api_key": "bob-key"})
    publish(hosted, bot)
    assert user("owner").post(f"/api/bots/{bot['id']}/owner", json={"owner_id": "bob"}).status_code == 200
    path, headers = conversation(hosted, bot)
    assert client.get(path + "/voice", headers=headers).json()["voice_unavailable"]


def test_disabled_during_inference_preserves_conversation(hosted, monkeypatch):
    settings, store = hosted[:2]
    settings.openai_realtime_key = "fake"
    enable_paid_voice(store)
    bot = save(hosted, new_bot(hosted), voice_model=pilots.OPENAI)
    publish(hosted, bot)
    async def revoke(*args, **kwargs):
        with store.transaction() as db:
            db.get(Organization, "school").disabled_voice_pilots = [pilots.OPENAI]
        return {"answer": "Withheld", "voice_audio": "withheld"}
    monkeypatch.setattr(pilots, "openai_turn", revoke)
    path, headers = conversation(hosted, bot)
    body = {**microphone_turn(), "request_id": "one"}
    result = hosted[3].post(path + "/messages", headers=headers, json=body)
    assert result.status_code == 403 and "withheld" not in result.text
    assert hosted[3].post(path + "/messages", headers=headers, json={
        "message": "A typed question", "request_id": "two"}).json()["answer"] == "Grounded answer"


@pytest.mark.parametrize("extended", [False, True])
@pytest.mark.parametrize("with_documents", [False, True])
@pytest.mark.parametrize("native_enabled", [False, True])
def test_gemini_wire_model_and_turn_completion(hosted, monkeypatch, extended, with_documents, native_enabled):
    hosted[0].gemini_native_turn_detection = native_enabled
    frames = [{"goAway": {"timeLeft": "60s"}}]
    sent = []
    audio = {"modelTurn": {"parts": [{"inlineData": {"mimeType": "audio/pcm;rate=24000", "data": "AAA="}}]},
             "outputTranscription": {"text": "Hello"}, "turnComplete": True}
    recording = None
    played = []
    if with_documents:
        recording = pilots.VoiceRecording(microphone_turn()["voice_input"], lambda q: "Get a compass", True)
        recording.on_audio = played.append
        frames.append({"serverContent": {**audio, "outputTranscription": {"text": "An early answer"},
                                         "interactionStatus": "IDLE"}})
        frames.append({"serverContent": {"inputTranscription": {"text": "What should I do first?"}}})
    if extended:
        frames.append({"serverContent": {**audio, "interactionStatus": "IN_PROGRESS"}})
    frames.append({"serverContent": {**audio, "interactionStatus": "IDLE"}})
    class Socket:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def send(self, data): sent.append(json.loads(data))
        async def recv(self): return '{"setupComplete":{}}'
        async def __aiter__(self):
            for frame in frames: yield json.dumps(frame)
    def connect(url, *, additional_headers, close_timeout):
        assert additional_headers == {"x-goog-api-key": "private"}
        return Socket()
    monkeypatch.setattr(pilots, "connect", connect)
    model = pilots.EXTENDED if extended else pilots.GEMINI
    result = asyncio.run(pilots.gemini_turn(hosted[0], model, [
        {"role": "system", "content": "A prompt"}, {"role": "user", "content": "A question"}], "neutral", {"api_key": "private"}, recording))
    setup = sent[0]["setup"]
    assert setup["model"] == "models/" + model
    assert setup["generationConfig"].get("thinkingConfig") == ({"thinkingLevel": "HIGH"} if extended else None)
    if recording:
        assert setup["realtimeInputConfig"]["automaticActivityDetection"]["disabled"] is True
        assert recording.question == "What should I do first?"
        assert played == (["AAA=", "AAA="] if extended else ["AAA="])
        assert "Get a compass" in sent[-1]["clientContent"]["turns"][0]["parts"][0]["text"]
    assert result["answer"] == ("HelloHello" if extended else "Hello")
    assert base64.b64decode(result["voice_audio"]).startswith(b"RIFF")


@pytest.mark.parametrize("with_documents", [False, True])
@pytest.mark.parametrize("ending", [
    [{"completionEnd": {"stopReason": "END_TURN"}}],
    [{"contentEnd": {"contentId": "audio", "type": "AUDIO", "stopReason": "END_TURN"}},
     {"contentEnd": {"contentId": "said", "type": "TEXT", "stopReason": "END_TURN"}}],
])
def test_nova_byok_protocol_sends_history_and_uses_final_transcript(hosted, monkeypatch, ending, with_documents):
    from aws_sdk_bedrock_runtime import client
    from aws_sdk_bedrock_runtime.models import BidirectionalOutputPayloadPart, InvokeModelWithBidirectionalStreamOutputChunk
    from asklit.hosted.nova_voice import nova_turn

    sent = []
    preliminary = []
    recording = None
    if with_documents:
        recording = pilots.VoiceRecording(microphone_turn()["voice_input"], lambda q: "Get a compass", True)
        preliminary = [
            {"contentStart": {"contentId": "q", "role": "USER", "type": "TEXT"}},
            {"textOutput": {"contentId": "q", "content": "What should I do first?"}},
            {"audioOutput": {"content": "AQE="}},
            {"contentStart": {"contentId": "said", "role": "ASSISTANT", "type": "TEXT",
                              "additionalModelFields": '{"generationStage":"FINAL"}'}},
            {"textOutput": {"contentId": "said", "content": "An early answer"}},
            {"usageEvent": {"details": {"total": {"input": {"speechTokens": 3, "textTokens": 1},
                                                 "output": {"speechTokens": 2, "textTokens": 1}}}}},
            *ending,
        ]
    # Nova sends all audio before its final, per-audio-block transcriptions.
    # The first final text ends with END_TURN even for a multi-block reply.
    start_audio = lambda id: {"contentStart": {"contentId": id, "role": "ASSISTANT", "type": "AUDIO"}}
    final = lambda id: {"contentStart": {"contentId": id, "role": "ASSISTANT", "type": "TEXT",
                                        "additionalModelFields": '{"generationStage":"FINAL"}'}}
    events = iter([
        *preliminary,
        {"contentStart": {"contentId": "plan", "role": "ASSISTANT", "type": "TEXT",
                          "additionalModelFields": '{"generationStage":"SPECULATIVE"}'}},
        {"textOutput": {"contentId": "plan", "content": "A plan"}},
        start_audio("one"),
        {"audioOutput": {"content": "AAA="}},
        {"contentEnd": {"contentId": "one", "type": "AUDIO", "stopReason": "PARTIAL_TURN"}},
        start_audio("two"),
        {"audioOutput": {"content": "AgI="}},
        {"contentEnd": {"contentId": "two", "type": "AUDIO", "stopReason": "END_TURN"}},
        final("first"),
        {"textOutput": {"contentId": "first", "content": "Hello."}},
        {"contentEnd": {"contentId": "first", "type": "TEXT", "stopReason": "END_TURN"}},
        final("said"),
        {"textOutput": {"contentId": "said", "content": " And goodbye."}},
        {"usageEvent": {"details": {"total": {"input": {"speechTokens": 2, "textTokens": 8},
                                             "output": {"speechTokens": 3, "textTokens": 1}}}}},
        *ending,
    ])

    class Stream:
        @property
        def input_stream(self): return self
        async def send(self, chunk): sent.append(json.loads(chunk.value.bytes_)["event"])
        async def await_output(self): return None, self
        async def receive(self):
            payload = json.dumps({"event": next(events)}).encode()
            return InvokeModelWithBidirectionalStreamOutputChunk(value=BidirectionalOutputPayloadPart(bytes_=payload))
        async def close(self): pass

    class Client:
        def __init__(self, config):
            assert config.aws_access_key_id == "byok-id" and config.aws_session_token == "temporary"
            assert config.region == "us-east-1"
        async def invoke_model_with_bidirectional_stream(self, body):
            assert body.model_id == "amazon.nova-2-5-sonic"
            return Stream()

    monkeypatch.setattr(client, "BedrockRuntimeClient", Client)
    key = {"access_key_id": "byok-id", "secret_access_key": "secret", "region": "us-east-1", "session_token": "temporary"}
    messages = [{"role": r, "content": t} for r, t in [
        ("system", "Instructions"), ("user", "Previous"), ("assistant", "Response"), ("user", "Next")]]
    streamed = []
    if recording:
        recording.on_audio = streamed.append
    result = asyncio.run(nova_turn(hosted[0], pilots.NOVA_ID, messages, "feminine", key, recording))
    assert result["answer"] == "Hello. And goodbye."
    assert result["usage"]["input_tokens"] == (14 if recording else 10)
    assert result["usage"]["output_tokens"] == (7 if recording else 4)
    assert sent[1]["promptStart"]["audioOutputConfiguration"]["voiceId"] == "tiffany"
    text_inputs = [event["textInput"]["content"] for event in sent if "textInput" in event]
    if recording:
        assert recording.question == "What should I do first?"
        assert len([event for event in sent if "sessionStart" in event]) == 2
        assert "Get a compass" in text_inputs[1] and "Instructions" in text_inputs[1]
        assert text_inputs[2:] == ["Previous", "Response"]
        assert base64.b64decode(result["voice_audio"])[44:] == bytes([0, 0, 2, 2])
        assert streamed == ["AAA=", "AgI="]
    else:
        assert text_inputs == [m["content"] for m in messages]
    assert list(sent[-1]) == ["sessionEnd"]


def test_nova_times_out_after_finished_microphone_without_first_audio(hosted, monkeypatch):
    from aws_sdk_bedrock_runtime import client
    from fastapi import HTTPException
    from asklit.hosted import nova_voice

    class Microphone:
        async def blocks(self):
            # An active speaker can take longer than the initial-reply deadline.
            await asyncio.sleep(0.04)
            yield bytes([1, 2]) * 1024

    sent = []
    class Stream:
        @property
        def input_stream(self): return self
        async def send(self, chunk): sent.append(json.loads(chunk.value.bytes_)["event"])
        async def await_output(self): return None, self
        async def receive(self): await asyncio.Event().wait()
        async def close(self): pass

    class Client:
        def __init__(self, config): pass
        async def invoke_model_with_bidirectional_stream(self, body): return Stream()

    monkeypatch.setattr(client, "BedrockRuntimeClient", Client)
    monkeypatch.setattr(nova_voice, "FIRST_AUDIO_TIMEOUT", 0.02)
    recording = pilots.VoiceRecording(Microphone(), None, False)
    keys = {"access_key_id": "test", "secret_access_key": "test", "region": "us-east-1"}
    messages = [{"role": "system", "content": "Listen"}, {"role": "user", "content": ""}]
    with pytest.raises(HTTPException) as error:
        asyncio.run(nova_voice.nova_turn(hosted[0], pilots.NOVA_ID, messages, "neutral", keys, recording))
    assert error.value.status_code == 504
    assert recording.pcm == bytes([1, 2]) * 1024
    frames = [base64.b64decode(e["audioInput"]["content"]) for e in sent if "audioInput" in e]
    first_speech = frames.index(recording.pcm)
    assert first_speech > 0 and all(not any(frame) for frame in frames[:first_speech])
    assert sum(map(len, frames[first_speech + 1:])) >= 64000
    assert list(sent[-1]) == ["sessionEnd"]


def test_provider_error_does_not_switch_to_hosted_or_retry(hosted, monkeypatch):
    settings, store, _, _, user, _ = hosted
    settings.openai_realtime_key = "operator"
    user("alice").put("/api/voice-keys/me/openai", json={"api_key": "failing-key"})
    bot = save(hosted, new_bot(hosted), voice_model=pilots.OPENAI, voice_funding="creator")
    seen = []
    async def reject(settings, model, messages, persona, key, recording):
        seen.append(key["api_key"])
        raise ValueError("synthetic provider failure")
    monkeypatch.setattr(pilots, "openai_turn", reject)
    result = user("alice").post("/api/bots/" + bot["id"] + "/preview", json=microphone_turn())
    assert result.status_code == 502 and seen == ["failing-key"]
    with store.transaction() as db:
        event = db.scalar(select(UsageEvent))
        assert event.status == "failed" and event.estimated_cost_usd == 0


def test_publishing_away_from_creator_billing_retires_consent(hosted):
    bot = save(hosted, new_bot(hosted), voice_model=pilots.OPENAI, voice_funding="creator")
    publish(hosted, bot)
    draft = save(hosted, bot, voice_funding="default")
    publish(hosted, draft)
    attempt = hosted[4]("owner").put("/api/bots/" + bot["id"], json={
        "version": draft["version"], "config": {**draft["config"], "voice_funding": "creator"}})
    assert attempt.status_code == 403


def test_direct_microphone_turn_routes_and_keeps_only_transcript(hosted, monkeypatch):
    from asklit.hosted.models import Conversation

    settings, store, _, client, user, _ = hosted
    settings.gemini_api_key = "test"
    enable_paid_voice(store)
    bot = save(hosted, new_bot(hosted), voice_mode="voice-to-voice", voice_model=pilots.GEMINI)
    publish(hosted, bot)
    path, headers = conversation(hosted, bot)
    policy = client.get(path + "/voice", headers=headers).json()
    assert policy["listen_mode"] == policy["speak_mode"] == "voice-to-voice"

    async def provider(settings, model, messages, persona, key, recording):
        assert recording.pcm
        recording.question = "Which color?"
        return {"answer": "Violet.", "voice_audio": "audio", "usage": None}

    monkeypatch.setattr(pilots, "gemini_turn", provider)
    data = microphone_turn()
    preview = "/api/bots/" + bot["id"] + "/preview"
    assert user("alice").post(preview, json=data).json()["voice_question"] == "Which color?"
    assert user("alice").post(preview, json={**data, "voice_input": "not a WAV"}).status_code == 422
    assert client.post(path + "/messages", json={"voice": True, "message": "dictated", "request_id": "t"}, headers=headers).status_code == 422
    result = client.post(path + "/messages", json={**data, "request_id": "a"}, headers=headers)
    assert result.json()["voice_question"] == "Which color?"
    with store.transaction() as db:
        conv = db.get(Conversation, path.split("/")[-1])
        assert conv.messages == [{"role": "user", "content": "Which color?"}, {"role": "assistant", "content": "Violet."}]
    for mode in ("browser", "stt-llm-tts"):
        bot = save(hosted, bot, voice_mode=mode)
        assert bot["config"]["voice_model"] is None
        assert user("alice").post(preview, json=data).status_code == 403


@pytest.mark.parametrize("pilot", pilots.PILOTS)
@pytest.mark.parametrize("revoke", [False, True])
def test_public_voice_stream_checks_access_before_audio_and_replays_transcript(hosted, monkeypatch, pilot, revoke):
    from asklit.hosted import nova_voice
    from asklit.hosted.models import Document
    settings, store, _, client, _, _ = hosted
    settings.gemini_api_key = settings.openai_realtime_key = "test"
    enable_paid_voice(store)
    bot = save(hosted, new_bot(hosted), voice_model=pilot, top_k=1)
    with store.transaction() as db:
        db.add(Document(bot_id=bot["id"], filename="Intake.txt", knowledgebase="default", status="ready",
                        content_hash="test", storage_key="test", size=40, embedding_model="test",
                        chunks=[{"page_number": 1, "content": "Pick up a purple compass."}], embeddings=[[1.0]]))
    publish(hosted, bot)
    calls = []
    async def provider(settings, model, messages, persona, key, recording):
        calls.append(model)
        assert "purple compass" in messages[0]["content"] and recording.references
        recording.question = "What first?"
        if revoke:
            with store.transaction() as db:
                db.get(Organization, "school").disabled_voice_pilots = [pilot]
        recording.on_audio("AAA=")
        return {"answer": "Pick up a purple compass.", "voice_audio": "unused"}
    module, name = {pilots.NOVA: (nova_voice, "nova_turn"), pilots.GEMINI: (pilots, "gemini_turn"),
                    pilots.OPENAI: (pilots, "openai_turn")}[pilot]
    monkeypatch.setattr(module, name, provider)
    path, headers = conversation(hosted, bot)
    headers["Accept"] = "application/x-ndjson"
    body = {**microphone_turn(), "request_id": "listen"}
    response = client.post(path + "/messages", headers=headers, json=body)
    assert response.headers["content-type"].startswith("application/x-ndjson")
    frames = [json.loads(line) for line in response.iter_lines()]
    if revoke:
        assert len(frames) == 1 and frames[0]["status"] == 403 and "audio" not in frames[0]
    else:
        audio, done = frames
        assert audio == {"audio": "AAA="}
        assert "voice_audio" not in done["result"] and done["result"]["sources"][0]["filename"] == "Intake.txt"
        assert client.post(path + "/messages", headers=headers, json=body).json() == done["result"]
    assert calls == [pilots.NOVA_ID if pilot == pilots.NOVA else pilot]


@pytest.mark.parametrize("transcript_first", [False, True])
@pytest.mark.parametrize("native_enabled", [False, True])
def test_gpt_transcribes_only_the_microphone_item_while_streaming(hosted, monkeypatch, transcript_first, native_enabled):
    hosted[0].openai_native_turn_detection = native_enabled
    requests, played = [], []
    rec = pilots.VoiceRecording(microphone_turn()["voice_input"], None, False)
    rec.on_audio = played.append
    def done(part, purpose=None):
        return {"type": "response.done", "response": {
            "status": "completed", "metadata": {"purpose": purpose},
            "output": [{"type": "message", "content": [part]}],
            "usage": {"input_tokens": 3, "output_tokens": 4, "output_token_details": {"audio_tokens": 0}}}}
    question = done({"type": "output_text", "text": "Where first?"}, "user_transcript")
    answer = done({"type": "output_audio", "transcript": "Go left. Then upstairs."})
    class Socket:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def send(self, data): requests.append(json.loads(data))
        async def __aiter__(self):
            yield json.dumps({"type": "input_audio_buffer.committed", "item_id": "microphone"})
            yield json.dumps({"type": "response.output_audio.delta", "delta": "AAA="})
            assert played == ["AAA="]
            yield json.dumps({"type": "response.output_audio_transcript.delta", "delta": "Go left."})
            for event in ([question, answer] if transcript_first else [answer, question]):
                yield json.dumps(event)
    monkeypatch.setattr(pilots, "connect", lambda *a, **kw: Socket())
    result = asyncio.run(pilots.openai_turn(hosted[0], pilots.OPENAI, [
        {"role": "system", "content": "Instructions"}, {"role": "user", "content": ""}], "neutral", {"api_key": "test"}, rec))
    assert requests[0]["session"]["audio"]["input"]["turn_detection"] is None
    assert requests[-1]["response"]["conversation"] == "none"
    assert requests[-1]["response"]["input"] == [{"type": "item_reference", "id": "microphone"}]
    assert rec.question == "Where first?" and result["answer"] == "Go left. Then upstairs."
    assert result["usage"]["input_tokens"] == 6 and result["usage"]["output_tokens"] == 8


def test_gemini_tool_turn_completion_precedes_grounded_audio(hosted, monkeypatch):
    rec = pilots.VoiceRecording(microphone_turn()["voice_input"], lambda q: "Reference", True)
    played = []
    rec.on_audio = played.append
    class Socket:
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def send(self, data): pass
        async def recv(self): return '{"setupComplete":{}}'
        async def __aiter__(self):
            yield json.dumps({"toolCall": {"functionCalls": [{"id": "tool", "name": pilots.SEARCH, "args": {"question": "Where?"}}]}})
            yield json.dumps({"serverContent": {"turnComplete": True}})
            for word in ("Go ", "upstairs."):
                yield json.dumps({"serverContent": {"modelTurn": {"parts": [{"inlineData": {"mimeType": "audio/pcm", "data": "AAA="}}]},
                                                    "outputTranscription": {"text": word}}})
            yield json.dumps({"serverContent": {"turnComplete": True}})
    monkeypatch.setattr(pilots, "connect", lambda *a, **kw: Socket())
    result = asyncio.run(pilots.gemini_turn(hosted[0], pilots.GEMINI, [{"role": "system", "content": "Instructions"},
        {"role": "user", "content": ""}], "neutral", {"api_key": "test"}, rec))
    assert result["answer"] == "Go upstairs." and played == ["AAA=", "AAA="]


@pytest.mark.parametrize("pilot", [pilots.NOVA, pilots.GEMINI, pilots.OPENAI])
@pytest.mark.parametrize("stop,audio_end_events", [(False, False), (False, True), (True, False)])
def test_live_microphone_streams_before_end_and_releases_turn_on_stop(hosted, monkeypatch, stop, audio_end_events, pilot):
    from threading import Event
    from asklit.hosted import nova_voice
    from asklit.hosted.models import Conversation, Turn

    settings, store, _, client, _, _ = hosted
    settings.gemini_api_key = settings.openai_realtime_key = "test"
    enable_paid_voice(store)
    bot = save(hosted, new_bot(hosted), voice_model=pilot)
    publish(hosted, bot)
    path, headers = conversation(hosted, bot)
    received, closed = Event(), Event()
    async def provider(settings, model, messages, persona, key, recording):
        data = bytearray()
        try:
            async for block in recording.microphone.blocks():
                data.extend(block)
                received.set()
            assert data == bytes(2048)
            recording.question = "First step?"
            recording.stream_audio("AAA=")
            if recording.microphone.audio_end_events:
                recording.stream_audio(None)
            return {"answer": "Go upstairs.", "voice_audio": "unused", "usage": {
                "input_tokens": 9, "output_tokens": 7, "cost": 0.001}}
        finally:
            closed.set()
    module, name = {pilots.NOVA: (nova_voice, "nova_turn"), pilots.GEMINI: (pilots, "gemini_turn"),
                    pilots.OPENAI: (pilots, "openai_turn")}[pilot]
    monkeypatch.setattr(module, name, provider)
    policy = client.get(path + "/voice", headers=headers).json()
    assert policy["live_input_rate"] == (24000 if pilot == pilots.OPENAI else 16000)
    with client.websocket_connect(path + "/messages/live", headers={"origin": "http://testserver"}) as ws:
        ws.send_json({"token": headers["Authorization"].split()[1], "body": {"request_id": "live"},
                      "audio_end_events": audio_end_events, "voice_model": pilot})
        ws.send_bytes(bytes(1024))
        assert received.wait(4)
        if stop:
            ws.close()
        else:
            ws.send_bytes(bytes(1024))
            ws.send_text("end")
            assert ws.receive_json() == {"audio": "AAA="}
            if audio_end_events:
                assert ws.receive_json() == {"audio_end": True}
            assert ws.receive_json()["result"]["answer"] == "Go upstairs."
    assert closed.wait(4)
    with store.transaction() as db:
        conv = db.get(Conversation, path.split("/")[-1])
        turn = db.get(Turn, (conv.id, "live"))
        event = db.scalars(select(UsageEvent)).one()
        assert not conv.busy_until
        assert turn.status == event.status == ("failed" if stop else "succeeded")
        if stop:
            assert conv.messages == []
        else:
            assert event.estimated_cost_usd == 0.001 and event.input_tokens == 9
            assert conv.messages[0]["content"] == "First step?"


def test_live_microphone_rejects_unauthorized_and_changed_voice(hosted):
    from starlette.websockets import WebSocketDisconnect
    settings, store, _, client, _, _ = hosted
    settings.gemini_api_key = "test"
    enable_paid_voice(store)
    bot = save(hosted, new_bot(hosted), voice_model=pilots.GEMINI)
    publish(hosted, bot)
    path, headers = conversation(hosted, bot)
    url = path + "/messages/live"
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(url, headers={"origin": "https://example.invalid"}):
        pass
    for token, status in [("invalid", 404), (headers["Authorization"].split()[1], 403)]:
        with client.websocket_connect(url, headers={"origin": "http://testserver"}) as ws:
            ws.send_json({"token": token, "body": {"request_id": "test"}})
            ws.send_bytes(bytes(1024))
            assert ws.receive_json()["status"] == status
    with store.transaction() as db:
        assert db.scalars(select(UsageEvent)).first() is None


@pytest.mark.parametrize("dollar_budget", [False, True])
def test_live_quota_handoff_leaves_conversation_available_for_text(hosted, dollar_budget):
    settings, store, _, client, _, _ = hosted
    enable_paid_voice(store)
    bot = save(hosted, new_bot(hosted), voice_model=pilots.NOVA)
    publish(hosted, bot)
    path, headers = conversation(hosted, bot)
    from asklit.hosted.models import Conversation
    if dollar_budget:
        settings.daily_voice_budget_usd = 0.000001
    else:
        settings.speech_daily_calls = 0
    with store.transaction() as db:
        db.get(Conversation, path.split("/")[-1]).turns = 11
    with client.websocket_connect(path + "/messages/live", headers={"origin": "http://testserver"}) as ws:
        ws.send_json({"token": headers["Authorization"].split()[1], "body": {"request_id": "capped"}})
        ws.send_bytes(bytes(1024))
        result = ws.receive_json()
        assert result["status"] == 429 and result["code"] == "speech_allowance_reached"
    with store.transaction() as db:
        assert db.scalars(select(UsageEvent)).first() is None
    response = client.post(path + "/messages", headers=headers, json={"request_id": "browser", "message": "Hello"})
    assert response.status_code == 200


@pytest.mark.parametrize('ending', ['provider', 'explicit', 'send_error', 'receive_error', 'cancelled'])
@pytest.mark.parametrize('documents', [False, True])
def test_gemini_native_concurrent_input_cleanup_and_grounding(hosted, monkeypatch, ending, documents):
    settings = hosted[0]
    settings.gemini_native_turn_detection = True
    settings.gemini_vad_silence_ms = 2500
    sent, closed, played = [], [], []

    async def run():
        input_sent = asyncio.Event()
        class Microphone:
            async def blocks(self):
                try:
                    yield b'\0\0' * 100
                    if ending == 'send_error':
                        raise ValueError('Microphone failed')
                    if ending != 'explicit':
                        await asyncio.Event().wait()
                finally:
                    closed.append('microphone')
        recording = pilots.VoiceRecording(Microphone(), lambda q: 'Reference material', documents)
        recording.on_audio = played.append
        class Socket:
            async def __aenter__(self): return self
            async def __aexit__(self, *args): closed.append('socket')
            async def send(self, data):
                item = json.loads(data)
                sent.append(item)
                if 'audio' in item.get('realtimeInput', {}): input_sent.set()
            async def recv(self): return '{"setupComplete":{}}'
            async def __aiter__(self):
                await input_sent.wait()
                if ending in ('send_error', 'cancelled'): await asyncio.Event().wait()
                if ending == 'receive_error': raise ValueError('Connection failed')
                if documents:
                    yield json.dumps({'toolCall': {'functionCalls': [{'id': 'lookup', 'name': pilots.SEARCH,
                                                                      'args': {'question': 'Full question'}}]}})
                yield json.dumps({'serverContent': {'inputTranscription': {'text': 'Full question'},
                    'modelTurn': {'parts': [{'inlineData': {'mimeType': 'audio/pcm;rate=24000', 'data': 'AAA='}}]},
                    'outputTranscription': {'text': 'Answer'}, 'turnComplete': True}})
        monkeypatch.setattr(pilots, 'connect', lambda *a, **kw: Socket())
        task = asyncio.create_task(pilots.gemini_turn(settings, pilots.GEMINI,
            [{'role': 'system', 'content': 'Instructions'}, {'role': 'user', 'content': ''}],
            'neutral', {'api_key': 'test'}, recording))
        if ending == 'cancelled':
            await input_sent.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError): await task
            return
        result = await asyncio.wait_for(task, 1)
        assert result['answer'] == 'Answer'
        assert recording.question == 'Full question'
        assert played == ['AAA=']
        if documents:
            assert recording.references == 'Reference material'
            assert any('toolResponse' in item for item in sent)
    if ending.endswith('error'):
        with pytest.raises(ValueError, match='failed'): asyncio.run(run())
    else:
        asyncio.run(run())
    assert sorted(closed) == ['microphone', 'socket']
    config = sent[0]['setup']['realtimeInputConfig']
    assert config['automaticActivityDetection']['disabled'] is False
    assert config['automaticActivityDetection']['silenceDurationMs'] == 2500
    realtime = [item['realtimeInput'] for item in sent if 'realtimeInput' in item]
    assert not any('activityStart' in item or 'activityEnd' in item for item in realtime)
    assert any(item.get('audioStreamEnd') for item in realtime) == (ending == 'explicit')


@pytest.mark.parametrize('enabled,model,extended,expected', [
    (False, pilots.GEMINI, False, False), (True, pilots.GEMINI, False, True),
    (True, pilots.GEMINI, True, False), (True, pilots.NOVA, False, False),
    (True, pilots.OPENAI, False, False),
])
def test_gemini_native_capability_has_independent_rollback_and_excludes_extended(hosted, enabled, model, extended, expected):
    from types import SimpleNamespace
    from asklit.hosted.speech import instructor_voice, voice_policy
    settings = hosted[0]
    settings.gemini_native_turn_detection = enabled
    settings.openai_native_turn_detection = False
    org = SimpleNamespace(paid_voice_enabled=False, organization_voice_billing=False, disabled_voice_pilots=[])
    rules = instructor_voice({'voice_model': model, 'voice_extended_thinking': extended})
    assert (voice_policy(org, settings, rules).get('turn_detection') == 'provider') is expected


@pytest.mark.parametrize('mode', ['server_vad', 'semantic_vad'])
@pytest.mark.parametrize('documents', [False, True])
@pytest.mark.parametrize('ending', ['provider', 'explicit', 'commit_race'])
def test_openai_native_streams_before_input_end_and_preserves_grounding(hosted, monkeypatch, mode, documents, ending):
    settings = hosted[0]
    settings.openai_native_turn_detection = True
    settings.openai_vad_mode = mode
    sent, closed, played = [], [], []

    async def run():
        input_sent = asyncio.Event()
        class Microphone:
            async def blocks(self):
                try:
                    yield b'\0\0' * 2400
                    if ending == 'provider': await asyncio.Event().wait()
                finally:
                    closed.append('microphone')
        rec = pilots.VoiceRecording(Microphone(), lambda q: 'Grounding reference', documents)
        rec.on_audio = played.append
        def done(output, purpose=None):
            return {'type': 'response.done', 'response': {'status': 'completed', 'metadata': {'purpose': purpose},
                'output': output, 'usage': {'input_tokens': 3, 'output_tokens': 4, 'output_token_details': {'audio_tokens': 0}}}}
        class Socket:
            async def __aenter__(self): return self
            async def __aexit__(self, *args): closed.append('socket')
            async def send(self, raw):
                event = json.loads(raw)
                sent.append(event)
                if event['type'] == 'input_audio_buffer.append': input_sent.set()
            async def __aiter__(self):
                await input_sent.wait()
                if ending == 'provider': yield json.dumps({'type': 'input_audio_buffer.speech_stopped'})
                yield json.dumps({'type': 'input_audio_buffer.committed', 'item_id': 'mic'})
                if ending == 'commit_race':
                    yield json.dumps({'type': 'input_audio_buffer.committed', 'item_id': 'mic'})
                    yield json.dumps({'type': 'error', 'error': {'code': 'input_audio_buffer_commit_empty'}})
                main = [x for x in sent if x['type'] == 'response.create' and x.get('response', {}).get('conversation') != 'none']
                assert len(main) == 1
                if documents:
                    assert main[0]['response']['tool_choice']['name'] == pilots.SEARCH
                    assert played == []
                    yield json.dumps(done([{'type': 'function_call', 'name': pilots.SEARCH, 'call_id': 'lookup',
                                            'arguments': json.dumps({'question': 'Where first?'})}]))
                    assert rec.references == 'Grounding reference'
                    assert any(x.get('item', {}).get('output') == 'Grounding reference' for x in sent)
                yield json.dumps({'type': 'response.output_audio.delta', 'delta': 'AAA='})
                yield json.dumps(done([{'type': 'message', 'content': [{'type': 'output_audio', 'transcript': 'Go upstairs.'}]}]))
                if not documents:
                    yield json.dumps(done([{'type': 'message', 'content': [{'type': 'output_text', 'text': 'Where first?'}]}], 'user_transcript'))
        monkeypatch.setattr(pilots, 'connect', lambda *a, **kw: Socket())
        result = await asyncio.wait_for(pilots.openai_turn(settings, pilots.OPENAI,
            [{'role': 'system', 'content': 'Instructions'}, {'role': 'user', 'content': ''}],
            'neutral', {'api_key': 'test'}, rec), 1)
        assert result['answer'] == 'Go upstairs.' and rec.question == 'Where first?'
        assert played == ['AAA=']
        assert result['usage']['input_tokens'] == 6
        transcription = [x for x in sent if x.get('response', {}).get('conversation') == 'none']
        assert len(transcription) == (0 if documents else 1)
    asyncio.run(run())
    assert sorted(closed) == ['microphone', 'socket']
    detection = sent[0]['session']['audio']['input']['turn_detection']
    assert detection == {'type': mode, 'create_response': False, 'interrupt_response': False,
                         **({'eagerness': 'high'} if mode == 'semantic_vad' else {'silence_duration_ms': 500})}
    assert sum(x['type'] == 'input_audio_buffer.commit' for x in sent) == (ending != 'provider')


@pytest.mark.parametrize('failure', ['sender', 'receiver', 'cancel', 'empty_commit'])
def test_openai_native_cleans_up_input_and_receiver_on_failure(hosted, monkeypatch, failure):
    hosted[0].openai_native_turn_detection = True
    closed = []
    async def run():
        input_sent = asyncio.Event()
        class Microphone:
            async def blocks(self):
                try:
                    yield b'\0\0' * 2400
                    if failure == 'sender': raise ValueError('Input failed')
                    await asyncio.Event().wait()
                finally: closed.append('microphone')
        class Socket:
            async def __aenter__(self): return self
            async def __aexit__(self, *args): closed.append('socket')
            async def send(self, raw):
                if json.loads(raw)['type'] == 'input_audio_buffer.append': input_sent.set()
            async def __aiter__(self):
                await input_sent.wait()
                if failure in ('sender', 'cancel'): await asyncio.Event().wait()
                if failure == 'receiver': raise ValueError('Connection failed')
                yield json.dumps({'type': 'error', 'error': {'code': 'input_audio_buffer_commit_empty'}})
        monkeypatch.setattr(pilots, 'connect', lambda *a, **kw: Socket())
        task = asyncio.create_task(pilots.openai_turn(hosted[0], pilots.OPENAI,
            [{'role': 'system', 'content': 'Instructions'}, {'role': 'user', 'content': ''}],
            'neutral', {'api_key': 'test'}, pilots.VoiceRecording(Microphone(), None, False)))
        if failure == 'cancel':
            await input_sent.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError): await task
        else:
            with pytest.raises(ValueError): await asyncio.wait_for(task, 1)
    asyncio.run(run())
    assert sorted(closed) == ['microphone', 'socket']


@pytest.mark.parametrize('enabled', [False, True])
def test_openai_native_capability_requires_its_own_flag(hosted, enabled):
    from types import SimpleNamespace
    from asklit.hosted.speech import instructor_voice, voice_policy
    settings = hosted[0]
    settings.openai_native_turn_detection = enabled
    org = SimpleNamespace(paid_voice_enabled=False, organization_voice_billing=False, disabled_voice_pilots=[])
    assert (voice_policy(org, settings, instructor_voice({'voice_model': pilots.OPENAI})).get('turn_detection') == 'provider') is enabled


def test_hosted_voice_pilots_require_paid_voice_while_byo_keys_work(hosted, monkeypatch):
    settings, store, _, client, user, _ = hosted
    settings.gemini_api_key = "hosted-gemini"
    user("owner").put("/api/voice-keys/school/google", json={"api_key": "org-gemini"})
    user("alice").put("/api/voice-keys/me/google", json={"api_key": "user-gemini"})

    async def provider(settings, model, messages, persona, key, recording):
        return {"voice_audio": "synthetic", "answer": "Spoken reply"}

    monkeypatch.setattr(pilots, "gemini_turn", provider)

    # With paid_voice_enabled=False, hosted billing is blocked while BYO keys remain available.
    bot = save(hosted, new_bot(hosted), voice_model=pilots.GEMINI, voice_funding="default")
    publish(hosted, bot)
    policy = user("alice").get(f"/api/bots/{bot['id']}/voice").json()
    assert policy["paid_voice_enabled"] is False
    assert policy["pilot_choices"]["default"] == []
    assert pilots.GEMINI in policy["pilot_choices"]["organization"]
    assert pilots.GEMINI in policy["pilot_choices"]["creator"]
    assert policy["voice_unavailable"] is True
    assert user("alice").post(f"/api/bots/{bot['id']}/preview", json=microphone_turn()).status_code == 403
    path, headers = conversation(hosted, bot)
    assert client.post(path + "/messages", headers=headers, json={**microphone_turn(), "request_id": "denied"}).status_code == 403

    for source in ("organization", "creator"):
        byo = save(hosted, bot, voice_model=pilots.GEMINI, voice_funding=source)
        bot = byo
        assert user("alice").post(f"/api/bots/{bot['id']}/preview", json=microphone_turn()).status_code == 200

    # Enabling paid_voice_enabled unlocks hosted Voice-to-voice models.
    enable_paid_voice(store)
    hosted_bot = save(hosted, bot, voice_model=pilots.GEMINI, voice_funding="default")
    publish(hosted, hosted_bot)
    policy = user("alice").get(f"/api/bots/{hosted_bot['id']}/voice").json()
    assert policy["paid_voice_enabled"] is True
    assert pilots.GEMINI in policy["pilot_choices"]["default"]
    assert not policy.get("voice_unavailable")
    assert user("alice").post(f"/api/bots/{hosted_bot['id']}/preview", json=microphone_turn()).status_code == 200


def test_operator_can_enable_paid_voice_when_only_live_voice_key_configured(hosted):
    from test_approval_requests import operator
    settings, _, _, _, user, _ = hosted
    settings.speech_stt_provider = settings.speech_tts_provider = "compatible"
    settings.speech_api_key = ""
    settings.gemini_api_key = "hosted-gemini"
    op = operator(hosted)
    path = "/api/operator/organizations/school/speech"
    assert op.get(path).json()["speech_configured"] is True
    updated = op.put(path, json={"paid_voice_enabled": True, "paid_voice_daily_calls": 100})
    assert updated.status_code == 200, updated.text
    assert updated.json()["paid_voice_enabled"] is True
    assert user("owner").get("/api/organizations/school/sharing").json()["speech_configured"] is True
