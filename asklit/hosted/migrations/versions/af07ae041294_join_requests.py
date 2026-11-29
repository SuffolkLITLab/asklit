"""Pending requests for organization membership."""

from alembic import op
import sqlalchemy as sa

revision = "af07ae041294"
down_revision = "fc861b642889"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("hosted_organizations", sa.Column("gallery_name", sa.String(200)))
    op.create_table(
        "hosted_join_requests",
        sa.Column(
            "org_id",
            sa.String(32),
            sa.ForeignKey("hosted_organizations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "user_id",
            sa.String(32),
            sa.ForeignKey("hosted_users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )


def downgrade():
    op.drop_column("hosted_organizations", "gallery_name")
    op.drop_table("hosted_join_requests")
