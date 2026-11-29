"""Server-selected conversational voice models for the hosted pilot."""
import asyncio
import base64
import io
import json
import logging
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


def available(org, settings, source="default", owner=None):
    source = funding_source(org, source)
    if source == "hosted":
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


async def gemini_turn(settings, model, messages, persona, key):
    reply = SpokenReply()
    generation = {"responseModalities": ["AUDIO"], "maxOutputTokens": MAX_TOKENS,
                  "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {
                      "voiceName": "Puck" if persona == "masculine" else "Kore"}}}}
    if model == EXTENDED:
        generation["thinkingConfig"] = {"thinkingLevel": "HIGH"}
    setup = {"model": "models/" + model, "generationConfig": generation, "outputAudioTranscription": {},
             "systemInstruction": {"parts": [{"text": messages[0]["content"]}]}}
    turns = [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
             for m in messages[1:]]
    if len(turns) > 1:
        setup["historyConfig"] = {"initialHistoryInClientContent": True}
    url = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1alpha.GenerativeService.BidiGenerateContent"
    async with connect(url, additional_headers={"x-goog-api-key": key["api_key"] if key else settings.gemini_api_key}, close_timeout=2) as ws:
        await ws.send(json.dumps({"setup": setup}))
        if "setupComplete" not in json.loads(await ws.recv()):
            raise ValueError("Gemini setup failed")
        if len(turns) > 1:
            await ws.send(json.dumps({"clientContent": {"turns": turns[:-1], "turnComplete": False}}))
        await ws.send(json.dumps({"clientContent": {"turns": turns[-1:], "turnComplete": True}}))
        async for frame in ws:
            event = json.loads(frame)
            if "error" in event or "goAway" in event:
                raise ValueError("Gemini ended the session")
            if usage := event.get("usageMetadata"):
                speech = sum(x["tokenCount"] for x in usage.get("responseTokensDetails", []) if x["modality"] == "AUDIO")
                output = usage.get("responseTokenCount")
                if output is not None and speech and not usage.get("cachedContentTokenCount"):
                    reply.usage = measured((0.75, 3, 4.5, 12), usage.get("promptTokenCount"), 0,
                                           output - speech + usage.get("thoughtsTokenCount", 0), speech)
            content = event.get("serverContent", {})
            for part in content.get("modelTurn", {}).get("parts", []):
                audio = part.get("inlineData", {})
                if audio.get("mimeType", "").startswith("audio/pcm"):
                    reply.audio(audio["data"])
            reply.text(content.get("outputTranscription", {}).get("text", ""))
            if ((model != EXTENDED and content.get("turnComplete"))
                    or (event.get("interactionStatus", content.get("interactionStatus")) == "IDLE" and reply.pcm)):
                return reply.result()
    raise ValueError("Gemini disconnected")


async def openai_turn(settings, model, messages, persona, key):
    reply = SpokenReply()
    url = "wss://api.openai.com/v1/realtime?model=" + model
    async with connect(url, additional_headers={"Authorization": "Bearer " + (key["api_key"] if key else openai_key(settings))}, close_timeout=2) as ws:
        session = {"type": "realtime", "instructions": messages[0]["content"], "output_modalities": ["audio"],
                   "max_output_tokens": MAX_TOKENS, "audio": {"output": {
                       "voice": "cedar" if persona == "masculine" else "marin",
                       "format": {"type": "audio/pcm", "rate": 24000}}}}
        await ws.send(json.dumps({"type": "session.update", "session": session}))
        for message in messages[1:]:
            role = message["role"]
            item = {"type": "message", "role": role, "content": [
                {"type": "output_text" if role == "assistant" else "input_text", "text": message["content"]}]}
            await ws.send(json.dumps({"type": "conversation.item.create", "item": item}))
        await ws.send(json.dumps({"type": "response.create"}))
        async for frame in ws:
            event = json.loads(frame)
            kind = event["type"]
            if kind == "response.output_audio.delta":
                reply.audio(event["delta"])
            elif kind == "response.output_audio_transcript.delta":
                reply.text(event["delta"])
            elif kind == "error":
                raise ValueError("Realtime session failed: " + str(event.get("error", {}).get("code")))
            elif kind == "response.done":
                if event["response"]["status"] != "completed":
                    raise ValueError("Incomplete realtime response")
                usage = event["response"].get("usage") or {}
                audio = (usage.get("output_token_details") or {}).get("audio_tokens")
                if audio is not None:
                    reply.usage = measured((4, 32, 24, 64), usage["input_tokens"], 0, usage["output_tokens"] - audio, audio)
                    if reply.usage:
                        # All inputs to this adapter are text. Discount cached text tokens.
                        cached = (usage.get("input_token_details") or {}).get("cached_tokens", 0)
                        reply.usage["cost"] -= cached * (4 - 0.4) / 1_000_000
                return reply.result()
    raise ValueError("Realtime disconnected")


def answer(settings, selection, messages, persona):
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
    price = {"model": model, "max_tokens": MAX_TOKENS, "budget_input_usd_per_million": max(rates[:2]) if model == NOVA_ID else rates[0],
             "budget_output_usd_per_million": max(rates[2:])}
    handle = begin_call(settings, "voice-pilot-" + billing.source, price, messages, voice_selection=selection)
    started = time.monotonic()
    try:
        result = asyncio.run(asyncio.wait_for(provider(settings, model, messages, persona, key), 90))
    except Exception as exc:
        finish_call(handle, "failed", None, time.monotonic() - started)
        logging.getLogger(__name__).warning("Voice turn failed for %s (%s)", model, type(exc).__name__)
        raise HTTPException(502, "The voice model could not answer. You can send a text message.") from None
    usage = result.pop("usage", None)
    cost = usage["cost"] if usage and billing.source == "hosted" else None
    finish_call(handle, "succeeded", usage, time.monotonic() - started, estimated_cost=cost)
    return result
