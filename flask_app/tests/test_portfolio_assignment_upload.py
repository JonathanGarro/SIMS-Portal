"""Who can upload a product from an assignment, and who it's credited to."""
import io
from datetime import date, timedelta

import pytest

from SIMS_Portal import db
from SIMS_Portal.models import Assignment, Portfolio, User
from SIMS_Portal.portfolios import routes as portfolio_routes
from SIMS_Portal.portfolios import utils as portfolio_utils
from tests.conftest import _login
from tests.seed import ADMIN_ID, MEMBER_ID

# assignment 1 in the seed data is MEMBER_ID's, on emergency 1
UPLOAD_URL = f'/portfolio/new_from_assignment/1/{MEMBER_ID}/1'
OTHER_ID = 50
COORDINATOR_ID = 51


@pytest.fixture(autouse=True)
def uploads(monkeypatch):
	"""Fake Dropbox, S3 and Slack."""
	saved = []

	def fake_dropbox(form_file, user_id, type):
		saved.append(user_id)
		return {'file_filename': f'{type}-user{user_id}-abc.pdf', 'share_link': 'https://dropbox.example/abc'}

	monkeypatch.setattr(portfolio_routes, 'save_portfolio_to_dropbox', fake_dropbox)
	monkeypatch.setattr(portfolio_routes, 'save_cover_image', lambda form_file, user_id, type: 'x.png')
	monkeypatch.setattr(portfolio_routes, 'send_slack_dm', lambda message, user: None)
	monkeypatch.setattr(portfolio_utils, '_upload_to_s3', lambda local_path, key, content_type=None: None)
	return saved


@pytest.fixture
def people(app):
	"""Another member with no role on the emergency, and the emergency's SIMS Remote Coordinator."""
	member = db.session.get(User, MEMBER_ID)
	for user_id, name in ((OTHER_ID, 'Olive'), (COORDINATOR_ID, 'Cora')):
		db.session.add(User(
			id=user_id, firstname=name, lastname='Test', email=f'{name.lower()}@example.org', password=member.password,
			status='Active', is_admin=False, ns_id=member.ns_id, password_compliant=True,
		))
	db.session.flush()
	db.session.add(Assignment(
		role='SIMS Remote Coordinator', start_date=date.today() - timedelta(days=3), end_date=date.today() + timedelta(days=3),
		remote=True, assignment_status='Active', user_id=COORDINATOR_ID, emergency_id=1,
	))
	db.session.commit()


def _form():
	return {
		'title': 'Flood Extent Map', 'description': 'Day 3', 'type': 'Map', 'format': 'PDF',
		'file': (io.BytesIO(b'%PDF-1.4'), 'map.pdf'),
	}


def _products():
	db.session.expire_all()
	return db.session.query(Portfolio).filter(Portfolio.title == 'Flood Extent Map').all()


@pytest.mark.parametrize('uploader', [MEMBER_ID, COORDINATOR_ID, ADMIN_ID])
def test_allowed_uploaders_credit_the_assignment_member(client, people, uploads, uploader):
	_login(client, uploader)
	assert client.get(UPLOAD_URL).status_code == 200
	response = client.post(UPLOAD_URL, data=_form(), content_type='multipart/form-data')
	assert response.status_code == 302
	[product] = _products()
	assert product.creator_id == MEMBER_ID
	assert product.assignment_id == 1


def test_other_members_cannot_upload_to_someone_elses_assignment(client, people, uploads):
	_login(client, OTHER_ID)
	assert client.get(UPLOAD_URL).status_code == 403
	assert client.post(UPLOAD_URL, data=_form(), content_type='multipart/form-data').status_code == 403
	assert _products() == [] and uploads == []


@pytest.mark.parametrize('url', [
	f'/portfolio/new_from_assignment/1/{ADMIN_ID}/1',   # someone else's name on the member's assignment
	f'/portfolio/new_from_assignment/1/{MEMBER_ID}/999',  # wrong emergency
	f'/portfolio/new_from_assignment/999/{MEMBER_ID}/1',  # no such assignment
])
def test_url_must_match_the_assignment(member_client, uploads, url):
	assert member_client.get(url).status_code == 404
	assert member_client.post(url, data=_form(), content_type='multipart/form-data').status_code == 404
	assert _products() == [] and uploads == []


def test_public_upload_with_no_coordinator_does_not_error(member_client, uploads):
	# emergency 1 has no SIMS Remote Coordinator in the seed data
	form = {**_form(), 'external': 'y'}
	response = member_client.post(UPLOAD_URL, data=form, content_type='multipart/form-data')
	assert response.status_code == 302
	[product] = _products()
	assert product.product_status == 'Pending Approval'
