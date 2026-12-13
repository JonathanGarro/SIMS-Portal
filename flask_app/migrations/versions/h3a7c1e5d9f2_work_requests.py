"""Requests: work asked of the SIMS network, with assignees, products, activity and intake links

Revision ID: h3a7c1e5d9f2
Revises: d1a7c3e9f5b2
Create Date: 2026-12-13 12:00:00

docs/v2/11-requests.md. Adds new tables only; nothing existing changes.
"""
from alembic import op
import sqlalchemy as sa


revision = 'h3a7c1e5d9f2'
down_revision = 'd1a7c3e9f5b2'
branch_labels = None
depends_on = None

STATUSES = ('new', 'triaged', 'assigned', 'in_progress', 'delivered', 'closed', 'declined')
PRIORITIES = ('urgent', 'high', 'normal', 'low')


def upgrade():
	op.create_table(
		'request_intake_link',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('emergency_id', sa.Integer(), nullable=False),
		sa.Column('token', sa.String(length=64), nullable=False),
		sa.Column('created_by_id', sa.Integer(), nullable=True),
		sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.Column('revoked_at', sa.DateTime(), nullable=True),
		sa.Column('revoked_by_id', sa.Integer(), nullable=True),
		sa.Column('last_used_at', sa.DateTime(), nullable=True),
		sa.Column('use_count', sa.Integer(), server_default='0', nullable=False),
		sa.ForeignKeyConstraint(['emergency_id'], ['emergency.id'], ondelete='CASCADE'),
		sa.ForeignKeyConstraint(['created_by_id'], ['user.id'], ondelete='SET NULL'),
		sa.ForeignKeyConstraint(['revoked_by_id'], ['user.id'], ondelete='SET NULL'),
		sa.PrimaryKeyConstraint('id'),
	)
	op.create_index('ix_request_intake_link_token', 'request_intake_link', ['token'], unique=True)
	op.create_index('ix_request_intake_link_emergency_id', 'request_intake_link', ['emergency_id'])

	op.create_table(
		'work_request',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('emergency_id', sa.Integer(), nullable=False),
		sa.Column('title', sa.String(length=200), nullable=False),
		sa.Column('details', sa.Text(), nullable=True),
		sa.Column('product_type', sa.String(length=100), nullable=True),
		sa.Column('priority', sa.String(length=20), server_default='normal', nullable=False),
		sa.Column('due_date', sa.Date(), nullable=True),
		sa.Column('requester_id', sa.Integer(), nullable=True),
		sa.Column('requester_name', sa.String(length=200), nullable=True),
		sa.Column('requester_org_type', sa.String(length=20), nullable=True),
		sa.Column('requester_org', sa.String(length=200), nullable=True),
		sa.Column('requester_email', sa.String(length=200), nullable=True),
		sa.Column('source', sa.String(length=20), server_default='portal', nullable=False),
		sa.Column('intake_link_id', sa.Integer(), nullable=True),
		sa.Column('status', sa.String(length=20), server_default='new', nullable=False),
		sa.Column('status_reason', sa.Text(), nullable=True),
		sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.Column('updated_at', sa.DateTime(), nullable=True),
		sa.Column('triaged_at', sa.DateTime(), nullable=True),
		sa.Column('delivered_at', sa.DateTime(), nullable=True),
		sa.Column('closed_at', sa.DateTime(), nullable=True),
		sa.ForeignKeyConstraint(['emergency_id'], ['emergency.id'], ondelete='CASCADE'),
		sa.ForeignKeyConstraint(['requester_id'], ['user.id'], ondelete='SET NULL'),
		sa.ForeignKeyConstraint(['intake_link_id'], ['request_intake_link.id'], ondelete='SET NULL'),
		sa.CheckConstraint(f"status IN ({', '.join(repr(s) for s in STATUSES)})", name='ck_work_request_status'),
		sa.CheckConstraint(f"priority IN ({', '.join(repr(p) for p in PRIORITIES)})", name='ck_work_request_priority'),
		sa.PrimaryKeyConstraint('id'),
	)
	op.create_index('ix_work_request_emergency_status', 'work_request', ['emergency_id', 'status'])

	op.create_table(
		'work_request_assignee',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('request_id', sa.Integer(), nullable=False),
		sa.Column('user_id', sa.Integer(), nullable=False),
		sa.Column('added_by_id', sa.Integer(), nullable=True),
		sa.Column('volunteered', sa.Boolean(), server_default=sa.false(), nullable=False),
		sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.ForeignKeyConstraint(['request_id'], ['work_request.id'], ondelete='CASCADE'),
		sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
		sa.ForeignKeyConstraint(['added_by_id'], ['user.id'], ondelete='SET NULL'),
		sa.PrimaryKeyConstraint('id'),
		sa.UniqueConstraint('request_id', 'user_id', name='uq_work_request_assignee'),
	)
	op.create_index('ix_work_request_assignee_user_id', 'work_request_assignee', ['user_id'])

	op.create_table(
		'work_request_product',
		sa.Column('request_id', sa.Integer(), nullable=False),
		sa.Column('product_id', sa.Integer(), nullable=False),
		sa.Column('linked_by_id', sa.Integer(), nullable=True),
		sa.Column('linked_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.ForeignKeyConstraint(['request_id'], ['work_request.id'], ondelete='CASCADE'),
		sa.ForeignKeyConstraint(['product_id'], ['portfolio.id'], ondelete='CASCADE'),
		sa.ForeignKeyConstraint(['linked_by_id'], ['user.id'], ondelete='SET NULL'),
		sa.PrimaryKeyConstraint('request_id', 'product_id'),
	)

	op.create_table(
		'work_request_event',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('request_id', sa.Integer(), nullable=False),
		sa.Column('user_id', sa.Integer(), nullable=True),
		sa.Column('kind', sa.String(length=20), nullable=False),
		sa.Column('from_status', sa.String(length=20), nullable=True),
		sa.Column('to_status', sa.String(length=20), nullable=True),
		sa.Column('subject_user_id', sa.Integer(), nullable=True),
		sa.Column('product_id', sa.Integer(), nullable=True),
		sa.Column('body', sa.Text(), nullable=True),
		sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.ForeignKeyConstraint(['request_id'], ['work_request.id'], ondelete='CASCADE'),
		sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='SET NULL'),
		sa.ForeignKeyConstraint(['subject_user_id'], ['user.id'], ondelete='SET NULL'),
		sa.ForeignKeyConstraint(['product_id'], ['portfolio.id'], ondelete='SET NULL'),
		sa.PrimaryKeyConstraint('id'),
	)
	op.create_index('ix_work_request_event_request_id', 'work_request_event', ['request_id', 'id'])


def downgrade():
	op.drop_index('ix_work_request_event_request_id', table_name='work_request_event')
	op.drop_table('work_request_event')
	op.drop_table('work_request_product')
	op.drop_index('ix_work_request_assignee_user_id', table_name='work_request_assignee')
	op.drop_table('work_request_assignee')
	op.drop_index('ix_work_request_emergency_status', table_name='work_request')
	op.drop_table('work_request')
	op.drop_index('ix_request_intake_link_emergency_id', table_name='request_intake_link')
	op.drop_index('ix_request_intake_link_token', table_name='request_intake_link')
	op.drop_table('request_intake_link')
