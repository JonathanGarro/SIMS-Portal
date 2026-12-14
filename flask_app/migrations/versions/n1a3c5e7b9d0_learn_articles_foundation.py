"""Learn articles: the foundation tables (docs/v2/learn/05-build-notes.md)

Revision ID: n1a3c5e7b9d0
Revises: m5d1f3b7c9e2
Create Date: 2026-12-13 23:06:04.219487

New tables only; nothing existing changes.
- learn_category, learn_tag, learn_article (+ generated search_vector tsvector, GIN index),
  learn_revision (every save), learn_article_author, learn_article_tag
- learn_editor (the learn-editor role), learn_review_event (workflow log)
- learn_redirect (old slugs and WordPress permalinks), learn_media, learn_path(+_item)

learn_article and learn_revision point at each other, so the article's two revision
foreign keys are added after both tables exist (and dropped first on downgrade).

Phase 2 migrations are reserved and chained after this one so parallel work never makes
two heads: n2b4d6f8a0c1 (reader), n3c5e7a9b1d2 (editor), n4d6f8b0c2e3 (importer).
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = 'n1a3c5e7b9d0'
down_revision = 'm5d1f3b7c9e2'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('learn_category',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('slug', sa.String(length=80), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('description', sa.Text(), nullable=True),
    sa.Column('icon', sa.String(length=40), nullable=True),
    sa.Column('position', sa.Integer(), server_default='0', nullable=False),
    sa.Column('review_interval_months', sa.Integer(), server_default='12', nullable=False),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('slug')
    )
    op.create_table('learn_tag',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('slug', sa.String(length=80), nullable=False),
    sa.Column('name', sa.String(length=80), nullable=False),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('slug')
    )
    op.create_table('learn_article',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('slug', sa.String(length=80), nullable=False),
    sa.Column('status', sa.String(length=12), server_default='draft', nullable=False),
    sa.Column('visibility', sa.String(length=8), server_default='public', nullable=False),
    sa.Column('article_type', sa.String(length=12), server_default='guide', nullable=False),
    sa.Column('category_id', sa.Integer(), nullable=True),
    sa.Column('language', sa.String(length=8), server_default='en', nullable=False),
    sa.Column('head_revision_id', sa.Integer(), nullable=True),
    sa.Column('published_revision_id', sa.Integer(), nullable=True),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('summary', sa.Text(), nullable=True),
    sa.Column('body_markdown', sa.Text(), server_default='', nullable=False),
    sa.Column('rendered_html', sa.Text(), nullable=True),
    sa.Column('toc', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
    sa.Column('body_text', sa.Text(), nullable=True),
    sa.Column('word_count', sa.Integer(), server_default='0', nullable=False),
    sa.Column('reading_minutes', sa.Integer(), server_default='1', nullable=False),
    sa.Column('renderer_version', sa.Integer(), server_default='0', nullable=False),
    sa.Column('search_vector', postgresql.TSVECTOR(), sa.Computed("setweight(to_tsvector('english'::regconfig, coalesce(title, '')), 'A') || setweight(to_tsvector('english'::regconfig, coalesce(summary, '')), 'B') || setweight(to_tsvector('english'::regconfig, coalesce(body_text, '')), 'C')", persisted=True), nullable=True),
    sa.Column('published_at', sa.DateTime(), nullable=True),
    sa.Column('last_published_at', sa.DateTime(), nullable=True),
    sa.Column('archived_at', sa.DateTime(), nullable=True),
    sa.Column('archived_reason', sa.Text(), nullable=True),
    sa.Column('created_by_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
    sa.Column('legacy_wp_id', sa.Integer(), nullable=True),
    sa.Column('legacy_url', sa.Text(), nullable=True),
    sa.CheckConstraint("article_type IN ('guide', 'tutorial', 'reference', 'checklist')", name='ck_learn_article_type'),
    sa.CheckConstraint("status IN ('draft', 'in_review', 'published', 'archived')", name='ck_learn_article_status'),
    sa.CheckConstraint("visibility IN ('public', 'members')", name='ck_learn_article_visibility'),
    sa.ForeignKeyConstraint(['category_id'], ['learn_category.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['created_by_id'], ['user.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('legacy_wp_id'),
    sa.UniqueConstraint('slug')
    )
    with op.batch_alter_table('learn_article', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_learn_article_category_id'), ['category_id'], unique=False)
        batch_op.create_index('ix_learn_article_search', ['search_vector'], unique=False, postgresql_using='gin')
        batch_op.create_index('ix_learn_article_status_published', ['status', 'published_at'], unique=False)

    op.create_table('learn_editor',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('category_id', sa.Integer(), nullable=True),
    sa.Column('created_by_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['category_id'], ['learn_category.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['created_by_id'], ['user.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('user_id', 'category_id', name='uq_learn_editor')
    )
    with op.batch_alter_table('learn_editor', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_learn_editor_user_id'), ['user_id'], unique=False)

    op.create_table('learn_media',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('storage_key', sa.String(length=500), nullable=False),
    sa.Column('kind', sa.String(length=8), server_default='image', nullable=False),
    sa.Column('filename', sa.String(length=255), nullable=False),
    sa.Column('content_type', sa.String(length=120), nullable=True),
    sa.Column('size_bytes', sa.BigInteger(), nullable=True),
    sa.Column('width', sa.Integer(), nullable=True),
    sa.Column('height', sa.Integer(), nullable=True),
    sa.Column('variants', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('sha256', sa.String(length=64), nullable=True),
    sa.Column('default_alt', sa.Text(), nullable=True),
    sa.Column('caption', sa.Text(), nullable=True),
    sa.Column('legacy_url', sa.Text(), nullable=True),
    sa.Column('uploaded_by_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('image', 'file')", name='ck_learn_media_kind'),
    sa.ForeignKeyConstraint(['uploaded_by_id'], ['user.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('learn_media', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_learn_media_sha256'), ['sha256'], unique=False)

    op.create_table('learn_path',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('slug', sa.String(length=80), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('summary', sa.Text(), nullable=True),
    sa.Column('status', sa.String(length=12), server_default='draft', nullable=False),
    sa.Column('position', sa.Integer(), server_default='0', nullable=False),
    sa.Column('created_by_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('draft', 'published')", name='ck_learn_path_status'),
    sa.ForeignKeyConstraint(['created_by_id'], ['user.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('slug')
    )
    op.create_table('learn_article_author',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('article_id', sa.Integer(), nullable=False),
    sa.Column('position', sa.Integer(), server_default='0', nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('display_name', sa.String(length=200), nullable=False),
    sa.Column('role', sa.String(length=12), server_default='author', nullable=False),
    sa.CheckConstraint("role IN ('author', 'contributor')", name='ck_learn_article_author_role'),
    sa.ForeignKeyConstraint(['article_id'], ['learn_article.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('article_id', 'position', name='uq_learn_article_author_position')
    )
    with op.batch_alter_table('learn_article_author', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_learn_article_author_user_id'), ['user_id'], unique=False)

    op.create_table('learn_article_tag',
    sa.Column('article_id', sa.Integer(), nullable=False),
    sa.Column('tag_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['article_id'], ['learn_article.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tag_id'], ['learn_tag.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('article_id', 'tag_id')
    )
    with op.batch_alter_table('learn_article_tag', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_learn_article_tag_tag_id'), ['tag_id'], unique=False)

    op.create_table('learn_path_item',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('path_id', sa.Integer(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('article_id', sa.Integer(), nullable=False),
    sa.Column('section_label', sa.String(length=120), nullable=True),
    sa.Column('optional', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.ForeignKeyConstraint(['article_id'], ['learn_article.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['path_id'], ['learn_path.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('path_id', 'position', name='uq_learn_path_item_position')
    )
    with op.batch_alter_table('learn_path_item', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_learn_path_item_article_id'), ['article_id'], unique=False)

    op.create_table('learn_redirect',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('from_path', sa.String(length=500), nullable=False),
    sa.Column('article_id', sa.Integer(), nullable=True),
    sa.Column('to_url', sa.Text(), nullable=True),
    sa.Column('status_code', sa.SmallInteger(), server_default='301', nullable=False),
    sa.Column('hits', sa.Integer(), server_default='0', nullable=False),
    sa.Column('last_hit_at', sa.DateTime(), nullable=True),
    sa.Column('source', sa.String(length=12), server_default='slug_change', nullable=False),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("source IN ('slug_change', 'wordpress', 'manual')", name='ck_learn_redirect_source'),
    sa.ForeignKeyConstraint(['article_id'], ['learn_article.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('from_path')
    )
    with op.batch_alter_table('learn_redirect', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_learn_redirect_article_id'), ['article_id'], unique=False)

    op.create_table('learn_revision',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('article_id', sa.Integer(), nullable=False),
    sa.Column('number', sa.Integer(), nullable=False),
    sa.Column('title', sa.String(length=200), nullable=False),
    sa.Column('summary', sa.Text(), nullable=True),
    sa.Column('body_markdown', sa.Text(), server_default='', nullable=False),
    sa.Column('body_sha256', sa.String(length=64), nullable=False),
    sa.Column('meta', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'{}'::jsonb"), nullable=False),
    sa.Column('kind', sa.String(length=10), server_default='save', nullable=False),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('base_revision_id', sa.Integer(), nullable=True),
    sa.Column('author_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('create', 'save', 'restore', 'import', 'minor')", name='ck_learn_revision_kind'),
    sa.ForeignKeyConstraint(['article_id'], ['learn_article.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['author_id'], ['user.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['base_revision_id'], ['learn_revision.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('article_id', 'number', name='uq_learn_revision_number')
    )
    op.create_foreign_key('fk_learn_article_head_revision', 'learn_article', 'learn_revision',
        ['head_revision_id'], ['id'], ondelete='SET NULL')
    op.create_foreign_key('fk_learn_article_published_revision', 'learn_article', 'learn_revision',
        ['published_revision_id'], ['id'], ondelete='SET NULL')
    op.create_table('learn_review_event',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('article_id', sa.Integer(), nullable=False),
    sa.Column('revision_id', sa.Integer(), nullable=True),
    sa.Column('action', sa.String(length=20), nullable=False),
    sa.Column('actor_id', sa.Integer(), nullable=True),
    sa.Column('note', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("action IN ('submitted', 'changes_requested', 'published', 'unpublished', 'archived', 'unarchived', 'slug_changed', 'restored')", name='ck_learn_review_event_action'),
    sa.ForeignKeyConstraint(['actor_id'], ['user.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['article_id'], ['learn_article.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['revision_id'], ['learn_revision.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('learn_review_event', schema=None) as batch_op:
        batch_op.create_index('ix_learn_review_event_article', ['article_id', 'created_at'], unique=False)



def downgrade():
    with op.batch_alter_table('learn_review_event', schema=None) as batch_op:
        batch_op.drop_index('ix_learn_review_event_article')

    op.drop_table('learn_review_event')
    op.drop_constraint('fk_learn_article_published_revision', 'learn_article', type_='foreignkey')
    op.drop_constraint('fk_learn_article_head_revision', 'learn_article', type_='foreignkey')
    op.drop_table('learn_revision')
    with op.batch_alter_table('learn_redirect', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_learn_redirect_article_id'))

    op.drop_table('learn_redirect')
    with op.batch_alter_table('learn_path_item', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_learn_path_item_article_id'))

    op.drop_table('learn_path_item')
    with op.batch_alter_table('learn_article_tag', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_learn_article_tag_tag_id'))

    op.drop_table('learn_article_tag')
    with op.batch_alter_table('learn_article_author', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_learn_article_author_user_id'))

    op.drop_table('learn_article_author')
    op.drop_table('learn_path')
    with op.batch_alter_table('learn_media', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_learn_media_sha256'))

    op.drop_table('learn_media')
    with op.batch_alter_table('learn_editor', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_learn_editor_user_id'))

    op.drop_table('learn_editor')
    with op.batch_alter_table('learn_article', schema=None) as batch_op:
        batch_op.drop_index('ix_learn_article_status_published')
        batch_op.drop_index('ix_learn_article_search', postgresql_using='gin')
        batch_op.drop_index(batch_op.f('ix_learn_article_category_id'))

    op.drop_table('learn_article')
    op.drop_table('learn_tag')
    op.drop_table('learn_category')
