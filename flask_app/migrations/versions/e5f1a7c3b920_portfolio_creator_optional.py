"""Let a portfolio product have no creator

Revision ID: e5f1a7c3b920
Revises: d4a8c61f2e07
Create Date: 2026-12-08 10:00:00.000000

Admins can now upload archive products from past operations straight to an
emergency, often without knowing who made them, so portfolio.creator_id may be
empty. Existing products keep their creator.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e5f1a7c3b920'
down_revision = 'd4a8c61f2e07'
branch_labels = None
depends_on = None


def upgrade():
	op.alter_column('portfolio', 'creator_id', existing_type=sa.Integer(), nullable=True)


def downgrade():
	# refuse rather than delete: archive products need a creator assigned (or to be
	# removed by hand) before the column can be required again
	missing = op.get_bind().execute(sa.text('SELECT count(*) FROM portfolio WHERE creator_id IS NULL')).scalar()
	if missing:
		raise RuntimeError(f'{missing} portfolio products have no creator; assign one before downgrading.')
	op.alter_column('portfolio', 'creator_id', existing_type=sa.Integer(), nullable=False)
