"""The shared workspace for authors who have no assigned organization."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .models import Bot, Membership, Organization, OrganizationAlias

DEFAULT_ID = "00000000000000000000000000000001"


def contributor_workspace(db):
    insert = pg_insert if db.bind.dialect.name == "postgresql" else sqlite_insert
    db.execute(
        insert(Organization)
        .values(id=DEFAULT_ID, name="default", slug="contributed", gallery_enabled=True)
        .on_conflict_do_nothing(index_elements=["id"])
    )
    db.execute(
        insert(OrganizationAlias)
        .values(slug="contributed", org_id=DEFAULT_ID)
        .on_conflict_do_nothing(index_elements=["slug"])
    )
    if db.get(OrganizationAlias, "contributed").org_id != DEFAULT_ID:
        raise HTTPException(
            409,
            "The contributed prefix is already assigned. Contact the service operator.",
        )
    return db.get(Organization, DEFAULT_ID)


def has_contributions(db, user_id):
    return (
        db.scalar(
            select(Bot.id)
            .where(Bot.org_id == DEFAULT_ID, Bot.owner_id == user_id)
            .limit(1)
        )
        is not None
    )


def leave_unused_default(db, user_id):
    fallback = db.get(Membership, (DEFAULT_ID, user_id))
    if fallback and not has_contributions(db, user_id):
        db.delete(fallback)
