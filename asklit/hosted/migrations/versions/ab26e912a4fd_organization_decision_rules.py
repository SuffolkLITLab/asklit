"""Add an organization-scoped decision-rule library."""

import sqlalchemy as sa
from alembic import op

revision = "ab26e912a4fd"
down_revision = "d761331bc2a4"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "hosted_organizations",
        sa.Column("decision_rules", sa.JSON(), server_default="[]", nullable=False),
    )


def downgrade():
    op.drop_column("hosted_organizations", "decision_rules")
