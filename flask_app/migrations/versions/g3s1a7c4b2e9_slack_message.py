"""Slack messages with buttons

Revision ID: g3s1a7c4b2e9
Revises: l3a9c5e1d7f2
Create Date: 2026-12-13 12:00:00.000000

Workstream G (Slack as a front door, docs/v2/10-slack-app.md): slack_message records each
interactive message the Portal sends (product reviews, member approvals, availability
prompts), so a decision taken from one copy updates every copy in place and a second click
can say it is already done. Adds one table; nothing existing changes.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'g3s1a7c4b2e9'
down_revision = 'l3a9c5e1d7f2'
branch_labels = None
depends_on = None


def upgrade():
	op.create_table(
		'slack_message',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('ref', sa.String(length=100), nullable=False),
		sa.Column('user_id', sa.Integer(), nullable=True),
		sa.Column('channel', sa.String(length=40), nullable=False),
		sa.Column('ts', sa.String(length=40), nullable=False),
		sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.Column('resolved_at', sa.DateTime(), nullable=True),
		sa.Column('resolved_by_id', sa.Integer(), nullable=True),
		sa.Column('resolved_text', sa.Text(), nullable=True),
		sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
		sa.ForeignKeyConstraint(['resolved_by_id'], ['user.id'], ondelete='SET NULL'),
		sa.PrimaryKeyConstraint('id'),
		sa.UniqueConstraint('channel', 'ts', name='uq_slack_message_channel_ts'),
	)
	op.create_index('ix_slack_message_ref', 'slack_message', ['ref'], unique=False)


def downgrade():
	op.drop_index('ix_slack_message_ref', table_name='slack_message')
	op.drop_table('slack_message')
