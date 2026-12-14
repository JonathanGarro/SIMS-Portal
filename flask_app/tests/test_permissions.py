"""
The access rules in SIMS_Portal/permissions.py, and the routes that use them: coordinator
rights that end, /uploads, /portal_admins, and the checks added to routes that had none.
"""
from datetime import date, datetime, timedelta

import pytest
from flask_login import AnonymousUserMixin

from SIMS_Portal import bcrypt, db, permissions
from SIMS_Portal.models import (
	Acronym, Assignment, Badge, Emergency, Learning, Portfolio, Story, User,
)
from tests.seed import ADMIN_ID, MEMBER_ID, NS_GO_ID, TEST_PASSWORD

OTHER_ID = 50
CO_ASSIGNMENT_ID = 60


def _add_other():
	db.session.add(User(
		id=OTHER_ID, firstname='Olive', lastname='Other', email='other@example.org',
		password=bcrypt.generate_password_hash(TEST_PASSWORD).decode('utf-8'),
		status='Active', is_admin=False, ns_id=NS_GO_ID, password_compliant=True,
	))
	db.session.commit()


def _sign_in(client, user_id):
	with client.session_transaction() as sess:
		sess['_user_id'] = str(user_id)
		sess['_fresh'] = True
	return client


@pytest.fixture
def other_client(client):
	"""An ordinary member with no link to the seeded emergency or assignment."""
	_add_other()
	return _sign_in(client, OTHER_ID)


def _make_coordinator(user_id, emergency_id=1, end_date=None, status='Active'):
	db.session.add(Assignment(id=CO_ASSIGNMENT_ID, role=permissions.COORDINATOR_ROLE, user_id=user_id, emergency_id=emergency_id,
	                          start_date=date.today() - timedelta(days=200), end_date=end_date, assignment_status=status))
	db.session.commit()


def _member():
	return db.session.get(User, MEMBER_ID)


def _admin():
	return db.session.get(User, ADMIN_ID)


def _emergency(id=1):
	return db.session.get(Emergency, id)


def _close(emergency_id=1, days_ago=0):
	emergency = _emergency(emergency_id)
	emergency.emergency_status = 'Closed'
	db.session.commit()
	emergency.closed_at = datetime.utcnow() - timedelta(days=days_ago)
	db.session.commit()


# ---------- who is who ----------

def test_visitors_are_neither_members_nor_admins():
	visitor = AnonymousUserMixin()
	assert not permissions.is_signed_in(visitor)
	assert not permissions.is_admin(visitor)
	assert not permissions.is_signed_in(None)
	assert not permissions.is_sims_co(visitor, 1)


def test_admin_and_member(app):
	assert permissions.is_admin(_admin())
	assert not permissions.is_admin(_member())
	assert permissions.is_self(_member(), MEMBER_ID)
	assert permissions.is_self(_member(), _member())
	assert not permissions.is_self(_member(), ADMIN_ID)


def test_every_rule_is_a_template_global(app):
	for rule in permissions.TEMPLATE_GLOBALS:
		assert app.jinja_env.globals[rule.__name__] is rule


# ---------- coordinator rights ----------

def test_open_ended_coordinator_on_an_active_emergency():
	_make_coordinator(MEMBER_ID)
	assert permissions.is_sims_co(_member(), 1)
	assert permissions.can_coordinate(_member(), _emergency())
	assert permissions.coordinated_emergency_ids(_member()) == {1}
	assert [u.id for u in permissions.active_coordinators(1)] == [MEMBER_ID]


def test_members_and_other_roles_are_not_coordinators():
	# the seeded assignment is an IM Coordinator one, not a SIMS Remote Coordinator
	assert not permissions.is_sims_co(_member(), 1)
	assert permissions.active_coordinators(1) == []


def test_removed_coordinator_assignment_gives_no_rights():
	_make_coordinator(MEMBER_ID, status='Removed')
	assert not permissions.is_sims_co(_member(), 1)


def test_rights_last_through_the_grace_period_after_the_end_date():
	_make_coordinator(MEMBER_ID, end_date=date.today() - timedelta(days=29))
	assert permissions.is_sims_co(_member(), 1)


def test_rights_end_after_the_grace_period(app):
	_make_coordinator(MEMBER_ID, end_date=date.today() - timedelta(days=31))
	assert not permissions.is_sims_co(_member(), 1)
	assert not permissions.can_edit_emergency(_member(), _emergency())


def test_end_date_limit_can_be_turned_off(app, monkeypatch):
	_make_coordinator(MEMBER_ID, end_date=date.today() - timedelta(days=400))
	monkeypatch.setitem(app.config, 'SIMS_CO_DAYS_AFTER_ASSIGNMENT_END', None)
	assert permissions.is_sims_co(_member(), 1)


def test_end_date_grace_is_configurable(app, monkeypatch):
	_make_coordinator(MEMBER_ID, end_date=date.today() - timedelta(days=3))
	monkeypatch.setitem(app.config, 'SIMS_CO_DAYS_AFTER_ASSIGNMENT_END', 0)
	assert not permissions.is_sims_co(_member(), 1)


def test_rights_continue_for_a_while_after_closeout():
	_make_coordinator(MEMBER_ID)
	_close(days_ago=5)
	assert permissions.is_sims_co(_member(), 1)


def test_rights_end_once_the_emergency_has_been_closed_long_enough():
	_make_coordinator(MEMBER_ID)
	_close(days_ago=31)
	assert not permissions.is_sims_co(_member(), 1)


def test_closed_emergency_with_no_close_date_gives_no_rights():
	_make_coordinator(MEMBER_ID)
	_close()
	_emergency().closed_at = None
	db.session.commit()
	assert not permissions.is_sims_co(_member(), 1)


def test_closeout_limit_can_be_turned_off(app, monkeypatch):
	_make_coordinator(MEMBER_ID)
	_close(days_ago=400)
	monkeypatch.setitem(app.config, 'SIMS_CO_DAYS_AFTER_CLOSEOUT', None)
	assert permissions.is_sims_co(_member(), 1)


def test_removed_emergency_ends_rights_at_once(app, monkeypatch):
	_make_coordinator(MEMBER_ID)
	monkeypatch.setitem(app.config, 'SIMS_CO_DAYS_AFTER_CLOSEOUT', None)
	_emergency().emergency_status = 'Removed'
	db.session.commit()
	assert not permissions.is_sims_co(_member(), 1)


def test_closing_records_the_time_and_reopening_clears_it():
	emergency = _emergency()
	assert emergency.closed_at is None
	emergency.emergency_status = 'Closed'
	assert emergency.closed_at is not None
	emergency.emergency_status = 'Active'
	assert emergency.closed_at is None


def test_closeout_route_records_the_close(admin_client, monkeypatch):
	monkeypatch.setattr('SIMS_Portal.emergencies.routes.request_learnings', lambda id: None)
	assert admin_client.post('/emergency/closeout/1').status_code == 302
	db.session.expire_all()
	emergency = _emergency()
	assert emergency.emergency_status == 'Closed'
	assert datetime.utcnow() - emergency.closed_at < timedelta(minutes=5)


@pytest.mark.parametrize('value, expected', [(None, 30), ('', None), (' ', None), ('7', 7), ('0', 0)])
def test_days_settings_read_from_the_environment(monkeypatch, value, expected):
	from SIMS_Portal.config import _days_setting
	if value is None:
		monkeypatch.delenv('SIMS_X_DAYS', raising=False)
	else:
		monkeypatch.setenv('SIMS_X_DAYS', value)
	assert _days_setting('SIMS_X_DAYS', 30) == expected


# expired coordinators lose access through the routes, not just the helper

def test_expired_coordinator_cannot_edit_the_emergency(member_client):
	_make_coordinator(MEMBER_ID, end_date=date.today() - timedelta(days=60))
	assert member_client.get('/emergency/edit/1').status_code == 403


def test_coordinator_within_grace_can_still_write_the_story(member_client):
	db.session.query(Story).delete()
	db.session.commit()
	_make_coordinator(MEMBER_ID, end_date=date.today() - timedelta(days=10))
	_close(days_ago=3)
	assert member_client.get('/story/create/1').status_code == 200


def test_coordinator_of_a_long_closed_emergency_cannot_review_products(member_client):
	_make_coordinator(MEMBER_ID)
	_close(days_ago=90)
	assert member_client.get('/portfolio/review/1').status_code == 403


def test_dashboard_review_queue_drops_expired_coordinators(member_client):
	_make_coordinator(MEMBER_ID, end_date=date.today() - timedelta(days=60))
	db.session.get(Portfolio, 1).product_status = 'Pending Approval'
	db.session.commit()
	html = member_client.get('/dashboard').get_data(as_text=True)
	assert '/portfolio/review/1' not in html


def test_dashboard_review_queue_lists_current_coordinators(member_client):
	_make_coordinator(MEMBER_ID)
	db.session.get(Portfolio, 1).product_status = 'Pending Approval'
	db.session.commit()
	html = member_client.get('/dashboard').get_data(as_text=True)
	assert '/portfolio/review/1' in html


# ---------- assignments ----------

def _edit_assignment(client, **changes):
	a = db.session.get(Assignment, 1)
	data = {'role': a.role, 'start_date': a.start_date.isoformat(), 'end_date': a.end_date.isoformat(),
	        'assignment_details': a.assignment_details, 'hours': a.hours or 0}
	data.update(changes)
	return client.post('/assignment/edit/1', data=data)


def test_member_cannot_make_themselves_a_coordinator(member_client):
	response = _edit_assignment(member_client, role=permissions.COORDINATOR_ROLE)
	assert response.status_code == 403
	db.session.expire_all()
	assert db.session.get(Assignment, 1).role == 'Information Management Coordinator'
	assert not permissions.is_sims_co(_member(), 1)


def test_member_cannot_extend_their_own_coordinator_assignment(member_client):
	a = db.session.get(Assignment, 1)
	a.role = permissions.COORDINATOR_ROLE
	a.end_date = date.today() - timedelta(days=60)
	db.session.commit()
	response = _edit_assignment(member_client, end_date=(date.today() + timedelta(days=60)).isoformat())
	assert response.status_code == 403
	db.session.expire_all()
	assert db.session.get(Assignment, 1).end_date < date.today()


def test_member_can_still_edit_their_own_assignment_details(member_client):
	assert _edit_assignment(member_client, assignment_details='Updated details').status_code == 302
	db.session.expire_all()
	assert db.session.get(Assignment, 1).assignment_details == 'Updated details'


def test_admin_can_make_someone_a_coordinator(admin_client):
	assert _edit_assignment(admin_client, role=permissions.COORDINATOR_ROLE).status_code == 302
	db.session.expire_all()
	assert permissions.is_sims_co(_member(), 1)


def test_deleting_an_unknown_assignment_is_404(admin_client):
	assert admin_client.post('/assignment/delete/999').status_code == 404


def test_coordinator_cannot_delete_someone_elses_assignment(other_client):
	_make_coordinator(OTHER_ID)
	assert other_client.post('/assignment/delete/1').status_code == 403
	html = other_client.get('/assignment/1').get_data(as_text=True)
	assert '/assignment/delete/1' not in html


def test_new_assignment_for_an_unknown_emergency_is_404(admin_client):
	assert admin_client.get('/assignment/new/999').status_code == 404


# ---------- learnings ----------

def test_learning_cannot_be_filed_against_someone_elses_assignment(other_client):
	db.session.query(Learning).delete()
	db.session.commit()
	assert other_client.get(f'/learning/assignment/new/{OTHER_ID}/1').status_code == 404
	assert other_client.get(f'/learning/assignment/new/{MEMBER_ID}/1').status_code == 403


def test_member_can_open_the_learning_survey_for_their_assignment(member_client):
	db.session.query(Learning).delete()
	db.session.commit()
	assert member_client.get(f'/learning/assignment/new/{MEMBER_ID}/1').status_code == 200


# ---------- emergency checklist, reviews, badges ----------

def test_members_cannot_tick_emergency_checklist_tasks(member_client):
	response = member_client.post('/emergency/manage_checklist/update/task/1/1', data={'task_completed': 'y'})
	assert response.status_code == 403


def test_coordinators_can_tick_emergency_checklist_tasks(member_client):
	_make_coordinator(MEMBER_ID)
	response = member_client.post('/emergency/manage_checklist/update/task/1/1', data={'task_completed': 'y'})
	assert response.status_code == 302


@pytest.mark.parametrize('url', ['/operation_review/new/1', '/badge_assignment_simsco/1'])
def test_admins_can_use_coordinator_tools(admin_client, url):
	assert admin_client.get(url).status_code == 200


@pytest.mark.parametrize('url', ['/operation_review/new/1', '/badge_assignment_simsco/1'])
def test_members_cannot_use_coordinator_tools(member_client, url):
	assert member_client.get(url).status_code == 403


def test_badge_refusal_lists_the_current_coordinators(member_client):
	_add_other()
	_make_coordinator(OTHER_ID)
	html = member_client.get('/badge_assignment_simsco/1').get_data(as_text=True)
	assert 'Olive Other' in html


# ---------- removed emergencies ----------

def _remove_emergency():
	_emergency().emergency_status = 'Removed'
	db.session.commit()


@pytest.mark.parametrize('url', ['/emergency/1', '/emergency/gantt/1', '/portfolio/emergency_more/1'])
def test_removed_emergency_pages_are_for_admins(member_client, url):
	_remove_emergency()
	assert member_client.get(url).status_code == 404
	_sign_in(member_client, ADMIN_ID)
	assert member_client.get(url).status_code == 200


def test_story_of_a_removed_emergency_is_hidden(client):
	assert client.get('/story/1').status_code == 200
	_remove_emergency()
	assert client.get('/story/1').status_code == 404


def test_public_emergency_api_hides_removed_emergencies(client):
	_remove_emergency()
	names = [e['emergency_name'] for e in client.get('/api/emergencies').get_json()]
	assert 'Test Flood' not in names


# ---------- products ----------

def test_public_product_api_lists_only_public_products(client):
	product = db.session.get(Portfolio, 1)
	product.external = False
	db.session.commit()
	assert client.get('/api/portfolio?emergency_id=1').get_json() == []
	product.external = True
	db.session.commit()
	assert [p['title'] for p in client.get('/api/portfolio?emergency_id=1').get_json()] == ['Test Map']


@pytest.mark.parametrize('url', ['/portfolio/add_supporter/999', '/portfolio/remove_supporter/999'])
def test_tagging_an_unknown_product_is_404(member_client, url):
	assert member_client.post(url).status_code == 404


def test_rules_for_products():
	product = db.session.get(Portfolio, 1)
	visitor = AnonymousUserMixin()
	assert permissions.can_edit_product(_member(), product)
	assert permissions.can_edit_product(_admin(), product)
	assert permissions.can_view_product(_member(), product)
	assert not permissions.can_view_product(visitor, product)  # approved but not external
	product.external = True
	assert permissions.can_view_product(visitor, product)
	product.product_status = 'Removed'
	assert not permissions.can_view_product(_member(), product)
	assert permissions.can_view_product(_admin(), product)


# ---------- acronyms ----------

def test_members_cannot_open_the_edit_form_for_someone_elses_acronym(other_client):
	assert other_client.get('/acronym/edit/1').status_code == 403


def test_submitter_can_edit_their_acronym(member_client):
	assert member_client.get('/acronym/edit/1').status_code == 200


def test_members_cannot_approve_acronyms(member_client):
	db.session.add(Acronym(id=80, acronym_eng='PEND', def_eng='Pending', added_by=MEMBER_ID))
	db.session.commit()
	assert member_client.post('/acronym/approve/80').status_code == 403
	db.session.expire_all()
	assert db.session.get(Acronym, 80).approved_by is None


# ---------- admin pages ----------

@pytest.mark.parametrize('url', [
	'/admin/process_acronyms', '/admin/send_slack_message', '/admin/manage_profiles',
	'/admin/assign_regional_focal_point', '/admin/edit_skills', '/admin/manage_checklist',
])
def test_admin_pages_refuse_members_and_send_visitors_to_log_in(client, url):
	response = client.get(url)
	assert response.status_code == 302 and '/login' in response.headers['Location']
	_sign_in(client, MEMBER_ID)
	assert client.get(url).status_code == 403
	_sign_in(client, ADMIN_ID)
	assert client.get(url).status_code == 200


def test_admin_form_posts_without_a_choice_dont_crash(admin_client):
	assert admin_client.post('/admin/manage_profiles', data={}).status_code == 302
	assert admin_client.post('/admin/edit_skills', data={}).status_code == 302


# ---------- members ----------

def test_members_cannot_open_the_location_form_for_someone_else(member_client):
	assert member_client.get(f'/save_work_location/{ADMIN_ID}').status_code == 403
	assert member_client.get(f'/save_work_location/{MEMBER_ID}').status_code == 200


def test_visitors_cannot_view_profiles_of_unlisted_accounts(client):
	assert client.get(f'/profile/view/{MEMBER_ID}').status_code == 200
	_member().status = 'Pending'
	db.session.commit()
	response = client.get(f'/profile/view/{MEMBER_ID}')
	assert response.status_code == 302 and '/login' in response.headers['Location']
	_member().status = 'Removed'  # gone, not behind a login: see test_member_privacy.py
	db.session.commit()
	assert client.get(f'/profile/view/{MEMBER_ID}').status_code == 404


def test_profile_contact_details_are_for_members(client):
	_member().slack_id = 'U0EXAMPLE'
	db.session.commit()
	assert 'member@example.org' not in client.get(f'/profile/view/{MEMBER_ID}').get_data(as_text=True)
	_sign_in(client, ADMIN_ID)
	assert 'member@example.org' in client.get(f'/profile/view/{MEMBER_ID}').get_data(as_text=True)


def test_admin_editing_an_unknown_member_is_404(admin_client):
	assert admin_client.get('/profile_edit/999').status_code == 404
	assert admin_client.post('/user/approve/999').status_code == 404


def test_member_private_fields_rule():
	assert permissions.can_view_member_private_fields(_member(), _member())
	assert permissions.can_view_member_private_fields(_admin(), _member())
	assert not permissions.can_view_member_private_fields(_member(), _admin())
	assert not permissions.can_view_member_private_fields(AnonymousUserMixin(), _member())


# ---------- /portal_admins ----------

def test_portal_admins_shows_names_but_not_emails_to_visitors(client):
	html = client.get('/portal_admins').get_data(as_text=True)
	assert 'Ada Admin' in html
	assert 'admin@example.org' not in html
	assert 'mailto:' not in html


def test_portal_admins_shows_emails_to_members(member_client):
	assert 'mailto:admin@example.org' in member_client.get('/portal_admins').get_data(as_text=True)


def test_portal_admins_leaves_out_removed_admins(client):
	_admin().status = 'Removed'
	db.session.commit()
	assert 'Ada Admin' not in client.get('/portal_admins').get_data(as_text=True)


# ---------- /uploads ----------

class _FakeS3Object:
	content_type = 'image/png'

	def download_fileobj(self, stream):
		stream.write(b'png-bytes')


class _FakeS3:
	def __init__(self):
		self.keys = []

	def Object(self, bucket, key):
		self.keys.append(key)
		return _FakeS3Object()


@pytest.fixture
def s3(monkeypatch):
	fake = _FakeS3()
	monkeypatch.setattr('SIMS_Portal.main.routes.boto3.resource', lambda name: fake)
	return fake


def _cover(product_id=1, status='Approved', external=True, key='portfolio_cover_images/Map-user2-abc.png'):
	product = db.session.get(Portfolio, product_id)
	product.image_file, product.product_status, product.external = key, status, external
	db.session.commit()
	return key


def test_public_product_cover_is_public(client, s3):
	key = _cover()
	response = client.get(f'/uploads/{key}')
	assert response.status_code == 200 and response.data == b'png-bytes'


def test_members_only_product_cover_needs_a_login(client, s3):
	key = _cover(external=False)
	response = client.get(f'/uploads/{key}')
	assert response.status_code == 302 and '/login' in response.headers['Location']
	assert s3.keys == []
	_sign_in(client, MEMBER_ID)
	response = client.get(f'/uploads/{key}')
	assert response.status_code == 200
	cache = response.headers['Cache-Control']
	assert 'public' not in cache and ('private' in cache or 'no-store' in cache)


def test_removed_product_cover_is_for_admins(member_client, s3):
	key = _cover(status='Removed')
	assert member_client.get(f'/uploads/{key}').status_code == 404
	_sign_in(member_client, ADMIN_ID)
	assert member_client.get(f'/uploads/{key}').status_code == 200


def test_avatar_follows_the_profile(client, s3):
	member = _member()
	member.image_file = 'pictures/abc123.jpg'
	db.session.commit()
	assert client.get('/uploads/pictures/abc123.jpg').status_code == 200
	member.private_profile = True
	db.session.commit()
	assert client.get('/uploads/pictures/abc123.jpg').status_code == 302


def test_badges_and_story_headers_are_public(client, s3):
	db.session.add(Badge(id=90, name='Example', badge_url='badges/Example.png', description='d'))
	db.session.get(Story, 1).header_image = 'stories/header.jpg'
	db.session.commit()
	assert client.get('/uploads/badges/Example.png').status_code == 200
	assert client.get('/uploads/stories/header.jpg').status_code == 200


def test_story_header_of_a_removed_emergency_is_for_admins(member_client, s3):
	db.session.get(Story, 1).header_image = 'stories/header.jpg'
	_emergency().emergency_status = 'Removed'
	db.session.commit()
	assert member_client.get('/uploads/stories/header.jpg').status_code == 404


def test_unknown_upload_needs_a_login(client, s3):
	assert client.get('/uploads/somewhere/else.pdf').status_code == 302
	_sign_in(client, MEMBER_ID)
	assert client.get('/uploads/somewhere/else.pdf').status_code == 200


def test_upload_rule_without_a_request(app):
	assert permissions.upload_visibility('badges/x.png') == 'public'
	assert permissions.upload_visibility('nothing/here.png') == 'members'
	assert permissions.upload_visibility('') == 'admins'
	assert not permissions.can_view_upload(AnonymousUserMixin(), 'nothing/here.png')
	assert permissions.can_view_upload(_member(), 'nothing/here.png')
