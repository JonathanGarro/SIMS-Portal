"""Record when an emergency was closed out

Revision ID: b3e9c2a7d4f1
Revises: f2c8a4d1b6e3
Create Date: 2026-12-13 12:00:00.000000

SIMS Remote Coordinator rights now end a set time after the emergency is closed
out (SIMS_CO_DAYS_AFTER_CLOSEOUT, see permissions.py), so the close needs a date.
Emergencies that are already Closed get their last update time (or creation time)
as a best guess, which for nearly all of them is long past the grace period.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b3e9c2a7d4f1'
down_revision = 'f2c8a4d1b6e3'
branch_labels = None
depends_on = None


def upgrade():
	op.add_column('emergency', sa.Column('closed_at', sa.DateTime(), nullable=True))
	op.execute("UPDATE emergency SET closed_at = COALESCE(updated_at, created_at) WHERE emergency_status = 'Closed'")


def downgrade():
	op.drop_column('emergency', 'closed_at')
