"""Store only a sha256 hash of each request intake link token

Revision ID: m5d1f3b7c9e2
Revises: j4c8e2a6b1d3
Create Date: 2026-12-13

The intake link (/ask/<token>) is shown once, when it is made, like an API token. Links
made before this keep working: their tokens are hashed in place. Downgrading can't recover
the tokens, so it turns every live link off.
"""
from alembic import op


revision = 'm5d1f3b7c9e2'
down_revision = 'j4c8e2a6b1d3'
branch_labels = None
depends_on = None


def upgrade():
	op.drop_index('ix_request_intake_link_token', table_name='request_intake_link')
	op.alter_column('request_intake_link', 'token', new_column_name='token_hash')
	op.execute("UPDATE request_intake_link SET token_hash = encode(sha256(convert_to(token_hash, 'UTF8')), 'hex')")
	op.create_index('ix_request_intake_link_token_hash', 'request_intake_link', ['token_hash'], unique=True)


def downgrade():
	op.drop_index('ix_request_intake_link_token_hash', table_name='request_intake_link')
	op.alter_column('request_intake_link', 'token_hash', new_column_name='token')
	# the original tokens are gone: turn the links off and give each an unguessable placeholder
	op.execute("UPDATE request_intake_link SET revoked_at = COALESCE(revoked_at, now()), token = 'revoked-' || id || '-' || md5(random()::text)")
	op.create_index('ix_request_intake_link_token', 'request_intake_link', ['token'], unique=True)
