"""Cache generated opening audio independently of participant conversations."""
from alembic import op
import sqlalchemy as sa

revision = "d761331bc2a4"
down_revision = "ade4d8a1a313"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("hosted_voice_openings",
        sa.Column("bot_id", sa.String(32), sa.ForeignKey("hosted_bots.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("signature", sa.String(64), primary_key=True),
        sa.Column("text_hash", sa.String(64), nullable=False),
        sa.Column("generation", sa.String(32), nullable=False),
        sa.Column("started", sa.Float(), nullable=False),
        sa.Column("audio", sa.LargeBinary(), nullable=True))


def downgrade():
    op.drop_table("hosted_voice_openings")
