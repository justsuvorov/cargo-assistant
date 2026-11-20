import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "policy_profiles",
        sa.Column("prompt_version", sa.String(64), nullable=False, server_default=""),
    )
    op.add_column(
        "declarations",
        sa.Column("profile_prompt_version", sa.String(64), nullable=False, server_default=""),
    )


def downgrade() -> None:
    with op.batch_alter_table("declarations") as batch:
        batch.drop_column("profile_prompt_version")
    with op.batch_alter_table("policy_profiles") as batch:
        batch.drop_column("prompt_version")
