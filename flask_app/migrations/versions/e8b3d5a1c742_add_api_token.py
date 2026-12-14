"""Personal API tokens for /api/v1

Revision ID: e8b3d5a1c742
Revises: b3e9c2a7d4f1
Create Date: 2026-12-13 12:00:00.000000

Members can create tokens for scripts and partner tools from their profile.
Only a SHA-256 hash of each token is stored. Adds a new table only; nothing
existing changes.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e8b3d5a1c742'
down_revision = 'b3e9c2a7d4f1'
branch_labels = None
depends_on = None


def upgrade():
	op.create_table(
		'api_token',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('user_id', sa.Integer(), nullable=False),
		sa.Column('name', sa.String(length=100), nullable=False),
		sa.Column('token_prefix', sa.String(length=20), nullable=False),
		sa.Column('token_hash', sa.String(length=64), nullable=False),
		sa.Column('scopes', sa.String(length=200), nullable=False),
		sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=True),
		sa.Column('expires_at', sa.DateTime(), nullable=False),
		sa.Column('last_used_at', sa.DateTime(), nullable=True),
		sa.Column('revoked_at', sa.DateTime(), nullable=True),
		sa.ForeignKeyConstraint(['user_id'], ['user.id']),
		sa.PrimaryKeyConstraint('id'),
	)
	op.create_index('ix_api_token_token_hash', 'api_token', ['token_hash'], unique=True)
	op.create_index('ix_api_token_user_id', 'api_token', ['user_id'])


def downgrade():
	op.drop_index('ix_api_token_user_id', table_name='api_token')
	op.drop_index('ix_api_token_token_hash', table_name='api_token')
	op.drop_table('api_token')
