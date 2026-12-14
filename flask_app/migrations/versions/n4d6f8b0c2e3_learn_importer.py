"""Learn phase 2: importer (the WordPress import's bookkeeping)

Revision ID: n4d6f8b0c2e3
Revises: n3c5e7a9b1d2
Create Date: 2026-12-13

Owned by the importer agent (learn/importer.py, `flask learn import-wxr`).

- learn_import_record: one row per imported WordPress post: the post id, its WordPress
  status and modified time, hashes of the source HTML and of the Markdown made from it, the
  revision the import wrote (when the article's head moves past it, the article was edited
  in the Portal and later imports leave it alone), the source HTML for the fidelity check,
  and the per-article report (JSONB).
Imported media are matched on learn_media.legacy_url (no new column needed).

New table only; nothing existing changes.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = 'n4d6f8b0c2e3'
down_revision = 'n3c5e7a9b1d2'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('learn_import_record',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('article_id', sa.Integer(), nullable=False),
    sa.Column('wp_post_id', sa.Integer(), nullable=False),
    sa.Column('wp_status', sa.String(length=20), nullable=True),
    sa.Column('wp_modified_gmt', sa.DateTime(), nullable=True),
    sa.Column('source_sha256', sa.String(length=64), nullable=True),
    sa.Column('markdown_sha256', sa.String(length=64), nullable=True),
    sa.Column('import_revision_id', sa.Integer(), nullable=True),
    sa.Column('source_html', sa.Text(), nullable=True),
    sa.Column('report', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['article_id'], ['learn_article.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['import_revision_id'], ['learn_revision.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('article_id'),
    sa.UniqueConstraint('wp_post_id')
    )


def downgrade():
    op.drop_table('learn_import_record')
