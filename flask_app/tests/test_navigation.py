"""The 2.0 app shell: sidebar for members, public header for visitors, palette, toasts."""
import collections
import json
import re

import pytest

from SIMS_Portal import db
from SIMS_Portal.models import Emergency
from tests.conftest import _login
from tests.seed import ADMIN_ID, MEMBER_ID

SECTION_LINKS = ['Home', 'Emergencies', 'Portfolio', 'Members', 'National societies',
                 'Learn', 'Resources', 'Acronyms', 'About SIMS']


def _sidebar(html):
	start = html.index('id="app-sidebar"')
	return html[start:html.index('</nav>', start)]


def _text(html):
	return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', html))


def test_members_get_the_sidebar_shell(member_client):
	html = member_client.get('/dashboard').get_data(as_text=True)
	assert 'class="app"' in html and 'class="app-topbar"' in html
	assert html.count('id="app-sidebar"') == 1
	assert 'aria-controls="app-sidebar"' in html  # the phone menu button opens it
	assert 'site-header' not in html


def test_sidebar_has_every_section_link(member_client):
	text = _text(_sidebar(member_client.get('/dashboard').get_data(as_text=True)))
	for label in SECTION_LINKS:
		assert label in text, label


def test_only_admins_get_the_admin_section(app):
	member, admin_client = _login(app.test_client(), MEMBER_ID), _login(app.test_client(), ADMIN_ID)
	assert '/admin/manage_profiles' not in _sidebar(member.get('/dashboard').get_data(as_text=True))
	admin = _sidebar(admin_client.get('/dashboard').get_data(as_text=True))
	for href in ('/admin/manage_profiles', '/admin/approve_members', '/admin/view_logs', '/admin/scheduled_jobs'):
		assert f'href="{href}"' in admin, href


@pytest.mark.parametrize('url,label', [
	('/dashboard', 'Home'), ('/emergencies/all', 'Emergencies'), ('/emergency/1', 'Emergencies'),
	('/members/all', 'Members'), ('/documentation', 'Learn'), ('/learn', 'Learn'), ('/all_products', 'Portfolio'),
])
def test_current_section_is_marked(member_client, url, label):
	sidebar = _sidebar(member_client.get(url).get_data(as_text=True))
	current = re.findall(r'aria-current="page"[^>]*>(?:<svg.*?</svg>)?<span class="app-nav__label">([^<]+)<', sidebar)
	assert label in current, current


def test_active_emergencies_listed_in_sidebar(member_client):
	sidebar = _sidebar(member_client.get('/dashboard').get_data(as_text=True))
	assert 'Active responses (1)' in sidebar
	assert 'href="/emergency/1"' in sidebar and 'Test Flood' in sidebar


def test_closed_emergencies_not_in_active_list(member_client):
	db.session.get(Emergency, 1).emergency_status = 'Closed'
	db.session.flush()
	sidebar = _sidebar(member_client.get('/dashboard').get_data(as_text=True))
	assert 'Test Flood' not in sidebar
	assert 'No active responses.' in sidebar


def test_logged_out_header(client):
	html = client.get('/about').get_data(as_text=True)
	assert 'class="site-header"' in html and 'class="site-footer"' in html
	assert 'app-sidebar' not in html and 'id="palette-data"' not in html
	nav = html[html.index('id="site-nav"'):]
	nav = nav[:nav.index('</nav>')]
	for label in ['About', 'Portfolio', 'Members', 'Log in']:
		assert f'>{label}</a>' in nav
	assert 'href="/about" aria-current="page"' in nav


def test_skip_link_and_landmarks(member_client, client):
	for c, url in ((member_client, '/dashboard'), (client, '/about')):
		html = c.get(url).get_data(as_text=True)
		assert html.index('class="ui-skip" href="#main"') < html.index('<main')
		assert '<main id="main"' in html and html.count('<main') == 1


def test_theme_applied_before_paint(client):
	html = client.get('/').get_data(as_text=True)
	head = html[:html.index('</head>')]
	script = head.index("localStorage.getItem('sims-theme')")
	assert script < head.index('css/v2/tokens.css')  # set data-theme before any CSS paints


@pytest.mark.parametrize('persona,url', [('member', '/dashboard'), ('admin', '/admin/view_logs'), ('anonymous', '/')])
def test_no_duplicate_element_ids(request, persona, url):
	client = request.getfixturevalue('client' if persona == 'anonymous' else f'{persona}_client')
	ids = re.findall(r'\sid="([^"{]+)"', client.get(url).get_data(as_text=True))
	dupes = [i for i, n in collections.Counter(ids).items() if n > 1]
	assert not dupes, dupes


class TestPalette:
	def test_builtin_entries_are_role_aware(self, app):
		member_client, admin_client = _login(app.test_client(), MEMBER_ID), _login(app.test_client(), ADMIN_ID)
		def entries(c):
			html = c.get('/dashboard').get_data(as_text=True)
			raw = re.search(r'<script type="application/json" id="palette-data">(.*?)</script>', html, re.S).group(1)
			return json.loads(raw)
		member = entries(member_client)
		assert member['remote'] == '/search/palette.json'
		assert {'Home', 'Emergencies', 'Members'} <= {p['label'] for p in member['pages']}
		assert not [p for p in member['pages'] if p['href'].startswith('/admin')]
		assert [p for p in entries(admin_client)['pages'] if p['href'] == '/admin/manage_profiles']

	def test_lookup_needs_login(self, client):
		response = client.get('/search/palette.json')
		assert response.status_code == 302 and '/login' in response.headers['Location']

	def test_lookup_data(self, member_client):
		data = member_client.get('/search/palette.json').get_json()
		assert {'id': 1, 'name': 'Test Flood', 'status': 'Active'} in data['emergencies']
		assert {'id': 2, 'name': 'Max Member'} in data['members']
		assert set(data) == {'emergencies', 'members', 'national_societies'}
		assert all(set(m) == {'id', 'name'} for m in data['members'])  # no emails or Slack IDs

	def test_removed_emergencies_only_for_admins(self, app):
		member_client, admin_client = _login(app.test_client(), MEMBER_ID), _login(app.test_client(), ADMIN_ID)
		db.session.get(Emergency, 1).emergency_status = 'Removed'
		db.session.flush()
		assert not member_client.get('/search/palette.json').get_json()['emergencies']
		assert admin_client.get('/search/palette.json').get_json()['emergencies'][0]['id'] == 1


class TestToasts:
	def test_flash_is_a_toast_shown_once(self, member_client):
		with member_client.session_transaction() as session:
			session['_flashes'] = [('success', 'Profile saved.')]
		html = member_client.get('/profile').get_data(as_text=True)  # profile.html also renders flashes inline
		assert html.count('Profile saved.') == 1
		toasts = html[html.index('id="toasts"'):]
		assert 'ui-toast--success' in toasts and 'role="status"' in toasts and 'Profile saved.' in toasts
		assert 'Profile saved.' not in member_client.get('/profile').get_data(as_text=True)

	def test_errors_are_alerts(self, client):
		with client.session_transaction() as session:
			session['_flashes'] = [('danger', 'Login failed.')]
		html = client.get('/login').get_data(as_text=True)
		toasts = html[html.index('id="toasts"'):]
		assert 'ui-toast--danger' in toasts and 'role="alert"' in toasts


def test_analytics_can_be_switched_off(app, client):
	assert 'googletagmanager.com/gtag' in client.get('/').get_data(as_text=True)
	app.config['ANALYTICS_ENABLED'] = False
	try:
		assert 'googletagmanager' not in client.get('/').get_data(as_text=True)
	finally:
		app.config['ANALYTICS_ENABLED'] = True
