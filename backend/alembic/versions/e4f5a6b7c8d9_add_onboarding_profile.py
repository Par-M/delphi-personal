"""Store the situations and role chosen during onboarding."""
from alembic import op
import sqlalchemy as sa

revision = "e4f5a6b7c8d9"
down_revision = "d2e3f4a5b6c7"
branch_labels = depends_on = None


def upgrade():
    op.add_column("users", sa.Column("onboarding_profile", sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("users", "onboarding_profile")
