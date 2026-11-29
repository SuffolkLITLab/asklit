"""Reserve the contributor workspace and make membership discovery opt-in."""

from alembic import op
import sqlalchemy as sa

revision = "b44a21f36c90"
down_revision = "af07ae041294"
branch_labels = None
depends_on = None

DEFAULT_ID = "00000000000000000000000000000001"


def upgrade():
    db = op.get_bind()
    params = {"id": DEFAULT_ID}
    conflict = db.scalar(
        sa.text("""
        SELECT org_id FROM hosted_organization_aliases WHERE slug='contributed' AND org_id<>:id
        UNION ALL
        SELECT id FROM hosted_organizations WHERE slug='contributed' AND id<>:id
    """),
        params,
    )
    if conflict:
        raise RuntimeError(
            f"Organization {conflict} already owns the contributed prefix. "
            "Resolve its canonical link and reserved alias before upgrading. Existing public links need a transition plan."
        )
    existing = db.execute(
        sa.text("SELECT slug FROM hosted_organizations WHERE id=:id"), params
    ).first()
    if existing and existing.slug != "contributed":
        raise RuntimeError(
            "The reserved default workspace ID already belongs to another organization."
        )
    if not existing:
        db.execute(
            sa.text("""
            INSERT INTO hosted_organizations (
                id, name, slug, quota_day, calls, gallery_enabled, archived, local_accounts_enabled,
                paid_voice_enabled, paid_voice_daily_calls, allowed_domains, microsoft_tenants
            ) VALUES (:id, 'default', 'contributed', '', 0, true, false, false, false, 100, '[]', '[]')
        """),
            params,
        )
    if not db.scalar(
        sa.text(
            "SELECT org_id FROM hosted_organization_aliases WHERE slug='contributed'"
        )
    ):
        db.execute(
            sa.text(
                "INSERT INTO hosted_organization_aliases (slug, org_id) VALUES ('contributed', :id)"
            ),
            params,
        )
    op.add_column(
        "hosted_organizations",
        sa.Column(
            "accepts_requests", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )
    op.add_column(
        "hosted_join_requests", sa.Column("retry_after", sa.Float(), nullable=True)
    )


def downgrade():
    op.drop_column("hosted_join_requests", "retry_after")
    op.drop_column("hosted_organizations", "accepts_requests")
    # The workspace may already own published AskLits.
