"""Versioned static URLs (/static/v/<content hash>/...) and the Cache-Control policy."""
import hashlib
import os
import re

import pytest
from flask import url_for

from SIMS_Portal.static_assets import (
	CACHE_IMMUTABLE, CACHE_PRIVATE, CACHE_PUBLIC_HTML, CACHE_STATIC_REVALIDATE,
	CACHE_STATIC_UNVERSIONED, StaticVersions,
)

TEMPLATES = os.path.join(os.path.dirname(__file__), '..', 'SIMS_Portal', 'templates')


def _hash(app, filename):
	with open(os.path.join(app.static_folder, filename), 'rb') as f:
		return hashlib.sha256(f.read()).hexdigest()[:12]


@pytest.mark.parametrize('filename', ['css/main.css', 'css/v2/tokens.css', 'css/v2/pages/home.css', 'js/v2/app.js', 'favicon.ico'])
def test_url_for_static_adds_the_content_hash(app, filename):
	with app.test_request_context():
		assert url_for('static', filename=filename) == f'/static/v/{_hash(app, filename)}/{filename}'


def test_missing_files_and_explicit_versions_are_left_alone(app):
	with app.test_request_context():
		assert url_for('static', filename='css/nope.css') == '/static/css/nope.css'
		assert url_for('static', filename='../config.py') == '/static/../config.py'
		assert url_for('static', filename='css/main.css', version='pinned') == '/static/v/pinned/css/main.css'


def test_version_follows_the_file_content(tmp_path):
	(tmp_path / 'css').mkdir()
	f = tmp_path / 'css' / 'a.css'
	f.write_text('a{}')
	versions = StaticVersions(str(tmp_path))
	versions.warm()
	first = versions.get('css/a.css')
	assert first == hashlib.sha256(b'a{}').hexdigest()[:12]
	f.write_text('a{color:red}')
	os.utime(f, ns=(1, 1))  # a different mtime, even on filesystems with coarse clocks
	assert versions.get('css/a.css') != first
	assert versions.get('css') is None  # a folder, not a file


def test_every_shell_asset_on_a_page_is_versioned(client):
	html = client.get('/').get_data(as_text=True)
	refs = re.findall(r'(?:href|src)="(/static/[^"]+)"', html)
	assert any('css/v2/tokens.css' in r for r in refs) and any('js/v2/app.js' in r for r in refs)
	for ref in refs:
		assert re.match(r'/static/v/[0-9a-f]{12}/', ref), ref


def test_templates_do_not_hard_code_static_paths():
	# url_for('static', ...) is what adds the version; a bare /static/ path skips it
	allowed = {'v2/styleguide.html'}  # a deliberately broken image in the avatar demo
	offenders = []
	for dirpath, _dirs, files in os.walk(TEMPLATES):
		for name in files:
			path = os.path.join(dirpath, name)
			rel = os.path.relpath(path, TEMPLATES).replace(os.sep, '/')
			# v1/ is the frozen classic UI copied from main; its plain /static/ files still get an hour's caching
			if rel in allowed or rel.startswith('v1/') or not name.endswith('.html'):
				continue
			with open(path, encoding='utf-8') as f:
				for n, line in enumerate(f, 1):
					if re.search(r'''["'(]/static/''', line):
						offenders.append(f'{rel}:{n}')
	assert not offenders


class TestStaticCacheHeaders:
	def test_matching_version_is_immutable(self, app, client):
		response = client.get(f'/static/v/{_hash(app, "css/v2/tokens.css")}/css/v2/tokens.css')
		assert response.status_code == 200
		assert response.headers['Cache-Control'] == CACHE_IMMUTABLE == 'public, max-age=31536000, immutable'

	def test_wrong_version_is_never_pinned(self, client):
		# during a rolling deploy an old task can get a request for the new URL
		response = client.get('/static/v/000000000000/css/v2/tokens.css')
		assert response.status_code == 200
		assert response.headers['Cache-Control'] == CACHE_STATIC_REVALIDATE

	def test_unversioned_gets_a_short_public_lifetime(self, client):
		response = client.get('/static/js/v2/app.js')
		assert response.headers['Cache-Control'] == CACHE_STATIC_UNVERSIONED
		assert response.headers.get('ETag') or response.headers.get('Last-Modified')

	def test_missing_static_file_is_not_cached(self, client):
		response = client.get('/static/v/000000000000/css/nope.css')
		assert response.status_code == 404
		assert response.headers['Cache-Control'] == CACHE_PRIVATE

	def test_versioned_and_plain_urls_serve_the_same_file(self, app, client):
		plain = client.get('/static/css/main.css').get_data()
		with app.test_request_context():
			versioned = client.get(url_for('static', filename='css/main.css')).get_data()
		assert plain == versioned and plain

	def test_security_headers_still_apply(self, client):
		response = client.get('/static/css/main.css')
		assert response.headers['X-Content-Type-Options'] == 'nosniff'


class TestHtmlCacheHeaders:
	def test_no_csrf_meta_for_visitors(self, client):
		# a token on every visitor page would start a session and stop any caching
		assert 'name="csrf-token"' not in client.get('/').get_data(as_text=True)

	def test_csrf_meta_for_members(self, member_client):
		assert 'name="csrf-token"' in member_client.get('/dashboard').get_data(as_text=True)

	def test_anonymous_public_page_gets_short_browser_caching(self, client):
		response = client.get('/')
		assert response.status_code == 200
		assert response.headers['Cache-Control'] == CACHE_PUBLIC_HTML
		assert 'Cookie' in response.headers['Vary']
		assert 'Set-Cookie' not in response.headers

	def test_signed_in_pages_are_private_no_store(self, member_client):
		for url in ('/', '/dashboard'):
			response = member_client.get(url)
			assert response.status_code == 200, url
			assert response.headers['Cache-Control'] == CACHE_PRIVATE
			assert 'no-store' in CACHE_PRIVATE and CACHE_PRIVATE.startswith('private')

	def test_anonymous_with_session_state_is_not_cached(self, client):
		# e.g. a CSRF token or a pending flash message lives in the session
		with client.session_transaction() as sess:
			sess['csrf_token'] = 'x'
		assert client.get('/').headers['Cache-Control'] == CACHE_PRIVATE

	def test_errors_redirects_and_json_are_not_cached(self, client):
		assert client.get('/does-not-exist').headers['Cache-Control'] == CACHE_PRIVATE
		redirect = client.get('/dashboard')
		assert redirect.status_code == 302 and redirect.headers['Cache-Control'] == CACHE_PRIVATE
		assert client.get('/health').headers['Cache-Control'] == CACHE_PRIVATE

	def test_a_view_that_sets_no_store_keeps_it(self, app):
		from SIMS_Portal.static_assets import init_static_assets
		from flask import Flask
		mini = Flask(__name__, static_folder=app.static_folder)
		mini.config['SECRET_KEY'] = 'x'
		from flask_login import LoginManager
		LoginManager(mini).user_loader(lambda user_id: None)

		@mini.route('/raw')
		def raw():
			return 'x', 200, {'Cache-Control': 'no-store'}
		init_static_assets(mini)
		assert mini.test_client().get('/raw').headers['Cache-Control'] == 'no-store'
