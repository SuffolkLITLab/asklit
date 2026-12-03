"""Optional paid speech; browser speech is always available without these endpoints."""
import asyncio
import hashlib
import hmac
import io
import json
import logging
import math
import re
import threading
import time
import wave
from dataclasses import replace
from datetime import datetime, timezone

import httpx
from fastapi import File, HTTPException, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import select

from .budget import SpeechAllowanceReached
from .models import User, Bot, Conversation, Organization, RateBucket, Revision, Turn, UsageEvent
from .schemas import SpeechRequest
from .security import accessible_bot, login_session, token

MAX_AUDIO_BYTES = 1024 * 1024
MAX_SECONDS = 30
MAX_SPEECH_CHARS = 4000
SLOTS = threading.BoundedSemaphore(4)


TRANSCRIBE_MIN_BILLED_SECONDS = 15  # Amazon Transcribe streaming bills at least 15 s per request.


_FILE = r"[\w.\-]+\.(?:pdf|docx?|txt|md|pptx|xlsx|csv|html?|odt)"
_PAGE = r"(?:\s*,?\s*(?:pages?|pp?\.)\s*\d+(?:\s*[-\u2013]\s*\d+)?)?"
_LEAD = r"(?:(?:according to|based on|per|from|in|see|as (?:stated|described) in)\s+(?:the\s+)?(?:(?:document|file|source)\s+)?)?"
_NUM = r"#?\d+(?:\s*(?:,|and|&|-)\s*#?\d+)*"


def spoken_text(text, sources=()):
    """The answer without source mentions, for read-aloud only; the chat text is never changed.
    Keep in sync with speakable() in static/voice.js."""
    names = sorted({str(s.get("filename")) for s in (sources or ()) if isinstance(s, dict) and s.get("filename")}, key=len, reverse=True)
    for name in names:
        text = re.sub(_LEAD + re.escape(name) + _PAGE + r"\s*,?", " ", text, flags=re.I)
    text = re.sub(_LEAD + _FILE + _PAGE + r"\s*,?", " ", text, flags=re.I)
    text = re.sub(r"\((?:see\s+)?(?:sources?|pages?|pp?\.)[^)]*\)", " ", text, flags=re.I)
    text = re.sub(r"\[\s*\d+(?:\s*[,;\u2013-]\s*\d+)*\s*\]", " ", text)
    text = re.sub(_LEAD + r"\bsources?\s*" + _NUM + r"\s*,?", " ", text, flags=re.I)
    text = re.sub(r"\(\s*[,;]?\s*\)", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"[,;:]+\s*([.!?])", r"\1", text)
    return text.strip()


POLLY_MAX_CHARS = 3000  # SynthesizeSpeech bills at most 3,000 characters per request


def max_speech_chars(settings):
    return min(MAX_SPEECH_CHARS, POLLY_MAX_CHARS) if provider_for(settings, "speak") == "aws" else MAX_SPEECH_CHARS


def provider_for(settings, kind):
    """Each direction picks its own provider; empty falls back to ASKLIT_SPEECH_PROVIDER."""
    return (settings.speech_stt_provider if kind == "transcribe" else settings.speech_tts_provider) or settings.speech_provider


def kind_configured(settings, kind):
    if provider_for(settings, kind) == "aws":
        return True  # Uses the service's own AWS credentials.
    model = settings.speech_stt_model if kind == "transcribe" else settings.speech_tts_model
    return bool(settings.speech_api_key and model)


def speech_configured(settings):
    return kind_configured(settings, "transcribe") or kind_configured(settings, "speak")


def speech_cost(settings, kind, payload):
    """Conservative list-price cost of one call, known before it is made. Every provider is metered in USD."""
    aws = provider_for(settings, kind) == "aws"
    if kind == "transcribe":
        audio_seconds = (len(payload) - 44) / 32000  # 16 kHz mono 16-bit
        if aws:
            return math.ceil(max(TRANSCRIBE_MIN_BILLED_SECONDS, audio_seconds)) / 60 * settings.speech_stt_usd_per_minute
        return math.ceil(max(1, audio_seconds)) / 60 * settings.speech_compat_stt_usd_per_minute
    rate = settings.speech_tts_usd_per_million_chars if aws else settings.speech_compat_tts_usd_per_million_chars
    return len(payload) * rate / 1_000_000


def speech_event_names(settings, kind):
    if provider_for(settings, kind) == "aws":
        if kind == "transcribe":
            return "aws-transcribe", "transcribe-streaming:" + settings.speech_language
        return "aws-polly", f"polly:{settings.speech_aws_engine}:{settings.speech_aws_voice}"
    return ("compatible-stt", settings.speech_stt_model) if kind == "transcribe" else ("compatible-tts", settings.speech_tts_model)


def record_speech_event(db, settings, org_id, bot, kind, cost):
    """Reserve cost against the monthly budget and write the ledger row in the caller's transaction."""
    from .budget import reserve_amount
    reserved = reserve_amount(db, settings, cost, hosted_voice=True)
    if reserved is None:
        reserved = cost  # No budget: still a known, bounded cost, not a $1 legacy unknown.
    preset, model = speech_event_names(settings, kind)
    event = UsageEvent(org_id=org_id, bot_id=bot.id, owner_id=bot.owner_id, purpose="speech-" + kind,
                       preset=preset, model=model, budget_reserved_usd=reserved)
    db.add(event)
    db.flush()
    return event.id


def finish_speech_event(store, event_id, status, cost, elapsed):
    if not event_id:
        return
    with store.transaction() as db:
        event = db.get(UsageEvent, event_id)
        if event is None:
            return  # Deleted organization: the reservation stays in the anonymous totals.
        event.status = status
        event.latency_ms = int(elapsed * 1000)
        if status == "succeeded":
            event.estimated_cost_usd = cost
        # A failed or interrupted call may still be billed: keep the reservation as its cost.


def instructor_voice(config):
    """What the instructor chose for this AskLit. Voice is on by default with free browser modes; paid voice needs the instructor to choose Service."""
    config = config or {}
    return {"mode": config.get("voice_mode") or ("voice-to-voice" if config.get("voice_model") else None),
            "extended_thinking": bool(config.get("voice_extended_thinking", False)),
            "funding": config.get("voice_funding", "default"), "model": config.get("voice_model"), "enabled": config.get("voice_enabled", True), "listen": config.get("voice_listen", "browser"),
            "speak": config.get("voice_speak", "browser"), "persona": config.get("voice_persona", "neutral"),
            "listen_provider": config.get("voice_listen_provider", "default"),
            "speak_provider": config.get("voice_speak_provider", "default")}


PROVIDER_NAMES = {"openai": "compatible", "aws": "aws"}


def with_providers(settings, rules):
    """Apply the instructor's provider choice for each direction; 'default' keeps the operator's."""
    changes = {}
    if PROVIDER_NAMES.get(rules.get("listen_provider")):
        changes["speech_stt_provider"] = PROVIDER_NAMES[rules["listen_provider"]]
    if PROVIDER_NAMES.get(rules.get("speak_provider")):
        changes["speech_tts_provider"] = PROVIDER_NAMES[rules["speak_provider"]]
    return replace(settings, **changes) if changes else settings


def available_providers(settings):
    """Providers an author may pick for each direction, given what the operator has configured."""
    out = {}
    for direction, kind in (("listen", "transcribe"), ("speak", "speak")):
        field = "speech_stt_provider" if kind == "transcribe" else "speech_tts_provider"
        out[direction] = [name for name, impl in PROVIDER_NAMES.items()
                          if kind_configured(replace(settings, **{field: impl}), kind)]
    return out


def bot_voice_rules(db, bot, published=True):
    """Published settings govern participants; the draft governs the author's own preview."""
    revision = db.get(Revision, bot.published_id) if published and bot.published_id else None
    return instructor_voice(revision.config if revision else bot.draft)


def voice_policy(org, settings, rules=None, owner=None, bot=None):
    settings = with_providers(settings, rules) if rules is not None else settings
    enabled = bool(org.paid_voice_enabled)
    stt, tts = enabled and kind_configured(settings, "transcribe"), enabled and kind_configured(settings, "speak")
    # `paid` (both directions) stays for clients that only know the combined Service mode.
    policy = {"browser": True, "paid": stt and tts, "paid_stt": stt, "paid_tts": tts,
              "max_recording_seconds": MAX_SECONDS, "max_speech_characters": max_speech_chars(settings)}
    if rules and rules["enabled"] and rules.get("model"):
        from .voice_pilots import available, live_input_rate
        funding = rules.get("funding", "default")
        policy["voice_model"] = rules["model"]
        policy["live_input_rate"] = live_input_rate(rules["model"])
        if ((settings.gemini_native_turn_detection and rules["model"] == "gemini-3.8-live" and not rules.get("extended_thinking"))
                or (settings.openai_native_turn_detection and rules["model"] == "gpt-realtime-2.1")):
            policy["turn_detection"] = "provider"
        if not (rules["model"] in available(org, settings, funding, owner)
                and (funding != "creator" or (bot and rules["model"] in bot.creator_voice_grants))):
            policy["voice_unavailable"] = True
    if rules is not None:  # participants: the instructor's choices are fixed
        if rules.get("mode") == "stt-llm-tts" and not (stt and tts):
            policy["voice_unavailable"] = True
        if rules.get("mode"):
            policy["mode"] = rules["mode"]
        policy.update(locked=True, enabled=bool(rules["enabled"]), persona=rules["persona"],
                      listen_mode="service" if rules["listen"] == "service" and stt else "browser",
                      speak_mode="service" if rules["speak"] == "service" and tts else "browser")
        if rules.get("mode") == "voice-to-voice":
            policy["listen_mode"] = policy["speak_mode"] = "voice-to-voice"
    return policy


def persona_settings(settings, persona):
    """Settings with the voice for the instructor's persona; neutral keeps the operator defaults."""
    if persona == "feminine":
        return replace(settings, speech_voice=settings.speech_voice_feminine, speech_aws_voice=settings.speech_aws_voice_feminine)
    if persona == "masculine":
        return replace(settings, speech_voice=settings.speech_voice_masculine, speech_aws_voice=settings.speech_aws_voice_masculine)
    return settings


def check_paid(org, settings, kind):
    if not org.paid_voice_enabled:
        raise HTTPException(403, "Paid voice is disabled for this organization. Use browser voice.")
    if not kind_configured(settings, kind):
        raise HTTPException(503, "Paid speech is not configured. Use browser voice.")


def normalized_wav(data):
    if not data or len(data) > MAX_AUDIO_BYTES:
        raise HTTPException(413, "Record up to 30 seconds of audio (1 MB maximum).")
    try:
        with wave.open(io.BytesIO(data), "rb") as reader:
            frames = reader.getnframes()
            if (reader.getnchannels() != 1 or reader.getframerate() != 16000
                or reader.getsampwidth() != 2 or reader.getcomptype() != "NONE"
                or not 0 < frames <= MAX_SECONDS * 16000):
                raise ValueError()
            samples = reader.readframes(frames)
            if len(samples) != frames * 2:
                raise ValueError()
        out = io.BytesIO()
        with wave.open(out, "wb") as writer:
            writer.setnchannels(1)
            writer.setsampwidth(2)
            writer.setframerate(16000)
            writer.writeframes(samples)
        return out.getvalue()
    except (wave.Error, EOFError, ValueError):
        raise HTTPException(422, "Use mono 16 kHz PCM WAV audio, no longer than 30 seconds.") from None


def reserve_speech(db, org, subject, request, settings):
    day = datetime.now(timezone.utc).date().isoformat()
    org_limit = ("org:" + org.id, org.paid_voice_daily_calls, "organization")
    limits = [org_limit]
    if settings.daily_voice_budget_usd is None:
        ip = request.client.host if request.client else "unknown"
        ip_hash = hmac.new(settings.secret_key.encode(), ip.encode(), hashlib.sha256).hexdigest()[:32]
        chat = subject.startswith("chat:")
        scope = "conversation" if chat else "opening" if subject.startswith("opening:") else "author"
        limits = [("global", settings.speech_daily_calls, "service"), org_limit,
                  ("subject:" + subject, 24 if chat else 60, scope), ("ip:" + ip_hash, 30, "IP address")]
    for label, limit, scope in limits:
        key = f"speech:{label}:{day}"
        if db.bind.dialect.name == "postgresql":
            from sqlalchemy.dialects.postgresql import insert
        else:
            from sqlalchemy.dialects.sqlite import insert
        db.execute(insert(RateBucket).values(key=key, count=0, expires=time.time() + 172800).on_conflict_do_nothing())
        row = db.scalar(select(RateBucket).where(RateBucket.key == key).with_for_update())
        if row.count >= limit:
            unit = "request" if limit == 1 else "requests"
            raise SpeechAllowanceReached(429, f"The daily paid-speech limit of {limit} {unit} for this {scope} "
                                              "has been reached. It resets at midnight UTC.")
        row.count += 1


def provider_request(settings, kind, value):
    """No automatic retries: each request may incur a charge."""
    if provider_for(settings, kind) == "aws":
        return aws_request(settings, kind, value)
    key = settings.speech_api_key
    headers = {settings.speech_key_header: "Bearer " + key if settings.speech_key_header == "Authorization" else key}
    if kind == "transcribe":
        path = "/audio/transcriptions"
        kwargs = {"data": {"model": settings.speech_stt_model}, "files": {"file": ("recording.wav", value, "audio/wav")}}
        limit = 65536
    else:
        path = "/audio/speech"
        kwargs = {"json": {"model": settings.speech_tts_model, "voice": settings.speech_voice,
                            "input": value, "response_format": "mp3"}}
        limit = 4 * 1024 * 1024
    try:
        start = time.monotonic()
        with httpx.Client(timeout=30, follow_redirects=False) as client:
            with client.stream("POST", settings.speech_base_url.rstrip("/") + path, headers=headers, **kwargs) as response:
                if response.status_code != 200:
                    raise ValueError()
                chunks, size = [], 0
                for chunk in response.iter_bytes(8192):
                    size += len(chunk)
                    if size > limit or time.monotonic() - start > 60:
                        raise ValueError()
                    chunks.append(chunk)
        data = b"".join(chunks)
        if kind == "transcribe":
            text = json.loads(data).get("text")
            if not isinstance(text, str) or not text.strip() or len(text) > 8000 or "\x00" in text:
                raise ValueError()
            return {"text": text.strip()}
        if not data:
            raise ValueError()
        return data
    except Exception:
        raise HTTPException(502, "The speech service could not complete this request. Try browser voice.") from None


def aws_request(settings, kind, value):
    try:
        if kind == "speak":
            import boto3
            from botocore.config import Config
            client = boto3.session.Session().client("polly", region_name=settings.speech_region,
                config=Config(connect_timeout=5, read_timeout=30, retries={"total_max_attempts": 1}))
            result = client.synthesize_speech(Text=value, TextType="text", OutputFormat="mp3",
                                              VoiceId=settings.speech_aws_voice, Engine=settings.speech_aws_engine)
            data = result["AudioStream"].read(4 * 1024 * 1024 + 1)
            if not data or len(data) > 4 * 1024 * 1024:
                raise ValueError()
            return data
        text = asyncio.run(asyncio.wait_for(aws_transcribe(settings, value), 45)).strip()
        if not text or len(text) > 8000 or "\x00" in text:
            raise ValueError()
        return {"text": text}
    except Exception as exc:
        logging.getLogger("asklit.speech").warning("AWS speech %s failed: %s", kind, type(exc).__name__)
        raise HTTPException(502, "The speech service could not complete this request. Try browser voice.") from None


async def aws_transcribe(settings, wav):
    """Stream a validated 16 kHz mono PCM recording to Amazon Transcribe and return the final transcript."""
    from amazon_transcribe.client import TranscribeStreamingClient
    from amazon_transcribe.handlers import TranscriptResultStreamHandler

    class Collect(TranscriptResultStreamHandler):
        def __init__(self, stream):
            super().__init__(stream)
            self.parts = []

        async def handle_transcript_event(self, event):
            for result in event.transcript.results:
                if not result.is_partial and result.alternatives:
                    self.parts.append(result.alternatives[0].transcript)

    with wave.open(io.BytesIO(wav), "rb") as reader:
        pcm = reader.readframes(reader.getnframes())
    client = TranscribeStreamingClient(region=settings.speech_region)
    stream = await client.start_stream_transcription(language_code=settings.speech_language,
                                                     media_sample_rate_hz=16000, media_encoding="pcm")

    async def send():
        for start in range(0, len(pcm), 16000):  # 0.5 s chunks
            await stream.input_stream.send_audio_event(audio_chunk=pcm[start:start + 16000])
        await stream.input_stream.end_stream()

    handler = Collect(stream.output_stream)
    await asyncio.gather(send(), handler.handle_events())
    return " ".join(handler.parts)


def run_paid(store, settings, request, authorize, kind, value):
    if not SLOTS.acquire(blocking=False):
        raise HTTPException(429, "Speech services are busy. Try browser voice.")
    lease = "speech-" + token()
    conversation_id = event_id = cost = None
    try:
        with store.transaction() as db:
            org_id, subject, conv, bot = authorize(db)
            org = db.scalar(select(Organization).where(Organization.id == org_id).with_for_update())
            rules = bot_voice_rules(db, bot, published=conv is not None)
            settings = with_providers(settings, rules)  # the author's provider choice, if any
            check_paid(org, settings, kind)
            if rules.get("mode") == "voice-to-voice":
                raise HTTPException(403, "This AskLit sends audio directly to its voice model.")
            if (conv is not None or rules.get("mode")) and (not rules["enabled"] or rules["listen" if kind == "transcribe" else "speak"] != "service"):
                raise HTTPException(403, "Your instructor has not enabled paid voice for this AskLit. Use browser voice.")
            settings = persona_settings(settings, rules["persona"]) if kind == "speak" else settings
            if conv:
                if conv.busy_until > time.time():
                    raise HTTPException(409, "Wait for the current request before using voice.")
                conversation_id = conv.id
            # Prepare/validate under the capability before reserving paid usage.
            payload = value(db, conv)
            if kind == "speak" and (not isinstance(payload, str) or not 0 < len(payload) <= max_speech_chars(settings)):
                raise HTTPException(422, "This answer is too long for paid speech. Use browser read-aloud.")
            reserve_speech(db, org, subject, request, settings)
            cost = speech_cost(settings, kind, payload)
            event_id = record_speech_event(db, settings, org_id, bot, kind, cost) if cost is not None else None
            if conv:
                conv.active_request, conv.busy_until = lease, time.time() + 120
        started = time.monotonic()
        try:
            result = provider_request(settings, kind, payload)
        except BaseException:
            finish_speech_event(store, event_id, "failed", cost, time.monotonic() - started)
            raise
        finish_speech_event(store, event_id, "succeeded", cost, time.monotonic() - started)
        with store.transaction() as db:
            org_id, _, conv, _ = authorize(db)
            check_paid(db.get(Organization, org_id), settings, kind)
            if conv and (conv.active_request != lease or conv.busy_until <= time.time()):
                raise HTTPException(409, "The speech request expired.")
        return result if kind == "transcribe" else Response(result, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})
    finally:
        try:
            if conversation_id:
                with store.transaction() as db:
                    conv = db.scalar(select(Conversation).where(Conversation.id == conversation_id).with_for_update())
                    if conv and conv.active_request == lease:
                        conv.busy_until = 0
        finally:
            SLOTS.release()


def add_public_speech_routes(router, settings, store, authorize_conversation):
    def authorize(db, conversation_id, request):
        conv = authorize_conversation(db, conversation_id, request)
        bot = db.get(Bot, conv.bot_id)
        return bot.org_id, "chat:" + conv.id, conv, bot

    @router.get("/conversations/{conversation_id}/voice")
    def policy(conversation_id: str, request: Request):
        with store.transaction() as db:
            org_id, _, _, bot = authorize(db, conversation_id, request)
            return voice_policy(db.get(Organization, org_id), settings, bot_voice_rules(db, bot), db.get(User, bot.owner_id), bot)

    @router.post("/conversations/{conversation_id}/transcribe")
    def transcribe(conversation_id: str, request: Request, file: UploadFile = File(...)):
        return run_paid(store, settings, request, lambda db: authorize(db, conversation_id, request),
                        "transcribe", lambda db, conv: normalized_wav(file.file.read(MAX_AUDIO_BYTES + 1)))

    @router.post("/conversations/{conversation_id}/speech")
    def speak(conversation_id: str, request: Request, body: SpeechRequest):
        def answer(db, conv):
            turn = db.get(Turn, (conv.id, body.request_id))
            if not turn or turn.status != "succeeded":
                raise HTTPException(404, "Answer not found.")
            return spoken_text(turn.result["answer"], turn.result.get("sources"))
        return run_paid(store, settings, request, lambda db: authorize(db, conversation_id, request), "speak", answer)


def add_preview_speech_routes(router, settings, store):
    def authorize(db, bot_id, request):
        session = login_session(db, request, True)
        bot = accessible_bot(db, bot_id, session.user_id)
        return bot.org_id, "author:" + session.user_id, None, bot

    @router.post("/bots/{bot_id}/preview/transcribe")
    def transcribe(bot_id: str, request: Request, file: UploadFile = File(...)):
        return run_paid(store, settings, request, lambda db: authorize(db, bot_id, request),
                        "transcribe", lambda db, conv: normalized_wav(file.file.read(MAX_AUDIO_BYTES + 1)))

    @router.post("/bots/{bot_id}/preview/speech")
    def speak(bot_id: str, request: Request, body: SpeechRequest):
        return run_paid(store, settings, request, lambda db: authorize(db, bot_id, request), "speak", lambda db, conv: spoken_text(body.text))
