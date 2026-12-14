"""Learn phase 2: reader

Revision ID: n2b4d6f8a0c1
Revises: n1a3c5e7b9d0
Create Date: 2026-12-13

Owned by the reader agent (docs/v2/learn/05-build-notes.md). New table only:
- learn_feedback: answers to "Did this guide help?" (article, revision seen, helpful yes/no,
  optional comment for the authors, member id when signed in).
Don't change revision or down_revision (the editor and importer migrations chain after it).
"""
from alembic import op
import sqlalchemy as sa


revision = 'n2b4d6f8a0c1'
down_revision = 'n1a3c5e7b9d0'
branch_labels = None
depends_on = None


def upgrade():
	op.create_table('learn_feedback',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('article_id', sa.Integer(), nullable=False),
		sa.Column('revision_id', sa.Integer(), nullable=True),
		sa.Column('helpful', sa.Boolean(), nullable=False),
		sa.Column('comment', sa.Text(), nullable=True),
		sa.Column('user_id', sa.Integer(), nullable=True),
		sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.ForeignKeyConstraint(['article_id'], ['learn_article.id'], ondelete='CASCADE'),
		sa.ForeignKeyConstraint(['revision_id'], ['learn_revision.id'], ondelete='SET NULL'),
		sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='SET NULL'),
		sa.PrimaryKeyConstraint('id'),
	)
	op.create_index('ix_learn_feedback_article', 'learn_feedback', ['article_id', 'created_at'], unique=False)


def downgrade():
	op.drop_index('ix_learn_feedback_article', table_name='learn_feedback')
	op.drop_table('learn_feedback')
