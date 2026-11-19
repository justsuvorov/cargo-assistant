from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("policies") as batch:
        batch.drop_constraint("uq_policy_package", type_="unique")


def downgrade() -> None:
    op.execute(
        "UPDATE policies SET package_sha = 'legacy-' || CAST(id AS VARCHAR(20)) "
        "WHERE id NOT IN (SELECT MIN(id) FROM policies GROUP BY owner, package_sha)"
    )
    with op.batch_alter_table("policies") as batch:
        batch.create_unique_constraint("uq_policy_package", ["owner", "package_sha"])
