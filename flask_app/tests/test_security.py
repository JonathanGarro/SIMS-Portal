"""
Regression tests for route input handling: SQL built from URL input, and eval()
of URL input or stored values.
"""
from datetime import datetime

import pytest

from SIMS_Portal import db
from SIMS_Portal.main import routes as main_routes
from SIMS_Portal.portal_admin import routes as portal_admin_routes
from SIMS_Portal.models import Availability, Portfolio
from tests.seed import MEMBER_ID

# anything that reaches eval() would append to this list
EXECUTED = []
EVAL_PAYLOAD = "__import__('tests.test_security', fromlist=['EXECUTED']).EXECUTED.append(1)"


@pytest.fixture(autouse=True)
def _reset_executed():
	EXECUTED.clear()
	yield
	assert not EXECUTED, 'a payload was executed'


@pytest.fixture
def csrf_enabled(app):
	app.config['WTF_CSRF_ENABLED'] = True
	yield
	app.config['WTF_CSRF_ENABLED'] = False


# --- /role_profile/<type> -----------------------------------------------------

@pytest.mark.parametrize('role_type', main_routes.ROLE_PROFILE_TYPES)
def test_role_profile_known_types_render(client, role_type):
	assert client.get(f'/role_profile/{role_type}').status_code == 200


@pytest.mark.parametrize('payload', [
	"simsco' OR '1'='1",
	"x'; DROP TABLE profile; --",
	"Simsco",
	"../layout",
	"nonexistent",
])
def test_role_profile_rejects_unknown_types(client, payload):
	assert client.get(f'/role_profile/{payload}').status_code == 404


# --- /manual_refresh/<func> ---------------------------------------------------

def test_manual_refresh_rejects_get(admin_client):
	assert admin_client.get('/manual_refresh/update_member_locations').status_code == 405


def test_manual_refresh_requires_login(client):
	response = client.post('/manual_refresh/update_member_locations')
	assert response.status_code == 302
	assert '/login' in response.headers['Location']


def test_manual_refresh_forbidden_for_members(member_client, monkeypatch):
	called = []
	monkeypatch.setitem(portal_admin_routes.MANUAL_REFRESH_JOBS, 'update_member_locations', lambda: called.append(1))
	assert member_client.post('/manual_refresh/update_member_locations').status_code == 403
	assert not called


@pytest.mark.parametrize('func', [EVAL_PAYLOAD, 'print', 'db.drop_all', 'auto_badge_assigner_big_wig'])
def test_manual_refresh_rejects_unlisted_names(admin_client, func):
	assert admin_client.post(f'/manual_refresh/{func}').status_code == 404


def test_manual_refresh_runs_allowlisted_job(admin_client, monkeypatch):
	called = []
	monkeypatch.setitem(portal_admin_routes.MANUAL_REFRESH_JOBS, 'big_wig', lambda: called.append(1))
	response = admin_client.post('/manual_refresh/big_wig')
	assert response.status_code == 302
	assert called == [1]


def test_manual_refresh_page_describes_every_job_and_nothing_else(admin_client):
	tasks = portal_admin_routes.MANUAL_REFRESH_BADGE_TASKS + portal_admin_routes.MANUAL_REFRESH_MAINTENANCE_TASKS
	assert sorted(name for name, *_ in tasks) == sorted(portal_admin_routes.MANUAL_REFRESH_JOBS)
	page = admin_client.get('/manual_refresh').get_data(as_text=True)
	for name, title, description, _ in tasks:
		assert f"/manual_refresh/{name}\"" in page
		assert f'Run {title}' in page


def test_manual_refresh_confirms_with_the_task_title(admin_client, monkeypatch):
	monkeypatch.setitem(portal_admin_routes.MANUAL_REFRESH_JOBS, 'big_wig', lambda: None)
	response = admin_client.post('/manual_refresh/big_wig', follow_redirects=True)
	assert 'Big Wig ran successfully.' in response.get_data(as_text=True)


def test_manual_refresh_requires_csrf_token(admin_client, csrf_enabled, monkeypatch):
	called = []
	monkeypatch.setitem(portal_admin_routes.MANUAL_REFRESH_JOBS, 'big_wig', lambda: called.append(1))
	assert admin_client.post('/manual_refresh/big_wig').status_code == 400
	assert not called


def test_manual_refresh_landing_renders_csrf_forms(admin_client, csrf_enabled):
	html = admin_client.get('/manual_refresh').get_data(as_text=True)
	assert html.count('name=\'csrf_token\'') == len(portal_admin_routes.MANUAL_REFRESH_JOBS)
	assert "href='/manual_refresh/" not in html


def test_manual_refresh_landing_forbidden_for_members(member_client):
	assert member_client.get('/manual_refresh').status_code == 403


# --- eval() of stored values --------------------------------------------------

def _this_week():
	# matches the timeframe stamp view_availability() looks up
	return f'{datetime.today().year}-{datetime.today().isocalendar()[1]}'


def test_availability_dates_are_not_evaluated(member_client):
	db.session.query(Availability).filter(Availability.id == 1).update({'dates': EVAL_PAYLOAD, 'timeframe': _this_week()})
	db.session.commit()
	try:
		member_client.get(f'/availability/view/{MEMBER_ID}/1')
	except (ValueError, SyntaxError):
		pass  # literal_eval refusing the payload is the expected outcome


def test_availability_dates_still_parse(member_client):
	db.session.query(Availability).filter(Availability.id == 1).update({'dates': "['Monday, January 05', 'Tuesday, January 06']", 'timeframe': _this_week()})
	db.session.commit()
	assert member_client.get(f'/availability/view/{MEMBER_ID}/1').status_code == 200


def test_portfolio_collaborators_still_parse(member_client):
	db.session.query(Portfolio).filter(Portfolio.id == 1).update({'collaborator_ids': '1,2'})
	db.session.commit()
	assert member_client.get('/portfolio/view/1').status_code == 200


# --- Manual Refresh in place (htmx) ---------------------------------------------

def test_manual_refresh_in_place_returns_the_result_snippet(admin_client, monkeypatch):
	monkeypatch.setitem(portal_admin_routes.MANUAL_REFRESH_JOBS, 'big_wig', lambda: None)
	response = admin_client.post('/manual_refresh/big_wig', headers={'HX-Request': 'true'})
	html = response.get_data(as_text=True)
	assert response.status_code == 200 and 'Big Wig</span> ran successfully' in html and 'alert-success' in html
	assert '<html' not in html  # a fragment, not a page


def test_manual_refresh_failure_is_shown_not_a_500(admin_client, monkeypatch):
	def broken():
		raise RuntimeError('GO is down')
	monkeypatch.setitem(portal_admin_routes.MANUAL_REFRESH_JOBS, 'big_wig', broken)
	in_place = admin_client.post('/manual_refresh/big_wig', headers={'HX-Request': 'true'})
	assert in_place.status_code == 200 and 'failed' in in_place.get_data(as_text=True) and 'GO is down' in in_place.get_data(as_text=True)
	plain = admin_client.post('/manual_refresh/big_wig', follow_redirects=True)
	assert plain.status_code == 200 and 'Big Wig failed: GO is down' in plain.get_data(as_text=True)


def test_manual_refresh_page_runs_tasks_in_place(admin_client):
	html = admin_client.get('/manual_refresh').get_data(as_text=True)
	assert 'htmx.min.js' in html and 'hx-post="/manual_refresh/big_wig"' in html and "id='result-big_wig'" in html


def test_manual_refresh_treats_a_false_return_as_failure(admin_client, monkeypatch):
	monkeypatch.setitem(portal_admin_routes.MANUAL_REFRESH_JOBS, 'refresh_surge_alerts_latest', lambda: False)
	html = admin_client.post('/manual_refresh/refresh_surge_alerts_latest', headers={'HX-Request': 'true'}).get_data(as_text=True)
	assert 'alert-danger' in html and 'reported a problem' in html
