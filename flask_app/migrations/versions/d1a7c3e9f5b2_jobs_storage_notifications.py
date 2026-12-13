"""Job queue, product assets and notification log

Revision ID: d1a7c3e9f5b2
Revises: f2c8a4d1b6e3
Create Date: 2026-12-13 06:50:08.064818

2.0 phase-1 plumbing (docs/v2/09-jobs-storage-deploy.md):
- job: the Postgres-backed background job queue (`flask worker`)
- product_asset: files stored for a product (its original upload, its cover)
- notification_log / notification_preference: the notification service
Adds new tables only; nothing existing changes.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = 'd1a7c3e9f5b2'
down_revision = 'f2c8a4d1b6e3'
branch_labels = None
depends_on = None


def upgrade():
	op.create_table(
		'job',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('name', sa.String(length=100), nullable=False),
		sa.Column('queue', sa.String(length=50), server_default='default', nullable=False),
		sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
		sa.Column('status', sa.String(length=20), server_default='queued', nullable=False),
		sa.Column('attempts', sa.Integer(), server_default='0', nullable=False),
		sa.Column('max_attempts', sa.Integer(), server_default='5', nullable=False),
		sa.Column('run_at', sa.DateTime(), nullable=False),
		sa.Column('idempotency_key', sa.String(length=200), nullable=True),
		sa.Column('locked_at', sa.DateTime(), nullable=True),
		sa.Column('locked_by', sa.String(length=100), nullable=True),
		sa.Column('last_error', sa.Text(), nullable=True),
		sa.Column('result', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
		sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.Column('finished_at', sa.DateTime(), nullable=True),
		sa.PrimaryKeyConstraint('id'),
		sa.UniqueConstraint('idempotency_key', name='uq_job_idempotency_key'),
	)
	op.create_index('ix_job_claim', 'job', ['queue', 'status', 'run_at'])

	op.create_table(
		'product_asset',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('product_id', sa.Integer(), nullable=False),
		sa.Column('kind', sa.String(length=20), nullable=False),
		sa.Column('storage_key', sa.String(length=500), nullable=False),
		sa.Column('filename', sa.String(length=300), nullable=True),
		sa.Column('content_type', sa.String(length=150), nullable=True),
		sa.Column('size_bytes', sa.BigInteger(), nullable=True),
		sa.Column('width', sa.Integer(), nullable=True),
		sa.Column('height', sa.Integer(), nullable=True),
		sa.Column('source', sa.String(length=20), nullable=True),
		sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.ForeignKeyConstraint(['product_id'], ['portfolio.id'], ondelete='CASCADE'),
		sa.PrimaryKeyConstraint('id'),
	)
	op.create_index('ix_product_asset_product_id_kind', 'product_asset', ['product_id', 'kind'])

	op.create_table(
		'notification_log',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('user_id', sa.Integer(), nullable=False),
		sa.Column('kind', sa.String(length=50), nullable=False),
		sa.Column('channel', sa.String(length=20), nullable=False),
		sa.Column('status', sa.String(length=20), nullable=False),
		sa.Column('error', sa.Text(), nullable=True),
		sa.Column('job_id', sa.Integer(), nullable=True),
		sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
		sa.PrimaryKeyConstraint('id'),
	)
	op.create_index('ix_notification_log_user_id_created_at', 'notification_log', ['user_id', 'created_at'])

	op.create_table(
		'notification_preference',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('user_id', sa.Integer(), nullable=False),
		sa.Column('kind', sa.String(length=50), server_default='*', nullable=False),
		sa.Column('channel', sa.String(length=20), nullable=False),
		sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
		sa.PrimaryKeyConstraint('id'),
		sa.UniqueConstraint('user_id', 'kind', name='uq_notification_preference_user_kind'),
	)


def downgrade():
	op.drop_table('notification_preference')
	op.drop_index('ix_notification_log_user_id_created_at', table_name='notification_log')
	op.drop_table('notification_log')
	op.drop_index('ix_product_asset_product_id_kind', table_name='product_asset')
	op.drop_table('product_asset')
	op.drop_index('ix_job_claim', table_name='job')
	op.drop_table('job')
