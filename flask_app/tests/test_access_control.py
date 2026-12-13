"""Who may sign in, and who may use the edit and admin routes that only checked for a login."""
import pytest

from SIMS_Portal import bcrypt, db
from SIMS_Portal.models import Acronym, Assignment, Review, User
from tests.seed import ADMIN_ID, MEMBER_ID, NS_GO_ID, TEST_PASSWORD

MEMBER_EMAIL = 'member@example.org'
OTHER_ID = 50


def _set_status(user_id, status):
	db.session.get(User, user_id).status = status
	db.session.commit()


def _log_in(client, email=MEMBER_EMAIL, password=TEST_PASSWORD):
	return client.post('/login', data={'email': email, 'password': password})


def _make_coordinator(user_id, emergency_id=1):
	db.session.add(Assignment(id=60, role='SIMS Remote Coordinator', user_id=user_id, emergency_id=emergency_id, assignment_status='Active'))
	db.session.commit()


@pytest.fixture
def other_client(client):
	"""A second ordinary member, with no link to the seeded emergency or assignment."""
	db.session.add(User(
		id=OTHER_ID, firstname='Olive', lastname='Other', email='other@example.org',
		password=bcrypt.generate_password_hash(TEST_PASSWORD).decode('utf-8'),
		status='Active', is_admin=False, ns_id=NS_GO_ID, password_compliant=True,
	))
	db.session.commit()
	with client.session_transaction() as sess:
		sess['_user_id'] = str(OTHER_ID)
		sess['_fresh'] = True
	return client


# ---------- signing in ----------

def test_pending_account_cannot_log_in(client):
	_set_status(MEMBER_ID, 'Pending')
	response = _log_in(client)
	assert response.status_code == 200
	assert 'waiting for an administrator to approve it' in response.get_data(as_text=True)
	assert client.get('/dashboard').status_code == 302


def test_removed_account_cannot_log_in_and_gets_the_wrong_password_message(client):
	_set_status(MEMBER_ID, 'Removed')
	response = _log_in(client)
	assert response.status_code == 200
	assert 'Login failed. Please check email and password' in response.get_data(as_text=True)
	assert client.get('/dashboard').status_code == 302


def test_pending_message_needs_the_right_password(client):
	_set_status(MEMBER_ID, 'Pending')
	html = _log_in(client, password='wrong-password').get_data(as_text=True)
	assert 'waiting for an administrator' not in html


def test_inactive_account_can_still_log_in_and_is_reactivated(client):
	_set_status(MEMBER_ID, 'Inactive')
	assert _log_in(client).status_code == 302
	assert client.get('/dashboard').status_code == 200
	db.session.expire_all()
	assert db.session.get(User, MEMBER_ID).status == 'Active'


def test_active_account_logs_in(client):
	assert _log_in(client).status_code == 302
	assert client.get('/dashboard').status_code == 200


@pytest.mark.parametrize('status', ['Pending', 'Removed'])
def test_existing_session_ends_when_account_is_blocked(member_client, status):
	assert member_client.get('/dashboard').status_code == 200
	_set_status(MEMBER_ID, status)
	response = member_client.get('/dashboard')
	assert response.status_code == 302 and '/login' in response.headers['Location']


# ---------- /api/users ----------

def test_api_users_needs_a_login(client):
	response = client.get('/api/users')
	assert response.status_code == 302 and '/login' in response.headers['Location']


def test_api_users_is_refused_to_members(member_client):
	response = member_client.get('/api/users')
	assert response.status_code == 403
	assert b'member@example.org' not in response.data


def test_api_users_still_works_for_admins(admin_client):
	data = admin_client.get('/api/users').get_json()
	assert {u['id'] for u in data} >= {ADMIN_ID, MEMBER_ID}


# ---------- editing an emergency ----------

def test_members_cannot_edit_an_emergency(member_client):
	assert member_client.get('/emergency/edit/1').status_code == 403
	response = member_client.post('/emergency/edit/1', data={'emergency_name': 'Renamed'})
	assert response.status_code == 403
	db.session.expire_all()
	from SIMS_Portal.models import Emergency
	assert db.session.get(Emergency, 1).emergency_name == 'Test Flood'


def test_coordinator_of_the_emergency_can_edit_it(member_client):
	_make_coordinator(MEMBER_ID)
	assert member_client.get('/emergency/edit/1').status_code == 200


def test_admin_can_edit_an_emergency(admin_client):
	assert admin_client.get('/emergency/edit/1').status_code == 200


def test_editing_an_unknown_emergency_is_404(admin_client):
	assert admin_client.get('/emergency/edit/999').status_code == 404


# ---------- assignments ----------

def test_members_cannot_use_the_any_emergency_assignment_form(member_client):
	assert member_client.get('/assignment/new').status_code == 403
	before = db.session.query(Assignment).count()
	member_client.post('/assignment/new', data={'user_id': MEMBER_ID, 'emergency_id': 1, 'role': 'Remote IM Support'})
	assert db.session.query(Assignment).count() == before


def test_admins_can_use_the_any_emergency_assignment_form(admin_client):
	assert admin_client.get('/assignment/new').status_code == 200


def test_member_can_edit_their_own_assignment(member_client):
	assert member_client.get('/assignment/edit/1').status_code == 200


def test_other_members_cannot_edit_someone_elses_assignment(other_client):
	assert other_client.get('/assignment/edit/1').status_code == 403
	response = other_client.post('/assignment/edit/1', data={'role': 'Remote IM Support', 'assignment_details': 'changed'})
	assert response.status_code == 403
	db.session.expire_all()
	assert db.session.get(Assignment, 1).role == 'Information Management Coordinator'


def test_coordinator_can_edit_assignments_on_their_emergency(other_client):
	_make_coordinator(OTHER_ID)
	assert other_client.get('/assignment/edit/1').status_code == 200


def test_admin_can_edit_any_assignment(admin_client):
	assert admin_client.get('/assignment/edit/1').status_code == 200


@pytest.mark.parametrize('url', ['/assignment/999', '/assignment/edit/999'])
def test_unknown_assignment_is_404(admin_client, url):
	assert admin_client.get(url).status_code == 404


# ---------- admin queues and reviews ----------

@pytest.mark.parametrize('url', ['/admin/approve_members', '/admin/process_reviews'])
def test_admin_queues_are_refused_to_members(member_client, url):
	assert member_client.get(url).status_code == 403


@pytest.mark.parametrize('url', ['/admin/approve_members', '/admin/process_reviews'])
def test_admin_queues_render_for_admins(admin_client, url):
	assert admin_client.get(url).status_code == 200


def test_members_cannot_drop_a_review(member_client):
	assert member_client.post('/operation_review/drop/1').status_code == 403
	db.session.expire_all()
	assert db.session.get(Review, 1).status == 'Pending Approval'


def test_admins_can_drop_a_review(admin_client):
	assert admin_client.post('/operation_review/drop/1').status_code == 302
	db.session.expire_all()
	assert db.session.get(Review, 1).status == 'Dropped'


# ---------- acronym links ----------

@pytest.mark.parametrize('link', ['javascript:alert(1)', ' JavaScript:alert(1)', 'data:text/html,hi', 'BRC strategy p16'])
def test_acronym_form_refuses_links_that_are_not_web_addresses(member_client, link):
	member_client.post('/submit_acronym/member', data={'acronym_eng': 'BADL', 'def_eng': 'Bad link', 'scope': 'general', 'relevant_link': link, 'submit': 'Submit Acronym'})
	assert db.session.query(Acronym).filter(Acronym.acronym_eng == 'BADL').first() is None


@pytest.mark.parametrize('link', ['https://example.org/page', 'example.org/page'])
def test_acronym_form_accepts_a_web_address(member_client, link):
	# member submissions are auto-approved by the Clara Barton bot account (user 63), as in production
	db.session.add(User(id=63, firstname='Clara', lastname='Barton', email='clara@example.org', password='x', status='Active', ns_id=NS_GO_ID))
	db.session.commit()
	member_client.post('/submit_acronym/member', data={'acronym_eng': 'GOODL', 'def_eng': 'Good link', 'scope': 'general', 'relevant_link': link, 'submit': 'Submit Acronym'})
	created = db.session.query(Acronym).filter(Acronym.acronym_eng == 'GOODL').first()
	assert created is not None and created.relevant_link == 'https://example.org/page'


@pytest.mark.parametrize('value, expected', [
	('https://www.who.int', 'https://www.who.int'),
	(' HTTP://ifrc.org ', 'HTTP://ifrc.org'),
	('www.who.int', 'https://www.who.int'),
	('www.rodekors.no/om/kontakt/', 'https://www.rodekors.no/om/kontakt/'),
	('javascript:alert(1)', None),
	('data:text/html,hi', None),
	('BRC International strategy p16', None),
	('', None),
	(None, None),
])
def test_safe_web_url(value, expected):
	from SIMS_Portal.acronym.utils import safe_web_url
	assert safe_web_url(value) == expected


def test_stored_script_links_are_not_rendered(client):
	db.session.add(Acronym(id=70, acronym_eng='SCRL', def_eng='Script link', relevant_link='javascript:alert(1)', added_by=MEMBER_ID, approved_by=ADMIN_ID))
	db.session.add(Acronym(id=71, acronym_eng='WEBL', def_eng='Web link', relevant_link='https://example.org/web', added_by=MEMBER_ID, approved_by=ADMIN_ID))
	db.session.add(Acronym(id=72, acronym_eng='BARL', def_eng='Bare link', relevant_link='www.who.int', added_by=MEMBER_ID, approved_by=ADMIN_ID))
	db.session.commit()
	assert 'href="https://www.who.int"' in client.get('/acronyms/search?search_column=acronym_eng&search_term=BARL').get_data(as_text=True)
	for url in ('/acronyms', '/acronyms/search?search_column=acronym_eng&search_term=L'):
		html = client.get(url).get_data(as_text=True)
		assert 'javascript:alert' not in html
	assert 'https://example.org/web' in client.get('/acronyms/search?search_column=acronym_eng&search_term=WEBL').get_data(as_text=True)
