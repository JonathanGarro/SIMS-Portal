"""Requests (docs/v2/11-requests.md): the lifecycle, who may do what, the ops room board and
its htmx actions, the member form, the field intake link, notifications, the home page
and the delivery metrics."""
import hashlib
import re
from datetime import date, datetime, timedelta

import pytest

from SIMS_Portal import db, permissions as perm
from SIMS_Portal.models import Assignment, Emergency, NotificationLog, Portfolio, User
from SIMS_Portal.work_requests import service
from SIMS_Portal.work_requests.models import RequestIntakeLink, WorkRequest, WorkRequestEvent
from tests.conftest import _login
from tests.seed import ADMIN_ID, MEMBER_ID, NS_GO_ID

COORD_ID = 60
OTHER_ID = 61
HX = {'HX-Request': 'true'}


@pytest.fixture
def people(app):
	password = db.session.get(User, MEMBER_ID).password
	db.session.add_all([
		User(id=COORD_ID, firstname='Cora', lastname='Coordinator', email='coord-rq@example.org', password=password,
			status='Active', ns_id=NS_GO_ID, password_compliant=True),
		User(id=OTHER_ID, firstname='Olly', lastname='Other', email='other-rq@example.org', password=password,
			status='Active', ns_id=NS_GO_ID, password_compliant=True),
		Emergency(id=7, emergency_name='Closed Storm', emergency_status='Closed', emergency_location_id=NS_GO_ID, emergency_type_id=1),
		Emergency(id=8, emergency_name='Removed Quake', emergency_status='Removed', emergency_location_id=NS_GO_ID, emergency_type_id=1),
	])
	db.session.flush()
	db.session.add_all([
		Assignment(id=60, role='SIMS Remote Coordinator', assignment_status='Active', user_id=COORD_ID, emergency_id=1,
			start_date=date.today() - timedelta(days=3)),
		Assignment(id=61, role='Remote IM Support', assignment_status='Active', user_id=OTHER_ID, emergency_id=1,
			start_date=date.today() - timedelta(days=3)),
		Portfolio(id=60, title='District basemap v1', type='Map', product_status='Personal', local_file='x.pdf',
			creator_id=OTHER_ID, emergency_id=1),
		Portfolio(id=61, title='Elsewhere map', type='Map', product_status='Personal', local_file='x.pdf',
			creator_id=OTHER_ID, emergency_id=7),
	])
	db.session.commit()
	return {k: db.session.get(User, i) for k, i in (('admin', ADMIN_ID), ('member', MEMBER_ID), ('coord', COORD_ID), ('other', OTHER_ID))}


def _new(title='3W dashboard', emergency_id=1, **kw):
	values, errors = service.clean_fields(title, **kw)
	assert not errors
	return service.create_request(db.session.get(Emergency, emergency_id), values, source='api')


def _client(app, user_id):
	return _login(app.test_client(), user_id)


# ---------- lifecycle ----------

def test_full_lifecycle_records_every_step(people):
	req = _new(priority='urgent')
	assert req.status == 'new'
	service.update_triage(req, people['coord'], priority='high', due_date='2030-01-02', product_type='Dashboard')
	assert req.status == 'triaged' and req.triaged_at and req.due_date == date(2030, 1, 2)
	service.volunteer(req, people['other'])
	assert req.status == 'assigned' and req.assignee_ids == {OTHER_ID}
	service.change_status(req, people['other'], 'in_progress')
	service.link_product(req, people['other'], db.session.get(Portfolio, 60))
	assert req.status == 'delivered' and req.delivered_at
	service.change_status(req, people['coord'], 'closed')
	assert req.status == 'closed' and req.closed_at
	kinds = [e.kind for e in req.events]
	assert kinds == ['created', 'triage', 'status', 'volunteered', 'status', 'status', 'product', 'status', 'status']
	service.change_status(req, people['coord'], 'triaged')  # reopen keeps the people on it
	assert req.status == 'assigned' and req.closed_at is None


@pytest.mark.parametrize('to_status', ['triaged', 'declined', 'closed'])
def test_members_can_not_triage_decline_or_close(people, to_status):
	req = _new()
	with pytest.raises(service.RequestError) as e:
		service.change_status(req, people['other'], to_status, reason='because')
	assert e.value.status == 403


def test_decline_and_early_close_need_a_reason(people):
	req = _new()
	for status in ('declined', 'closed'):
		with pytest.raises(service.RequestError) as e:
			service.change_status(req, people['coord'], status)
		assert e.value.status == 422 and e.value.field == 'reason'
	service.change_status(req, people['admin'], 'declined', reason='Out of scope')
	assert req.status == 'declined' and req.status_reason == 'Out of scope'


def test_assigned_and_delivered_are_not_set_by_hand(people):
	req = _new()
	for status in ('assigned', 'delivered', 'nonsense'):
		with pytest.raises(service.RequestError) as e:
			service.change_status(req, people['coord'], status)
		assert e.value.status == 422


def test_volunteering_needs_a_triaged_request_nobody_is_on(people):
	req = _new()
	with pytest.raises(service.RequestError):
		service.volunteer(req, people['other'])  # still new
	service.change_status(req, people['coord'], 'triaged')
	service.volunteer(req, people['other'])
	with pytest.raises(service.RequestError):
		service.volunteer(req, people['member'])  # someone is on it
	assert not perm.can_volunteer_for_request(people['member'], req)


def test_last_assignee_leaving_drops_it_back_to_triaged(people):
	req = _new()
	service.assign(req, people['coord'], people['other'])
	assert req.status == 'assigned'
	with pytest.raises(service.RequestError) as e:
		service.unassign(req, people['member'], OTHER_ID)  # not theirs to remove
	assert e.value.status == 403
	service.unassign(req, people['other'], OTHER_ID)
	assert req.status == 'triaged' and not req.assignees


def test_only_people_on_it_and_coordinators_deliver(people):
	req = _new()
	product = db.session.get(Portfolio, 60)
	with pytest.raises(service.RequestError) as e:
		service.link_product(req, people['member'], product)
	assert e.value.status == 403
	with pytest.raises(service.RequestError) as e:
		service.link_product(req, people['coord'], db.session.get(Portfolio, 61))  # another emergency
	assert e.value.field == 'product_id'
	service.link_product(req, people['coord'], product)  # straight from new
	assert req.status == 'delivered'


def test_coordinator_rights_follow_permissions(people):
	req = _new()
	assert perm.can_triage_request(people['coord'], req) and perm.can_triage_request(people['admin'], req)
	assert not perm.can_triage_request(people['member'], req)
	db.session.get(Assignment, 60).assignment_status = 'Removed'
	db.session.commit()
	assert not perm.can_triage_request(people['coord'], req)


def test_requests_on_removed_emergencies_are_for_admins(app, people):
	req = WorkRequest(emergency_id=8, title='Hidden')
	db.session.add(req)
	db.session.commit()
	assert not perm.can_view_request(people['member'], req)
	assert perm.can_view_request(people['admin'], req)
	assert _client(app, MEMBER_ID).get(f'/requests/{req.id}').status_code == 404
	assert _client(app, ADMIN_ID).get(f'/requests/{req.id}').status_code == 200


def test_members_can_not_ask_on_closed_emergencies(people):
	assert not perm.can_submit_request(people['member'], db.session.get(Emergency, 7))
	values, _ = service.clean_fields('A map')
	with pytest.raises(service.RequestError):
		service.create_request(db.session.get(Emergency, 7), values, user=people['member'])


# ---------- metrics ----------

def test_delivery_metrics_use_the_median():
	now = datetime(2026, 12, 1, 12)
	reqs = [WorkRequest(status='closed', created_at=now, delivered_at=now + timedelta(hours=h)) for h in (2, 4, 400)]
	reqs.append(WorkRequest(status='new', created_at=now, due_date=date(2000, 1, 1)))
	reqs.append(WorkRequest(status='declined', created_at=now))
	m = service.delivery_metrics(reqs)
	assert (m['received'], m['delivered'], m['open'], m['new'], m['overdue'], m['declined']) == (5, 3, 1, 1, 1, 1)
	assert m['median_hours'] == 4 and m['median_label'] == '4 hours'
	assert service.duration_label(0.2) == 'under 1 hour'
	assert service.duration_label(60) == '2.5 days'
	assert service.delivery_metrics([])['median_label'] is None


# ---------- pages ----------

def test_ops_room_shows_the_board_and_kpis(app, people):
	_new('Shelter map')
	html = _client(app, MEMBER_ID).get('/emergency/1').get_data(as_text=True)
	assert 'id="rq-board"' in html and 'Shelter map' in html and 'Basemap of the test district' in html
	assert 'Median time to deliver' in html and 'Open requests' in html
	assert 'Field intake link' not in html and 'Make an intake link' not in html  # coordinators only
	coord_html = _client(app, COORD_ID).get('/emergency/1').get_data(as_text=True)
	assert 'Make an intake link' in coord_html


def test_requester_email_is_for_coordinators(app, people):
	assert 'requester@example.org' not in _client(app, OTHER_ID).get('/requests/1').get_data(as_text=True)
	assert 'requester@example.org' in _client(app, COORD_ID).get('/requests/1').get_data(as_text=True)


def test_detail_page_and_htmx_fragment(app, people):
	client = _client(app, MEMBER_ID)
	page = client.get('/requests/1')
	assert page.status_code == 200 and '<h1' in page.get_data(as_text=True)
	fragment = client.get('/requests/1', headers=HX).get_data(as_text=True)
	assert 'id="rq-detail"' in fragment and '<html' not in fragment
	assert client.get('/requests/9999').status_code == 404
	assert _client(app, MEMBER_ID).get('/emergency/1/requests').status_code == 302
	assert 'id="rq-board"' in client.get('/emergency/1/requests', headers=HX).get_data(as_text=True)


def test_htmx_volunteer_from_the_board(app, people):
	req = _new()
	service.change_status(req, people['coord'], 'triaged')
	resp = _client(app, OTHER_ID).post(f'/requests/{req.id}/volunteer', headers={**HX, 'HX-Target': 'rq-board'})
	assert resp.status_code == 200 and 'id="rq-board"' in resp.get_data(as_text=True)
	assert 'toast' in resp.headers['HX-Trigger']
	assert db.session.get(WorkRequest, req.id).status == 'assigned'


def test_htmx_action_from_the_drawer_refreshes_the_board_out_of_band(app, people):
	req = _new()
	resp = _client(app, COORD_ID).post(f'/requests/{req.id}/triage', data={'priority': 'urgent', 'due_date': '', 'product_type': 'Map'},
		headers={**HX, 'HX-Target': 'rq-detail', 'HX-Current-URL': 'http://localhost/emergency/1'})
	html = resp.get_data(as_text=True)
	assert 'id="rq-detail"' in html and 'hx-swap-oob="true"' in html
	assert db.session.get(WorkRequest, req.id).priority == 'urgent'


def test_forbidden_htmx_action_is_403(app, people):
	req = _new()
	resp = _client(app, MEMBER_ID).post(f'/requests/{req.id}/status', data={'status': 'triaged'}, headers={**HX, 'HX-Target': 'rq-detail'})
	assert resp.status_code == 403
	assert db.session.get(WorkRequest, req.id).status == 'new'


def test_invalid_action_without_js_redirects_with_a_message(app, people):
	req = _new()
	resp = _client(app, COORD_ID).post(f'/requests/{req.id}/status', data={'status': 'declined'})
	assert resp.status_code == 302 and resp.headers['Location'].endswith(f'/requests/{req.id}')
	assert db.session.get(WorkRequest, req.id).status == 'new'


def test_assign_link_product_and_comment_through_the_routes(app, people):
	req = _new()
	coord = _client(app, COORD_ID)
	assert coord.post(f'/requests/{req.id}/assign', data={'user_id': OTHER_ID}).status_code == 302
	worker = _client(app, OTHER_ID)
	worker.post(f'/requests/{req.id}/comments', data={'body': 'On it, first draft tonight.'})
	worker.post(f'/requests/{req.id}/products', data={'product_id': 60})
	req = db.session.get(WorkRequest, req.id)
	assert req.status == 'delivered' and [p.id for p in req.products] == [60]
	html = worker.get(f'/requests/{req.id}').get_data(as_text=True)
	assert 'On it, first draft tonight.' in html and 'District basemap v1' in html
	log = db.session.query(NotificationLog).filter_by(user_id=OTHER_ID, kind='request_assigned').count()
	assert log == 1


def test_member_form_creates_and_tells_the_coordinators(app, people):
	client = _client(app, MEMBER_ID)
	assert client.get('/emergency/1/requests/new').status_code == 200
	bad = client.post('/emergency/1/requests/new', data={'title': '', 'priority': 'normal'})
	assert bad.status_code == 422 and 'aria-invalid="true"' in bad.get_data(as_text=True)
	resp = client.post('/emergency/1/requests/new', data={'title': 'Flood extent map', 'priority': 'high', 'due_date': '2030-05-01', 'product_type': 'Map'})
	assert resp.status_code == 302
	req = db.session.query(WorkRequest).filter_by(title='Flood extent map').one()
	assert req.requester_id == MEMBER_ID and req.requester_name == 'Max Member' and req.source == 'portal'
	kinds = {(n.user_id, n.kind) for n in db.session.query(NotificationLog).all()}
	assert (COORD_ID, 'request_submitted') in kinds
	assert (MEMBER_ID, 'request_submitted') not in kinds
	assert client.get('/emergency/7/requests/new').status_code == 302  # closed


def test_notification_message_mentions_the_request():
	from SIMS_Portal.notifications import MESSAGES
	user = User(firstname='Cora')
	msg = MESSAGES['request_submitted'](user, emergency_name='Cyclone Ilse 2026', title='Basemap', requester='K. Example',
		priority='High', url='https://example.org/requests/1', due='3 Jan 2027')
	assert 'Basemap' in msg.subject and 'needed by 3 Jan 2027' in msg.text
	msg = MESSAGES['request_assigned'](user, emergency_name='Cyclone Ilse 2026', title='Basemap', assigned_by='L. Demo', url='https://example.org/requests/1')
	assert 'L. Demo' in msg.text


# ---------- field intake ----------

def _make_link(app):
	"""Make a link as the coordinator; returns the stored link with .token, the token read
	from the one time the board shows it."""
	html = _client(app, COORD_ID).post('/emergency/1/requests/intake-link', headers=HX).get_data(as_text=True)
	link = service.live_intake_link(1)
	link.token = re.search(r'/ask/([A-Za-z0-9_-]+)"', html).group(1)
	return link


def test_only_coordinators_make_intake_links(app, people):
	assert _client(app, MEMBER_ID).post('/emergency/1/requests/intake-link', headers=HX).status_code == 403
	assert service.live_intake_link(1) is None
	first = _make_link(app)
	assert first and len(first.token) >= 32
	second = _make_link(app)
	assert second.token != first.token
	assert db.session.get(RequestIntakeLink, first.id).revoked_at is not None


def test_intake_links_are_stored_hashed_and_shown_once(app, people):
	link = _make_link(app)
	assert link.token_hash == hashlib.sha256(link.token.encode()).hexdigest()
	assert link.token not in link.token_hash
	board = _client(app, COORD_ID).get('/emergency/1').get_data(as_text=True)
	assert link.token not in board and 'Field intake link is on' in board


def test_intake_link_made_without_htmx_is_shown_on_the_next_page_only(app, people):
	coord = _client(app, COORD_ID)
	response = coord.post('/emergency/1/requests/intake-link')
	assert response.status_code == 302
	first = coord.get('/emergency/1').get_data(as_text=True)
	token = re.search(r'/ask/([A-Za-z0-9_-]+)"', first).group(1)
	assert service.usable_intake_link(token) is not None
	assert token not in coord.get('/emergency/1').get_data(as_text=True)


def test_visitor_can_ask_through_the_link(app, people):
	link = _make_link(app)
	visitor = app.test_client()
	page = visitor.get(f'/ask/{link.token}')
	assert page.status_code == 200 and 'Ask SIMS for support' in page.get_data(as_text=True)
	assert 'Basemap of the test district' not in page.get_data(as_text=True)  # nothing else leaks
	bad = visitor.post(f'/ask/{link.token}', data={'title': 'Map please'})
	assert bad.status_code == 422
	resp = visitor.post(f'/ask/{link.token}', data={'title': 'Map of health facilities', 'requester_name': 'L. Demo',
		'requester_email': 'l.demo@example.org', 'requester_org_type': 'field', 'priority': 'urgent'})
	assert resp.status_code == 200 and 'Request sent' in resp.get_data(as_text=True)
	req = db.session.query(WorkRequest).filter_by(title='Map of health facilities').one()
	assert req.source == 'intake' and req.requester_id is None and req.intake_link_id == link.id
	assert db.session.get(RequestIntakeLink, link.id).use_count == 1
	assert db.session.query(WorkRequestEvent).filter_by(request_id=req.id, kind='created').one().user_id is None
	assert db.session.query(NotificationLog).filter_by(user_id=COORD_ID, kind='request_submitted').count() == 1


def test_honeypot_submissions_are_dropped(app, people):
	link = _make_link(app)
	resp = app.test_client().post(f'/ask/{link.token}', data={'title': 'Spam', 'requester_name': 'x', 'requester_email': 'x@example.org', 'website': 'http://spam'})
	assert resp.status_code == 200
	assert db.session.query(WorkRequest).filter_by(title='Spam').count() == 0


def test_dead_links_all_look_the_same(app, people):
	link = _make_link(app)
	assert app.test_client().get('/ask/not-a-real-token').status_code == 404
	_client(app, COORD_ID).post('/emergency/1/requests/intake-link/revoke')
	assert app.test_client().get(f'/ask/{link.token}').status_code == 404
	link2 = _make_link(app)
	db.session.get(Emergency, 1).emergency_status = 'Closed'
	db.session.commit()
	assert app.test_client().get(f'/ask/{link2.token}').status_code == 404


def test_intake_is_rate_limited(app, people):
	link = _make_link(app)
	client = app.test_client()
	codes = [client.post(f'/ask/{link.token}', data={'title': ''}).status_code for _ in range(6)]
	assert codes[:5] == [422] * 5 and codes[5] == 429


def test_intake_needs_csrf(app, people):
	link = _make_link(app)
	# the tests share one app context: drop the CSRF token Flask-WTF cached on g while
	# rendering the coordinator's board, or the visitor's page would reuse it
	from flask import g
	g.pop('csrf_token', None)
	app.config['WTF_CSRF_ENABLED'] = True
	try:
		client = app.test_client()
		data = {'title': 'Map', 'requester_name': 'L. Demo', 'requester_email': 'l.demo@example.org'}
		assert client.post(f'/ask/{link.token}', data=data).status_code == 400
		html = client.get(f'/ask/{link.token}').get_data(as_text=True)
		token = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
		assert client.post(f'/ask/{link.token}', data={**data, 'csrf_token': token}).status_code == 200
	finally:
		app.config['WTF_CSRF_ENABLED'] = False


# ---------- home ----------

def test_home_lists_my_requests_and_due_soon_tasks(app, people):
	html = _client(app, MEMBER_ID).get('/dashboard').get_data(as_text=True)
	assert 'Your requests' in html and 'Basemap of the test district' in html
	assert '&#34;Basemap of the test district&#34; for Test Flood is due' in html or '"Basemap of the test district" for Test Flood is due' in html


def test_home_asks_coordinators_to_triage(app, people):
	_new('New thing')
	html = _client(app, COORD_ID).get('/dashboard').get_data(as_text=True)
	assert '1 new request to triage for Test Flood' in html
	assert 'to triage' not in _client(app, OTHER_ID).get('/dashboard').get_data(as_text=True)
