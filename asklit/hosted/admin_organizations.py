"""Service operators provision school organizations and named invitations."""
import re
import time
from typing import Literal
from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, func, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import undefer
from .contributors import DEFAULT_ID
from .schemas import GallerySettings, ConversationLimit
from .conversation_limits import DEFAULT_TURN_LIMIT
from .sharing import set_gallery
from .voice_pilots import hosted_voice_configured
from .models import Organization, OrganizationAlias, Membership, User, Invitation
from .local_accounts import username
from .security import audit, digest, token
from .usage import platform_operator, usage_report
from .tool_registry import REGISTRY, granted_tools, may_share_rules
from .resource_directory import DIRECTORY_BYTES, categories, export_csv, has_open311, parse_csv, parse_open311


class NewOrganization(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=200)
    slug: str = Field(min_length=2, max_length=80, pattern=r'^[a-z0-9]+(?:-[a-z0-9]+)*$')

    @field_validator('name')
    @classmethod
    def clean_name(cls, value):
        if not value.strip(): raise ValueError('Enter an organization name.')
        return value.strip()


class PaidSpeechSettings(BaseModel):
    model_config = ConfigDict(extra='forbid')
    paid_voice_enabled: bool
    paid_voice_daily_calls: int = Field(ge=1, le=5000)


class ApprovalToggle(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    approved: bool


class SchoolInvite(BaseModel):
    model_config = ConfigDict(extra='forbid')
    email: str = Field(max_length=320)
    role: Literal['member', 'admin', 'owner'] = 'member'

    @field_validator('email')
    @classmethod
    def clean_email(cls, value): return username(value)


def admin_organizations_router(settings, store):
    router=APIRouter(prefix='/api/operator')

    @router.get('/organizations')
    def organizations(request: Request, days: int=Query(30,ge=1,le=366), q: str=Query('',max_length=200), page: int=Query(1,ge=1), status: Literal['active','archived','all']='active'):
        with store.transaction() as db:
            platform_operator(db,request)
            stmt=select(Organization)
            if status != "all":stmt=stmt.where(Organization.archived.is_(status=="archived"))
            if q.strip():
                term=q.strip().lower()
                stmt=stmt.where(or_(func.lower(Organization.name).contains(term,autoescape=True),func.lower(Organization.slug).contains(term,autoescape=True)))
            orgs=db.scalars(stmt.order_by(Organization.name,Organization.id).offset((page-1)*100).limit(101)).all()
            ids=[o.id for o in orgs[:100]]
            counts={r.org_id:(r.members,r.approved) for r in db.execute(select(Membership.org_id,func.count().label('members'),func.count().filter(User.author_approved.is_(True)).label('approved')).join(User,User.id==Membership.user_id).where(Membership.org_id.in_(ids)).group_by(Membership.org_id))}
            # Aggregate the existing content-free usage rows once, across schools.
            usage={oid:{'requests':0,'estimated_cost_usd':0,'unknown_cost_requests':0} for oid in ids}
            for row in usage_report(db,days)['rows']:
                if row['org_id'] in usage:
                    for key in usage[row['org_id']]:usage[row['org_id']][key]+=row[key]
            return {'page':page,'has_more':len(orgs)>100,'days':days,'organizations':[{'id':o.id,'name':o.name,'slug':o.slug,'gallery_name': o.gallery_name or o.name,'gallery_enabled':o.gallery_enabled,'gallery_url': settings.base_url + '/' + (o.slug or 'org-' + o.id),'archived':o.archived,'can_manage_tools':not o.archived,'can_manage_rule_sharing':o.id != DEFAULT_ID and not o.archived,'members':counts.get(o.id,(0,0))[0],'approved_members':counts.get(o.id,(0,0))[1],**usage[o.id]} for o in orgs[:100]]}

    @router.post('/organizations')
    def create(body: NewOrganization, request: Request):
        if body.slug in {'contributed','api','auth','static','gallery','health','docs','redoc','openapi','o','a','privacy','terms'} or re.fullmatch(r'org-[a-f0-9]{32}',body.slug):
            raise HTTPException(422,'That organization prefix is reserved.')
        try:
            with store.transaction() as db:
                operator=platform_operator(db,request,True)
                if db.get(OrganizationAlias,body.slug):raise HTTPException(409,'That organization prefix is already in use.')
                org=Organization(name=body.name,slug=body.slug,local_accounts_enabled=True)
                db.add(org);db.flush()
                db.add(OrganizationAlias(slug=body.slug,org_id=org.id))
                audit(db,operator.id,org.id,'organization.provision',org.id)
                return {'id': org.id, 'name': org.name, 'slug': org.slug, 'gallery_name': org.name,
                        'gallery_enabled': org.gallery_enabled, 'gallery_url': settings.base_url + '/' + org.slug}
        except IntegrityError:raise HTTPException(409,'That organization prefix is already in use.') from None

    @router.put('/organizations/{org_id}/gallery')
    def gallery(org_id: str, body: GallerySettings, request: Request):
        try:
            with store.transaction() as db:
                actor = platform_operator(db, request, True)
                org = db.scalar(select(Organization).where(Organization.id == org_id).with_for_update())
                if not org or org.archived:
                    raise HTTPException(404, 'Active organization not found.')
                set_gallery(db, org, body)
                audit(db, actor.id, org_id, 'organization.gallery', org_id)
                return {'slug': org.slug, 'gallery_url': settings.base_url + '/' + org.slug,
                        'gallery_enabled': org.gallery_enabled, 'gallery_name': org.gallery_name or org.name}
        except IntegrityError:
            raise HTTPException(409, 'That organization link is already in use.') from None

    @router.get('/organizations/{org_id}/conversation-limit')
    def get_conversation_limit(org_id: str, request: Request):
        with store.transaction() as db:
            platform_operator(db, request)
            org = db.get(Organization, org_id)
            if not org or org.archived:
                raise HTTPException(404, 'Active organization not found.')
            return {'turns': org.conversation_turn_ceiling, 'can_change': org.id != DEFAULT_ID}

    @router.put('/organizations/{org_id}/conversation-limit')
    def put_conversation_limit(org_id: str, body: ConversationLimit, request: Request):
        with store.transaction() as db:
            actor = platform_operator(db, request, True)
            org = db.get(Organization, org_id, with_for_update=True)
            if not org or org.archived:
                raise HTTPException(404, 'Active organization not found.')
            if org.id == DEFAULT_ID and body.turns > DEFAULT_TURN_LIMIT:
                raise HTTPException(422, 'Approve a named organization rather than the shared Contributors workspace.')
            org.conversation_turn_ceiling = body.turns
            audit(db, actor.id, org_id, 'organization.conversation_limit', org_id)
            return {'turns': org.conversation_turn_ceiling, 'can_change': org.id != DEFAULT_ID}

    def speech_view(org):
        return {
            'paid_voice_enabled': org.paid_voice_enabled,
            'paid_voice_daily_calls': org.paid_voice_daily_calls,
            'speech_configured': hosted_voice_configured(settings),
        }

    @router.get('/organizations/{org_id}/speech')
    def get_speech(org_id: str, request: Request):
        with store.transaction() as db:
            platform_operator(db, request)
            org = db.get(Organization, org_id)
            if not org:
                raise HTTPException(404, 'Organization not found.')
            return speech_view(org)

    @router.put('/organizations/{org_id}/speech')
    def put_speech(org_id: str, body: PaidSpeechSettings, request: Request):
        with store.transaction() as db:
            actor = platform_operator(db, request, True)
            org = db.scalar(select(Organization).where(Organization.id == org_id).with_for_update())
            if not org or org.archived:
                raise HTTPException(404, 'Active organization not found.')
            if body.paid_voice_enabled and not org.paid_voice_enabled and not hosted_voice_configured(settings):
                raise HTTPException(422, 'The operator must configure paid speech services first.')
            org.paid_voice_enabled = body.paid_voice_enabled
            org.paid_voice_daily_calls = body.paid_voice_daily_calls
            audit(db, actor.id, org_id, 'organization.speech', org_id)
            return speech_view(org)

    @router.get('/organizations/{org_id}/usage')
    def usage(org_id: str, request: Request, days: int=Query(30,ge=1,le=366)):
        with store.transaction() as db:
            platform_operator(db,request)
            if not db.get(Organization,org_id):raise HTTPException(404,'Organization not found.')
            return usage_report(db,days,org_id)

    def active_tool_org(db, org_id, lock=False):
        org = db.get(Organization, org_id, with_for_update=lock)
        if not org or org.archived:
            raise HTTPException(404, "Active organization not found.")
        return org

    def tool_view(org):
        approved = granted_tools(settings, org.id, org)
        return [{"key": key, "title": tool.title, "description": tool.description,
                 "approved": key in approved} for key, tool in REGISTRY.items()]

    @router.get("/organizations/{org_id}/resource-directory")
    def resource_directory(org_id: str, request: Request):
        with store.transaction() as db:
            platform_operator(db, request)
            org = active_tool_org(db, org_id)
            return {"count": len(org.resource_directory or [])}

    @router.get("/organizations/{org_id}/resource-directory.csv")
    def download_resource_directory(org_id: str, request: Request):
        with store.transaction() as db:
            platform_operator(db, request)
            org = active_tool_org(db, org_id)
            return Response(export_csv(org.resource_directory or []), media_type="text/csv", headers={
                "Content-Disposition": 'attachment; filename="resource-directory.csv"',
                "Cache-Control": "no-store",
            })

    @router.get("/organizations/{org_id}/resource-directory.json")
    def download_open311(org_id: str, request: Request, response: Response):
        with store.transaction() as db:
            platform_operator(db, request)
            rows = active_tool_org(db, org_id).resource_directory
            if not has_open311(rows):
                raise HTTPException(404, "This directory has no Open311 source.")
            response.headers["Content-Disposition"] = 'attachment; filename="services.json"'
            response.headers["Cache-Control"] = "no-store"
            return [row["open311"] for row in rows]

    @router.put("/organizations/{org_id}/resource-directory")
    async def save_resource_directory(org_id: str, request: Request, town: str = "", website: str = ""):
        with store.transaction() as db:
            platform_operator(db, request, True)
            active_tool_org(db, org_id)
        media = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if media not in ("text/csv", "application/json"):
            raise HTTPException(415, "Upload a CSV or an Open311 JSON service list.")
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > DIRECTORY_BYTES:
                raise HTTPException(413, "Choose a file up to 2 MB.")
            raw.extend(chunk)
        try:
            rows = (parse_open311(bytes(raw), town, website) if media == "application/json"
                    else parse_csv(bytes(raw)))
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        with store.transaction() as db:
            actor = platform_operator(db, request, True)
            org = active_tool_org(db, org_id, lock=True)
            org.resource_directory = rows
            audit(db, actor.id, org.id, "resource_directory.replace", str(len(rows)))
        return {"count": len(rows), "categories": categories(rows)}

    @router.get("/organizations/{org_id}/tool-grants")
    def get_tool_grants(org_id: str, request: Request):
        with store.transaction() as db:
            platform_operator(db, request)
            return tool_view(active_tool_org(db, org_id))

    @router.put("/organizations/{org_id}/tool-grants/{key}")
    def put_tool_grant(org_id: str, key: str, body: ApprovalToggle, request: Request):
        with store.transaction() as db:
            actor = platform_operator(db, request, True)
            org = active_tool_org(db, org_id, lock=True)
            if key not in REGISTRY:
                raise HTTPException(404, "Installed tool not found.")
            approved = set(granted_tools(settings, org_id, org))
            if body.approved:
                approved.add(key)
            else:
                approved.discard(key)
            org.registered_tool_grants = sorted(approved)
            audit(db, actor.id, org_id, "tool.approve" if body.approved else "tool.revoke", key)
            return tool_view(org)

    @router.put("/organizations/{org_id}/members/{user_id}/rule-publishing")
    def put_rule_publishing(org_id: str, user_id: str, body: ApprovalToggle, request: Request):
        with store.transaction() as db:
            actor = platform_operator(db, request, True)
            org = active_tool_org(db, org_id, lock=True)
            if org.id == DEFAULT_ID:
                raise HTTPException(404, "Rule sharing is unavailable in Contributed.")
            member = db.get(Membership, (org.id, user_id), with_for_update=True)
            if not member or member.role != "member":
                raise HTTPException(404, "Ordinary organization member not found.")
            member.rule_publishing_grant = body.approved
            audit(db, actor.id, org.id, "rule_publishing.approve" if body.approved else "rule_publishing.revoke", user_id)
            return {"approved": member.rule_publishing_grant}

    @router.get('/organizations/{org_id}/members')
    def members(org_id: str, request: Request):
        with store.transaction() as db:
            platform_operator(db,request)
            org = db.get(Organization, org_id)
            if not org:raise HTTPException(404,'Organization not found.')
            stmt = (select(User, Membership).join(Membership, Membership.user_id == User.id)
                    .where(Membership.org_id == org_id).options(undefer(Membership.rule_publishing_grant))
                    .order_by(User.name))
            return [{"id": u.id, "name": u.name, "email": u.email, "role": m.role, "approved": u.author_approved,
                     "rule_publishing_approved": may_share_rules(settings, org, m)} for u, m in db.execute(stmt)]

    @router.post('/organizations/{org_id}/invitations')
    def invite(org_id: str, body: SchoolInvite, request: Request):
        raw=token()
        with store.transaction() as db:
            operator=platform_operator(db,request,True)
            org=db.get(Organization,org_id)
            if not org:raise HTTPException(404,'Organization not found.')
            if org.id == DEFAULT_ID and body.role != "member":raise HTTPException(422, "Contributors must be ordinary members.")
            if org.archived:raise HTTPException(409,'Restore the organization before inviting members.')
            existing=db.scalar(select(User.id).join(Membership, Membership.user_id==User.id).where(Membership.org_id==org.id,func.lower(User.email)==body.email).limit(1))
            if existing:raise HTTPException(409,'This person is already a member. Use Hosting approvals for approval, or organization member settings to change their role.')
            invitation=Invitation(token_hash=digest(raw),org_id=org.id,role=body.role,recipient_email=body.email,grants_hosting=True,expires=time.time()+7*86400)
            db.add(invitation)
            audit(db,operator.id,org.id,'invitation.provision',invitation.token_hash)
            return {'url':f'{settings.base_url}/#invite={raw}','expires':invitation.expires,'email':body.email,'id':invitation.token_hash}

    @router.get('/organizations/{org_id}/invitations')
    def invitations(org_id: str,request: Request):
        with store.transaction() as db:
            platform_operator(db,request)
            return [{'id':i.token_hash,'email':i.recipient_email,'role':i.role,'expires':i.expires,'hosting_approved':i.grants_hosting} for i in db.scalars(select(Invitation).where(Invitation.org_id==org_id,Invitation.used.is_(False),Invitation.expires>time.time()).order_by(Invitation.expires))]

    @router.delete('/organizations/{org_id}/invitations/{invitation_id}')
    def revoke(org_id: str,invitation_id: str,request: Request):
        with store.transaction() as db:
            operator=platform_operator(db,request,True)
            invite=db.scalar(select(Invitation).where(Invitation.token_hash==invitation_id,Invitation.org_id==org_id).with_for_update())
            if not invite:raise HTTPException(404,'Invitation not found.')
            invite.used=True
            audit(db,operator.id,org_id,'invitation.revoke',invitation_id)
            return {'revoked':True}
    return router
