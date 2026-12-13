"""Watch board: GDACS/ReliefWeb events, watch rules, notices and feed status

Revision ID: j4c8e2a6b1d3
Revises: d1a7c3e9f5b2
Create Date: 2026-12-13 08:00:00.000000

Workstream J (the GDACS watch board). New tables only; nothing existing changes.
- watch_event: hazards seen in GDACS (and ReliefWeb), one row per source event
- watch_rule: hazards, regions and countries a member follows
- watch_notice: the highest alert level each member was told about, per event
- watch_source: feed polling state (last success, failures in a row, backoff)
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = 'j4c8e2a6b1d3'
down_revision = 'd1a7c3e9f5b2'
branch_labels = None
depends_on = None


def upgrade():
	op.create_table(
		'watch_event',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('source', sa.String(length=20), nullable=False),
		sa.Column('source_id', sa.String(length=50), nullable=False),
		sa.Column('hazard', sa.String(length=4), nullable=False),
		sa.Column('name', sa.String(length=300), nullable=False),
		sa.Column('alert_level', sa.String(length=10), nullable=True),
		sa.Column('alert_score', sa.Float(), nullable=True),
		sa.Column('episode_id', sa.Integer(), nullable=True),
		sa.Column('countries', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
		sa.Column('iso3s', postgresql.ARRAY(sa.String(length=3)), server_default='{}', nullable=False),
		sa.Column('population', sa.BigInteger(), nullable=True),
		sa.Column('population_text', sa.String(length=300), nullable=True),
		sa.Column('severity_text', sa.String(length=300), nullable=True),
		sa.Column('glide', sa.String(length=40), nullable=True),
		sa.Column('url', sa.String(length=500), nullable=True),
		sa.Column('links', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
		sa.Column('latitude', sa.Float(), nullable=True),
		sa.Column('longitude', sa.Float(), nullable=True),
		sa.Column('from_date', sa.DateTime(), nullable=True),
		sa.Column('to_date', sa.DateTime(), nullable=True),
		sa.Column('is_current', sa.Boolean(), server_default=sa.true(), nullable=False),
		sa.Column('source_modified_at', sa.DateTime(), nullable=True),
		sa.Column('level_changed_at', sa.DateTime(), nullable=True),
		sa.Column('first_seen_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.Column('last_seen_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.Column('emergency_id', sa.Integer(), nullable=True),
		sa.ForeignKeyConstraint(['emergency_id'], ['emergency.id'], ondelete='SET NULL'),
		sa.PrimaryKeyConstraint('id'),
		sa.UniqueConstraint('source', 'source_id', name='uq_watch_event_source'),
	)
	op.create_index('ix_watch_event_level_seen', 'watch_event', ['alert_level', 'last_seen_at'])
	op.create_index('ix_watch_event_glide', 'watch_event', ['glide'])

	op.create_table(
		'watch_rule',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('user_id', sa.Integer(), nullable=False),
		sa.Column('kind', sa.String(length=10), nullable=False),
		sa.Column('value', sa.String(length=20), nullable=False),
		sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
		sa.PrimaryKeyConstraint('id'),
		sa.UniqueConstraint('user_id', 'kind', 'value', name='uq_watch_rule_user_kind_value'),
	)
	op.create_index(op.f('ix_watch_rule_user_id'), 'watch_rule', ['user_id'])

	op.create_table(
		'watch_notice',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('event_id', sa.Integer(), nullable=False),
		sa.Column('user_id', sa.Integer(), nullable=False),
		sa.Column('alert_level', sa.String(length=10), nullable=False),
		sa.Column('notified_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.ForeignKeyConstraint(['event_id'], ['watch_event.id'], ondelete='CASCADE'),
		sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
		sa.PrimaryKeyConstraint('id'),
		sa.UniqueConstraint('event_id', 'user_id', name='uq_watch_notice_event_user'),
	)

	op.create_table(
		'watch_source',
		sa.Column('source', sa.String(length=20), nullable=False),
		sa.Column('last_attempt_at', sa.DateTime(), nullable=True),
		sa.Column('last_success_at', sa.DateTime(), nullable=True),
		sa.Column('failures', sa.Integer(), server_default='0', nullable=False),
		sa.Column('next_attempt_at', sa.DateTime(), nullable=True),
		sa.Column('last_error', sa.Text(), nullable=True),
		sa.Column('events_seen', sa.Integer(), nullable=True),
		sa.PrimaryKeyConstraint('source'),
	)


def downgrade():
	op.drop_table('watch_source')
	op.drop_table('watch_notice')
	op.drop_index(op.f('ix_watch_rule_user_id'), table_name='watch_rule')
	op.drop_table('watch_rule')
	op.drop_index('ix_watch_event_glide', table_name='watch_event')
	op.drop_index('ix_watch_event_level_seen', table_name='watch_event')
	op.drop_table('watch_event')
