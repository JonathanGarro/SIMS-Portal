"""Learn phase 2: editor

Revision ID: n3c5e7a9b1d2
Revises: n2b4d6f8a0c1
Create Date: 2026-12-13

Owned by the editor agent (docs/v2/learn/05-build-notes.md). New tables only:
- learn_autosave: the editor's rolling unsaved copy, one row per member per article
  (not a revision; Save writes the revision and clears it).
- learn_article_seo: optional search and sharing overrides per article (SEO title, meta
  description, noindex).
Don't change revision or down_revision (the importer migration chains after it).
"""
from alembic import op
import sqlalchemy as sa


revision = 'n3c5e7a9b1d2'
down_revision = 'n2b4d6f8a0c1'
branch_labels = None
depends_on = None


def upgrade():
	op.create_table('learn_autosave',
		sa.Column('article_id', sa.Integer(), nullable=False),
		sa.Column('user_id', sa.Integer(), nullable=False),
		sa.Column('title', sa.String(length=200), nullable=True),
		sa.Column('summary', sa.Text(), nullable=True),
		sa.Column('body_markdown', sa.Text(), server_default='', nullable=False),
		sa.Column('base_revision_id', sa.Integer(), nullable=True),
		sa.Column('saved_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.ForeignKeyConstraint(['article_id'], ['learn_article.id'], ondelete='CASCADE'),
		sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
		sa.ForeignKeyConstraint(['base_revision_id'], ['learn_revision.id'], ondelete='SET NULL'),
		sa.PrimaryKeyConstraint('article_id', 'user_id'),
	)
	op.create_table('learn_article_seo',
		sa.Column('article_id', sa.Integer(), nullable=False),
		sa.Column('seo_title', sa.String(length=120), nullable=True),
		sa.Column('seo_description', sa.String(length=300), nullable=True),
		sa.Column('noindex', sa.Boolean(), server_default=sa.false(), nullable=False),
		sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.ForeignKeyConstraint(['article_id'], ['learn_article.id'], ondelete='CASCADE'),
		sa.PrimaryKeyConstraint('article_id'),
	)


def downgrade():
	op.drop_table('learn_article_seo')
	op.drop_table('learn_autosave')
