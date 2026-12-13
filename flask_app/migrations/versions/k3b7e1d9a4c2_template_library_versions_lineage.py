"""Template library, product versions and lineage

Revision ID: k3b7e1d9a4c2
Revises: d1a7c3e9f5b2
Create Date: 2026-12-13 12:00:00

2.0 workstream K (make the knowledge reusable):
- product_version: numbered versions of a product's file, with a changelog note
- product_asset.version_id: which version a stored file belongs to
- product_template: a product offered for reuse in the library (software, hazards,
  regions, languages, tags, licence, usage notes, public flag)
- product_lineage: "derived from" links between products
New tables and one new nullable column; nothing existing changes.
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision = 'k3b7e1d9a4c2'
down_revision = 'd1a7c3e9f5b2'
branch_labels = None
depends_on = None


def _jsonb_list(name):
	return sa.Column(name, postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False)


def upgrade():
	op.create_table(
		'product_version',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('product_id', sa.Integer(), nullable=False),
		sa.Column('number', sa.Integer(), nullable=False),
		sa.Column('note', sa.Text(), nullable=True),
		sa.Column('created_by_id', sa.Integer(), nullable=True),
		sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.ForeignKeyConstraint(['product_id'], ['portfolio.id'], ondelete='CASCADE'),
		sa.ForeignKeyConstraint(['created_by_id'], ['user.id'], ondelete='SET NULL'),
		sa.PrimaryKeyConstraint('id'),
		sa.UniqueConstraint('product_id', 'number', name='uq_product_version_number'),
	)

	op.add_column('product_asset', sa.Column('version_id', sa.Integer(), nullable=True))
	op.create_foreign_key('product_asset_version_id_fkey', 'product_asset', 'product_version', ['version_id'], ['id'], ondelete='CASCADE')
	op.create_index(op.f('ix_product_asset_version_id'), 'product_asset', ['version_id'])

	op.create_table(
		'product_template',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('product_id', sa.Integer(), nullable=False),
		_jsonb_list('software'),
		_jsonb_list('hazards'),
		_jsonb_list('regions'),
		_jsonb_list('languages'),
		_jsonb_list('tags'),
		sa.Column('license', sa.String(length=100), nullable=True),
		sa.Column('usage_notes', sa.Text(), nullable=True),
		sa.Column('public', sa.Boolean(), server_default=sa.false(), nullable=False),
		sa.Column('created_by_id', sa.Integer(), nullable=True),
		sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.Column('updated_at', sa.DateTime(), nullable=True),
		sa.ForeignKeyConstraint(['product_id'], ['portfolio.id'], ondelete='CASCADE'),
		sa.ForeignKeyConstraint(['created_by_id'], ['user.id'], ondelete='SET NULL'),
		sa.PrimaryKeyConstraint('id'),
		sa.UniqueConstraint('product_id'),
	)

	op.create_table(
		'product_lineage',
		sa.Column('id', sa.Integer(), nullable=False),
		sa.Column('product_id', sa.Integer(), nullable=False),
		sa.Column('source_id', sa.Integer(), nullable=False),
		sa.Column('created_by_id', sa.Integer(), nullable=True),
		sa.Column('created_at', sa.DateTime(), server_default=sa.text('now()'), nullable=False),
		sa.CheckConstraint('product_id <> source_id', name='ck_product_lineage_not_self'),
		sa.ForeignKeyConstraint(['product_id'], ['portfolio.id'], ondelete='CASCADE'),
		sa.ForeignKeyConstraint(['source_id'], ['portfolio.id'], ondelete='CASCADE'),
		sa.ForeignKeyConstraint(['created_by_id'], ['user.id'], ondelete='SET NULL'),
		sa.PrimaryKeyConstraint('id'),
		sa.UniqueConstraint('product_id', 'source_id', name='uq_product_lineage_pair'),
	)
	op.create_index(op.f('ix_product_lineage_product_id'), 'product_lineage', ['product_id'])
	op.create_index(op.f('ix_product_lineage_source_id'), 'product_lineage', ['source_id'])


def downgrade():
	op.drop_index(op.f('ix_product_lineage_source_id'), table_name='product_lineage')
	op.drop_index(op.f('ix_product_lineage_product_id'), table_name='product_lineage')
	op.drop_table('product_lineage')
	op.drop_table('product_template')
	op.drop_index(op.f('ix_product_asset_version_id'), table_name='product_asset')
	op.drop_constraint('product_asset_version_id_fkey', 'product_asset', type_='foreignkey')
	op.drop_column('product_asset', 'version_id')
	op.drop_table('product_version')
