"""Author-controlled links/access and administrator-controlled organization rules."""

import re
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from .contributors import DEFAULT_ID
from .access import ensure_links, hash_password, password_lookup, public_path
from .models import BotAlias, Organization, OrganizationAlias, PasswordKey
from .schemas import BotSharing, NewPassword, OrganizationSharing, PasswordState
from . import voice_pilots
from .schemas import VoicePilotPolicy
from .models import User
from .voice_keys import pilot_admin
from .speech import voice_policy, speech_configured, bot_voice_rules, available_providers, with_providers
from .security import accessible_bot, audit, login_session, membership


def set_gallery(db, org, body):
    org_id = org.id
    if (body.slug == 'contributed') != (org.id == DEFAULT_ID):
        raise HTTPException(422, 'The default workspace uses the contributed prefix.')
    if re.fullmatch(r"org-[a-f0-9]{32}", body.slug) and body.slug != "org-" + org_id:
        raise HTTPException(422, "Choose a name outside the reserved org-ID format.")
    if body.slug in {"api", "auth", "static", "gallery", "health", "docs", "redoc", "openapi", "o", "a", "privacy", "terms"}:
        raise HTTPException(422, "That organization prefix is reserved.")
    alias = db.get(OrganizationAlias, body.slug)
    if alias and alias.org_id != org_id:
        raise HTTPException(
            409, "That organization link is already in use."
        )
    if not alias:
        db.add(OrganizationAlias(slug=body.slug, org_id=org_id))
    org.slug = body.slug
    org.gallery_enabled = body.gallery_enabled
    if body.name is not None:
        org.gallery_name = body.name.strip()


def sharing_router(settings, store):
    router = APIRouter(prefix="/api")

    def org_view(org):
        slug = org.slug or "org-" + org.id
        return {
            "slug": slug,
            "name": org.gallery_name or org.name,
            "accepts_requests": org.accepts_requests,
            "gallery_enabled": org.gallery_enabled,
            "paid_voice_enabled": org.paid_voice_enabled,
            "paid_voice_daily_calls": org.paid_voice_daily_calls,
            "speech_configured": voice_pilots.hosted_voice_configured(settings),
            "allowed_domains": org.allowed_domains,
            "microsoft_tenants": org.microsoft_tenants,
            "gallery_url": settings.base_url + "/" + slug,
        }

    def bot_view(db, bot):
        org = db.get(Organization, bot.org_id)
        return {
            "slug": bot.slug or "asklit-" + bot.id,
            "access_mode": bot.access_mode,
            "url": settings.base_url + public_path(db, bot),
            "organization": org_view(org),
        }

    @router.get("/organizations/{org_id}/sharing")
    def get_org(org_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request)
            membership(db, org_id, session.user_id, True)
            return org_view(db.get(Organization, org_id))

    @router.put("/organizations/{org_id}/sharing")
    def put_org(org_id: str, body: OrganizationSharing, request: Request):
        domains = sorted(
            set(d.strip().lower().rstrip(".") for d in body.allowed_domains)
        )
        if any(
            len(d) > 253
            or not re.fullmatch(
                r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+",
                d,
            )
            for d in domains
        ):
            raise HTTPException(
                422, "Enter domains such as school.edu, without @, wildcards or URLs."
            )
        try:
            tenants = sorted(set(str(UUID(t)) for t in body.microsoft_tenants))
        except ValueError:
            raise HTTPException(422, "Microsoft tenant IDs must be UUIDs.") from None
        try:
            with store.transaction() as db:
                session = login_session(db, request, True)
                membership(db, org_id, session.user_id, True)
                org = db.scalar(
                    select(Organization)
                    .where(Organization.id == org_id)
                    .with_for_update()
                )
                set_gallery(db, org, body)
                if "accepts_requests" in body.model_fields_set:
                    org.accepts_requests = body.accepts_requests
                if body.paid_voice_enabled and not org.paid_voice_enabled and not voice_pilots.hosted_voice_configured(settings):
                    raise HTTPException(422, "The operator must configure paid speech services first.")
                if "paid_voice_enabled" in body.model_fields_set:
                    org.paid_voice_enabled = body.paid_voice_enabled
                if "paid_voice_daily_calls" in body.model_fields_set:
                    org.paid_voice_daily_calls = body.paid_voice_daily_calls
                org.allowed_domains = domains
                org.microsoft_tenants = tenants
                audit(db, session.user_id, org_id, "organization.sharing", org_id)
                return org_view(org)
        except IntegrityError:
            raise HTTPException(
                409, "That organization link is already in use."
            ) from None

    @router.get("/organizations/{org_id}/voice-pilots")
    def get_voice_pilots(org_id: str, request: Request):
        with store.transaction() as db:
            _, org = pilot_admin(db, org_id, request)
            return {"disabled_voice_pilots": org.disabled_voice_pilots, "organization_voice_billing": org.organization_voice_billing}

    @router.put("/organizations/{org_id}/voice-pilots")
    def put_voice_pilots(org_id: str, body: VoicePilotPolicy, request: Request):
        with store.transaction() as db:
            session, org = pilot_admin(db, org_id, request, True)
            org.disabled_voice_pilots = sorted(body.disabled_voice_pilots)
            if "organization_voice_billing" in body.model_fields_set:
                org.organization_voice_billing = body.organization_voice_billing
            audit(db, session.user_id, org.id, "organization.voice_pilots", org.id)
            return {"disabled_voice_pilots": org.disabled_voice_pilots, "organization_voice_billing": org.organization_voice_billing}

    @router.get("/bots/{bot_id}/sharing")
    def get_bot(bot_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request)
            return bot_view(db, accessible_bot(db, bot_id, session.user_id))

    @router.get("/bots/{bot_id}/voice")
    def bot_voice(bot_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request)
            bot = accessible_bot(db, bot_id, session.user_id, allow_operator=True)
            # Authors can try every option; the draft persona shows how participants will hear it.
            rules = bot_voice_rules(db, bot, published=False)
            org = db.get(Organization, bot.org_id)
            owner = db.get(User, bot.owner_id)
            choices = {source: voice_pilots.available(org, settings, source, owner) for source in ("default", "organization", "creator")}
            if session.user_id != bot.owner_id:
                choices["creator"] = [m for m in choices["creator"] if m in bot.creator_voice_grants]
            return {**voice_policy(org, settings, rules, owner, bot),
                    "paid_voice_enabled": bool(org.paid_voice_enabled),
                    "pilot_choices": choices, "organization_voice_billing": org.organization_voice_billing,
                    "persona": rules["persona"], "providers": available_providers(settings)}

    @router.put("/bots/{bot_id}/sharing")
    def put_bot(bot_id: str, body: BotSharing, request: Request):
        try:
            with store.transaction() as db:
                session = login_session(db, request, True)
                bot = accessible_bot(db, bot_id, session.user_id, True)
                if re.fullmatch(r"asklit-[a-f0-9]{32}", body.slug) and body.slug != "asklit-" + bot.id:
                    raise HTTPException(422, "Choose a name outside the reserved asklit-ID format.")
                if bot.org_id == DEFAULT_ID and body.access_mode == "organization":
                    raise HTTPException(422, "Join an organization to use organization-only access.")
                ensure_links(db, bot)
                alias = db.get(BotAlias, (bot.org_id, body.slug))
                if alias and alias.bot_id != bot.id:
                    raise HTTPException(
                        409, "That link is already in use in this organization."
                    )
                if not alias:
                    db.add(BotAlias(org_id=bot.org_id, slug=body.slug, bot_id=bot.id))
                bot.slug = body.slug
                if bot.access_mode != body.access_mode:
                    bot.access_version += 1
                    bot.access_mode = body.access_mode
                audit(db, session.user_id, bot.org_id, "bot.sharing", bot.id)
                return bot_view(db, bot)
        except IntegrityError:
            raise HTTPException(
                409, "That link is already in use in this organization."
            ) from None

    @router.get("/bots/{bot_id}/passwords")
    def passwords(bot_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request)
            accessible_bot(db, bot_id, session.user_id)
            return [
                {"id": k.id, "label": k.label, "enabled": k.enabled}
                for k in db.scalars(
                    select(PasswordKey)
                    .where(PasswordKey.bot_id == bot_id)
                    .order_by(PasswordKey.label, PasswordKey.id)
                )
            ]

    @router.post("/bots/{bot_id}/passwords")
    def add_password(bot_id: str, body: NewPassword, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id, True)
            lookup = password_lookup(body.password, settings)
            if db.scalar(
                select(PasswordKey).where(
                    PasswordKey.bot_id == bot_id, PasswordKey.lookup == lookup
                )
            ):
                raise HTTPException(
                    409,
                    "This password already exists for this AskLit. Enable its existing entry instead.",
                )
            key = PasswordKey(
                bot_id=bot_id,
                label=body.label,
                lookup=lookup,
                password_hash=hash_password(body.password),
            )
            db.add(key)
            db.flush()
            audit(db, session.user_id, bot.org_id, "password.create", key.id)
            return {"id": key.id, "label": key.label, "enabled": key.enabled}

    @router.patch("/bots/{bot_id}/passwords/{key_id}")
    def toggle_password(
        bot_id: str, key_id: str, body: PasswordState, request: Request
    ):
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id, True)
            key = db.get(PasswordKey, key_id)
            if not key or key.bot_id != bot.id:
                raise HTTPException(404)
            if key.enabled != body.enabled:
                key.enabled = body.enabled
                key.version += 1
            audit(
                db,
                session.user_id,
                bot.org_id,
                "password.enable" if body.enabled else "password.disable",
                key.id,
            )
            return {"id": key.id, "label": key.label, "enabled": key.enabled}

    return router
