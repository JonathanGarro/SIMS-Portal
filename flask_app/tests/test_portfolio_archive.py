"""Admins upload archive products straight to an emergency, with no assignment or author."""
import io

import pytest

from SIMS_Portal import db
from SIMS_Portal.models import Emergency, Portfolio
from SIMS_Portal.portfolios import routes as portfolio_routes
from SIMS_Portal.portfolios import utils as portfolio_utils
from tests.seed import ADMIN_ID

UPLOAD_URL = '/portfolio/new_for_emergency/1'


@pytest.fixture
def uploads(monkeypatch):
	"""Fake Dropbox and S3: record what would have been uploaded."""
	saved = []

	def fake_dropbox(form_file, user_id, type):
		saved.append(user_id)
		return {'file_filename': f'{type}-user{user_id}-abc.pdf', 'share_link': 'https://dropbox.example/abc'}

	monkeypatch.setattr(portfolio_routes, 'save_portfolio_to_dropbox', fake_dropbox)
	monkeypatch.setattr(portfolio_routes, 'save_cover_image', lambda form_file, user_id, type: 'portfolio_cover_images/x.png')
	# automatic covers are generated for real; only the upload to S3 is faked
	monkeypatch.setattr(portfolio_utils, '_upload_to_s3', lambda local_path, key, content_type=None: None)
	return saved


def _form(**overrides):
	data = {
		'title': '2019 Flood Extent Map', 'description': 'Found in the old shared drive', 'type': 'Map',
		'format': 'PDF', 'file': (io.BytesIO(b'%PDF-1.4'), 'map.pdf'),
	}
	data.update(overrides)
	return data


def _archive_products():
	db.session.expire_all()
	return db.session.query(Portfolio).filter(Portfolio.creator_id.is_(None)).all()


def test_members_cannot_open_or_post_the_archive_upload(member_client, uploads):
	assert member_client.get(UPLOAD_URL).status_code == 403
	assert member_client.post(UPLOAD_URL, data=_form(), content_type='multipart/form-data').status_code == 403
	assert _archive_products() == [] and uploads == []


def test_unknown_emergency_is_404(admin_client):
	assert admin_client.get('/portfolio/new_for_emergency/999').status_code == 404


def test_admin_uploads_an_approved_product_with_no_author_to_a_closed_emergency(admin_client, uploads):
	db.session.get(Emergency, 1).emergency_status = 'Closed'
	db.session.commit()

	page = admin_client.get(UPLOAD_URL)
	assert page.status_code == 200 and b'Test Flood' in page.data

	response = admin_client.post(UPLOAD_URL, data=_form(), content_type='multipart/form-data')
	assert response.status_code == 302

	[product] = _archive_products()
	assert product.emergency_id == 1 and product.assignment_id is None
	assert product.product_status == 'Approved' and product.external is False
	assert product.approver_id == ADMIN_ID
	# no cover uploaded: one is made from the file (this fake PDF can't be read: a title card)
	assert product.image_file.startswith('portfolio_cover_images/Map-userarchive-') and product.image_file.endswith('.png')
	assert uploads == ['archive']  # files aren't named after the admin who uploaded them


def test_share_publicly_puts_it_on_the_public_portfolio(admin_client, client, uploads):
	admin_client.post(UPLOAD_URL, data=_form(external='y'), content_type='multipart/form-data')
	[product] = _archive_products()
	assert product.external is True
	admin_client.get('/logout')
	assert b'2019 Flood Extent Map' in client.get('/portfolio').data


def test_missing_file_uploads_nothing(admin_client, uploads):
	response = admin_client.post(UPLOAD_URL, data=_form(file=(io.BytesIO(b''), '')), content_type='multipart/form-data')
	# the form comes back with the error and everything typed, instead of redirecting to a blank form
	assert response.status_code == 200 and _archive_products() == [] and uploads == []
	page = response.get_data(as_text=True)
	assert 'Choose the file to upload.' in page and '2019 Flood Extent Map' in page


def test_products_without_an_author_show_on_every_product_page(admin_client, uploads):
	admin_client.post(UPLOAD_URL, data=_form(), content_type='multipart/form-data')
	[product] = _archive_products()

	view = admin_client.get(f'/portfolio/view/{product.id}')
	assert view.status_code == 200 and b'Unattributed' in view.data
	listing = admin_client.get('/all_products')
	assert listing.status_code == 200 and b'2019 Flood Extent Map' in listing.data
	assert b'2019 Flood Extent Map' in admin_client.get('/portfolio/emergency_more/1').data


@pytest.mark.parametrize('status', ['Active', 'Closed'])
def test_admins_see_the_upload_link_on_open_and_closed_emergencies(admin_client, status):
	# on closed emergencies the Coordinator Actions list is hidden, so the link must live elsewhere
	db.session.get(Emergency, 1).emergency_status = status
	db.session.commit()
	assert UPLOAD_URL.encode() in admin_client.get('/emergency/1').data


def test_members_do_not_see_the_upload_link(member_client):
	assert UPLOAD_URL.encode() not in member_client.get('/emergency/1').data
