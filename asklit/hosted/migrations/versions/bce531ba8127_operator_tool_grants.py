"""Add durable operator overrides for tool and author grants."""

import sqlalchemy as sa
from alembic import op

revision = "bce531ba8127"
down_revision = "ab26e912a4fd"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("hosted_organizations", sa.Column("registered_tool_grants", sa.JSON(none_as_null=True), nullable=True))
    op.add_column("hosted_memberships", sa.Column("rule_publishing_grant", sa.Boolean(), nullable=True))


def downgrade():
    op.drop_column("hosted_memberships", "rule_publishing_grant")
    op.drop_column("hosted_organizations", "registered_tool_grants")
