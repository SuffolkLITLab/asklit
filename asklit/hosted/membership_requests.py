"""Organization discovery, owner review and service operator transfers."""

from time import time as current_time

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import func, select

from .access import ensure_links, matches_signin_rules
from .contributors import DEFAULT_ID, leave_unused_default
from .models import (
    Bot,
    Identity,
    JoinRequest,
    LocalAccount,
    Membership,
    Organization,
    User,
)
from .security import audit, login_session, membership
from .usage import platform_operator


def membership_requests_router(settings, store):
    router = APIRouter(prefix="/api")

    def owner(db, org_id, user_id):
        if membership(db, org_id, user_id, True).role != "owner":
            raise HTTPException(403, "Only the organization owner can review requests.")

    def lock_user(db, user_id):
        return db.scalar(select(User).where(User.id == user_id).with_for_update())

    @router.get("/account/organizations")
    def discover(request: Request, q: str = Query("", max_length=200)):
        with store.transaction() as db:
            session = login_session(db, request)
            local = db.get(LocalAccount, session.user_id)
            if local and local.managed_org_id != DEFAULT_ID:
                return []
            owned = select(Membership.org_id).where(Membership.role == "owner")
            joined = select(Membership.org_id).where(
                Membership.user_id == session.user_id
            )
            query = select(Organization).where(
                Organization.accepts_requests.is_(True),
                Organization.id.in_(owned),
                Organization.id.not_in(joined),
                Organization.archived.is_(False),
                Organization.id != DEFAULT_ID,
            )
            term = q.strip().lower()
            if term:
                query = query.where(
                    func.lower(Organization.name).contains(term, autoescape=True)
                    | Organization.slug.contains(term, autoescape=True)
                )
            identities = list(
                db.scalars(select(Identity).where(Identity.user_id == session.user_id))
            )
            requests = dict(
                db.execute(
                    select(JoinRequest.org_id, JoinRequest.retry_after).where(
                        JoinRequest.user_id == session.user_id
                    )
                ).all()
            )
            now = current_time()
            return [
                {
                    "id": org.id,
                    "name": org.name,
                    "slug": org.slug,
                    "pending": org.id in requests and requests[org.id] is None,
                    "retry_after": requests.get(org.id)
                    if (requests.get(org.id) or 0) > now
                    else None,
                    "matches_signin": matches_signin_rules(org, identities),
                }
                for org in db.scalars(
                    query.order_by(Organization.name, Organization.id).limit(50)
                )
            ]

    @router.post("/account/organizations/{org_id}/request")
    def apply(org_id: str, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            org = db.scalar(
                select(Organization)
                .where(Organization.id == org_id)
                .with_for_update(read=True)
            )
            lock_user(db, session.user_id)
            local = db.get(LocalAccount, session.user_id)
            if local and local.managed_org_id != DEFAULT_ID:
                raise HTTPException(
                    409, "Ask the service administrator to move this managed account."
                )
            if (
                not org
                or not org.accepts_requests
                or org.archived
                or org.id == DEFAULT_ID
                or not db.scalar(
                    select(Membership.user_id)
                    .where(Membership.org_id == org_id, Membership.role == "owner")
                    .limit(1)
                )
            ):
                raise HTTPException(404, "Organization unavailable for requests.")
            if db.get(Membership, (org_id, session.user_id)):
                raise HTTPException(409, "Already a member.")
            item = db.get(JoinRequest, (org_id, session.user_id))
            if item and item.retry_after and item.retry_after > current_time():
                raise HTTPException(
                    429,
                    "Please wait seven days after a declined request before applying again.",
                )
            if not item or item.retry_after is not None:
                if item:
                    item.retry_after = None
                else:
                    db.add(JoinRequest(org_id=org_id, user_id=session.user_id))
                audit(
                    db, session.user_id, org_id, "membership.request", session.user_id
                )
            return {"pending": True}

    @router.get("/organizations/{org_id}/requests")
    def pending(org_id: str, request: Request):
        with store.transaction() as db:
            owner(db, org_id, login_session(db, request).user_id)
            return [
                {"id": u.id, "name": u.name, "email": u.email}
                for u in db.scalars(
                    select(User)
                    .join(JoinRequest)
                    .where(
                        JoinRequest.org_id == org_id, JoinRequest.retry_after.is_(None)
                    )
                    .order_by(User.name)
                )
            ]

    @router.post("/organizations/{org_id}/requests/{user_id}")
    def review(org_id: str, user_id: str, approve: bool, request: Request):
        with store.transaction() as db:
            session = login_session(db, request, True)
            lock_user(db, user_id)
            owner(db, org_id, session.user_id)
            item = db.get(JoinRequest, (org_id, user_id))
            if not item or item.retry_after is not None:
                raise HTTPException(404, "Request already reviewed.")
            if approve and not db.get(Membership, (org_id, user_id)):
                local = db.get(LocalAccount, user_id)
                if local and local.managed_org_id != DEFAULT_ID:
                    raise HTTPException(
                        409,
                        "Ask the service administrator to move this managed account.",
                    )
                db.add(Membership(org_id=org_id, user_id=user_id, role="member"))
                leave_unused_default(db, user_id)
            if approve:
                db.delete(item)
            else:
                item.retry_after = current_time() + 7 * 86400
            audit(
                db,
                session.user_id,
                org_id,
                "membership.approve" if approve else "membership.decline",
                user_id,
            )
            return {"approved": approve}

    @router.get("/operator/move-destinations")
    def move_destinations(request: Request):
        with store.transaction() as db:
            platform_operator(db, request)
            return [
                {"id": org.id, "name": org.name, "slug": org.slug or "org-" + org.id}
                for org in db.scalars(
                    select(Organization)
                    .where(Organization.archived.is_(False))
                    .order_by(Organization.name, Organization.id)
                )
            ]

    @router.post(
        "/operator/organizations/{org_id}/members/{user_id}/move/{destination}"
    )
    def move(org_id: str, user_id: str, destination: str, request: Request):
        with store.transaction() as db:
            actor = platform_operator(db, request, True)
            orgs = {
                o.id: o
                for o in db.scalars(
                    select(Organization)
                    .where(Organization.id.in_([org_id, destination]))
                    .order_by(Organization.id)
                    .with_for_update()
                )
            }
            if len(orgs) != 2 or orgs[destination].archived:
                raise HTTPException(409, "Choose another active organization.")
            user = lock_user(db, user_id)
            source = db.get(Membership, (org_id, user_id))
            if not source:
                raise HTTPException(404, "Source membership not found.")
            if source.role == "owner" and not db.scalar(
                select(Membership.user_id)
                .where(
                    Membership.org_id == org_id,
                    Membership.role == "owner",
                    Membership.user_id != user_id,
                )
                .limit(1)
            ):
                raise HTTPException(
                    409, "Assign another owner before moving the last owner."
                )
            local = db.get(LocalAccount, user_id)
            if local and user.platform_admin:
                raise HTTPException(
                    409,
                    "Remove platform administration before transferring management of this login.",
                )
            if local:
                local.managed_org_id = destination
            if not db.get(Membership, (destination, user_id)):
                db.add(Membership(org_id=destination, user_id=user_id, role="member"))
            bots = db.scalars(
                select(Bot).where(Bot.org_id == org_id, Bot.owner_id == user_id)
                .order_by(Bot.id).with_for_update()
            ).all()
            for bot in bots:
                previous_slug = bot.slug
                bot.org_id = destination
                bot.slug = None
                bot.version += 1
                bot.access_version += 1
                ensure_links(db, bot, preferred_slug=previous_slug)
                audit(db, actor.id, destination, "bot.move", bot.id)
            db.delete(source)
            pending = db.get(JoinRequest, (destination, user_id))
            if pending:
                db.delete(pending)
            audit(db, actor.id, org_id, "membership.move.out", user_id)
            audit(db, actor.id, destination, "membership.move.in", user_id)
            return {"org_id": destination, "moved_asklits": len(bots)}

    return router
