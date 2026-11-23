import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("policy_profiles") as batch:
        batch.drop_column("approved_at")
        batch.drop_column("approved_by")
        batch.drop_column("status")


def downgrade() -> None:
    with op.batch_alter_table("policy_profiles") as batch:
        batch.add_column(sa.Column("status", sa.String(16), nullable=False, server_default="draft"))
        batch.add_column(
            sa.Column("approved_by", sa.String(128), nullable=False, server_default="")
        )
        batch.add_column(sa.Column("approved_at", sa.DateTime(), nullable=True))
