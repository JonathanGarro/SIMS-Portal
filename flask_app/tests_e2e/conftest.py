"""
Browser (Playwright) tests for the 2.0 UI. Not part of the regular suite: pytest.ini's
testpaths only covers tests/, so run these explicitly from flask_app/:

    E2E_DATABASE_URL=postgresql://sims:sims@localhost:5433/sims_test \
        python -m pytest tests_e2e                          # bundled chromium (CI)
    ... python -m pytest tests_e2e --browser-channel chrome  # installed Chrome (local)

The app runs in a background thread on 127.0.0.1:$E2E_PORT (default 5076) against a
database seeded with invented data (tests_e2e/seed.py). The same safety rails as the unit
tests apply: .env is never read, the database must be a localhost one with "test" in its
name (its tables are dropped), the Flask process cannot open connections to anything but
localhost, and the browser may only fetch from the app and the CDNs that layout.html uses.

Failure artefacts: pass --tracing retain-on-failure --output DIR (screenshots of failed
tests always go to --output, default test-results/, which is git-ignored).
"""
import tempfile
import logging
import os
import socket
import threading
from urllib.parse import urlparse

import pytest

DATABASE_URL = os.environ.get('E2E_DATABASE_URL', 'postgresql://sims:sims@localhost:5433/sims_test')
PORT = int(os.environ.get('E2E_PORT', '5076'))
BASE_URL = f'http://127.0.0.1:{PORT}'

os.environ['SIMS_SKIP_DOTENV'] = '1'
os.environ.pop('FLASK_DEBUG', None)
os.environ['SQLALCHEMY_DATABASE_URI'] = DATABASE_URL
os.environ.setdefault('SECRET_KEY', 'e2e-secret-key')
for _var in ('AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'AWS_SESSION_TOKEN', 'AWS_PROFILE'):
	os.environ.pop(_var, None)
os.environ['AWS_CONFIG_FILE'] = os.devnull
os.environ['AWS_SHARED_CREDENTIALS_FILE'] = os.devnull
os.environ['AWS_EC2_METADATA_DISABLED'] = 'true'

_parsed = urlparse(DATABASE_URL)
if _parsed.hostname not in ('localhost', '127.0.0.1') or 'test' not in (_parsed.path or ''):
	raise RuntimeError(
		f'Refusing to run browser tests against {_parsed.hostname}{_parsed.path}: E2E_DATABASE_URL '
		'must be a localhost database with "test" in its name (its tables get dropped).'
	)

_LOCAL_HOSTS = {'localhost', '127.0.0.1', '::1'}
_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex


def _check_address(address):
	if isinstance(address, tuple) and address and address[0] not in _LOCAL_HOSTS:
		raise OSError(f'The app under test tried to open a network connection to {address!r}')


def _guarded_connect(self, address):
	_check_address(address)
	return _real_connect(self, address)


def _guarded_connect_ex(self, address):
	_check_address(address)
	return _real_connect_ex(self, address)


socket.socket.connect = _guarded_connect
socket.socket.connect_ex = _guarded_connect_ex

from werkzeug.serving import make_server  # noqa: E402

from SIMS_Portal import create_app, db  # noqa: E402
from SIMS_Portal.config import Config  # noqa: E402

from tests_e2e import seed  # noqa: E402

# Third-party hosts the layout loads scripts, styles and fonts from. Everything else
# (analytics, map tiles, S3 uploads) is refused, so the tests never depend on it.
ALLOWED_HOSTS = {
	'127.0.0.1', 'localhost', 'cdn.jsdelivr.net', 'cdn.datatables.net', 'ajax.googleapis.com',
	'fonts.googleapis.com', 'fonts.gstatic.com',
}

logging.getLogger('werkzeug').setLevel(logging.WARNING)


class E2EConfig(Config):
	DEBUG = False
	TESTING = False
	SECRET_KEY = 'e2e-secret-key'
	SQLALCHEMY_DATABASE_URI = DATABASE_URL
	SCHEDULER_ENABLED = False
	CACHE_TYPE = 'NullCache'
	RATELIMIT_ENABLED = False
	RECAPTCHA_PUBLIC_KEY = 'test'
	RECAPTCHA_PRIVATE_KEY = 'test'
	SESSION_COOKIE_SECURE = False
	REMEMBER_COOKIE_SECURE = False
	ANALYTICS_ENABLED = False
	ROOT_URL = BASE_URL
	# the suite drives the 2.0 pages; classic (v1) pages are covered by tests/test_ui_version.py
	UI_DEFAULT_VERSION = 'v2'
	# jobs run inline and files stay on disk, as in the unit tests
	JOBS_EAGER = True
	STORAGE_BACKEND = 'local'
	STORAGE_LOCAL_ROOT = tempfile.mkdtemp(prefix='sims-e2e-storage-')
	SIMS_PORTAL_SLACK_BOT = None
	MAIL_SERVER = None


@pytest.fixture(scope='session')
def live_server():
	app = create_app(E2EConfig)
	with app.app_context():
		db.drop_all()
		db.create_all()
		seed.seed_database()
	server = make_server('127.0.0.1', PORT, app, threaded=True)
	thread = threading.Thread(target=server.serve_forever, daemon=True)
	thread.start()
	yield app
	server.shutdown()
	thread.join(timeout=5)
	with app.app_context():
		db.session.remove()
		db.drop_all()


@pytest.fixture(scope='session')
def base_url(live_server):
	return BASE_URL


@pytest.fixture(scope='session')
def browser_context_args(browser_context_args):
	return {**browser_context_args, 'viewport': {'width': 1440, 'height': 900}, 'locale': 'en-GB', 'timezone_id': 'Europe/London'}


def _route_filter(route):
	host = urlparse(route.request.url).hostname
	path = urlparse(route.request.url).path
	if host in ('127.0.0.1', 'localhost') and path.startswith('/uploads/'):
		return route.fulfill(status=404, body='')
	if host in ALLOWED_HOSTS:
		return route.continue_()
	return route.abort()


@pytest.fixture
def context(context):
	context.route('**/*', _route_filter)
	context.set_default_timeout(10_000)
	return context


@pytest.fixture
def page(page):
	"""Fail the test on any uncaught JavaScript error on the page."""
	errors = []
	page.on('pageerror', lambda exc: errors.append(str(exc)))
	yield page
	assert not errors, f'JavaScript errors on the page: {errors}'


def _login_state(browser, browser_context_args, user, tmp_path_factory):
	ctx = browser.new_context(**browser_context_args)
	ctx.route('**/*', _route_filter)
	pg = ctx.new_page()
	pg.goto(f'{BASE_URL}/login')
	pg.get_by_label('Email').fill(user['email'])
	pg.get_by_label('Password').fill(seed.PASSWORD)
	pg.locator('form').get_by_role('button', name='Log in').click()
	pg.wait_for_url('**/dashboard')
	path = tmp_path_factory.mktemp('auth') / f'user-{user["id"]}.json'
	ctx.storage_state(path=str(path))
	ctx.close()
	return str(path)


@pytest.fixture(scope='session')
def auth_states(live_server, browser, browser_context_args, tmp_path_factory):
	"""Log each seeded role in once through the real form and keep its cookies."""
	return {
		role: _login_state(browser, browser_context_args, user, tmp_path_factory)
		for role, user in (('admin', seed.ADMIN), ('member', seed.MEMBER), ('coordinator', seed.COORDINATOR))
	}


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
	"""Keep each phase's report on the test item, so fixtures can tell if the test failed."""
	outcome = yield
	report = outcome.get_result()
	setattr(item, f'rep_{report.when}', report)


@pytest.fixture
def new_page(request, browser, browser_context_args, auth_states):
	"""new_page(role=None, theme='light', phone=False): a fresh page, signed in as one of
	the seeded roles (admin, member, coordinator) or as a visitor. When the test fails, every
	page it opened is screenshotted and, with --tracing on/retain-on-failure, its trace kept,
	under --output (pytest-playwright only does this for its own `page` fixture)."""
	contexts = []
	errors = []
	tracing = request.config.getoption('--tracing', default='off') != 'off'

	def make(role=None, theme='light', phone=False):
		args = dict(browser_context_args, color_scheme=theme)
		if phone:
			args.update(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True, device_scale_factor=2)
		if role:
			args['storage_state'] = auth_states[role]
		ctx = browser.new_context(**args)
		ctx.route('**/*', _route_filter)
		ctx.set_default_timeout(10_000)
		if tracing:
			ctx.tracing.start(screenshots=True, snapshots=True, sources=False)
		contexts.append(ctx)
		pg = ctx.new_page()
		pg.on('pageerror', lambda exc: errors.append(str(exc)))
		return pg

	yield make

	rep = getattr(request.node, 'rep_call', None)
	failed = rep is not None and rep.failed
	out = request.config.getoption('--output', default='test-results')
	safe = ''.join(ch if ch.isalnum() else '-' for ch in request.node.nodeid)[-120:]
	for i, ctx in enumerate(contexts):
		if failed:
			os.makedirs(out, exist_ok=True)
			for j, pg in enumerate(ctx.pages):
				try:
					pg.screenshot(path=os.path.join(out, f'{safe}-{i}-{j}.png'), full_page=True)
				except Exception:  # noqa: BLE001  (a crashed page has nothing to show)
					pass
		if tracing:
			ctx.tracing.stop(path=os.path.join(out, f'{safe}-{i}-trace.zip') if failed else None)
		ctx.close()
	assert not errors, f'JavaScript errors on the page: {errors}'
