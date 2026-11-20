import sqlalchemy as sa
from alembic import op

from migrations.monitoring import Views

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        for statement in Views().adding():
            op.execute(sa.text(statement))


def downgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        for statement in Views().removing():
            op.execute(sa.text(statement))
