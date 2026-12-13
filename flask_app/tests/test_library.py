"""The template library, template pages, product versions and "derived from" links (workstream K)."""
import io

import pytest

from SIMS_Portal import db
from SIMS_Portal.api import tokens as t
from SIMS_Portal.library import lineage as lin
from SIMS_Portal.library.versions import versions_of
from SIMS_Portal.models import (
	Emergency, Portfolio, ProductAsset, ProductLineage, ProductTemplate, ProductVersion, User,
)
from SIMS_Portal.storage import get_storage
from tests.conftest import _login
from tests.seed import ADMIN_ID, MEMBER_ID

OTHER_ID = 950
REMOVED_EMERGENCY_ID = 951

# id, title, status, external, template (None, or (public, software, hazards, license)), emergency
PRODUCTS = [
	(901, 'Flood map layout A3', 'Personal', False, (False, ['QGIS'], ['Flood'], 'SIMS members only'), 1),
	(902, 'Open 3W dashboard', 'Personal', False, (True, ['Power BI'], ['Any hazard'], 'CC BY 4.0'), None),
	(903, 'Public cyclone map', 'Approved', True, None, 1),
	(904, 'Members cyclone map', 'Personal', False, None, 1),
	(905, 'Deleted template', 'Removed', False, (False, ['QGIS'], [], None), 1),
	(906, 'Hidden emergency template', 'Personal', False, (False, ['QGIS'], [], None), REMOVED_EMERGENCY_ID),
]


@pytest.fixture
def visitor(app):
	return app.test_client()


@pytest.fixture
def member(app):
	return _login(app.test_client(), MEMBER_ID)


@pytest.fixture
def other(app, library):
	return _login(app.test_client(), OTHER_ID)


@pytest.fixture
def admin(app):
	return _login(app.test_client(), ADMIN_ID)


def _store(product_id, name=b'file', filename='file.pdf', kind='original', version_id=None):
	key = f'products/originals/test-{product_id}-{kind}-{filename}'
	get_storage().put(key, name, content_type='application/octet-stream')
	asset = ProductAsset(product_id=product_id, kind=kind, storage_key=key, filename=filename, size_bytes=len(name), version_id=version_id)
	db.session.add(asset)
	return asset


@pytest.fixture
def library(app):
	member = db.session.get(User, MEMBER_ID)
	db.session.add(User(id=OTHER_ID, firstname='T.', lastname='Sample', email='t.sample@example.org', password=member.password,
	                    status='Active', is_admin=False, ns_id=member.ns_id, password_compliant=True))
	db.session.add(Emergency(id=REMOVED_EMERGENCY_ID, emergency_name='Cyclone Ilse 2026', emergency_status='Removed',
	                         emergency_location_id=member.ns_id, emergency_type_id=1))
	db.session.flush()
	for pid, title, status, external, template, emergency in PRODUCTS:
		db.session.add(Portfolio(id=pid, title=title, type='Map', format='PDF', local_file='x.pdf', image_file='PDF.png',
		                         description=f'About {title}', creator_id=MEMBER_ID, emergency_id=emergency,
		                         product_status=status, external=external))
		db.session.flush()
		_store(pid, f'v1 of {pid}'.encode())
		if template:
			public, software, hazards, license = template
			db.session.add(ProductTemplate(product_id=pid, public=public, software=software, hazards=hazards, license=license,
			                               usage_notes='Swap the basemap first.'))
	# the members' cyclone map was made from the flood layout
	db.session.add(ProductLineage(product_id=904, source_id=901))
	db.session.commit()


def _text(response):
	return response.get_data(as_text=True)


# ---- the library page ------------------------------------------------------------

def test_visitors_see_only_public_templates(visitor, library):
	page = _text(visitor.get('/library'))
	assert 'Open 3W dashboard' in page
	for title in ('Flood map layout A3', 'Deleted template', 'Hidden emergency template'):
		assert title not in page


def test_members_see_every_template_but_removed_ones(member, library):
	page = _text(member.get('/library'))
	assert 'Flood map layout A3' in page and 'Open 3W dashboard' in page
	assert 'Deleted template' not in page and 'Hidden emergency template' not in page
	assert 'Used in 1 product' in page


def test_admins_see_templates_on_removed_emergencies(admin, library):
	assert 'Hidden emergency template' in _text(admin.get('/library'))


def test_library_filters(member, library):
	qgis = _text(member.get('/library?software=QGIS'))
	assert 'Flood map layout A3' in qgis and 'Open 3W dashboard' not in qgis
	# 'Any hazard' templates suit every hazard
	flood = _text(member.get('/library?hazard=Flood'))
	assert 'Flood map layout A3' in flood and 'Open 3W dashboard' in flood
	cyclone = _text(member.get('/library?hazard=Cyclone'))
	assert 'Open 3W dashboard' in cyclone and 'Flood map layout A3' not in cyclone
	assert 'No templates match' in _text(member.get('/library?language=Arabic'))
	# unknown values are ignored, not errors
	assert member.get('/library?software=Nope&sort=bogus').status_code == 200


def test_library_sorts_most_used_first(member, library):
	page = _text(member.get('/library?sort=used'))
	assert page.index('Flood map layout A3') < page.index('Open 3W dashboard')
	page = _text(member.get('/library?sort=title'))
	assert page.index('Flood map layout A3') < page.index('Open 3W dashboard')


def test_htmx_filter_returns_the_results_fragment(member, library):
	response = member.get('/library?software=QGIS', headers={'HX-Request': 'true'})
	assert response.status_code == 200 and 'id="lib-results"' in _text(response) and '<html' not in _text(response)
	assert response.headers['HX-Push-Url'] == '/library?software=QGIS'


def test_library_is_in_the_member_sidebar(member):
	page = _text(member.get('/dashboard'))
	assert 'href="/library"' in page and '>Library<' in page


# ---- template pages and downloads -----------------------------------------------

def test_template_page_for_members(member, library):
	page = _text(member.get('/library/901'))
	assert 'Swap the basemap first.' in page and 'QGIS' in page and 'Members cyclone map' in page
	assert 'Made from this template' in page


def test_members_only_template_sends_visitors_to_log_in(visitor, library):
	assert visitor.get('/library/901').status_code == 302
	assert visitor.get('/library/905').status_code == 302


def test_public_template_is_open_to_visitors_without_member_details(visitor, library):
	page = _text(visitor.get('/library/902'))
	assert 'Open 3W dashboard' in page and 'Made by' not in page
	asset = db.session.query(ProductAsset).filter_by(product_id=902, kind='original').first()
	assert visitor.get(f'/portfolio/902/files/{asset.id}').status_code == 200


def test_removed_and_hidden_templates_404_for_members(member, admin, library):
	assert member.get('/library/905').status_code == 404
	assert member.get('/library/906').status_code == 404
	assert admin.get('/library/906').status_code == 200


def test_a_product_that_is_not_a_template_redirects_to_its_page(member, library):
	response = member.get('/library/903')
	assert response.status_code == 302 and response.headers['Location'].endswith('/portfolio/view/903')


def test_standalone_template_product_page_redirects_to_the_library(member, library):
	response = member.get('/portfolio/view/902')
	assert response.status_code == 302 and response.headers['Location'].endswith('/library/902')


def test_source_files_need_membership_unless_the_template_is_public(visitor, member, library):
	source = _store(903, b'qgis project', 'layout.qgz', kind='source')
	db.session.commit()
	# a public product's file is public; its source file is not
	assert visitor.get(f'/portfolio/903/files/{source.id}').status_code == 302
	assert member.get(f'/portfolio/903/files/{source.id}').status_code == 200
	# files of another product can't be fetched through this one
	assert member.get(f'/portfolio/901/files/{source.id}').status_code == 404


# ---- adding, editing and sharing templates -----------------------------------------

def _template_form(**extra):
	data = {'title': 'Sitrep InDesign template', 'type': 'External Report', 'description': 'A4 sitrep',
	        'software': ['Adobe InDesign', 'Made up'], 'hazards': ['Any hazard'], 'languages': ['English', 'French'],
	        'tags': 'sitrep, A4,  sitrep', 'license': 'CC BY 4.0', 'usage_notes': 'Install the fonts.'}
	data.update(extra)
	return data


def test_member_adds_a_new_template(member, library):
	data = _template_form(file=(io.BytesIO(b'indd'), 'sitrep.indd'), source_files=[(io.BytesIO(b'fonts'), 'fonts.zip')],
	                      derived_from=['901'])
	response = member.post('/library/new', data=data, content_type='multipart/form-data')
	assert response.status_code == 302
	product = db.session.query(Portfolio).filter_by(title='Sitrep InDesign template').one()
	assert response.headers['Location'].endswith(f'/library/{product.id}')
	assert product.emergency_id is None and product.creator_id == MEMBER_ID and product.format == 'INDD'
	template = db.session.query(ProductTemplate).filter_by(product_id=product.id).one()
	assert template.software == ['Adobe InDesign'] and template.tags == ['sitrep', 'A4'] and template.public is False
	kinds = sorted(a.kind for a in db.session.query(ProductAsset).filter_by(product_id=product.id) if a.kind != 'cover')
	assert kinds == ['original', 'source']
	assert [s['id'] for s in lin.sources_of(product, db.session.get(User, MEMBER_ID))] == [901]


def test_new_template_needs_a_file_and_visitors_cannot_add(member, visitor, library):
	response = member.post('/library/new', data=_template_form(), content_type='multipart/form-data')
	assert response.status_code == 200 and 'Choose the template file' in _text(response)
	assert visitor.get('/library/new').status_code == 302


def test_owner_offers_a_product_as_a_template(member, other, library):
	assert other.get('/library/new?product=903').status_code == 403
	assert member.get('/library/new?product=903').status_code == 200
	response = member.post('/library/new?product=903', data=_template_form(title='Public cyclone map'), content_type='multipart/form-data')
	assert response.status_code == 302
	assert db.session.query(ProductTemplate).filter_by(product_id=903).count() == 1
	# offering it again goes to the edit page
	assert member.get('/library/new?product=903').headers['Location'].endswith('/library/903/edit')


def test_edit_template(member, other, library):
	assert other.get('/library/901/edit').status_code == 403
	response = member.post('/library/901/edit', data=_template_form(title='Flood layout A3 v2', license=''), content_type='multipart/form-data')
	assert response.status_code == 302
	db.session.expire_all()
	assert db.session.get(Portfolio, 901).title == 'Flood layout A3 v2'
	assert db.session.query(ProductTemplate).filter_by(product_id=901).one().license is None


def test_only_admins_share_and_only_open_licences(member, admin, library):
	assert member.post('/library/901/share', data={'public': '1'}).status_code == 403
	admin.post('/library/901/share', data={'public': '1'})  # 'SIMS members only' is not an open licence
	assert db.session.query(ProductTemplate).filter_by(product_id=901).one().public is False
	db.session.query(ProductTemplate).filter_by(product_id=901).update({'license': 'CC0'})
	db.session.commit()
	admin.post('/library/901/share', data={'public': '1'})
	db.session.expire_all()
	assert db.session.query(ProductTemplate).filter_by(product_id=901).one().public is True


def test_removing_a_template(member, library):
	member.post('/library/901/remove')
	db.session.expire_all()
	assert db.session.query(ProductTemplate).filter_by(product_id=901).count() == 0
	assert db.session.get(Portfolio, 901).product_status == 'Personal'  # on an emergency: the product stays
	member.post('/library/902/remove')
	db.session.expire_all()
	assert db.session.get(Portfolio, 902).product_status == 'Removed'  # library-only: deleted


# ---- versions --------------------------------------------------------------------

def test_new_version_keeps_the_url_and_the_history(member, library):
	response = member.post('/portfolio/904/versions/new', data={'file': (io.BytesIO(b'second'), 'map_v2.pdf'), 'note': 'Fixed the legend'},
	                       content_type='multipart/form-data')
	assert response.status_code == 302 and response.headers['Location'].endswith('/portfolio/view/904')
	product = db.session.get(Portfolio, 904)
	versions = versions_of(product)
	assert [v.number for v in versions] == [2, 1] and versions[0].note == 'Fixed the legend' and versions[0].current
	# the product's download serves the new file; the old one stays downloadable
	assert member.get('/portfolio/download/904').get_data() == b'second'
	assert member.get(f'/portfolio/904/files/{versions[1].original.id}').get_data() == b'v1 of 904'
	page = _text(member.get('/portfolio/view/904'))
	assert 'Version 2' in page and 'Fixed the legend' in page


def test_new_version_of_a_public_product_goes_back_to_review(member, library):
	member.post('/portfolio/903/versions/new', data={'file': (io.BytesIO(b'new'), 'map.pdf')}, content_type='multipart/form-data')
	db.session.expire_all()
	assert db.session.get(Portfolio, 903).product_status == 'Pending Approval'


def test_new_version_of_a_public_template_makes_it_members_only(member, library):
	member.post('/portfolio/902/versions/new', data={'file': (io.BytesIO(b'new'), 'dash.pbix')}, content_type='multipart/form-data')
	db.session.expire_all()
	assert db.session.query(ProductTemplate).filter_by(product_id=902).one().public is False
	assert db.session.get(Portfolio, 902).format == 'PBIX'


def test_only_the_owner_or_an_admin_uploads_versions(other, admin, library):
	assert other.get('/portfolio/904/versions/new').status_code == 403
	assert admin.get('/portfolio/904/versions/new').status_code == 200
	assert other.get('/portfolio/905/versions/new').status_code == 403


def test_new_version_requires_a_file(member, library):
	response = member.post('/portfolio/904/versions/new', data={'note': 'x'}, content_type='multipart/form-data')
	assert response.status_code == 200 and 'Choose the new file' in _text(response)
	assert db.session.query(ProductVersion).filter_by(product_id=904).count() == 0


# ---- lineage ---------------------------------------------------------------------

def test_upload_from_an_assignment_records_derived_from(member, library):
	response = member.post('/portfolio/new_from_assignment/1/2/1', data={
		'title': 'Flood map day 5', 'description': 'Day 5', 'type': 'Map', 'format': 'PDF',
		'file': (io.BytesIO(b'%PDF-1.4'), 'map.pdf'), 'derived_from': ['901', '905', '99999', 'abc'],
	}, content_type='multipart/form-data')
	assert response.status_code == 302
	product = db.session.query(Portfolio).filter_by(title='Flood map day 5').one()
	sources = [s for (s,) in db.session.query(ProductLineage.source_id).filter_by(product_id=product.id)]
	assert sources == [901]  # removed and unknown sources are dropped


def test_upload_form_preselects_a_template(member, library):
	page = _text(member.get('/portfolio/new_from_assignment/1/2/1?derived_from=901'))
	assert 'name="derived_from" value="901"' in page and 'checked' in page


def test_product_page_shows_derived_from_and_used_in(member, visitor, library):
	page = _text(member.get('/portfolio/view/904'))
	assert 'Derived from' in page and 'Flood map layout A3' in page
	page = _text(member.get('/portfolio/view/901'))
	assert 'Used in 1 product' in page and 'Members cyclone map' in page
	preview = _text(member.get('/portfolio/preview/904'))
	assert 'Derived from' in preview and 'Flood map layout A3' in preview


def test_visitors_never_see_members_only_lineage(visitor, library):
	db.session.add(ProductLineage(product_id=903, source_id=901))
	db.session.commit()
	page = _text(visitor.get('/portfolio/view/903'))
	assert 'Flood map layout A3' not in page
	preview = _text(visitor.get('/portfolio/preview/903'))
	assert 'Flood map layout A3' not in preview


def test_owner_adds_and_removes_sources(member, other, library):
	assert other.post('/portfolio/903/lineage', data={'derived_from': ['902']}).status_code == 403
	member.post('/portfolio/903/lineage', data={'derived_from': ['902', '903']})
	pairs = {s for (s,) in db.session.query(ProductLineage.source_id).filter_by(product_id=903)}
	assert pairs == {902}
	# a loop (901 made from 904, which is made from 901) is refused
	member.post('/portfolio/901/lineage', data={'derived_from': ['904']})
	assert db.session.query(ProductLineage).filter_by(product_id=901).count() == 0
	member.post('/portfolio/903/lineage/902/remove')
	assert db.session.query(ProductLineage).filter_by(product_id=903).count() == 0


def test_source_picker_fragment(member, visitor, library):
	page = _text(member.get('/library/sources?derived_q=cyclone'))
	assert 'Public cyclone map' in page and 'Members cyclone map' in page and 'Deleted' not in page
	page = _text(member.get('/library/sources?derived_q=&exclude=901'))
	assert 'Open 3W dashboard' in page and 'Flood map layout A3' not in page
	assert visitor.get('/library/sources').status_code == 302


# ---- permissions on covers ----------------------------------------------------------

def test_public_template_covers_are_public(library):
	from SIMS_Portal.permissions import upload_visibility
	db.session.query(Portfolio).filter(Portfolio.id.in_([901, 902])).update(
		{Portfolio.image_file: Portfolio.id.cast(db.String) + '-user2-cover.png'}, synchronize_session=False)
	db.session.commit()
	assert upload_visibility('902-user2-cover.png') == 'public'
	assert upload_visibility('901-user2-cover.png') == 'members'


# ---- /api/v1/templates ---------------------------------------------------------------

def _ids(response):
	assert response.status_code == 200, response.get_data(as_text=True)
	return {row['id'] for row in response.get_json()['data']}


def test_api_templates_by_viewer(app, visitor, member, library):
	assert _ids(visitor.get('/api/v1/templates')) == {902}
	assert _ids(member.get('/api/v1/templates')) == {901, 902}
	token, raw = t.create_token(db.session.get(User, ADMIN_ID), 'test', ('read',), 30)
	db.session.commit()
	tokened = app.test_client()
	# a token never carries admin rights: no removed emergencies
	assert _ids(tokened.get('/api/v1/templates', headers={'Authorization': f'Bearer {raw}'})) == {901, 902}


def test_api_template_fields_and_filters(visitor, member, library):
	data = member.get('/api/v1/templates/901').get_json()['data']
	assert data['software'] == ['QGIS'] and data['used_in'] == 1 and data['downloadable'] is True
	assert data['current_version']['number'] == 1 and data['current_version']['files'][0]['download_url']
	assert data['creator']['id'] == MEMBER_ID
	assert _ids(member.get('/api/v1/templates?software=QGIS')) == {901}
	assert _ids(member.get('/api/v1/templates?hazard=Cyclone')) == {902}
	assert _ids(member.get('/api/v1/templates?public=true')) == {902}
	assert member.get('/api/v1/templates?software=Nope').status_code == 400
	public = visitor.get('/api/v1/templates/902').get_json()['data']
	assert 'creator' not in public and public['downloadable'] is True


def test_api_hidden_templates_are_404(visitor, member, library):
	assert visitor.get('/api/v1/templates/901').status_code == 404
	assert member.get('/api/v1/templates/905').status_code == 404
	assert member.get('/api/v1/templates/906').status_code == 404
	assert member.get('/api/v1/templates/903').status_code == 404  # not a template


def test_api_products_made_from_a_template(visitor, member, library):
	assert _ids(member.get('/api/v1/templates/901/derived')) == {904}
	db.session.add(ProductLineage(product_id=903, source_id=902))
	db.session.commit()
	assert _ids(visitor.get('/api/v1/templates/902/derived')) == {903}


def test_api_spec_describes_templates(visitor):
	spec = visitor.get('/api/v1/openapi.json').get_json()
	assert {'/templates', '/templates/{template_id}', '/templates/{template_id}/derived'} <= set(spec['paths'])
	assert 'Template' in spec['components']['schemas']
