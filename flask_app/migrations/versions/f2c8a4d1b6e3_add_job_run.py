"""Record each run of a background job

Revision ID: f2c8a4d1b6e3
Revises: e5f1a7c3b920
Create Date: 2026-12-11 12:00:00.000000

The admin Scheduled Jobs page shows when each job last ran and whether it
worked. Adds a new table only; nothing existing changes.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'f2c8a4d1b6e3'
down_revision = 'e5f1a7c3b920'
branch_labels = None
depends_on = None


def upgrade():
	op.create_table(
		'job_run',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('job_id', sa.String(length=100), nullable=False),
		sa.Column('trigger', sa.String(length=20), nullable=False),
		sa.Column('user_id', sa.Integer(), nullable=True),
		sa.Column('started_at', sa.DateTime(), nullable=False),
		sa.Column('finished_at', sa.DateTime(), nullable=True),
		sa.Column('status', sa.String(length=20), nullable=False),
		sa.Column('error', sa.Text(), nullable=True),
		sa.ForeignKeyConstraint(['user_id'], ['user.id']),
		sa.PrimaryKeyConstraint('id'),
	)
	op.create_index('ix_job_run_job_id_started_at', 'job_run', ['job_id', 'started_at'])


def downgrade():
	op.drop_index('ix_job_run_job_id_started_at', table_name='job_run')
	op.drop_table('job_run')
