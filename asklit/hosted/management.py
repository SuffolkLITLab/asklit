"""Authenticated organization and authoring API."""

from .voice_diagnostics import BrowserFailure, record
from .conversation_limits import effective_turn_limit

import copy
import hashlib
import time
from functools import lru_cache, partial
from pathlib import Path

import yaml
from fastapi import APIRouter, WebSocket, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from .usage import meter
from .storage import object_store
from . import voice_pilots
from .voice_openings import opening_audio
from .voice_stream import voice_response
from .live_microphone import live_socket, require_live_model
from .speech import add_preview_speech_routes, reserve_speech
from .contributors import DEFAULT_ID, leave_unused_default
from .access import ensure_links, public_path
from sqlalchemy import delete, func, or_, select
from asklit.experiments import parse_scenario_csv, scenarios_to_csv
from .evaluation import plan, generate, scenario_from_scaffold, scaffold_scenarios

from .models import (
    Audit,
    Bot,
    Document,
    JoinRequest,
    Invitation,
    Identity,
    Job,
    Membership,
    LocalAccount,
    Organization,
    Revision,
    User,
    VoiceOpening,
    uid,
)
from .runtime import MAX_CHUNKS, profile_for, selected_documents, validate_config
from .rules import (
    LIBRARY_LIMIT, DecisionRule, InvalidDraft, RowDraftRequest, RuleDraftRequest, RulePublish, RuleTest, ScreenInput,
    draft_schema, evaluate as evaluate_decision_rule, has_active_checks, rule_cards, suggest_conditions, suggest_rule,
)
from .screening import screen
from .chat_tools import ChatTools
from . import resource_directory
from .built_in_checks import DEADLINE
from .tool_registry import RETIRED_TOOLS, available_tools, granted_tools, may_share_rules, selected_tools
from .schemas import (
    GenerateScenarios,
    ScenarioCSV,
    AcceptInvite,
    BotConfig,
    ConversationLimit,
    ImportWorkspace,
    Invite,
    Name,
    NewBot,
    Preview,
    RenameKnowledgebase,
    Role,
    SaveBot,
    Transfer,
    Version,
)
from .security import (
    accessible_bot,
    audit,
    digest,
    login_session,
    membership,
    reserve_calls,
    token,
)


@lru_cache(maxsize=1)
def rule_examples():
    """Share the same decision tables as the downloadable example workspaces."""
    directory = Path(__file__).resolve().parents[2] / "examples"
    examples = []
    for name in (
        "library-loans.yaml", "ma-93a-multiple-damages.yaml",
        "ma-snap-simple-2026-10.yaml", "ma-snap-feel-2026-10.yaml",
    ):
        workspace = yaml.safe_load((directory / name).read_text(encoding="utf-8"))
        rules = workspace["asklit_workspace"]["app_config"]["hosted_decision_rules"]
        examples.extend(DecisionRule.model_validate(rule).model_dump() for rule in rules)
    return examples


def draft_config(config):
    """Retire the demo in Studio while keeping published revisions intact."""
    if DEADLINE not in config.get("built_in_checks", []):
        return config
    return {**config, "built_in_checks": [key for key in config["built_in_checks"] if key != DEADLINE]}


def bot_view(db, bot, settings):
    config = draft_config(bot.draft)
    org = db.get(Organization, bot.org_id)
    directory = granted_tools(settings, bot.org_id, org).get(resource_directory.KEY)
    return {
        "id": bot.id,
        "org_id": bot.org_id,
        "owner_id": bot.owner_id,
        "title": bot.title,
        "version": bot.version,
        "published_id": bot.published_id,
        "config": config,
        "conversation_turn_limit": effective_turn_limit(org, bot),
        "conversation_turn_ceiling": org.conversation_turn_ceiling,
        "rule_checks": rule_cards(config, selected_tools(config, settings, bot.org_id, org).values()),
        "resource_directory": {
            "tool": directory.summary(),
            "organization": org.name,
            "count": len(org.resource_directory or []),
            "headers": resource_directory.HEADERS,
            "open311": resource_directory.has_open311(org.resource_directory),
            "categories": resource_directory.categories(org.resource_directory or []),
        } if directory else None,
        "supports_tool_grants": not org.archived,
        "available_tools": [tool.summary() for tool in available_tools(settings, bot.org_id, org).values()],
        "instructor_notes": bot.instructor_notes,
        "instructor_shared": bool(bot.instructor_password_hash),
    }


def require_tool_grants(db, config, settings, org_id):
    if set(config.get("registered_tools", [])) - RETIRED_TOOLS - available_tools(settings, org_id, db.get(Organization, org_id)).keys():
        raise HTTPException(403, "Remove tools that are not approved for this organization before saving or publishing.")


def library_admin(member):
    return member.role in {"owner", "admin"}


def granted_library_author(settings, bot, org, member):
    return bot.owner_id == member.user_id and may_share_rules(settings, org, member)


def check_version(bot, version):
    if bot.version != version:
        raise HTTPException(
            409, "This draft changed in another tab. Reload before saving."
        )


def ready_documents(db, bot):
    docs = selected_documents(db, bot.id)
    if any(d.status != "ready" for d in docs):
        raise HTTPException(
            409, "Wait for indexing to finish, or remove failed documents."
        )
    if sum(len(d.chunks) for d in docs) > MAX_CHUNKS:
        raise HTTPException(422, f"A bot can contain at most {MAX_CHUNKS} chunks.")
    if len({d.embedding_model for d in docs}) > 1:
        raise HTTPException(
            422,
            "All sources must use the same embedding model. Reupload sources into a new bot.",
        )
    for p in bot.draft["profiles"]:
        if not p.get("files_enabled", True):
            continue
        available = {d.filename for d in docs if d.knowledgebase == p["knowledgebase"]}
        missing = sorted(set(p["connected_files"]) - available)
        if missing:
            raise HTTPException(
                422,
                f"Some connected files for {p['label']} are missing: {', '.join(missing)}. "
                "Uncheck them in Connected files or upload them again.",
            )
    return docs


def enqueue(db, bot, kind, payload):
    existing = db.scalar(
        select(Job.id).where(
            Job.bot_id == bot.id,
            Job.status.in_(["queued", "running"]),
            Job.kind.in_(["evaluate", "export"]),
        )
    )
    if existing and kind != "index":
        raise HTTPException(
            409, "A task is already running for this bot. Wait for it to finish."
        )
    job = Job(bot_id=bot.id, kind=kind, payload=payload)
    db.add(job)
    db.flush()
    return {"id": job.id, "status": job.status}


def approved_owner(db, settings, user_id):
    if not settings.approval_required: return
    owner = db.scalar(select(User).where(User.id == user_id).with_for_update(read=True))
    if not owner or not owner.author_approved:
        raise HTTPException(403, "The author needs hosting approval.")


def publication_bot(db, settings, bot_id, user_id, *, allow_operator=False):
    snapshot = accessible_bot(db, bot_id, user_id, allow_operator=allow_operator)
    owner_id = snapshot.owner_id
    # Same lock order as suspension: owner, then bot.
    approved_owner(db, settings, owner_id)
    bot = accessible_bot(db, bot_id, user_id, True, allow_operator=allow_operator)
    if bot.owner_id != owner_id:
        raise HTTPException(409, "The owner changed. Reload and try again.")
    return bot


def trim_creator_voice_grants(db, bot):
    """Retire personal billing consent once neither the draft nor the publication uses it."""
    if not bot.creator_voice_grants:
        return
    configs = [bot.draft]
    if bot.published_id:
        configs.append(db.get(Revision, bot.published_id).config)
    needed = {c.get("voice_model") for c in configs if c.get("voice_funding") == "creator" and c.get("voice_enabled", True)}
    bot.creator_voice_grants = [model for model in bot.creator_voice_grants if model in needed]


def management_router(settings, store, runtime):
    router = APIRouter(prefix="/api")

    @router.post("/organizations")
    def create_org(body: Name, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            if db.get(LocalAccount, session.user_id):
                raise HTTPException(403, "Managed local accounts belong to one organization. Use an OAuth account for additional workspaces.")
            org = Organization(name=body.name)
            db.add(org)
            db.flush()
            db.add(Membership(org_id=org.id, user_id=session.user_id, role="owner"))
            leave_unused_default(db, session.user_id)
            audit(db, session.user_id, org.id, "organization.create", org.id)
            return {"id": org.id, "name": org.name}

    @router.get("/organizations/{org_id}/members")
    def members(org_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request)
            membership(db, org_id, session.user_id, True)
            rows = db.execute(
                select(User, Membership)
                .join(Membership)
                .where(Membership.org_id == org_id)
            ).all()
            return [
                {
                    "id": u.id,
                    "name": u.name,
                    "email": u.email,
                    "role": m.role,
                    "identities": [
                        {"issuer": i.issuer, "email_verified": i.email_verified}
                        for i in db.scalars(
                            select(Identity).where(Identity.user_id == u.id)
                        )
                    ],
                }
                for u, m in rows
            ]

    @router.post("/organizations/{org_id}/invitations")
    def invite(org_id: str, body: Invite, request: Request):
        raw = token()
        with store.transaction() as db:
            session = login_session(db, request, True)
            member = membership(db, org_id, session.user_id, True)
            if body.role == "admin" and member.role != "owner":
                raise HTTPException(403, "Only an owner can invite administrators.")
            db.add(
                Invitation(
                    token_hash=digest(raw),
                    org_id=org_id,
                    role=body.role,
                    expires=time.time() + 7 * 86400,
                )
            )
            audit(db, session.user_id, org_id, "invitation.create", body.role)
        # A fragment keeps the invitation capability out of HTTP request/access logs.
        return {"url": f"{settings.base_url}/#invite={raw}"}

    @router.post("/invitations/accept")
    def accept_invite(body: AcceptInvite, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            invite = db.scalar(
                select(Invitation)
                .where(Invitation.token_hash == digest(body.token))
                .with_for_update()
            )
            if not invite or invite.used or invite.expires <= time.time() or db.get(Organization, invite.org_id).archived:
                raise HTTPException(404, "Invitation is invalid or expired.")
            user = db.scalar(select(User).where(User.id == session.user_id).with_for_update())
            if invite.recipient_email and user.email.strip().lower() != invite.recipient_email:
                raise HTTPException(403, "Sign in with the email address this invitation was issued to.")
            local = db.get(LocalAccount, session.user_id)
            if local and local.managed_org_id not in {DEFAULT_ID, invite.org_id}:
                raise HTTPException(403, "Use an OAuth account to join another organization.")
            member = db.get(Membership, (invite.org_id, session.user_id))
            if member and member.role != invite.role:
                raise HTTPException(409, "You already belong to this organization with a different role. Ask an organization owner to change your role.")
            if not member:
                db.add(
                    Membership(
                        org_id=invite.org_id, user_id=session.user_id, role=invite.role
                    )
                )
            if invite.org_id != DEFAULT_ID:
                leave_unused_default(db, session.user_id)
            pending = db.get(JoinRequest, (invite.org_id, session.user_id))
            if pending:
                db.delete(pending)
            if invite.grants_hosting:
                user.author_approved = True
                user.approval_deleted = False
            invite.used = True
            audit(
                db, session.user_id, invite.org_id, "invitation.accept", session.user_id
            )
            return {"org_id": invite.org_id}

    @router.patch("/operator/organizations/{org_id}/members/{user_id}")
    @router.patch("/organizations/{org_id}/members/{user_id}")
    def change_role(org_id: str, user_id: str, body: Role, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            # Serialize all membership edits, including last-owner checks.
            db.scalar(
                select(Organization).where(Organization.id == org_id).with_for_update()
            )
            if request.url.path.startswith('/api/operator/'):
                from .usage import platform_operator
                platform_operator(db, request, True)
            else:
                caller = membership(db, org_id, session.user_id, True)
                if caller.role != "owner":
                    raise HTTPException(403, "Only organization owners can change roles.")
            if org_id == DEFAULT_ID and body.role != "member":
                raise HTTPException(422, "Contributors must be ordinary members.")
            target = membership(db, org_id, user_id)
            local = db.scalar(select(LocalAccount).where(LocalAccount.user_id == user_id).with_for_update())
            if body.role in {"owner", "admin"} and local and (not local.enabled or local.must_change_password):
                raise HTTPException(409, "Enable the account and have its user change the initial password before granting administrator access.")
            owners = db.scalar(
                select(func.count())
                .select_from(Membership)
                .where(Membership.org_id == org_id, Membership.role == "owner")
            )
            if target.role == "owner" and body.role != "owner" and owners <= 1:
                raise HTTPException(409, "An organization must retain an owner.")
            target.role = body.role
            audit(db, session.user_id, org_id, "membership.role", user_id)
            return {"role": target.role}

    @router.delete("/organizations/{org_id}/members/{user_id}")
    def remove_member(org_id: str, user_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            db.scalar(
                select(Organization).where(Organization.id == org_id).with_for_update()
            )
            caller = membership(db, org_id, session.user_id, True)
            target = membership(db, org_id, user_id)
            if caller.role != "owner" or target.role == "owner":
                raise HTTPException(
                    403, "An owner must demote an owner before removing them."
                )
            local = db.get(LocalAccount, user_id)
            if local and local.managed_org_id == org_id:
                raise HTTPException(409, "Disable managed local accounts from Local accounts instead.")
            db.delete(target)
            audit(db, session.user_id, org_id, "membership.remove", user_id)
            return {"removed": True}

    @router.get("/organizations/{org_id}/audit")
    def events(org_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request)
            membership(db, org_id, session.user_id, True)
            events = db.scalars(
                select(Audit)
                .where(Audit.org_id == org_id)
                .order_by(Audit.created.desc())
                .limit(100)
            )
            return [
                {
                    "action": e.action,
                    "user_id": e.user_id,
                    "target": e.target,
                    "created": e.created,
                }
                for e in events
            ]

    @router.get("/operator/accounts/{user_id}/bots")
    @router.get("/organizations/{org_id}/members/{user_id}/bots")
    def account_bots(user_id: str, request: Request, org_id: str | None = None):
        from .usage import platform_operator
        with store.transaction() as db:
            if org_id is None:
                platform_operator(db, request)
            else:
                membership(db, org_id, login_session(db, request).user_id, admin=True)
            stmt = (
                select(Bot, Organization.name).join(Organization, Organization.id == Bot.org_id)
                .where(Bot.owner_id == user_id, Bot.archived.is_(False), Organization.archived.is_(False))
                .order_by(Organization.name, Bot.title, Bot.id)
            )
            if org_id is not None:
                stmt = stmt.where(Bot.org_id == org_id)
            return [{**bot_view(db, bot, settings), "organization": name} for bot, name in db.execute(stmt)]

    @router.get("/bots")
    def bots(request: Request):
        with store.transaction() as db:
            session = login_session(db, request)
            rows = db.scalars(
                select(Bot)
                .join(Membership, Membership.org_id == Bot.org_id)
                .where(
                    Membership.user_id == session.user_id,
                    Bot.archived.is_(False),
                    Bot.org_id.in_(select(Organization.id).where(Organization.archived.is_(False))),
                    or_(
                        Bot.owner_id == session.user_id,
                        Membership.role.in_(["owner", "admin"]),
                    ),
                )
                .order_by(Bot.title)
            )
            return [bot_view(db, b, settings) for b in rows]

    @router.post("/bots")
    def new_bot(body: NewBot, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            # Serialize creation with member moves before checking membership.
            db.get(Organization, body.org_id, with_for_update=True)
            membership(db, body.org_id, session.user_id)
            preset = settings.default_model_preset
            bot = Bot(
                org_id=body.org_id,
                owner_id=session.user_id,
                title=body.title,
                draft=BotConfig(title=body.title, model_preset=preset).model_dump(),
            )
            db.add(bot)
            db.flush()
            ensure_links(db, bot)
            audit(db, session.user_id, bot.org_id, "bot.create", bot.id)
            return bot_view(db, bot, settings)

    @router.get("/bots/{bot_id}")
    def get_bot(bot_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request)
            return bot_view(db, accessible_bot(db, bot_id, session.user_id), settings)

    @router.put("/bots/{bot_id}/conversation-limit")
    def set_conversation_limit(bot_id: str, body: ConversationLimit, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id, allow_operator=True)
            # Organization lifecycle operations lock the organization before its bots.
            org = db.get(Organization, bot.org_id, with_for_update=True, populate_existing=True)
            bot = accessible_bot(db, bot_id, session.user_id, True, allow_operator=True)
            if not org or bot.org_id != org.id or org.archived:
                raise HTTPException(409, "The organization changed. Reload and try again.")
            if not db.get(User, session.user_id).platform_admin:
                membership(db, bot.org_id, session.user_id, admin=True)
            if body.turns > org.conversation_turn_ceiling:
                raise HTTPException(422, f"The approved maximum for this organization is {org.conversation_turn_ceiling} questions.")
            bot.conversation_turn_limit = body.turns
            audit(db, session.user_id, org.id, "bot.conversation_limit", bot.id)
            return {"conversation_turn_limit": effective_turn_limit(org, bot),
                    "conversation_turn_ceiling": org.conversation_turn_ceiling}

    @router.put("/bots/{bot_id}")
    def save_bot(bot_id: str, body: SaveBot, request: Request):
        # Authorize expensive work before starting Node or hashing passwords.
        # Recheck under the write lock below in case access or the draft changed.
        if body.instructor_password or any(rule.computed_facts for rule in body.config.rules):
            with store.transaction() as db:
                session = login_session(db, request, True)
                bot = accessible_bot(db, bot_id, session.user_id, allow_operator=True)
                check_version(bot, body.version)
        config = validate_config(body.config, settings)
        hashed = None
        if body.instructor_password:
            from .local_accounts import password_hash
            hashed = password_hash(body.instructor_password)
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id, True, allow_operator=True)
            check_version(bot, body.version)
            require_tool_grants(db, config, settings, bot.org_id)
            if config.get("voice_funding") == "creator" and config.get("voice_model"):
                model = config["voice_model"]
                if model not in bot.creator_voice_grants:
                    if bot.owner_id != session.user_id:
                        raise HTTPException(403, "Only the AskLit owner can authorize their personal voice key.")
                    bot.creator_voice_grants = [*bot.creator_voice_grants, model]
            if body.instructor_notes is not None:bot.instructor_notes = body.instructor_notes
            if hashed:bot.instructor_password_hash = hashed
            if body.instructor_shared is False:bot.instructor_password_hash = ""
            if body.instructor_shared and not bot.instructor_password_hash:
                raise HTTPException(422, "Set an instructor password of at least 12 characters.")
            bot.draft, bot.title, bot.version = config, config["title"], bot.version + 1
            trim_creator_voice_grants(db, bot)
            audit(db, session.user_id, bot.org_id, "bot.save", bot.id)
            return bot_view(db, bot, settings)

    @router.get("/rules/examples")
    def list_rule_examples(request: Request):
        with store.transaction() as db:
            login_session(db, request)
        return rule_examples()

    @router.get("/bots/{bot_id}/rules/library")
    def rule_library(bot_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request)
            bot = accessible_bot(db, bot_id, session.user_id)
            if bot.org_id == DEFAULT_ID:
                return {"can_publish": False, "rules": []}
            member = membership(db, bot.org_id, session.user_id)
            org = db.get(Organization, bot.org_id)
            return {
                "can_publish": library_admin(member) or granted_library_author(settings, bot, org, member),
                "rules": org.decision_rules,
            }

    @router.post("/bots/{bot_id}/rules/library")
    def publish_rule(bot_id: str, body: RulePublish, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id)
            if bot.org_id == DEFAULT_ID:
                raise HTTPException(403, "The default organization cannot share rules.")
            # The organization lock serializes library edits and membership changes.
            org = db.get(Organization, bot.org_id, with_for_update=True, populate_existing=True)
            member = membership(db, bot.org_id, session.user_id)
            admin = library_admin(member)
            if not admin and not granted_library_author(settings, bot, org, member):
                raise HTTPException(404, "Organization not found.")
            check_version(bot, body.version)
            rule = next((r for r in bot.draft.get("rules", []) if r["key"] == body.key), None)
            if rule is None:
                raise HTTPException(404, "Save this rule to the AskLit first.")
            library = {r["key"]: r for r in org.decision_rules}
            if not admin and body.key in library:
                raise HTTPException(409, "This rule ID is already shared. Pick a new ID or ask an administrator to replace it.")
            if body.key not in library and len(library) >= LIBRARY_LIMIT:
                raise HTTPException(422, "This organization's rule library is full.")
            library[body.key] = copy.deepcopy(rule)
            org.decision_rules = list(library.values())
            audit(db, session.user_id, bot.org_id, "rule.publish", body.key)
            return {"can_publish": True, "rules": org.decision_rules}

    @router.post("/bots/{bot_id}/rules/draft")
    def draft_rule(bot_id: str, body: RuleDraftRequest, request: Request):
        return author_rule(bot_id, body, request, whole=True)

    @router.post("/bots/{bot_id}/rules/draft-row")
    def draft_rule_row(bot_id: str, body: RowDraftRequest, request: Request):
        return author_rule(bot_id, body, request, whole=False)

    def author_rule(bot_id, body, request, *, whole):
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id)
            preset = body.model_preset or settings.rule_model_preset
            if preset not in settings.models or settings.models[preset].get("hidden"):
                raise HTTPException(422, "Choose an available drafting model.")
            reserve_calls(db, bot.org_id, settings)
            audit(db, session.user_id, bot.org_id, "rule.draft" if whole else "rule.draft_row", bot.id)

        def reserve_repair():
            with store.transaction() as db:
                current = login_session(db, request, True)
                target = accessible_bot(db, bot_id, current.user_id)
                if target.org_id != bot.org_id or current.user_id != session.user_id:
                    raise HTTPException(409, "Workspace changed. Reopen the rule editor.")
                reserve_calls(db, target.org_id, settings)
                audit(db, current.user_id, target.org_id, "rule.repair", bot_id)

        try:
            with meter(store, bot, "rule_authoring"):
                call = partial(runtime.call, rule_draft=whole, response_schema=draft_schema(whole=whole))
                if whole:
                    return suggest_rule(call, preset, body, reserve_repair)
                return suggest_conditions(call, preset, body)
        except HTTPException:
            raise
        except InvalidDraft as error:
            raise HTTPException(502, str(error)) from None
        except Exception:
            if whole:
                raise HTTPException(502, "The drafting model did not return a usable response. "
                                         "Try again or choose another drafting model.") from None
            raise HTTPException(502, "Could not draft conditions. Try rephrasing or edit the table directly.") from None

    @router.post("/bots/{bot_id}/rule-check")
    def preview_rule_check(bot_id: str, body: ScreenInput, request: Request):
        def authorize(db):
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id)
            return bot, draft_config(bot.draft), bot.version

        return screen(store, settings, runtime, body, authorize, audience="authoring")

    @router.post("/bots/{bot_id}/rules/test")
    def test_rule(bot_id: str, body: RuleTest, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            accessible_bot(db, bot_id, session.user_id)
        try:
            body.rule.validate_calculations()
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        return evaluate_decision_rule(body.rule.model_dump(), body.facts)

    @router.delete("/bots/{bot_id}")
    def archive_bot(bot_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id, True)
            bot.archived, bot.published_id = True, None
            audit(db, session.user_id, bot.org_id, "bot.archive", bot.id)
            return {"archived": True}

    @router.post("/bots/{bot_id}/owner")
    def transfer_bot(bot_id: str, body: Transfer, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            approved_owner(db, settings, body.owner_id)
            bot = accessible_bot(db, bot_id, session.user_id, True)
            membership(db, bot.org_id, session.user_id, True)
            membership(db, bot.org_id, body.owner_id)
            if bot.owner_id != body.owner_id:
                bot.creator_voice_grants = []
            bot.owner_id = body.owner_id
            audit(db, session.user_id, bot.org_id, "bot.transfer", bot.id)
            return bot_view(db, bot, settings)

    @router.get("/bots/{bot_id}/documents")
    def documents(bot_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request)
            accessible_bot(db, bot_id, session.user_id)
            return [
                {
                    "id": d.id,
                    "filename": d.filename,
                    "knowledgebase": d.knowledgebase,
                    "status": d.status,
                    "size": d.size,
                    "chunks": len(d.chunks),
                }
                for d in selected_documents(db, bot_id)
            ]

    @router.post("/bots/{bot_id}/documents")
    def upload(
        bot_id: str,
        request: Request,
        knowledgebase: str = Form("default"),
        file: UploadFile = File(...),
    ):
        import re

        if not re.fullmatch(r"[a-z0-9-]{1,100}", knowledgebase):
            raise HTTPException(422, "Invalid knowledge base name.")
        filename = Path((file.filename or "").replace("\\", "/")).name[:255]
        ext = Path(filename).suffix.lower()
        if ext not in {".pdf", ".docx", ".txt", ".md", ".html", ".htm"}:
            raise HTTPException(
                422, "Upload PDF, DOCX, text, Markdown, or HTML documents."
            )
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id, True)
        data = file.file.read(settings.max_upload_bytes + 1)
        if len(data) > settings.max_upload_bytes or not data:
            raise HTTPException(
                413, "Documents must be nonempty and no larger than 10 MB."
            )
        storage_key = uid() + ext
        object_store(settings).put_bytes(storage_key, data)
        # Recheck permissions after the network transfer, before accepting the file.
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id, True)
            docs = selected_documents(db, bot_id)
            checksum = hashlib.sha256(data).hexdigest()
            if any(
                d.content_hash == checksum and d.knowledgebase == knowledgebase
                for d in docs
            ):
                return {"duplicate": True}
            if len(docs) >= 100 or any(
                d.filename == filename and d.knowledgebase == knowledgebase
                for d in docs
            ):
                raise HTTPException(
                    409,
                    "Remove the previous file with this name, or reduce the document count below 100.",
                )
            doc = Document(
                id=uid(),
                bot_id=bot_id,
                filename=filename,
                knowledgebase=knowledgebase,
                content_hash=checksum,
                size=len(data),
                storage_key=storage_key,
                embedding_model=docs[0].embedding_model
                if docs
                else settings.embedding_model,
            )
            db.add(doc)
            db.flush()
            job = enqueue(db, bot, "index", {"document_id": doc.id})
            bot.version += 1
            audit(db, session.user_id, bot.org_id, "document.upload", doc.id)
            return {"document_id": doc.id, "job": job}

    @router.delete("/bots/{bot_id}/documents/{document_id}")
    def remove_document(bot_id: str, document_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id, True)
            doc = db.get(Document, document_id)
            if not doc or doc.bot_id != bot.id:
                raise HTTPException(404)
            if doc.active:
                config = copy.deepcopy(bot.draft)
                config["source_details"] = [
                    item for item in config.get("source_details", [])
                    if (item["knowledgebase"], item["filename"]) != (doc.knowledgebase, doc.filename)
                ]
                bot.draft = config
            doc.active = False
            bot.version += 1
            audit(db, session.user_id, bot.org_id, "document.remove", doc.id)
            return {"removed": True}

    @router.post("/bots/{bot_id}/knowledgebases/rename")
    def rename_knowledgebase(bot_id: str, body: RenameKnowledgebase, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id, True)
            check_version(bot, body.version)
            docs = ready_documents(db, bot)
            if body.old_name == body.new_name:
                return bot_view(db, bot, settings)
            if any(d.knowledgebase == body.new_name for d in docs):
                raise HTTPException(
                    409, "The destination knowledge base already has documents."
                )
            for doc in docs:
                if doc.knowledgebase != body.old_name:
                    continue
                # Clone immutable metadata, retaining old IDs for published revisions.
                db.add(
                    Document(
                        bot_id=bot.id,
                        filename=doc.filename,
                        knowledgebase=body.new_name,
                        content_hash=doc.content_hash,
                        storage_key=doc.storage_key,
                        size=doc.size,
                        status="ready",
                        chunks=doc.chunks,
                        embeddings=doc.embeddings,
                        embedding_model=doc.embedding_model,
                    )
                )
                doc.active = False
            config = copy.deepcopy(bot.draft)
            for profile in config["profiles"]:
                if profile["knowledgebase"] == body.old_name:
                    profile["knowledgebase"] = body.new_name
            for details in config.get("source_details", []):
                if details["knowledgebase"] == body.old_name:
                    details["knowledgebase"] = body.new_name
            bot.draft, bot.version = config, bot.version + 1
            audit(db, session.user_id, bot.org_id, "knowledgebase.rename", bot.id)
            return bot_view(db, bot, settings)

    @router.post("/bots/{bot_id}/publish")
    def publish(bot_id: str, body: Version, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = publication_bot(db, settings, bot_id, session.user_id, allow_operator=True)
            check_version(bot, body.version)
            validate_config(bot.draft, settings)
            require_tool_grants(db, bot.draft, settings, bot.org_id)
            docs = ready_documents(db, bot)
            revision = Revision(
                bot_id=bot.id,
                config=copy.deepcopy(draft_config(bot.draft)),
                document_ids=[d.id for d in docs],
            )
            db.add(revision)
            db.flush()
            bot.published_id = revision.id
            trim_creator_voice_grants(db, bot)
            ensure_links(db, bot)
            audit(db, session.user_id, bot.org_id, "bot.publish", revision.id)
            return {
                "revision_id": revision.id,
                "bot_id": bot.id,
                "url": settings.base_url + public_path(db, bot),
            }

    @router.post("/bots/{bot_id}/unpublish")
    def unpublish(bot_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id, True, allow_operator=True)
            bot.published_id = None
            trim_creator_voice_grants(db, bot)
            audit(db, session.user_id, bot.org_id, "bot.unpublish", bot.id)
            return {"published": False}

    @router.get("/bots/{bot_id}/revisions")
    def revisions(bot_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request)
            accessible_bot(db, bot_id, session.user_id)
            return [
                {"id": r.id, "title": r.config["title"], "created": r.created}
                for r in db.scalars(
                    select(Revision)
                    .where(Revision.bot_id == bot_id)
                    .order_by(Revision.created.desc())
                )
            ]

    @router.post("/bots/{bot_id}/revisions/{revision_id}/activate")
    def rollback(bot_id: str, revision_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = publication_bot(db, settings, bot_id, session.user_id)
            revision = db.get(Revision, revision_id)
            if not revision or revision.bot_id != bot.id:
                raise HTTPException(404)
            validate_config(revision.config, settings)
            require_tool_grants(db, revision.config, settings, bot.org_id)
            bot.published_id = revision.id
            trim_creator_voice_grants(db, bot)
            audit(db, session.user_id, bot.org_id, "bot.rollback", revision.id)
            return {"revision_id": revision.id}

    @router.post("/bots/{bot_id}/preview/attachments")
    def preview_attachment(bot_id: str, request: Request, file: UploadFile = File(...)):
        from .uploads import MAX_BYTES, convert_upload, filename_for, reserve_upload
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id)
            if not bot.draft.get("uploads_enabled", False):
                raise HTTPException(422, "Enable file uploads in Instructions (prompts) first.")
            reserve_upload(db, request, settings, bot.org_id, session.user_id)
        filename = filename_for(file.filename)
        value = convert_upload(file.file.read(MAX_BYTES + 1), filename)
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id)
            if not bot.draft.get("uploads_enabled", False):
                raise HTTPException(422, "File uploads are disabled.")
        return {"filename": filename, "text": value["text"]}

    @router.post("/bots/{bot_id}/preview")
    def preview(bot_id: str, body: Preview, request: Request):
        return answer_preview(bot_id, body, request)

    @router.websocket("/bots/{bot_id}/preview/live")
    async def live_preview(bot_id: str, socket: WebSocket):
        await live_socket(socket, settings, Preview, answer_preview, bot_id, preview=True)

    def answer_preview(bot_id, body, request, microphone=None):
        if any(
            set(m) != {"role", "content"}
            or m["role"] not in {"user", "assistant"}
            or not isinstance(m["content"], str)
            or len(m["content"]) > 8000
            for m in body.history
        ):
            raise HTTPException(422, "Invalid preview history.")
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id)
            org = db.get(Organization, bot.org_id)
            turn_limit = effective_turn_limit(org, bot)
            # Preview history is supplied by the authenticated author, not persisted.
            # Cap each request's history as well as enforcing the UI limit.
            if len(body.history) >= 2 * turn_limit or sum(m["role"] == "user" for m in body.history) >= turn_limit:
                raise HTTPException(429, f"Start a new preview after {turn_limit} questions.")
            docs = ready_documents(db, bot)
            profile_for(bot.draft, body.profile)
            from .uploads import attachment_context
            attachment_context(bot.draft, [a.model_dump() for a in body.attachments])
            config = draft_config(bot.draft)
            extra = {}
            if not body.voice and has_active_checks(config):
                def authorize_tool(db):
                    current = login_session(db, request, True)
                    draft = accessible_bot(db, bot_id, current.user_id)
                    return draft, draft.draft, draft.version

                extra["chat_tools"] = ChatTools(
                    store, settings, bot, db.get(Organization, bot.org_id), config, bot.version, authorize_tool,
                    question=body.message, attachments=body.attachments, paused_rule=body.paused_rule,
                )
            if "chat_tools" not in extra or not extra["chat_tools"].direct:
                reserve_calls(db, bot.org_id, settings)
            if body.voice:
                org = db.get(Organization, bot.org_id)
                extra["voice_model"] = voice_pilots.selected(config, org, settings, db.get(User, bot.owner_id), bot)
                require_live_model(microphone, extra["voice_model"])
                extra["voice_input"] = microphone or body.voice_input
                reserve_speech(db, org, "author:" + session.user_id, request, settings)

        def check_audio_access():
            with store.transaction() as db:
                session = login_session(db, request, True)
                bot = accessible_bot(db, bot_id, session.user_id)
                selection = voice_pilots.selected(
                    bot.draft, db.get(Organization, bot.org_id), settings, db.get(User, bot.owner_id), bot,
                )
                if selection != extra["voice_model"]:
                    raise HTTPException(403, "Voice settings changed. Try the preview again.")

        def finish(on_audio=None):
            if on_audio:
                extra["on_audio"] = on_audio
            try:
                with meter(store, bot, "preview"):
                    result = runtime.answer(
                        config, docs, body.message, body.profile, body.history,
                        attachments=[a.model_dump() for a in body.attachments], **extra,
                    )
                if body.voice:
                    check_audio_access()
                return result
            except HTTPException:
                raise
            except Exception:
                raise HTTPException(
                    502,
                    "The model could not answer. Check the operator's model configuration.",
                ) from None

        if microphone is not None:
            microphone.check_access = check_audio_access
        return voice_response(request, extra.get("voice_model"), finish, check_audio_access)

    @router.get("/bots/{bot_id}/evaluation-plan")
    def evaluation_plan(bot_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request)
            bot = accessible_bot(db, bot_id, session.user_id)
            return plan(bot.draft, settings)

    @router.post("/bots/{bot_id}/scenarios/import")
    def import_scenarios(bot_id: str, body: ScenarioCSV, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            accessible_bot(db, bot_id, session.user_id)
        try:
            rows = parse_scenario_csv(body.csv)
            if len(rows) > 120:
                raise ValueError("Import at most 120 questions.")
            return {"scenarios": [scenario_from_scaffold(row) for row in rows]}
        except ValueError:
            raise HTTPException(
                422,
                "Use a CSV with input and expected-answer columns, up to 120 questions.",
            ) from None

    @router.get("/bots/{bot_id}/scenarios.csv")
    def download_scenarios(bot_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request)
            bot = accessible_bot(db, bot_id, session.user_id)
            data = scenarios_to_csv(scaffold_scenarios(bot.draft["scenarios"]))
        return Response(
            data,
            media_type="text/csv",
            headers={
                "Content-Disposition": 'attachment; filename="asklit-scenarios.csv"'
            },
        )

    @router.post("/bots/{bot_id}/scenarios/generate")
    def generate_scenarios(bot_id: str, body: GenerateScenarios, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id)
            docs = ready_documents(db, bot)
            profile = profile_for(bot.draft, body.profile)
            if body.model not in settings.models:
                raise HTTPException(422, "Select an operator-configured model.")
            if not any(d.chunks for d in runtime.connected_documents(docs, profile)):
                raise HTTPException(422, "Add and index sources for this prompt first.")
            reserve_calls(db, bot.org_id, settings)
            audit(db, session.user_id, bot.org_id, "scenarios.generate", bot.id)
        try:
            with meter(store, bot, "scenario_generation"):
                return {"scenarios": generate(runtime, docs, profile, body.model, body.count)}
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(
                502,
                "Could not generate questions. Try fewer questions or another model.",
            ) from None

    @router.post("/bots/{bot_id}/evaluate")
    def evaluate(bot_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id, True)
            docs = ready_documents(db, bot)
            config = bot.draft
            if not config["scenarios"]:
                raise HTTPException(422, "Add evaluation scenarios first.")
            run = plan(config, settings)
            if run["total_calls"] > settings.evaluation_max_calls:
                raise HTTPException(
                    422,
                    f"This matrix needs {run['total_calls']} calls. The limit is {settings.evaluation_max_calls}, including judge calls.",
                )
            result = enqueue(
                db,
                bot,
                "evaluate",
                {"config": config, "plan": run, "document_ids": [d.id for d in docs]},
            )
            reserve_calls(db, bot.org_id, settings, run["total_calls"])
            audit(db, session.user_id, bot.org_id, "evaluation.enqueue", result["id"])
            return result

    @router.get("/bots/{bot_id}/jobs")
    def jobs(bot_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request)
            accessible_bot(db, bot_id, session.user_id)
            return [
                {
                    "id": j.id,
                    "kind": j.kind,
                    "status": j.status,
                    "result": j.result,
                    "created": j.created,
                }
                for j in db.scalars(
                    select(Job)
                    .where(Job.bot_id == bot_id)
                    .order_by(Job.created.desc())
                    .limit(30)
                )
            ]

    @router.post("/bots/{bot_id}/export")
    def export_bundle(bot_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id, True)
            config = draft_config(bot.draft)
            if config.get("tools_enabled") is not False and set(config.get("registered_tools", [])) - RETIRED_TOOLS:
                raise HTTPException(422, "Deployment-approved tools cannot be exported to Streamlit.")
            if has_active_checks({**config, "registered_tools": []}):
                raise HTTPException(422, "Rule checks run in Studio only. Download workspace YAML to keep them.")
            docs = ready_documents(db, bot)
            return enqueue(
                db,
                bot,
                "export",
                {"config": bot.draft, "document_ids": [d.id for d in docs]},
            )

    @router.get("/bots/{bot_id}/jobs/{job_id}/download")
    def download(bot_id: str, job_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request)
            accessible_bot(db, bot_id, session.user_id)
            job = db.get(Job, job_id)
            if (
                not job
                or job.bot_id != bot_id
                or job.kind != "export"
                or job.status != "succeeded"
            ):
                raise HTTPException(404)
            storage_key = job.result["storage_key"]
        try:
            return object_store(settings).download_response(storage_key)
        except FileNotFoundError:
            raise HTTPException(
                410, "This export has expired. Generate it again."
            ) from None

    @router.get("/bots/{bot_id}/workspace")
    def workspace(bot_id: str, request: Request):
        from .portability import workspace_yaml

        with store.transaction() as db:
            session = login_session(db, request)
            bot = accessible_bot(db, bot_id, session.user_id)
            value = workspace_yaml(draft_config(bot.draft), settings, selected_documents(db, bot_id))
            return Response(
                value,
                media_type="application/yaml",
                headers={
                    "Content-Disposition": 'attachment; filename="asklit-workspace.yaml"'
                },
            )

    @router.post("/bots/{bot_id}/workspace")
    def import_workspace(bot_id: str, body: ImportWorkspace, request: Request):
        from .portability import read_workspace

        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id)
            check_version(bot, body.version)
        try:
            config, missing = read_workspace(body.yaml, settings)
        except (ValueError, TypeError, KeyError):
            raise HTTPException(
                422, "Invalid or unsupported workspace YAML."
            ) from None
        with store.transaction() as db:
            session = login_session(db, request, True)
            bot = accessible_bot(db, bot_id, session.user_id, True)
            check_version(bot, body.version)
            if selected_documents(db, bot_id):
                raise HTTPException(
                    409,
                    "Import into a new bot so existing documents are not reassigned.",
                )
            bot.draft, bot.title, bot.version = config, config["title"], bot.version + 1
            trim_creator_voice_grants(db, bot)
            audit(db, session.user_id, bot.org_id, "workspace.import", bot.id)
            return {
                "bot": bot_view(db, bot, settings),
                "files_to_reupload": missing,
                "notice": "The hosted model preset is operator-controlled. Reupload source files; custom endpoints and image branding were not imported.",
            }

    def opening_author(db, bot_id, request):
        session = login_session(db, request, True)
        return accessible_bot(db, bot_id, session.user_id, lock=True)

    @router.post("/bots/{bot_id}/preview/voice/diagnostics")
    def preview_diagnostic(bot_id: str, body: BrowserFailure, request: Request):
        from .public import limit_session_creation
        with store.transaction() as db:
            opening_author(db, bot_id, request)
            limit_session_creation(db, request, settings, namespace="voice-diagnostics")
        return {"diagnostic_id": record("browser_failure", target=bot_id, preview=True,
                                       stage=body.stage, error=body.error)}

    @router.post("/bots/{bot_id}/preview/voice/opening")
    def preview_opening(bot_id: str, request: Request):
        return opening_audio(store, settings, request, lambda db: opening_author(db, bot_id, request), preview=True)

    @router.delete("/bots/{bot_id}/voice/cache")
    def clear_voice_cache(bot_id: str, request: Request):
        with store.transaction() as db:
            opening_author(db, bot_id, request)
            db.execute(delete(VoiceOpening).where(VoiceOpening.bot_id == bot_id))
        return Response(status_code=204)

    add_preview_speech_routes(router, settings, store)
    return router
