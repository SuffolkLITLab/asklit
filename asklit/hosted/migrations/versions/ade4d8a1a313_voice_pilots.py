"""Allow administrators to disable individual voice pilots for a school."""
from alembic import op
import sqlalchemy as sa

revision = "ade4d8a1a313"
down_revision = "b44a21f36c90"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("hosted_users", "hosted_organizations"):
        op.add_column(table, sa.Column("voice_keys", sa.JSON(), nullable=False, server_default="{}"))
    op.add_column("hosted_organizations", sa.Column("organization_voice_billing", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("hosted_bots", sa.Column("creator_voice_grants", sa.JSON(), nullable=False, server_default="[]"))
    op.add_column("hosted_organizations", sa.Column("disabled_voice_pilots", sa.JSON(), nullable=False, server_default="[]"))


def downgrade():
    op.drop_column("hosted_bots", "creator_voice_grants")
    op.drop_column("hosted_organizations", "organization_voice_billing")
    for table in ("hosted_users", "hosted_organizations"):
        op.drop_column(table, "voice_keys")
    op.drop_column("hosted_organizations", "disabled_voice_pilots")
