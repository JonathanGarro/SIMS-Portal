"""GO event cache and emergency setup steps

Revision ID: i4b2d6f8a1c3
Revises: d1a7c3e9f5b2
Create Date: 2026-12-13 12:00:00.000000

Workstream I (start a response from IFRC GO):
- go_event_cache: cached GO event snapshots and documents, refreshed by the GO sync job
- emergency_setup_step: per-step status of the activation wizard's setup jobs
Adds new tables only; nothing existing changes.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = 'i4b2d6f8a1c3'
down_revision = 'd1a7c3e9f5b2'
branch_labels = None
depends_on = None


def upgrade():
	op.create_table(
		'go_event_cache',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('go_event_id', sa.Integer(), nullable=False),
		sa.Column('event', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
		sa.Column('documents', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
		sa.Column('etag', sa.String(length=200), nullable=True),
		sa.Column('last_modified', sa.String(length=100), nullable=True),
		sa.Column('fetched_at', sa.DateTime(), nullable=True),
		sa.Column('checked_at', sa.DateTime(), nullable=True),
		sa.Column('last_error', sa.Text(), nullable=True),
		sa.Column('failures', sa.Integer(), server_default='0', nullable=False),
		sa.Column('next_attempt_at', sa.DateTime(), nullable=True),
		sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.PrimaryKeyConstraint('id'),
		sa.UniqueConstraint('go_event_id'),
	)
	op.create_table(
		'emergency_setup_step',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('emergency_id', sa.Integer(), nullable=False),
		sa.Column('step', sa.String(length=20), nullable=False),
		sa.Column('status', sa.String(length=20), server_default='queued', nullable=False),
		sa.Column('options', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
		sa.Column('detail', sa.Text(), nullable=True),
		sa.Column('result_url', sa.String(length=500), nullable=True),
		sa.Column('job_id', sa.Integer(), nullable=True),
		sa.Column('started_by', sa.Integer(), nullable=True),
		sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.Column('updated_at', sa.DateTime(), nullable=True),
		sa.ForeignKeyConstraint(['emergency_id'], ['emergency.id'], ondelete='CASCADE'),
		sa.ForeignKeyConstraint(['started_by'], ['user.id'], ondelete='SET NULL'),
		sa.PrimaryKeyConstraint('id'),
		sa.UniqueConstraint('emergency_id', 'step', name='uq_emergency_setup_step'),
	)


def downgrade():
	op.drop_table('emergency_setup_step')
	op.drop_table('go_event_cache')
