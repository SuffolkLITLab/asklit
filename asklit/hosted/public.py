"""Public metadata is read-only. Conversation creation and inference require POST."""

import hashlib
import json
import hmac
import secrets
import time

from fastapi import APIRouter, BackgroundTasks, WebSocket, HTTPException, Request, UploadFile, File
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select

from .models import User, Attachment, Bot, Organization, Conversation, RateBucket, Revision, Turn
from .runtime import public_profiles, selected_documents
from .schemas import AccessRequest, Message, StartChat, TranscriptExport
from .participant_feedback import (topic_details_for, feedback, latest_feedback, participant_feedback_enabled,
                                   feedback_view, pending_feedback, UNAVAILABLE)
from .rules import ScreenInput, has_active_checks, rule_cards
from .screening import screen
from .chat_tools import ChatTools
from .tool_registry import selected_tools
from .access import (
    access_attempt,
    conversation_allowed,
    issue_access,
    public_path,
    require_access,
)
from .security import digest, reserve_calls, token
from . import voice_pilots
from .voice_openings import opening_audio
from .voice_stream import voice_response
from .live_microphone import live_socket, require_live_model
from .speech import reserve_speech, voice_policy, instructor_voice, add_public_speech_routes
from .usage import meter
from .voice_diagnostics import BrowserFailure, record
from .uploads import (MAX_BYTES, MAX_CHARS, MAX_FILES, convert_upload, filename_for, reserve_upload, upload_metadata)


def public_bot(db, bot_id, *, lock=False):
    bot = db.get(Bot, bot_id, with_for_update=lock or None)
    if not bot or bot.archived or not bot.published_id or db.get(Organization, bot.org_id).archived:
        raise HTTPException(404, "This assistant is not published.")
    return bot


def limit_session_creation(db, request, settings, namespace="sessions"):
    # Trust proxy headers only when uvicorn is explicitly configured for a trusted proxy.
    ip = request.client.host if request.client else "unknown"
    bucket = int(time.time() // 3600)
    scope = f"{ip}:{bucket}" if namespace == "sessions" else f"{namespace}:{ip}:{bucket}"
    key = hmac.new(
        settings.secret_key.encode(), scope.encode(), hashlib.sha256
    ).hexdigest()
    if db.bind.dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    db.execute(
        insert(RateBucket)
        .values(key=key, count=0, expires=(bucket + 2) * 3600)
        .on_conflict_do_nothing()
    )
    row = db.scalar(select(RateBucket).where(RateBucket.key == key).with_for_update())
    if row.count >= 30:
        raise HTTPException(429, "Too many new conversations. Try again later.")
    row.count += 1


def public_router(settings, store, runtime):
    router = APIRouter(prefix="/api/public")

    def turn_error(status, code, message):
        return JSONResponse({"detail": message, "code": code}, status_code=status)

    def bot_metadata(db, bot, raw=""):
        locked = False
        try:
            require_access(db, bot, raw, settings)
        except HTTPException:
            locked = True
        organization = db.get(Organization, bot.org_id)
        common = {
            "id": bot.id,
            "instructor_notes_available": bool(bot.instructor_notes and bot.instructor_password_hash),
            "organization": {"name": organization.name, "slug": organization.slug},
            "access_mode": bot.access_mode,
            "locked": locked,
            "url": settings.base_url + public_path(db, bot),
            "retention_days": settings.retention_days,
        }
        if locked:
            return {
                **common,
                "title": "Protected AskLit",
                "welcome": "",
                "footer": "",
                "profiles": [],
            }
        config = db.get(Revision, bot.published_id).config
        download = bool(config.get("transcript_download_enabled"))
        return {
            **common,
            **({"transcript_download_enabled": True} if download else {}),
            **({"participant_feedback_enabled": True} if participant_feedback_enabled(config) else {}),
            "uploads": upload_metadata(config),
            "rule_checks": rule_cards(config, selected_tools(config, settings, bot.org_id, organization).values()),
            "rule_snapshot": bot.published_id,
            "voice": voice_policy(db.get(Organization, bot.org_id), settings, instructor_voice(config), db.get(User, bot.owner_id), bot),
            "title": config["title"],
            "welcome": config["welcome"],
            "student_instructions": config.get("student_instructions", ""),
            "show_citations": config.get("show_citations", True),
            "footer": config["footer"],
            "profiles": [
                {
                    "key": p["key"],
                    "label": p["label"],
                    "conversation_starters": p["conversation_starters"],
                    **({"details": topic_details_for(config, p["key"])} if topic_details_for(config, p["key"]) else {}),
                }
                for p in public_profiles(config)
            ],
        }

    def visible_result(db, bot_id, result):
        # Current publication can hide reference text even for old/retried turns.
        bot = public_bot(db, bot_id)
        config = db.get(Revision, bot.published_id).config
        if "participant_feedback" in result:
            result = {**result, "participant_feedback": feedback_view(result["participant_feedback"])}
        return result if config.get("show_citations", True) else {**result, "sources": []}

    @router.post("/bots/{bot_id}/instructor-notes")
    def instructor_notes(bot_id: str, body: AccessRequest, request: Request):
        from .local_accounts import reserve_login, password_matches, DUMMY_HASH
        reserve_login(store, request, settings, bot_id, instructor=True)
        with store.transaction() as db:
            bot = public_bot(db, bot_id)
            observed = bot.instructor_password_hash
        valid = password_matches(body.password, observed or DUMMY_HASH)
        with store.transaction() as db:
            bot = public_bot(db, bot_id)
            if not valid or not observed or bot.instructor_password_hash != observed:
                raise HTTPException(403, "Incorrect instructor password or instructor access is disabled.")
            return JSONResponse({'notes': bot.instructor_notes}, headers={'Cache-Control': 'no-store'})

    @router.get("/bots/{bot_id}")
    def metadata(bot_id: str, request: Request):
        with store.transaction() as db:
            bot = public_bot(db, bot_id)
            return bot_metadata(
                db,
                bot,
                request.headers.get("authorization", "").removeprefix("Bearer "),
            )

    @router.post("/bots/{bot_id}/rule-check")
    def check_rule(bot_id: str, body: ScreenInput, request: Request):
        def authorize(db):
            bot = public_bot(db, bot_id)
            raw = request.headers.get("authorization", "").removeprefix("Bearer ")
            require_access(db, bot, raw, settings)
            return bot, db.get(Revision, bot.published_id).config, bot.published_id

        return screen(
            store, settings, runtime, body, authorize, audience="public",
            throttle=lambda db: limit_session_creation(db, request, settings, namespace="rule-suggestions"),
        )

    @router.post("/bots/{bot_id}/access")
    def access(bot_id: str, body: AccessRequest, request: Request):
        with store.transaction() as db:
            bot = public_bot(db, bot_id)
            if bot.access_mode == "password" and not access_attempt(db, request, settings):
                raise HTTPException(429, "Too many access attempts. Try again later.")
            try:
                raw = issue_access(db, bot, request, body.password, settings)
            except HTTPException as exc:
                if bot.access_mode == "password" and exc.status_code == 403:
                    access_attempt(db, request, settings, failed=True)
                    return JSONResponse({"detail": exc.detail}, status_code=403)
                raise
            db.flush()
            return {"token": raw, "metadata": bot_metadata(db, bot, raw)}

    @router.post("/bots/{bot_id}/voice/diagnostics")
    def voice_diagnostic(bot_id: str, body: BrowserFailure, request: Request):
        with store.transaction() as db:
            bot = public_bot(db, bot_id)
            require_access(db, bot, request.headers.get("authorization", "").removeprefix("Bearer "), settings)
            limit_session_creation(db, request, settings, namespace="voice-diagnostics")
        return {"diagnostic_id": record("browser_failure", target=bot_id, preview=False,
                                       stage=body.stage, error=body.error)}

    @router.post("/bots/{bot_id}/voice/opening")
    def opening(bot_id: str, request: Request):
        def authorize(db):
            bot = public_bot(db, bot_id, lock=True)
            require_access(db, bot, request.headers.get("authorization", "").removeprefix("Bearer "), settings)
            return bot
        return opening_audio(store, settings, request, authorize, preview=False)

    @router.post("/bots/{bot_id}/conversations")
    def start(bot_id: str, body: StartChat, request: Request):
        raw = token()
        with store.transaction() as db:
            bot = public_bot(db, bot_id)
            grant = require_access(db, bot, body.access_token, settings)
            revision = db.get(Revision, bot.published_id)
            visible = public_profiles(revision.config)
            selected = body.profile or visible[0]["key"]
            if not any(p["key"] == selected for p in visible):
                raise HTTPException(404, "Prompt not found.")
            limit_session_creation(db, request, settings)
            conversation = Conversation(
                bot_id=bot.id,
                revision_id=revision.id,
                profile=selected,
                access_version=bot.access_version,
                access_grant=grant.token_hash if grant else None,
                token_hash=digest(raw),
                expires=time.time() + settings.retention_days * 86400,
            )
            db.add(conversation)
            db.flush()
            return {"id": conversation.id, "token": raw, "revision_id": revision.id}

    def authorized_conversation(db, conversation_id, request, require_published=True):
        conversation = db.scalar(
            select(Conversation)
            .where(Conversation.id == conversation_id)
            .with_for_update()
        )
        bearer = request.headers.get("authorization", "")
        raw = bearer[7:] if bearer.startswith("Bearer ") else ""
        if (
            not conversation
            or not raw
            or not secrets.compare_digest(conversation.token_hash, digest(raw))
            or conversation.expires <= time.time()
        ):
            raise HTTPException(404, "Conversation not found or expired.")
        if require_published:
            bot = public_bot(db, conversation.bot_id)
            if not conversation_allowed(db, bot, conversation, settings):
                raise HTTPException(
                    403, "Access has changed. Unlock this AskLit again."
                )
        return conversation

    @router.get("/conversations/{conversation_id}/history")
    def history(conversation_id: str, request: Request, full: bool = False):
        with store.transaction() as db:
            conversation = authorized_conversation(db, conversation_id, request)
            revision = db.get(Revision, conversation.revision_id)
            download = revision.config.get("transcript_download_enabled", False)
            bot = public_bot(db, conversation.bot_id)
            show_sources = db.get(Revision, bot.published_id).config.get("show_citations", True)
            return JSONResponse(
                {
                    "bot_id": conversation.bot_id,
                    **({"profile": conversation.profile, "transcript_download_enabled": download,
                        "pending": conversation.busy_until > time.time(),
                        "expires": conversation.expires} if download or full else {}),
                    **({"participant_feedback": latest_feedback(conversation.messages)} if participant_feedback_enabled(revision.config) else {}),
                    "messages": [
                        {"role": m["role"], "content": m["content"],
                         **({"sources": m.get("sources", []) if show_sources else []} if download or full else {}),
                         **({k: m[k] for k in ("tool_title", "tool_links", "tool_used", "guided_check_started")
                             if k in m} if full else {})}
                        for m in conversation.messages
                        if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str)
                    ],
                },
                headers={"Cache-Control": "no-store"},
            )

    @router.post("/conversations/{conversation_id}/transcript-pdf")
    def transcript_pdf(conversation_id: str, body: TranscriptExport, request: Request):
        from .transcript_pdf import build_transcript_pdf_bytes
        with store.transaction() as db:
            conversation = authorized_conversation(db, conversation_id, request)
            revision = db.get(Revision, conversation.revision_id)
            config = revision.config
            if conversation.busy_until > time.time():
                raise HTTPException(409, "Wait for the current reply before downloading.")
            bot = public_bot(db, conversation.bot_id)
            show_sources = db.get(Revision, bot.published_id).config.get("show_citations", True)
            messages = [
                {**m, "sources": m.get("sources", []) if show_sources else [],
                 "content": ("Guided check started. Interactive results not shared in chat are separate."
                             if m.get("guided_check_started") else m["content"])}
                for m in conversation.messages
                if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str)
            ]
            if len(messages) < 2:
                raise HTTPException(409, "Complete a discussion exchange before downloading.")
            profile = next(p for p in config["profiles"] if p["key"] == conversation.profile)
            title = config["title"] + " — " + profile["label"]
            organization_name = db.get(Organization, bot.org_id).name
            bot_id = bot.id
            status = latest_feedback(messages) if participant_feedback_enabled(config) else None
            filename = "transcript-" + conversation.profile + ".pdf"
        # Generate outside the DB transaction, from a copy of the same saved snapshot.
        pdf = build_transcript_pdf_bytes(title, messages, status, body.student_name, organization_name, bot_id)
        return Response(pdf, media_type="application/pdf", headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
        })

    @router.delete("/conversations/{conversation_id}")
    def forget(conversation_id: str, request: Request):
        with store.transaction() as db:
            conversation = authorized_conversation(
                db, conversation_id, request, require_published=False
            )
            if conversation.busy_until > time.time():
                raise HTTPException(
                    409,
                    "Wait for the current answer before clearing this conversation.",
                )
            from sqlalchemy import delete

            db.execute(delete(Turn).where(Turn.conversation_id == conversation_id))
            db.delete(conversation)
        return {"deleted": True}

    def attachments_for(db, conversation_id):
        return list(db.scalars(select(Attachment).where(
            Attachment.conversation_id == conversation_id
        ).order_by(Attachment.created, Attachment.id)))

    def attachment_view(item):
        return {"id": item.id, "filename": item.filename, "size": item.size, "characters": len(item.text)}

    @router.get("/conversations/{conversation_id}/attachments")
    def list_attachments(conversation_id: str, request: Request):
        with store.transaction() as db:
            authorized_conversation(db, conversation_id, request)
            return [attachment_view(a) for a in attachments_for(db, conversation_id)]

    @router.post("/conversations/{conversation_id}/attachments")
    def upload_attachment(conversation_id: str, request: Request, file: UploadFile = File(...)):
        lease = "upload-" + token()
        with store.transaction() as db:
            conv = authorized_conversation(db, conversation_id, request)
            config = db.get(Revision, conv.revision_id).config
            if not config.get("uploads_enabled", False):
                raise HTTPException(422, "File uploads are disabled for this AskLit.")
            if conv.busy_until > time.time():
                raise HTTPException(409, "Wait for the current request before uploading.")
            existing = attachments_for(db, conv.id)
            if len(existing) >= MAX_FILES:
                raise HTTPException(422, "A conversation can have up to three attached files.")
            remaining = MAX_CHARS - sum(len(a.text) for a in existing)
            if remaining <= 0:
                raise HTTPException(422, "This conversation has reached its attachment text limit.")
            reserve_upload(db, request, settings, db.get(Bot, conv.bot_id).org_id, conv.id)
            conv.active_request, conv.busy_until = lease, time.time() + 60
        try:
            filename = filename_for(file.filename)
            data = file.file.read(MAX_BYTES + 1)
            converted = convert_upload(data, filename, max_chars=remaining)
            with store.transaction() as db:
                conv = authorized_conversation(db, conversation_id, request)
                if conv.active_request != lease or conv.busy_until <= time.time():
                    raise HTTPException(409, "This upload expired. Try again.")
                item = Attachment(conversation_id=conv.id, filename=filename,
                                  text=converted["text"], size=len(data))
                db.add(item)
                db.flush()
                conv.busy_until = 0
                return attachment_view(item)
        finally:
            with store.transaction() as db:
                conv = db.scalar(select(Conversation).where(Conversation.id == conversation_id).with_for_update())
                if conv and conv.active_request == lease:
                    conv.busy_until = 0

    @router.delete("/conversations/{conversation_id}/attachments/{attachment_id}")
    def remove_attachment(conversation_id: str, attachment_id: str, request: Request):
        with store.transaction() as db:
            conv = authorized_conversation(db, conversation_id, request)
            if conv.busy_until > time.time():
                raise HTTPException(409, "Wait for the current request before removing a file.")
            item = db.get(Attachment, attachment_id)
            if not item or item.conversation_id != conv.id:
                raise HTTPException(404, "Attachment not found.")
            db.delete(item)
        return {"deleted": True}

    @router.post("/conversations/{conversation_id}/messages")
    def message(conversation_id: str, body: Message, request: Request, background_tasks: BackgroundTasks):
        return answer_message(conversation_id, body, request, background_tasks=background_tasks)

    @router.websocket("/conversations/{conversation_id}/messages/live")
    async def live_message(conversation_id: str, socket: WebSocket):
        await live_socket(socket, settings, Message, answer_message, conversation_id)

    def answer_message(conversation_id, body, request, microphone=None, background_tasks=None):
        with store.transaction() as db:
            conversation = authorized_conversation(db, conversation_id, request)
            attachments = attachments_for(db, conversation.id)
            turn_input = "live:" + body.request_id if microphone else body.voice_input or body.message
            input_hash = digest(turn_input + (json.dumps([a.id for a in attachments]) if attachments else ""))
            snapshot = None
            if body.context is not None:
                if body.voice:
                    raise HTTPException(422, "Interview context requires text chat.")
                snapshot = body.context.model_dump(exclude_defaults=True)
                input_hash = digest("context:" + input_hash + json.dumps(snapshot, sort_keys=True))
            if body.voice:
                input_hash = digest("voice:" + input_hash)
            if body.paused_rule:
                input_hash = digest("paused:" + body.paused_rule + ":" + input_hash)
            previous = db.get(Turn, (conversation.id, body.request_id))
            if previous:
                if previous.input_hash != input_hash:
                    return turn_error(
                        409,
                        "request_conflict",
                        "This request ID belongs to a different message.",
                    )
                if previous.status == "succeeded":
                    return visible_result(db, conversation.bot_id, previous.result)
                if (
                    previous.status == "failed"
                    or conversation.busy_until <= time.time()
                    or conversation.active_request != body.request_id
                ):
                    previous.status = "failed"
                    return turn_error(
                        410,
                        "turn_failed",
                        "The previous attempt failed or timed out. Send again to start a new attempt.",
                    )
                return turn_error(
                    409,
                    "turn_pending",
                    "This answer is still in progress. Try again shortly to retrieve it.",
                )
            if conversation.busy_until > time.time():
                return turn_error(
                    409, "conversation_busy", "An answer is already in progress."
                )
            if conversation.turns >= 12:
                return turn_error(
                    429, "turn_limit", "This conversation has reached its 12-question limit."
                )
            bot = public_bot(db, conversation.bot_id)
            revision = db.get(Revision, conversation.revision_id)
            current_config = db.get(Revision, bot.published_id).config
            config = {**revision.config, "show_citations": current_config.get("show_citations", True)}
            docs = selected_documents(db, bot.id, revision.document_ids)
            download = bool(config.get("transcript_download_enabled"))
            if download and (body.voice or body.context is not None or body.paused_rule or attachments):
                raise HTTPException(422, "Separate topic discussions support ordinary text chat only.")
            voice_model = None
            if body.voice:
                org = db.get(Organization, bot.org_id)
                try:
                    voice_model = voice_pilots.selected(current_config, org, settings, db.get(User, bot.owner_id), bot)
                except HTTPException as exc:
                    return turn_error(exc.status_code, "voice_unavailable", exc.detail)
                require_live_model(microphone, voice_model)
                config["voice_persona"] = current_config.get("voice_persona", "neutral")
            chat_tools = None
            if not body.voice and has_active_checks(config):
                def authorize_tool(db):
                    conv = authorized_conversation(db, conversation_id, request)
                    if conv.active_request != body.request_id or conv.busy_until <= time.time():
                        raise HTTPException(410, "This turn has expired.")
                    current = public_bot(db, conv.bot_id)
                    return current, db.get(Revision, current.published_id).config, current.published_id

                chat_tools = ChatTools(
                    store, settings, bot, db.get(Organization, bot.org_id), config, revision.id, authorize_tool,
                    question=body.message, attachments=attachments, paused_rule=body.paused_rule,
                    throttle=lambda db: limit_session_creation(db, request, settings, namespace="rule-suggestions"),
                )
            feedback_requested = (background_tasks is not None and participant_feedback_enabled(config)
                                  and not body.voice and not (chat_tools and chat_tools.direct))
            if not chat_tools or not chat_tools.direct:
                reserve_calls(db, bot.org_id, settings, audience="public")
            if body.voice:
                reserve_speech(db, org, "chat:" + conversation.id, request, settings)
            conversation.turns += 1
            conversation.busy_until = time.time() + 180
            conversation.active_request = body.request_id
            db.add(
                Turn(
                    conversation_id=conversation.id,
                    request_id=body.request_id,
                    input_hash=input_hash,
                )
            )
            history = conversation.messages
            profile = conversation.profile

        def check_audio_access():
            with store.transaction() as db:
                conv = authorized_conversation(db, conversation_id, request)
                if conv.active_request != body.request_id or conv.busy_until <= time.time():
                    raise HTTPException(410, "This voice turn has expired.")
                current = public_bot(db, conv.bot_id)
                latest = db.get(Revision, current.published_id).config
                if voice_pilots.selected(latest, db.get(Organization, current.org_id), settings,
                                         db.get(User, current.owner_id), current) != voice_model:
                    raise HTTPException(403, "Voice settings changed. Send a new message.")

        def finish(on_audio=None):
            try:
                extra = {"attachments": [{"filename": a.filename, "text": a.text} for a in attachments]} if attachments else {}
                if body.voice:
                    extra["voice_model"] = voice_model
                    extra["voice_input"] = microphone or body.voice_input
                    if on_audio:
                        extra["on_audio"] = on_audio
                if snapshot:
                    extra["chat_context"] = snapshot
                if chat_tools:
                    extra["chat_tools"] = chat_tools
                with meter(store, bot, "public_chat"):
                    result = runtime.answer(config, docs, body.message, profile, history, **extra)
                    if feedback_requested and not (result.get("guided_check") or result.get("tool_picker")):
                        result["participant_feedback"] = pending_feedback()
            except Exception as exc:
                with store.transaction() as db:
                    conv = db.scalar(
                        select(Conversation)
                        .where(Conversation.id == conversation_id)
                        .with_for_update()
                    )
                    turn = db.get(Turn, (conversation_id, body.request_id))
                    if turn:
                        turn.status = "failed"
                    if conv and conv.active_request == body.request_id:
                        conv.busy_until = 0
                        if getattr(exc, "code", None) == "speech_allowance_reached":
                            conv.turns -= 1  # The denied voice request can continue as browser text.
                from .budget import BillingError
                if isinstance(exc, BillingError) or ((body.voice or chat_tools) and isinstance(exc, HTTPException)):
                    raise exc
                raise HTTPException(
                    502,
                    "The assistant could not answer. Please try again with a new request.",
                ) from None
            with store.transaction() as db:
                conv = db.scalar(
                    select(Conversation)
                    .where(Conversation.id == conversation_id)
                    .with_for_update()
                )
                turn = db.get(Turn, (conversation_id, body.request_id))
                if not conv or not turn:
                    return turn_error(
                        410, "turn_failed", "This conversation has been cleared."
                    )
                current_bot = db.get(Bot, conv.bot_id)
                active = (
                    current_bot
                    and not current_bot.archived
                    and not db.get(Organization, current_bot.org_id).archived
                    and current_bot.published_id
                    and conversation_allowed(db, current_bot, conv, settings)
                )
                owns_lease = conv.active_request == body.request_id
                if (
                    not active
                    or conv.expires <= time.time()
                    or conv.busy_until <= time.time()
                    or not owns_lease
                ):
                    turn.status = "failed"
                    if owns_lease:
                        conv.busy_until = 0
                    # Returning instead of raising commits the terminal status and releases
                    # the lease even if the assistant was unpublished during inference.
                    return turn_error(
                        410 if active else 404,
                        "turn_failed",
                        "The answer expired or the assistant is no longer published. Start a new attempt.",
                    )
                if body.voice:
                    latest = db.get(Revision, current_bot.published_id).config
                    try:
                        still_allowed = voice_pilots.selected(
                            latest, db.get(Organization, current_bot.org_id), settings,
                            db.get(User, current_bot.owner_id), current_bot,
                        ) == voice_model
                    except HTTPException:
                        still_allowed = False
                    if not still_allowed:
                        turn.status = "failed"
                        conv.busy_until = 0
                        return turn_error(403, "voice_disabled", "Voice settings changed. Send a new message.")
                conv.messages = list(conv.messages) + [
                    {"role": "user", "content": result.get("voice_question") or body.message},
                    {"role": "assistant", "content": result["answer"],
                     **({"participant_feedback": result["participant_feedback"]} if "participant_feedback" in result else {}),
                     **({"sources": result["sources"]} if not body.voice and config.get("show_citations", True) and result.get("sources") else {}),
                     **{k: result[k] for k in ("tool_title", "tool_links", "tool_used") if k in result},
                     **({"guided_check_started": True} if result.get("guided_check") or result.get("tool_picker") else {})},
                ]
                conv.busy_until = 0
                turn.status, turn.result = "succeeded", {k: v for k, v in result.items() if k != "voice_audio"}
                if result.get("participant_feedback", {}).get("pending"):
                    # The core reply now commits with its own lease and quota. The
                    # optional evaluation runs after the HTTP response is sent.
                    background_tasks.add_task(finish_feedback, len(history) + 1)
                return visible_result(db, conv.bot_id, result)

        def finish_feedback(index):
            # Re-check authorization and reserve a model call only if the
            # completed turn still exists. A missing allowance is advisory only.
            def active_turn(db):
                conv = authorized_conversation(db, conversation_id, request)
                turn = db.get(Turn, (conversation_id, body.request_id))
                if (not turn or turn.status != "succeeded" or index >= len(conv.messages)
                        or not turn.result.get("participant_feedback", {}).get("pending")):
                    return None, None
                return conv, turn

            outcome = dict(UNAVAILABLE)
            try:
                with store.transaction() as db:
                    conv, turn = active_turn(db)
                    if not turn:
                        return
                    if not feedback_view(turn.result["participant_feedback"]).get("pending"):
                        raise HTTPException(410, "Advisory feedback expired.")
                    reserve_calls(db, bot.org_id, settings, audience="public")
                with meter(store, bot, "public_chat"):
                    outcome = feedback(runtime, config, profile, history, body.message)
            except HTTPException:
                # No allowance, expired access, or no longer published.
                pass
            except Exception:
                # Advisory work must not turn a successful reply into an error.
                pass

            try:
                with store.transaction() as db:
                    conv, turn = active_turn(db)
                    if not turn:
                        return
                    # A newer turn may already exist. Update the original turn
                    # by its fixed index, never overwrite the newer history.
                    updated = list(conv.messages)
                    updated[index] = {**updated[index], "participant_feedback": outcome}
                    conv.messages = updated
                    turn.result = {**turn.result, "participant_feedback": outcome}
            except Exception:
                # Cleared/revoked or interrupted; expiry presents unavailable.
                return

        if microphone is not None:
            microphone.check_access = check_audio_access
        return voice_response(request, voice_model, finish, check_audio_access)

    add_public_speech_routes(router, settings, store, authorized_conversation)
    return router
