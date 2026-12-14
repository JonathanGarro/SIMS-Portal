"""Remember which Portal (classic or 2.0) each member chose

Revision ID: c3a7e91d5b20
Revises: f2c8a4d1b6e3
Create Date: 2026-12-13 12:00:00.000000

Adds a nullable user.ui_version ('v1' or 'v2'). NULL means the member never used the
switch and gets the site default (UI_DEFAULT_VERSION). Nothing existing changes.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c3a7e91d5b20'
down_revision = 'f2c8a4d1b6e3'
branch_labels = None
depends_on = None


def upgrade():
	op.add_column('user', sa.Column('ui_version', sa.String(length=2), nullable=True))


def downgrade():
	op.drop_column('user', 'ui_version')
