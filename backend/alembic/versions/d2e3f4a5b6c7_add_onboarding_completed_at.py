"""Track first-practice onboarding completion on users."""
from alembic import op
import sqlalchemy as sa

revision = "d2e3f4a5b6c7"
down_revision = "c1f2a3b4c5d6"
branch_labels = depends_on = None


def upgrade():
    op.add_column("users", sa.Column("onboarding_completed_at", sa.DateTime(), nullable=True))
    # Accounts that existed before onboarding shipped are already past it.
    op.execute("UPDATE users SET onboarding_completed_at = now()")


def downgrade():
    op.drop_column("users", "onboarding_completed_at")
