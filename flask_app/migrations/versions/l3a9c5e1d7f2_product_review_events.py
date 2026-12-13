"""Product review history and resubmission time

Revision ID: l3a9c5e1d7f2
Revises: d1a7c3e9f5b2
Create Date: 2026-12-13 12:00:00.000000

Fair product reviews (docs/v2/04-workflows.md §1, §5):
- product_review_event: who decided, when, the outcome and the reason, plus members
  asking again after changes
- portfolio.review_requested_at: when public sharing was last asked for (empty means at
  upload), so the review wait can be measured after a resubmission
Adds a table and a nullable column; nothing existing changes.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'l3a9c5e1d7f2'
down_revision = 'd1a7c3e9f5b2'
branch_labels = None
depends_on = None


def upgrade():
	op.create_table(
		'product_review_event',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('product_id', sa.Integer(), nullable=False),
		sa.Column('action', sa.String(length=20), nullable=False),
		sa.Column('actor_id', sa.Integer(), nullable=True),
		sa.Column('reason', sa.String(length=50), nullable=True),
		sa.Column('note', sa.Text(), nullable=True),
		sa.Column('waited_seconds', sa.Integer(), nullable=True),
		sa.Column('via', sa.String(length=20), server_default='web', nullable=False),
		sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.ForeignKeyConstraint(['actor_id'], ['user.id'], ondelete='SET NULL'),
		sa.ForeignKeyConstraint(['product_id'], ['portfolio.id'], ondelete='CASCADE'),
		sa.PrimaryKeyConstraint('id'),
	)
	op.create_index('ix_product_review_event_product_id_created_at', 'product_review_event', ['product_id', 'created_at'], unique=False)
	op.add_column('portfolio', sa.Column('review_requested_at', sa.DateTime(), nullable=True))


def downgrade():
	op.drop_column('portfolio', 'review_requested_at')
	op.drop_index('ix_product_review_event_product_id_created_at', table_name='product_review_event')
	op.drop_table('product_review_event')
