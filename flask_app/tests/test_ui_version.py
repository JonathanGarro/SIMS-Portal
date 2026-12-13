"""
The classic (v1) / 2.0 (v2) switch: template selection, the stored choice, and every GET
route rendering in both UIs for an anonymous visitor, a member and an admin.

The render test uses a stricter Undefined than production: printing, iterating or
measuring a variable the route never passed is an error, so a v1 template that lost
context in the 2.0 routes fails here instead of rendering blank (see v1_compat.py).
"""
import pytest
from flask import template_rendered
from jinja2 import Undefined, UndefinedError

from SIMS_Portal import db
from SIMS_Portal.models import Log, User
from SIMS_Portal.ui_version import UI_COOKIE, V1_PREFIX
from tests.seed import ADMIN_ID, MEMBER_ID
from tests.test_smoke import KNOWN_FAILURES, _build_url, _get_routes

PERSONAS = ('anonymous', 'member', 'admin')
CLIENTS = {'anonymous': 'client', 'member': 'member_client', 'admin': 'admin_client'}


# Undefined names the classic templates already printed blank on `main` (not caused by
# 2.0): name -> where. Anything else undefined in a v1 page is a missing compat context.
ALREADY_BLANK_ON_MAIN = {
	'selected_search_term': 'acronyms_search.html: the search box is never pre-filled',
	'availability_id': 'assignment_availability.html: hidden field the route never sets',
	'profiles': 'profile_edit.html: {{ form.profiles }} has no field on UpdateAccountForm',
	'profile_types': 'profile_edit.html: the support profile checkboxes the route never fills',
	'current_focal_points': 'admin_assign_regional_focal_point.html: non-admins get the form without the list',
}


class LoudUndefined(Undefined):
	"""Fine in {% if x %} and |default, an error when printed, looped over or counted."""
	__slots__ = ()

	def _loud(self):
		return self._undefined_name not in ALREADY_BLANK_ON_MAIN

	def __str__(self):
		if self._loud():
			self._fail_with_undefined_error()
		return ''

	def __iter__(self):
		if self._loud():
			self._fail_with_undefined_error()
		return iter(())

	def __len__(self):
		if self._loud():
			self._fail_with_undefined_error()
		return 0


@pytest.fixture
def loud_undefined(app):
	original = app.jinja_env.undefined
	app.jinja_env.undefined = LoudUndefined
	yield
	app.jinja_env.undefined = original


@pytest.fixture
def rendered(app):
	names = []

	def record(sender, template, context, **extra):
		names.append(template.name)
	template_rendered.connect(record, app)
	yield names
	template_rendered.disconnect(record, app)


def _client(request, persona, version):
	client = request.getfixturevalue(CLIENTS[persona])
	client.set_cookie(UI_COOKIE, version, domain='localhost')
	return client


def _params():
	params = []
	for version in ('v1', 'v2'):
		for persona in PERSONAS:
			for rule in _get_routes():
				reason = KNOWN_FAILURES.get((persona, rule.endpoint)) or KNOWN_FAILURES.get(('*', rule.endpoint))
				marks = [pytest.mark.xfail(reason=reason, strict=True)] if reason else []
				params.append(pytest.param(version, persona, _build_url(rule), marks=marks, id=f'{version}-{persona}-{rule.endpoint}'))
	return params


@pytest.mark.parametrize('version,persona,url', _params())
def test_every_get_route_renders_in_both_uis(request, app, loud_undefined, rendered, version, persona, url):
	client = _client(request, persona, version)
	try:
		response = client.get(url)
	except UndefinedError as e:  # raised straight through: TESTING propagates exceptions
		pytest.fail(f'{version} {url}: {e}')
	assert response.status_code < 500, response.get_data(as_text=True)[:500]

	v1_names = {n for n in app.jinja_env.loader.list_templates() if n.startswith(V1_PREFIX)}
	if version == 'v1':
		# every template that has a classic copy rendered as that copy
		wrong = [n for n in rendered if V1_PREFIX + n in v1_names]
	else:
		wrong = [n for n in rendered if n.startswith(V1_PREFIX)]
	assert not wrong, f'{version} {url} rendered {wrong}'


# --- template selection -----------------------------------------------------------

def test_v1_mode_renders_the_classic_layout(client):
	client.set_cookie(UI_COOKIE, 'v1', domain='localhost')
	html = client.get('/about').get_data(as_text=True)
	assert 'navbar_top' in html and 'v1/css/main.css' in html
	assert 'Try the new SIMS Portal' in html


def test_v2_mode_renders_the_new_shell(client):
	client.set_cookie(UI_COOKIE, 'v2', domain='localhost')
	html = client.get('/about').get_data(as_text=True)
	assert 'navbar_top' not in html and 'v1/css/main.css' not in html
	assert 'Switch back to the classic Portal' in html


def test_default_comes_from_config(app, client):
	original = app.config['UI_DEFAULT_VERSION']
	try:
		app.config['UI_DEFAULT_VERSION'] = 'v1'
		assert 'navbar_top' in client.get('/about').get_data(as_text=True)
		app.config['UI_DEFAULT_VERSION'] = 'v2'
		assert 'navbar_top' not in client.get('/about').get_data(as_text=True)
	finally:
		app.config['UI_DEFAULT_VERSION'] = original


def test_both_versions_share_one_environment_without_mixing_cache(client):
	# alternate the same page between the UIs: Jinja's cache must not hand back the wrong one
	for version, marker_present in (('v1', True), ('v2', False), ('v1', True), ('v2', False)):
		client.set_cookie(UI_COOKIE, version, domain='localhost')
		assert ('navbar_top' in client.get('/about').get_data(as_text=True)) is marker_present


def test_v2_only_page_renders_as_v2_in_v1_mode(admin_client, rendered):
	admin_client.set_cookie(UI_COOKIE, 'v1', domain='localhost')
	assert admin_client.get('/admin/inbox').status_code == 200
	assert rendered[0] == 'admin/inbox.html'
	assert 'app-sidebar' in admin_client.get('/admin/inbox').get_data(as_text=True)
	assert not [n for n in rendered if n.startswith(V1_PREFIX)]


def test_member_choice_overrides_the_cookie(member_client):
	db.session.get(User, MEMBER_ID).ui_version = 'v2'
	db.session.commit()
	member_client.set_cookie(UI_COOKIE, 'v1', domain='localhost')
	assert 'navbar_top' not in member_client.get('/dashboard').get_data(as_text=True)


# --- the switch -------------------------------------------------------------------

def test_switch_stores_the_choice_logs_it_and_returns_to_the_page(member_client):
	response = member_client.post('/ui/switch', data={'version': 'v2', 'next': '/emergencies/all'})
	assert response.status_code == 302 and response.headers['Location'].endswith('/emergencies/all')
	assert 'sims_ui=v2' in response.headers['Set-Cookie']
	assert db.session.get(User, MEMBER_ID).ui_version == 'v2'
	assert db.session.query(Log).filter(Log.user_id == MEMBER_ID, Log.message.like('%switched to the new Portal%')).count() == 1

	member_client.post('/ui/switch', data={'version': 'v1', 'next': '/dashboard'})
	assert db.session.get(User, MEMBER_ID).ui_version == 'v1'
	assert 'navbar_top' in member_client.get('/dashboard').get_data(as_text=True)


def test_switch_for_visitors_uses_a_cookie(client):
	response = client.post('/ui/switch', data={'version': 'v2', 'next': '/about'})
	assert response.status_code == 302
	assert 'navbar_top' not in client.get('/about').get_data(as_text=True)
	client.post('/ui/switch', data={'version': 'v1', 'next': '/about'})
	assert 'navbar_top' in client.get('/about').get_data(as_text=True)


@pytest.mark.parametrize('target', ['https://evil.example/', '//evil.example/x', 'javascript:alert(1)', '/\\evil.example'])
def test_switch_never_redirects_off_site(client, target):
	response = client.post('/ui/switch', data={'version': 'v2', 'next': target})
	assert response.status_code == 302
	assert 'evil' not in response.headers['Location'] and 'javascript' not in response.headers['Location']


def test_switch_rejects_unknown_or_missing_versions(client):
	assert client.post('/ui/switch', data={'version': 'v3'}).status_code == 400
	assert client.get('/ui/switch').status_code == 400


def test_get_switch_never_changes_a_members_saved_choice(member_client):
	# only the CSRF-checked POST may change account state; a GET link just sets the cookie
	db.session.get(User, MEMBER_ID).ui_version = 'v2'
	db.session.commit()
	member_client.get('/ui/switch?version=v1')
	db.session.expire_all()
	assert db.session.get(User, MEMBER_ID).ui_version == 'v2'


def test_admins_see_how_many_members_use_2_0(admin_client):
	db.session.get(User, MEMBER_ID).ui_version = 'v2'
	db.session.commit()
	admin_client.set_cookie(UI_COOKIE, 'v2', domain='localhost')
	html = admin_client.get('/admin/inbox').get_data(as_text=True)
	assert 'use the new Portal' in html


def test_admin_user_column_is_unset_by_default():
	assert db.session.get(User, ADMIN_ID).ui_version is None


class TestVisitorSwitchLink:
	"""Visitors switch with a plain link, so public pages carry no CSRF token and stay cacheable."""

	def test_visitor_page_has_link_not_form(self, client):
		html = client.get('/').get_data(as_text=True)
		assert '/ui/switch?version=v1' in html
		assert 'name="csrf_token"' not in html

	def test_get_sets_cookie_only(self, client):
		response = client.get('/ui/switch?version=v1&next=/about')
		assert response.status_code == 302
		assert response.headers['Location'].endswith('/about')
		assert 'sims_ui=v1' in response.headers.get('Set-Cookie', '')

	def test_get_rejects_unknown_version(self, client):
		assert client.get('/ui/switch?version=v9').status_code == 400

	def test_get_ignores_off_site_next(self, client):
		response = client.get('/ui/switch?version=v1&next=//evil.example/')
		assert 'evil.example' not in response.headers['Location']
