"""One generated recording for each configured opening text and voice on an AskLit."""
import base64
import json
import time

from fastapi import HTTPException
from fastapi.responses import Response
from sqlalchemy import delete

from . import speech, voice_pilots
from .models import Organization, Revision, User, VoiceOpening, uid
from .security import digest, reserve_calls
from .usage import meter
from .voice_diagnostics import record, trace


def opening_audio(store, settings, request, authorize, *, preview):
    marker = trace.set(uid())
    started = time.monotonic()
    try:
        return _opening_audio(store, settings, request, authorize, preview=preview)
    except Exception as exc:
        record("opening_failed", target=request.path_params.get("bot_id"), preview=preview,
               error=type(exc).__name__, status=exc.status_code if isinstance(exc, HTTPException) else 500,
               elapsed_ms=int((time.monotonic() - started) * 1000))
        raise
    finally:
        trace.reset(marker)


def _opening_audio(store, settings, request, authorize, *, preview):
    # Both authorizers lock the bot for the short cache transactions. Generation
    # runs outside the transaction so concurrent listeners and Clear can proceed.
    def configuration(db):
        bot = authorize(db)
        revision = db.get(Revision, bot.published_id) if bot.published_id else None
        config = bot.draft if preview else revision.config
        text = config.get("welcome", "").strip()
        rules = speech.instructor_voice(config)
        if not rules["enabled"] or not text:
            raise HTTPException(404, "No spoken opening is available.")
        org = db.get(Organization, bot.org_id)
        persona = rules["persona"]
        selection = None
        tts = None
        if rules["model"]:
            selection = voice_pilots.selected(config, org, settings, db.get(User, bot.owner_id), bot)
            voice = [selection[0], persona]
        else:
            if rules["speak"] != "service":
                raise HTTPException(403, "This AskLit uses the browser to read its opening.")
            tts = speech.persona_settings(speech.with_providers(settings, rules), persona)
            speech.check_paid(org, tts, "speak")
            if len(text) > speech.max_speech_chars(tts):
                raise HTTPException(422, "This opening is too long for the selected voice.")
            voice = [*speech.speech_event_names(tts, "speak"), tts.speech_voice, tts.speech_base_url, tts.speech_region]
        signature = digest(json.dumps([text, voice]))
        return bot, revision, org, text, persona, selection, tts, signature

    generation = uid()
    with store.transaction() as db:
        bot, revision, org, text, persona, selection, tts, signature = configuration(db)
        bot_id = bot.id
        key = (bot_id, signature)
        media_type = "audio/wav" if selection else "audio/mpeg"
        headers = {"Cache-Control": "no-store"}
        row = db.get(VoiceOpening, key)
        if row and row.audio is not None:
            return Response(row.audio, media_type=media_type, headers=headers)
        now = time.time()
        if row and now - row.started < 180:
            return Response(status_code=202, headers={**headers, "Retry-After": "1"})
        if row is None:
            row = VoiceOpening(bot_id=bot_id, signature=signature, text_hash=digest(text))
            db.add(row)
        row.generation, row.started = generation, now
        # Keep the current draft and published openings, including their voices.
        current_texts = [digest(c.get("welcome", "").strip()) for c in
                         [bot.draft, revision.config if revision else {}]]
        db.execute(delete(VoiceOpening).where(VoiceOpening.bot_id == bot_id, VoiceOpening.text_hash.not_in(current_texts)))
        speech.reserve_speech(db, org, "opening:" + bot_id, request, settings)
        if selection:
            reserve_calls(db, org.id, settings, audience="authoring" if preview else "public")
        else:
            cost = speech.speech_cost(tts, "speak", text)
            event = speech.record_speech_event(db, tts, org.id, bot, "speak", cost)
    try:
        if selection:
            messages = [{"role": "system", "content": "Read the supplied opening message aloud verbatim. "
                         "Speak only its words. Preserve the language, including questions, without answering them."},
                        {"role": "user", "content": text}]
            with meter(store, bot, "preview" if preview else "public_chat"):
                result = voice_pilots.answer(settings, selection, messages, persona)
            audio = base64.b64decode(result["voice_audio"], validate=True)
        else:
            started = time.monotonic()
            try:
                audio = speech.provider_request(tts, "speak", text)
            except Exception:
                speech.finish_speech_event(store, event, "failed", cost, time.monotonic() - started)
                raise
            speech.finish_speech_event(store, event, "succeeded", cost, time.monotonic() - started)
        with store.transaction() as db:
            *_, current_signature = configuration(db)
            row = db.get(VoiceOpening, key)
            if current_signature != signature or row is None or row.generation != generation:
                raise HTTPException(409, "The opening or its cache changed. Start voice again.")
            row.audio = audio
        return Response(audio, media_type=media_type, headers=headers)
    except Exception:
        with store.transaction() as db:
            db.execute(delete(VoiceOpening).where(VoiceOpening.bot_id == bot_id, VoiceOpening.signature == signature,
                                                 VoiceOpening.generation == generation))
        raise
