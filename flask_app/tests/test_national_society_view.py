"""National Society page member list: active members by default, ?show=all for everyone (#208)."""
import pytest

from SIMS_Portal import db
from SIMS_Portal.models import User
from tests.seed import NS_GO_ID

URL = f'/national_societies/{NS_GO_ID}'


@pytest.fixture
def inactive_member(app):
	user = User(
		firstname='Ina', lastname='Inactive', email='inactive@example.org', password='x',
		status='Inactive', is_admin=False, ns_id=NS_GO_ID, coordinates='[0, 0]',
	)
	db.session.add(user)
	db.session.flush()
	return user


def test_requires_login(client):
	response = client.get(URL)
	assert response.status_code == 302 and '/login' in response.headers['Location']


def test_default_shows_only_active_members(member_client, inactive_member):
	html = member_client.get(URL).get_data(as_text=True)
	assert 'Max Member' in html
	assert 'Ina Inactive' not in html


def test_show_all_includes_inactive_members(member_client, inactive_member):
	html = member_client.get(f'{URL}?show=all').get_data(as_text=True)
	assert 'Max Member' in html
	assert 'Ina Inactive' in html


def test_empty_active_list_links_to_all(member_client):
	db.session.query(User).filter(User.ns_id == NS_GO_ID).update({'status': 'Inactive'})
	db.session.flush()
	html = member_client.get(URL).get_data(as_text=True)
	assert 'No active members right now.' in html
	assert '?show=all' in html
