"""Operator approval and aggregate usage reports, without conversation content."""
import time
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Request, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, func, case, update, or_
from typing import Literal
from .models import User, Bot, UsageEvent, Organization, Audit, Membership, LocalAccount
from .security import login_session, membership

class Approval(BaseModel):
    model_config = ConfigDict(extra='forbid')
    approved: bool


class GlobalAdmin(BaseModel):
    model_config = ConfigDict(extra='forbid')
    enabled: bool


def platform_operator(db, request, mutation=False):
    session = login_session(db, request, mutation)
    user = db.get(User, session.user_id)
    if not user.platform_admin:
        raise HTTPException(403, 'Only a LIT Lab service operator can manage hosting approvals.')
    return user


def usage_report(db, days, org_id=None):
    since = time.time() - days * 86400
    stmt = select(
        UsageEvent.org_id, Organization.name, UsageEvent.bot_id, Bot.title,
        UsageEvent.preset, UsageEvent.model, UsageEvent.purpose, UsageEvent.owner_id,
        func.count().label('requests'),
        func.sum(case((UsageEvent.status == 'succeeded', 1), else_=0)).label('succeeded'),
        func.sum(case((UsageEvent.status == 'failed', 1), else_=0)).label('failed'),
        func.sum(case((UsageEvent.status == 'started', 1), else_=0)).label('unfinished'),
        func.sum(func.coalesce(UsageEvent.input_tokens, 0)).label('input_tokens'),
        func.sum(func.coalesce(UsageEvent.output_tokens, 0)).label('output_tokens'),
        func.sum(func.coalesce(UsageEvent.estimated_cost_usd, 0)).label('estimated_cost_usd'),
        func.sum(case((UsageEvent.estimated_cost_usd.is_(None), 1), else_=0)).label('unknown_cost_requests'),
    ).join(Organization,Organization.id==UsageEvent.org_id).join(Bot,Bot.id==UsageEvent.bot_id).where(UsageEvent.created>=since)
    if org_id: stmt=stmt.where(UsageEvent.org_id==org_id)
    stmt=stmt.group_by(UsageEvent.org_id, Organization.name, UsageEvent.bot_id, Bot.title, UsageEvent.preset, UsageEvent.model, UsageEvent.purpose, UsageEvent.owner_id)
    rows=[]
    for row in db.execute(stmt):
        item=dict(row._mapping);item['organization']=item.pop('name');item['asklit']=item.pop('title');rows.append(item)
    keys=['requests','succeeded','failed','unfinished','input_tokens','output_tokens','estimated_cost_usd','unknown_cost_requests']
    return {'days':days,'since':since,'totals':{k:sum(r[k] for r in rows) for k in keys},'rows':rows,
            'note':'Estimated model cost in USD, before tax and hosting fees. Unknown-cost calls are not included in the estimate. Reconcile with AWS billing; failures or interrupted calls may still be charged.'}


def usage_router(settings, store):
    router=APIRouter(prefix='/api')

    @router.get('/operator/accounts')
    def accounts(request: Request, page: int=Query(1,ge=1), page_size: int=Query(100,ge=1,le=100), q: str=Query("",max_length=320), status: Literal["all", "pending", "approved", "deleted"]="all"):
        with store.transaction() as db:
            platform_operator(db,request)
            stmt = select(User).where(User.approval_deleted.is_(status == "deleted"))
            if status == "pending": stmt = stmt.where(User.author_approved.is_(False))
            if status == "approved": stmt = stmt.where(User.author_approved.is_(True))
            if q.strip():
                term = q.strip().lower()
                stmt = stmt.where(or_(func.lower(User.name).contains(term, autoescape=True), func.lower(User.email).contains(term, autoescape=True), func.lower(User.id).contains(term, autoescape=True)))
            users=db.scalars(stmt.order_by(User.author_approved,User.id).offset((page-1)*page_size).limit(page_size+1)).all()
            return {'has_more':len(users)>page_size,'page':page,'accounts':[{'id':u.id,'name':u.name,'email':u.email,'approved':u.author_approved,'operator':u.platform_admin,'request_deleted':u.approval_deleted} for u in users[:page_size]]}

    @router.get('/operator/accounts/{user_id}')
    def account(user_id: str, request: Request):
        with store.transaction() as db:
            platform_operator(db, request)
            user = db.get(User, user_id)
            if not user:
                raise HTTPException(404, 'Account not found.')
            organizations = db.execute(select(Organization, Membership).join(
                Membership, Membership.org_id == Organization.id
            ).where(Membership.user_id == user_id).order_by(Organization.name)).all()
            return {'id': user.id, 'name': user.name, 'email': user.email,
                    'operator': user.platform_admin,
                    'organizations': [{'id': org.id, 'name': org.name, 'role': member.role,
                                       'archived': org.archived} for org, member in organizations]}

    @router.put('/operator/accounts/{user_id}/global-admin')
    def global_admin(user_id: str, body: GlobalAdmin, request: Request):
        with store.transaction() as db:
            actor = platform_operator(db, request, True)
            # Share the account lock with organization password resets and disables.
            user = db.scalar(select(User).where(User.id == user_id).with_for_update())
            local = db.scalar(select(LocalAccount).where(LocalAccount.user_id == user_id).with_for_update())
            if not user:
                raise HTTPException(404, 'Account not found.')
            if actor.id == user.id and not body.enabled:
                raise HTTPException(409, 'Another global admin must remove your global admin access.')
            if body.enabled and local and (not local.enabled or local.must_change_password):
                raise HTTPException(409, 'Enable the account and have its user change the initial password before granting global admin access.')
            user.platform_admin = body.enabled
            if body.enabled:
                user.author_approved = True
                user.approval_deleted = False
            org_ids = db.scalars(select(Membership.org_id).where(Membership.user_id == user_id)).all()
            for org_id in org_ids or ['platform']:
                db.add(Audit(user_id=actor.id, org_id=org_id,
                             action='platform_admin.grant' if body.enabled else 'platform_admin.revoke', target=user.id))
            return {'id': user.id, 'operator': user.platform_admin}

    @router.patch('/operator/accounts/{user_id}')
    def approve(user_id: str, body: Approval, request: Request):
        with store.transaction() as db:
            actor=platform_operator(db,request,True)
            user=db.scalar(select(User).where(User.id==user_id).with_for_update())
            if not user:raise HTTPException(404,'Account not found.')
            if user.platform_admin and not body.approved:raise HTTPException(409,'Operator accounts cannot be suspended here.')
            user.author_approved=body.approved
            user.approval_deleted=False
            if not body.approved:
                db.execute(update(Bot).where(Bot.owner_id==user.id).values(published_id=None,access_version=Bot.access_version+1))
            # Operator audit belongs to each affected workspace, avoiding a fabricated org.
            from .models import Membership
            orgs=db.scalars(select(Membership.org_id).where(Membership.user_id==user.id)).all()
            for org in orgs:db.add(Audit(user_id=actor.id,org_id=org,action='hosting.approve' if body.approved else 'hosting.suspend',target=user.id))
            return {'id':user.id,'approved':user.author_approved}


    def change_request(user_id, request, deleted):
        with store.transaction() as db:
            actor = platform_operator(db, request, True)
            user = db.scalar(select(User).where(User.id == user_id).with_for_update())
            if not user: raise HTTPException(404, 'Account not found.')
            if user.platform_admin or user.author_approved:
                raise HTTPException(409, 'Only pending approval requests can be deleted or restored.')
            user.approval_deleted = deleted
            from .models import Membership
            for org_id in db.scalars(select(Membership.org_id).where(Membership.user_id == user_id)):
                db.add(Audit(user_id=actor.id, org_id=org_id, action='hosting.request_delete' if deleted else 'hosting.request_restore', target=user.id))
            return {'id': user.id, 'request_deleted': deleted}

    @router.delete('/operator/accounts/{user_id}/approval-request')
    def delete_request(user_id: str, request: Request):
        return change_request(user_id, request, True)

    @router.post('/operator/accounts/{user_id}/approval-request')
    def restore_request(user_id: str, request: Request):
        return change_request(user_id, request, False)

    @router.get('/operator/usage')
    def all_usage(request: Request, days: int=Query(30,ge=1,le=366)):
        with store.transaction() as db:
            platform_operator(db,request)
            report = usage_report(db,days)
            from .budget import budget_report
            report["budget"] = budget_report(db, settings)
            return report

    @router.get('/organizations/{org_id}/usage')
    def organization_usage(org_id: str, request: Request, days: int=Query(30,ge=1,le=366)):
        with store.transaction() as db:
            session=login_session(db,request)
            membership(db,org_id,session.user_id,True)
            return usage_report(db,days,org_id)
    return router

# ContextVars isolate concurrent FastAPI threads and evaluation calls.
from contextvars import ContextVar
from contextlib import contextmanager
_usage_context = ContextVar('asklit_usage_context', default=None)

@contextmanager
def meter(store, bot, purpose):
    marker=_usage_context.set((store,bot.org_id,bot.id,purpose))
    try:yield
    finally:_usage_context.reset(marker)


def begin_call(settings, preset, model, messages=None, *, voice_selection=None):
    context=_usage_context.get()
    if context is None:
        if settings.approval_required or settings.monthly_ai_budget_usd is not None or (voice_selection and settings.daily_voice_budget_usd is not None):
            raise RuntimeError('Model call requires a usage context.')
        return None
    store,org_id,bot_id,purpose=context
    with store.transaction() as db:
        org=db.scalar(select(Organization).where(Organization.id==org_id).with_for_update())
        if not org or org.archived:raise HTTPException(403,"This organization is archived.")
        bot=db.get(Bot,bot_id)
        owner=db.get(User,bot.owner_id) if bot else None
        if settings.approval_required and (not owner or not owner.author_approved):
            raise HTTPException(403,'The author must be approved for hosting before using AI services.')
        from .budget import reserve_budget
        external = False
        if voice_selection is not None:
            from . import voice_pilots
            from .models import Revision
            revision = db.get(Revision, bot.published_id) if bot.published_id else None
            config = bot.draft if purpose == "preview" else revision.config if revision else {}
            if bot.archived or voice_pilots.selected(config, org, settings, owner, bot) != voice_selection:
                raise HTTPException(403, "Voice settings changed. Try again.")
            external = voice_selection[1].source != "hosted"
        reservation = 0.0 if external else reserve_budget(db, settings, model, messages, hosted_voice=voice_selection is not None)
        event=UsageEvent(budget_reserved_usd=reservation,estimated_cost_usd=0.0 if external else None,org_id=org_id,bot_id=bot_id,owner_id=bot.owner_id,purpose=purpose,preset=preset,model=model['model'],
                         input_rate=model.get('input_usd_per_million'),output_rate=model.get('output_usd_per_million'))
        db.add(event);db.flush();event_id=event.id
    return store,event_id


def estimate_usage_cost(
    usage,
    input_rate,
    output_rate,
    *,
    cache_read_rate=None,
    cache_write_rate=None,
):
    """Estimate USD cost using provider-specific input/cache token semantics.

    Returns None (unknown) rather than underpricing whenever required rates are
    missing, context exceeds a single-rate tier, or token counts are inconsistent.
    """
    if not usage or usage.get("unpriced_context"):
        return None
    input_tokens = usage.get("input_tokens")
    output_tokens = usage.get("output_tokens")
    if any(v is None for v in (input_tokens, output_tokens, input_rate, output_rate)):
        return None
    cache_read = usage.get("cache_read_tokens")
    cache_write = usage.get("cache_write_tokens")
    if cache_read is None and cache_write is None:
        # Legacy callers reporting only combined cached_tokens cannot separate
        # read vs write billing; keep cost unknown if any cached usage occurred.
        if usage.get("cached_tokens"):
            return None
        cache_read = 0
        cache_write = 0
    cache_read = cache_read or 0
    cache_write = cache_write or 0
    if cache_read < 0 or cache_write < 0:
        return None
    if cache_read > 0 and cache_read_rate is None:
        return None
    if cache_write > 0 and cache_write_rate is None:
        return None
    if usage.get("input_tokens_include_cached"):
        # LiteLLM normalizes prompt_tokens to include cached tokens.
        uncached_input = input_tokens - cache_read - cache_write
        if uncached_input < 0:
            return None
    else:
        # Bedrock Converse reports uncached inputTokens separately from cache read/write.
        uncached_input = input_tokens
    return (
        uncached_input * input_rate
        + cache_read * (cache_read_rate or 0)
        + cache_write * (cache_write_rate or 0)
        + output_tokens * output_rate
    ) / 1_000_000


def finish_call(
    handle,
    status,
    usage,
    elapsed,
    *,
    estimated_cost=None,
    cache_read_rate=None,
    cache_write_rate=None,
):
    if handle is None:return
    store,event_id=handle
    with store.transaction() as db:
        event=db.get(UsageEvent,event_id)
        if event is None:return  # Deleted organization: reservation remains in anonymous totals.
        event.status=status;event.latency_ms=int(elapsed*1000)
        if estimated_cost is not None:
            event.estimated_cost_usd = estimated_cost
        if usage:
            event.input_tokens=usage.get('input_tokens')
            event.output_tokens=usage.get('output_tokens')
            computed = estimate_usage_cost(
                usage,
                event.input_rate,
                event.output_rate,
                cache_read_rate=cache_read_rate,
                cache_write_rate=cache_write_rate,
            )
            if computed is not None:
                event.estimated_cost_usd = computed
