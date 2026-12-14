"""
Versioned static URLs and the HTTP cache policy.

Every ``url_for('static', filename='css/main.css')`` becomes
``/static/v/<content hash>/css/main.css``, so a deploy that changes a file changes
its URL and browsers and CloudFront fetch the new copy. Templates need no changes:
a second URL rule on the ``static`` endpoint carries the version, and werkzeug
picks it whenever a version is given. The version sits in the path rather than a
query string so it works whatever CloudFront's cache key does with query strings.
The plain ``/static/<filename>`` URL keeps working. Hashes are kept per file and checked against the file's
size and mtime, so a file that changes while the app runs (a cover written to
static/assets/portfolio, a template edited in the preview) gets a new version.

Cache-Control (set here, not in security.py):

* static, version matches the file being served  ->  public, one year, immutable
* static, version does not match (a rolling deploy can send a new URL to an old
  task, or an old URL to a new one; a relative url() inside a versioned CSS file)
  ->  no-cache, so the wrong copy is never pinned
* static without a version (hard-coded paths, fetches from JS)  ->  public, one hour
* HTML for a visitor who is not signed in and has no session  ->  browser-only, 60s
* everything else (signed-in pages, forms with a CSRF token, JSON, redirects,
  errors)  ->  private, no-store, as before (the AmRC hosting requirement)

See docs/v2/08-caching-deploy-notes.md for how this fits CloudFront and the ALB.
"""
import hashlib
import os

from flask import request, session
from flask_login import current_user
from werkzeug.security import safe_join

from SIMS_Portal.storage import UPLOAD_IMAGE_CACHE_CONTROL

VERSION_ARG = 'version'
HASH_LENGTH = 12

CACHE_IMMUTABLE = 'public, max-age=31536000, immutable'
CACHE_STATIC_UNVERSIONED = 'public, max-age=3600'
CACHE_STATIC_REVALIDATE = 'no-cache'
CACHE_PRIVATE = 'private, no-store, no-cache, must-revalidate, max-age=0'
CACHE_PUBLIC_HTML = 'private, max-age=60'

# Folders hashed when the app starts; anything else is hashed on first use
_WARM_DIRS = ('css', 'js')


class StaticVersions:
	"""Content hashes for files under one static folder, cached per process."""

	def __init__(self, static_folder):
		self.static_folder = static_folder
		self._cache = {}  # filename -> (mtime_ns, size, digest)

	def path(self, filename):
		return safe_join(self.static_folder, filename) if self.static_folder else None

	def get(self, filename):
		"""The version for `filename`, or None when it is not a file in the folder."""
		path = self.path(filename)
		if not path:
			return None
		try:
			st = os.stat(path)
		except OSError:
			return None
		if not os.path.isfile(path):
			return None
		cached = self._cache.get(filename)
		if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
			return cached[2]
		digest = _file_hash(path)
		self._cache[filename] = (st.st_mtime_ns, st.st_size, digest)
		return digest

	def warm(self, subdirs=_WARM_DIRS):
		"""Hash every file under the given subfolders now, so first requests pay nothing."""
		if not self.static_folder:
			return
		for sub in subdirs:
			root = os.path.join(self.static_folder, sub)
			for dirpath, _dirs, files in os.walk(root, followlinks=True):
				for name in files:
					rel = os.path.relpath(os.path.join(dirpath, name), self.static_folder)
					self.get(rel.replace(os.sep, '/'))


def _file_hash(path):
	h = hashlib.sha256()
	with open(path, 'rb') as f:
		for chunk in iter(lambda: f.read(1 << 16), b''):
			h.update(chunk)
	return h.hexdigest()[:HASH_LENGTH]


def static_cache_control(versions, filename, requested_version):
	if requested_version is None:
		return CACHE_STATIC_UNVERSIONED
	if requested_version == versions.get(filename):
		return CACHE_IMMUTABLE
	return CACHE_STATIC_REVALIDATE


def _is_public_page(response):
	"""A plain page for an anonymous visitor with no session state at all."""
	if request.method not in ('GET', 'HEAD') or response.status_code != 200:
		return False
	if response.mimetype != 'text/html' or 'Set-Cookie' in response.headers:
		return False
	if current_user.is_authenticated:
		return False
	# a non-empty or changed session means the page may carry a CSRF token or flash
	return not session.modified and not dict(session)


def init_static_assets(app):
	versions = StaticVersions(app.static_folder)
	versions.warm()
	app.extensions['static_versions'] = versions

	# /static/v/<version>/<path>: same files, same endpoint; the version is ignored
	# when serving and only decides the Cache-Control header below
	serve_static = app.view_functions['static']
	app.add_url_rule(f'{app.static_url_path}/v/<{VERSION_ARG}>/<path:filename>', endpoint='static')

	def static_view(filename, **_version):
		return serve_static(filename=filename)
	app.view_functions['static'] = static_view

	@app.url_defaults
	def add_static_version(endpoint, values):
		if endpoint != 'static' or VERSION_ARG in values or 'filename' not in values:
			return
		version = versions.get(values['filename'])
		if version:
			values[VERSION_ARG] = version

	@app.after_request
	def set_cache_control(response):
		if request.endpoint == 'static' and response.status_code in (200, 206, 304):
			filename = request.view_args.get('filename', '')
			response.headers['Cache-Control'] = static_cache_control(versions, filename, request.view_args.get(VERSION_ARG))
			return response
		if _is_public_page(response) and 'Cache-Control' not in response.headers:
			response.headers['Cache-Control'] = CACHE_PUBLIC_HTML
			response.vary.add('Cookie')
			return response
		# an upload image redirect may be kept by the viewer's own browser for a few minutes
		# (storage.upload_image_redirect); it carries no page content
		if request.endpoint == 'main.download_file' and response.status_code == 302 \
				and response.headers.get('Cache-Control') == UPLOAD_IMAGE_CACHE_CONTROL:
			return response
		# never loosen a stricter policy a view set itself
		if 'no-store' not in response.headers.get('Cache-Control', ''):
			response.headers['Cache-Control'] = CACHE_PRIVATE
		return response
