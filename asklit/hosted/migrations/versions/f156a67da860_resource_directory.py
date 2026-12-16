"""Add an organization-owned resource directory."""

import sqlalchemy as sa
from alembic import op

revision = "f156a67da860"
down_revision = "bce531ba8127"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("hosted_organizations", sa.Column("resource_directory", sa.JSON(none_as_null=True), nullable=True))


def downgrade():
    op.drop_column("hosted_organizations", "resource_directory")
