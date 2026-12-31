"""Add operator-approved organization limits and per-AskLIT limits."""
import sqlalchemy as sa
from alembic import op

revision = "e93f8610a7c2"
down_revision = "f156a67da860"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("hosted_organizations", sa.Column("conversation_turn_ceiling", sa.Integer(), nullable=False, server_default="12"))
    op.add_column("hosted_bots", sa.Column("conversation_turn_limit", sa.Integer(), nullable=False, server_default="12"))


def downgrade():
    op.drop_column("hosted_bots", "conversation_turn_limit")
    op.drop_column("hosted_organizations", "conversation_turn_ceiling")
