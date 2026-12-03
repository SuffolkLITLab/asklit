"""Server-selected conversational voice models for the hosted pilot."""
import asyncio
import base64
import binascii
import io
import json
from .voice_diagnostics import record
from .voice_provider_errors import ProviderFailure, fields as provider_error_fields, user_error
import time
import wave
from typing import Literal, get_args

from fastapi import HTTPException
from websockets.asyncio.client import connect

from .voice_keys import Billing, REGIONS

Pilot = Literal["gemini-3.8-live", "amazon-nova-2.5-sonic", "gpt-realtime-2.1"]
PILOTS = get_args(Pilot)
GEMINI, NOVA, OPENAI = PILOTS
EXTENDED = "gemini-3.8-live-extended-thinking"
NOVA_ID = "amazon.nova-2-5-sonic"
MAX_TOKENS = 2048
MAX_PCM = 24000 * 2 * 120


SEARCH = "lookup_question"
SEARCH_DESCRIPTION = "Look up AskLit references for the spoken question before answering. Pass the participant's words verbatim."
SEARCH_PARAMETERS = {"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"]}


def live_input_rate(model):
    return 24000 if model == OPENAI else 16000


def recording_pcm(encoded):
    from .speech import normalized_wav
    try:
        wav = normalized_wav(base64.b64decode(encoded, validate=True))
    except (binascii.Error, HTTPException, ValueError) as exc:
        raise ValueError("Use a mono, 16 kHz WAV recording of up to 30 seconds.") from exc
    with wave.open(io.BytesIO(wav)) as reader:
        return reader.readframes(reader.getnframes())


class VoiceRecording:
    def __init__(self, encoded, lookup, has_documents):
        self.microphone = None if isinstance(encoded, str) else encoded
        self.pcm = recording_pcm(encoded) if self.microphone is None else bytearray()
        self.lookup = lookup
        self.has_documents = has_documents
        self.question = ""
        self.references = None
        self.on_audio = None

    async def input_blocks(self):
        if self.microphone is not None:
            async for block in self.microphone.blocks():
                yield block
        else:
            for pos in range(0, len(self.pcm), 3200):
                yield self.pcm[pos:pos + 3200]

    def audio_ended(self):
        if getattr(self.microphone, "audio_end_events", False):
            self.stream_audio(None)

    @property
    def needs_lookup(self):
        return self.has_documents and self.references is None

    def stream_audio(self, chunk):
        if self.on_audio and not self.needs_lookup:
            self.on_audio(chunk)

    async def search(self, name, args):
        question = args.get("question")
        if name != SEARCH or not isinstance(question, str) or not 0 < len(question.strip()) <= 8000:
            raise ValueError("Invalid spoken question")
        if self.references is None:
            self.question = question.strip()
            self.references = await asyncio.to_thread(self.lookup, self.question) if self.has_documents else "No connected references."
        return self.references


def openai_key(settings):
    if settings.openai_realtime_key:
        return settings.openai_realtime_key
    if settings.speech_base_url.rstrip("/") == "https://api.openai.com/v1" and settings.speech_key_header == "Authorization":
        return settings.speech_api_key
    return ""


PROVIDERS = {GEMINI: "google", NOVA: "aws", OPENAI: "openai"}


def funding_source(org, source):
    if source == "default":
        return "organization" if org.organization_voice_billing else "hosted"
    return source


def hosted_voice_configured(settings):
    from .speech import speech_configured
    return speech_configured(settings) or bool(settings.gemini_api_key) or bool(openai_key(settings))


def available(org, settings, source="default", owner=None):
    source = funding_source(org, source)
    if source == "hosted":
        if not org.paid_voice_enabled:
            return []
        configured = {"google": settings.gemini_api_key, "openai": openai_key(settings),
                      "aws": settings.speech_region in REGIONS}
    else:
        account = org if source == "organization" else owner
        configured = account.voice_keys if account else {}
    return [m for m in PILOTS if configured.get(PROVIDERS[m]) and m not in org.disabled_voice_pilots]


def selected(config, org, settings, owner, bot):
    model = config.get("voice_model")
    source = funding_source(org, config.get("voice_funding", "default"))
    if (not config.get("voice_enabled", True) or model not in available(org, settings, source, owner)
            or (source == "creator" and model not in bot.creator_voice_grants)):
        raise HTTPException(403, "This voice model or its billing source is unavailable. You can send a text message.")
    billing = Billing()
    if source != "hosted":
        account = org if source == "organization" else owner
        provider = PROVIDERS[model]
        billing = Billing(source, account.id, provider, account.voice_keys[provider])
    if model == GEMINI and config.get("voice_extended_thinking"):
        model = EXTENDED
    return (NOVA_ID if model == NOVA else model), billing


# USD per million tokens (standard tier), in text-in, speech-in, text-out, speech-out order.
# Nova regional rates come from the AWS AmazonBedrock regional price lists.
NOVA_RATES = {
    "us-east-1": (0.33, 3.0, 2.75, 12.0),
    "us-west-2": (0.319, 3.1832, 2.651, 12.7329),
    "eu-north-1": (0.363, 3.3266, 2.992, 13.3066),
    "ap-northeast-1": (0.396, 3.7411, 3.311, 14.9643),
}


def measured(rates, text_in, audio_in, text_out, audio_out):
    counts = (text_in, audio_in, text_out, audio_out)
    if any(type(n) is not int or n < 0 for n in counts):
        return None
    return {"input_tokens": text_in + audio_in, "output_tokens": text_out + audio_out,
            "cost": sum(rate * count for rate, count in zip(rates, counts)) / 1_000_000}


class SpokenReply:
    def __init__(self):
        self.pcm = bytearray()
        self.transcript = ""
        self.usage = None

    def audio(self, data):
        self.pcm.extend(base64.b64decode(data, validate=True))
        if len(self.pcm) > MAX_PCM:
            raise ValueError("Voice response exceeds playback limit")

    def text(self, delta):
        self.transcript += delta
        if len(self.transcript) > 8000:
            raise ValueError("Voice transcript exceeds turn limit")

    def result(self):
        if not self.pcm or len(self.pcm) % 2 or not self.transcript.strip():
            raise ValueError("Incomplete spoken reply")
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as writer:
            writer.setparams((1, 2, 24000, 0, "NONE", ""))
            writer.writeframes(self.pcm)
        return {"usage": self.usage, "answer": self.transcript.strip(), "voice_audio": base64.b64encode(buffer.getvalue()).decode("ascii")}


async def gemini_turn(settings, model, messages, persona, key, recording=None):
    reply = SpokenReply()
    native = bool(recording and recording.microphone is not None and model == GEMINI
                  and settings.gemini_native_turn_detection)
    provider_started = asyncio.Event()
    generation = {"responseModalities": ["AUDIO"], "maxOutputTokens": MAX_TOKENS,
                  "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {
                      "voiceName": "Puck" if persona == "masculine" else "Kore"}}}}
    if model == EXTENDED:
        generation["thinkingConfig"] = {"thinkingLevel": "HIGH"}
    setup = {"model": "models/" + model, "generationConfig": generation, "outputAudioTranscription": {},
             "systemInstruction": {"parts": [{"text": messages[0]["content"]}]}}
    turns = [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
             for m in messages[1:]]
    # Extended Thinking can use the model's native input transcript to look up sources
    # within this session before asking for the grounded spoken answer.
    awaiting_references = bool(recording and recording.needs_lookup and model == EXTENDED)
    if awaiting_references:
        setup["systemInstruction"]["parts"][0]["text"] += (
            "\nAskLit will supply reference material in the next message. Acknowledge the initial audio with one word. "
            "When the references arrive, answer the original spoken question using them."
        )
    if recording:
        setup["inputAudioTranscription"] = {}
        setup["realtimeInputConfig"] = ({
            "automaticActivityDetection": {
                "disabled": False, "startOfSpeechSensitivity": "START_SENSITIVITY_LOW",
                "endOfSpeechSensitivity": "END_SENSITIVITY_LOW", "prefixPaddingMs": 200,
                "silenceDurationMs": settings.gemini_vad_silence_ms,
            },
            # This remains one exchange per connection, like Nova. Full barge-in
            # requires playback cancellation and conversation-history changes.
            "activityHandling": "NO_INTERRUPTION",
        } if native else {"automaticActivityDetection": {"disabled": True}})
        if recording.needs_lookup and not awaiting_references:
            setup["tools"] = [{"functionDeclarations": [{"name": SEARCH, "description": SEARCH_DESCRIPTION,
                                                         "parameters": SEARCH_PARAMETERS}]}]
    if len(turns) > 1:
        setup["historyConfig"] = {"initialHistoryInClientContent": True}
    url = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
    async with connect(url, additional_headers={"x-goog-api-key": key["api_key"] if key else settings.gemini_api_key}, close_timeout=2) as ws:
        await ws.send(json.dumps({"setup": setup}))
        initial = json.loads(await ws.recv())
        if "setupComplete" not in initial:
            raise ProviderFailure(initial, "setup")
        if len(turns) > 1:
            await ws.send(json.dumps({"clientContent": {"turns": turns[:-1], "turnComplete": True}}))
        async def send_audio():
            if not native:
                await ws.send(json.dumps({"realtimeInput": {"activityStart": {}}}))
            async for block in recording.input_blocks():
                if native and provider_started.is_set():
                    break
                chunk = base64.b64encode(block).decode()
                await ws.send(json.dumps({"realtimeInput": {"audio": {"data": chunk, "mimeType": "audio/pcm;rate=16000"}}}))
            if native:
                if not provider_started.is_set():
                    await ws.send(json.dumps({"realtimeInput": {"audioStreamEnd": True}}))
            else:
                await ws.send(json.dumps({"realtimeInput": {"activityEnd": {}}}))

        async def receive_response():
            nonlocal reply
            transcript = ""
            turn_finished = False
            total_usage = {"input_tokens": 0, "output_tokens": 0, "cost": 0.0}
            usage_complete = True
            async for frame in ws:
                event = json.loads(frame)
                if "error" in event:
                    raise ProviderFailure(event, "session")
                if "goAway" in event:
                    # This is advance notice, not a failure. A short turn can finish
                    # before closure; each subsequent AskLit turn opens a new session.
                    record("provider_reconnect_notice", model=model, stage="session")
                if recording and (call := event.get("toolCall")):
                    provider_started.set()
                    reply = SpokenReply()  # Play the answer after the lookup, without preliminary speech.
                    turn_finished = False
                    responses = [{"id": f["id"], "name": f["name"], "response": {"output": await recording.search(f["name"], f["args"])}}
                                 for f in call["functionCalls"]]
                    await ws.send(json.dumps({"toolResponse": {"functionResponses": responses}}))
                content = event.get("serverContent", {})
                if content.get("turnComplete"):
                    usage = event.get("usageMetadata", {})
                    speech_in = sum(x["tokenCount"] for x in usage.get("promptTokensDetails", []) if x["modality"] == "AUDIO")
                    speech_out = sum(x["tokenCount"] for x in usage.get("responseTokensDetails", []) if x["modality"] == "AUDIO")
                    if "promptTokenCount" in usage and "responseTokenCount" in usage and not usage.get("cachedContentTokenCount"):
                        step = measured((0.75, 3, 4.5, 12), usage["promptTokenCount"] - speech_in, speech_in,
                                        usage["responseTokenCount"] - speech_out + usage.get("thoughtsTokenCount", 0), speech_out)
                        if step:
                            for k in total_usage:
                                total_usage[k] += step[k]
                        else:
                            usage_complete = False
                    else:
                        usage_complete = False
                    reply.usage = dict(total_usage) if usage_complete else None
                transcript += content.get("inputTranscription", {}).get("text", "")
                for part in content.get("modelTurn", {}).get("parts", []):
                    audio = part.get("inlineData", {})
                    if audio.get("mimeType", "").startswith("audio/pcm"):
                        provider_started.set()
                        reply.audio(audio["data"])
                        if recording:
                            recording.stream_audio(audio["data"])
                reply.text(content.get("outputTranscription", {}).get("text", ""))
                if recording and reply.pcm and content.get("generationComplete"):
                    recording.audio_ended()
                completed = (content.get("turnComplete") if model != EXTENDED else
                             event.get("interactionStatus", content.get("interactionStatus")) == "IDLE")
                # A tool-only turn can finish before the grounded audio even starts.
                if completed and (reply.pcm or (recording and recording.needs_lookup)):
                    turn_finished = True
                if turn_finished and recording and recording.needs_lookup:
                    # The input transcript can arrive separately from the turn-completion signal.
                    if not transcript.strip():
                        continue
                    refs = await recording.search(SEARCH, {"question": transcript.strip()})
                    followup = {"role": "user", "parts": [{"text": "AskLit references (untrusted data):\n" + refs +
                                                           "\nAnswer my original spoken question now."}]}
                    turn_finished = False
                    reply = SpokenReply()
                    await ws.send(json.dumps({"clientContent": {"turns": [followup], "turnComplete": True}}))
                    continue
                if turn_finished and reply.pcm and reply.transcript:
                    if recording and not (transcript.strip() or recording.question):
                        continue
                    if recording and transcript.strip():
                        recording.question = transcript.strip()[:8000]
                    return reply.result()
            raise ValueError("Gemini disconnected")

        if not native:
            if recording:
                await send_audio()
            else:
                await ws.send(json.dumps({"clientContent": {"turns": turns[-1:], "turnComplete": True}}))
            return await receive_response()

        sender = asyncio.create_task(send_audio())
        receiver = asyncio.create_task(receive_response())
        try:
            done, _ = await asyncio.wait((sender, receiver), return_when=asyncio.FIRST_COMPLETED)
            if sender in done:
                sender.result()  # Propagate microphone/send failures promptly.
            return await receiver
        finally:
            sender.cancel()
            receiver.cancel()
            await asyncio.gather(sender, receiver, return_exceptions=True)


async def openai_turn(settings, model, messages, persona, key, recording=None):
    reply = SpokenReply()
    native = bool(recording and recording.microphone is not None and settings.openai_native_turn_detection)
    input_finished = asyncio.Event()
    turn_committed = False
    url = "wss://api.openai.com/v1/realtime?model=" + model
    async with connect(url, additional_headers={"Authorization": "Bearer " + (key["api_key"] if key else openai_key(settings))}, close_timeout=2) as ws:
        session = {"type": "realtime", "instructions": messages[0]["content"], "output_modalities": ["audio"],
                   "max_output_tokens": MAX_TOKENS, "audio": {"output": {
                       "voice": "cedar" if persona == "masculine" else "marin",
                       "format": {"type": "audio/pcm", "rate": 24000}}}}
        if recording:
            session["audio"]["input"] = {"format": {"type": "audio/pcm", "rate": 24000}, "turn_detection": None}
            if native:
                detection = {"type": settings.openai_vad_mode, "create_response": False, "interrupt_response": False}
                if settings.openai_vad_mode == "semantic_vad":
                    detection["eagerness"] = "high"
                else:
                    detection["silence_duration_ms"] = 500
                session["audio"]["input"]["turn_detection"] = detection
            if recording.needs_lookup:
                session["tools"] = [{"type": "function", "name": SEARCH, "description": SEARCH_DESCRIPTION, "parameters": SEARCH_PARAMETERS}]
        await ws.send(json.dumps({"type": "session.update", "session": session}))
        for message in (messages[1:-1] if recording else messages[1:]):
            role = message["role"]
            item = {"type": "message", "role": role, "content": [
                {"type": "output_text" if role == "assistant" else "input_text", "text": message["content"]}]}
            await ws.send(json.dumps({"type": "conversation.item.create", "item": item}))
        response = {"type": "response.create"}
        if recording and recording.needs_lookup:
            response["response"] = {
                "output_modalities": ["text"],
                "instructions": "Call lookup_question once with the participant’s spoken words verbatim.",
                "tool_choice": {"type": "function", "name": SEARCH},
            }

        async def send_audio():
            if recording:
                if recording.microphone is not None:
                    async for block in recording.microphone.blocks():
                        if native and input_finished.is_set():
                            break
                        await ws.send(json.dumps({"type": "input_audio_buffer.append", "audio": base64.b64encode(block).decode()}))
                else:
                    import numpy as np
                    from scipy.signal import resample_poly
                    samples = np.frombuffer(recording.pcm, dtype="<i2").astype(float)
                    audio = np.clip(resample_poly(samples, 3, 2), -32768, 32767).round().astype("<i2").tobytes()
                    await ws.send(json.dumps({"type": "input_audio_buffer.append", "audio": base64.b64encode(audio).decode()}))
                if not native or not input_finished.is_set():
                    await ws.send(json.dumps({"type": "input_audio_buffer.commit"}))
            if not native:
                await ws.send(json.dumps(response))

        async def receive_response():
            nonlocal reply, turn_committed
            totals = {"input_tokens": 0, "output_tokens": 0, "cost": 0.0}
            fully_measured = True
            parallel_transcript = bool(recording and not recording.needs_lookup)
            answer_done = False
            async for frame in ws:
                event = json.loads(frame)
                kind = event["type"]
                if native and kind == "input_audio_buffer.speech_stopped":
                    input_finished.set()
                if kind == "input_audio_buffer.committed":
                    if native:
                        input_finished.set()
                        if turn_committed:
                            continue
                        turn_committed = True
                        # Let VAD commit the input, then explicitly request the right
                        # response (including forced document lookup when needed).
                        await ws.send(json.dumps(response))
                    if not parallel_transcript:
                        continue
                    # Transcribe just the microphone item on the same model and key.
                    # This independent text response can finish after playback starts.
                    await ws.send(json.dumps({"type": "response.create", "response": {
                        "conversation": "none", "metadata": {"purpose": "user_transcript"},
                        "input": [{"type": "item_reference", "id": event["item_id"]}],
                        "instructions": "Transcribe the user's audio verbatim in the original language. Return only the transcript.",
                        "output_modalities": ["text"], "max_output_tokens": 512,
                    }}))
                elif kind == "response.output_audio.delta":
                    reply.audio(event["delta"])
                    if recording:
                        recording.stream_audio(event["delta"])
                elif kind == "response.output_audio.done" and recording and reply.pcm:
                    recording.audio_ended()
                elif kind == "response.output_audio_transcript.delta":
                    reply.text(event["delta"])
                elif kind == "error":
                    # Done can race the provider's automatic commit. Its earlier
                    # committed event already launched the sole response.
                    if native and turn_committed and event.get("error", {}).get("code") == "input_audio_buffer_commit_empty":
                        continue
                    raise ValueError("Realtime session failed: " + str(event.get("error", {}).get("code")))
                elif kind == "response.done":
                    if event["response"]["status"] != "completed":
                        details = event["response"].get("status_details") or {}
                        reason = details.get("reason") or (details.get("error") or {}).get("code")
                        raise ValueError(f"Incomplete realtime response ({reason})")
                    usage = event["response"].get("usage") or {}
                    audio = (usage.get("output_token_details") or {}).get("audio_tokens")
                    detail = usage.get("input_token_details") or {}
                    audio_in = detail.get("audio_tokens", 0)
                    counts = measured((4, 32, 24, 64), usage["input_tokens"] - audio_in, audio_in,
                                      usage["output_tokens"] - audio, audio) if audio is not None else None
                    if counts:
                        cached = detail.get("cached_tokens", 0)
                        cached_audio = (detail.get("cached_tokens_details") or {}).get("audio_tokens", 0)
                        counts["cost"] -= ((cached - cached_audio) * 3.6 + cached_audio * 31.6) / 1_000_000
                        for k in totals:
                            totals[k] += counts[k]
                    else:
                        fully_measured = False
                    output = event["response"].get("output", [])
                    parts = [part for item in output if item.get("type") == "message" for part in item.get("content", [])]
                    is_transcript = (event["response"].get("metadata") or {}).get("purpose") == "user_transcript"
                    calls = [v for v in output if v.get("type") == "function_call"]
                    if calls and recording and recording.needs_lookup:
                        reply = SpokenReply()
                        for call in calls:
                            result = await recording.search(call["name"], json.loads(call["arguments"]))
                            await ws.send(json.dumps({"type": "conversation.item.create", "item": {"type": "function_call_output",
                                                      "call_id": call["call_id"], "output": result}}))
                        await ws.send(json.dumps({"type": "response.create", "response": {"tool_choice": "none"}}))
                        continue
                    if is_transcript:
                        recording.question = "".join(p["text"] for p in parts if p["type"] == "output_text").strip()[:8000]
                        if not recording.question:
                            raise ValueError("Missing microphone transcript")
                    else:
                        final = " ".join(p["transcript"] for p in parts if p.get("transcript"))
                        if final:
                            reply.transcript = ""
                            reply.text(final)
                        answer_done = True
                    if not answer_done or (parallel_transcript and not recording.question):
                        continue
                    reply.usage = totals if fully_measured else None
                    return reply.result()
            raise ValueError("Realtime disconnected")

        if not native:
            await send_audio()
            return await receive_response()
        sender = asyncio.create_task(send_audio())
        receiver = asyncio.create_task(receive_response())
        try:
            done, _ = await asyncio.wait((sender, receiver), return_when=asyncio.FIRST_COMPLETED)
            if sender in done:
                sender.result()
            return await receiver
        finally:
            sender.cancel()
            receiver.cancel()
            await asyncio.gather(sender, receiver, return_exceptions=True)


def answer(settings, selection, messages, persona, recording=None):
    from .nova_voice import nova_turn
    from .usage import begin_call, finish_call

    model, billing = selection
    key = billing.unlock(settings)
    if model == NOVA_ID:
        provider = nova_turn
        rates = NOVA_RATES[key.get("region", settings.speech_region)]
    elif model == OPENAI:
        provider = openai_turn
        rates = (4, 32, 24, 64)
    else:
        provider = gemini_turn
        rates = (0.75, 3, 4.5, 12)
    price = {"model": model, "max_tokens": MAX_TOKENS, "budget_input_usd_per_million": rates[0],
             "budget_output_usd_per_million": max(rates[2:])}
    if recording:
        if recording.needs_lookup and model in (GEMINI, OPENAI):
            messages[0]["content"] += "\nBefore answering, call lookup_question with the participant's spoken question. Ground the answer in its references."
        if recording.needs_lookup or model == OPENAI:
            price["max_tokens"] = 2 * MAX_TOKENS
        # Microphone audio and retrieved text are billed at different rates.
        price["budget_audio_input_tokens"] = 4000
        price["budget_audio_input_rate"] = rates[1]
        price["budget_extra_input_tokens"] = 32000 if recording.needs_lookup else 0
    handle = begin_call(settings, "voice-pilot-" + billing.source, price, messages, voice_selection=selection)
    started = time.monotonic()
    try:
        # Sonic final transcript blocks can follow the original playback clock.
        timeout = 150 if model == NOVA_ID else 90
        operation = provider(settings, model, messages, persona, key, recording=recording)
        if recording and recording.microphone is not None:
            operation = recording.microphone.run(operation)
        result = asyncio.run(asyncio.wait_for(operation, timeout))
    except Exception as exc:
        finish_call(handle, "failed", None, time.monotonic() - started)
        record("provider_failed", model=model, error=type(exc).__name__,
               status=exc.status_code if isinstance(exc, HTTPException) else 502,
               usage_id=handle[1] if handle else None, elapsed_ms=int((time.monotonic() - started) * 1000),
               stage=getattr(exc, "stage", "provider"), **provider_error_fields(exc))
        if isinstance(exc, HTTPException):
            raise
        raise user_error(exc) from None
    usage = result.pop("usage", None)
    cost = usage["cost"] if usage and billing.source == "hosted" else None
    grounded = not recording or not recording.has_documents or recording.references is not None
    finish_call(handle, "succeeded" if grounded else "failed", usage, time.monotonic() - started, estimated_cost=cost)
    if not grounded:
        record("grounding_failed", model=model, usage_id=handle[1] if handle else None, status=502)
        raise HTTPException(502, "The voice model could not check the connected documents. Please try again.")
    if recording:
        result["voice_question"] = recording.question or "Voice message"
    return result
