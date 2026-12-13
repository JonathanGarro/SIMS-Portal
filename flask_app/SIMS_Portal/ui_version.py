"""Classic (v1) or new (v2) Portal, chosen per request.

2.0 ships with the classic Portal as the default. Members can try the new one (and go
back) with the switch in either UI; the choice is stored on their account
(`User.ui_version`) and in a cookie, so logged-out visitors keep theirs too. Anyone who
has never chosen gets `UI_DEFAULT_VERSION` (config, 'v1' unless the environment says
otherwise): set it to 'v2' to make the new Portal the default for everyone.

How a page picks its templates: routes keep calling render_template('emergency.html').
`VersionedEnvironment` maps that name to 'v1/emergency.html' when the request is in v1
mode and the classic copy exists, and maps every extends/include/import inside a v1
template to its v1 copy too. Templates that only exist in 2.0 (the admin inbox, htmx
fragments) render as 2.0 in either mode. Jinja caches templates by their final name, so
'layout.html' and 'v1/layout.html' never share a cache entry.

The classic templates expect some context the 2.0 routes no longer pass; v1_compat.py
adds it just before a v1 template renders.
"""
from urllib.parse import urlsplit

from flask import (
	Blueprint, abort, current_app, has_request_context, redirect, request, url_for
)
from flask.templating import Environment
from flask_login import current_user

UI_VERSIONS = ('v1', 'v2')
UI_COOKIE = 'sims_ui'
UI_COOKIE_MAX_AGE = 60 * 60 * 24 * 365 * 2  # two years
V1_PREFIX = 'v1/'


def default_ui_version():
	version = current_app.config.get('UI_DEFAULT_VERSION', 'v1')
	return version if version in UI_VERSIONS else 'v1'


def ui_version():
	"""'v1' or 'v2' for the current request: the member's choice, else the cookie, else the default."""
	if not has_request_context():
		return default_ui_version()
	if current_user and current_user.is_authenticated:
		chosen = getattr(current_user, 'ui_version', None)
		if chosen in UI_VERSIONS:
			return chosen
	chosen = request.cookies.get(UI_COOKIE)
	if chosen in UI_VERSIONS:
		return chosen
	return default_ui_version()


def is_v1():
	return ui_version() == 'v1'


class VersionedEnvironment(Environment):
	"""Flask's Jinja environment, resolving template names to their v1 copies in v1 mode."""

	_v1_cache = None

	def _v1_names(self):
		if self._v1_cache is None or self.auto_reload:
			names = frozenset(n for n in self.loader.list_templates() if n.startswith(V1_PREFIX))
			if self.auto_reload:
				return names
			self._v1_cache = names
		return self._v1_cache

	def _versioned(self, name, parent):
		if not isinstance(name, str) or name.startswith(V1_PREFIX):
			return name
		if parent is not None:
			use_v1 = parent.startswith(V1_PREFIX)
		else:
			use_v1 = has_request_context() and is_v1()
		if use_v1 and V1_PREFIX + name in self._v1_names():
			return V1_PREFIX + name
		return name

	def join_path(self, template, parent):
		# extends / include / import inside a template
		return self._versioned(template, parent)

	def get_template(self, name, parent=None, globals=None):
		if parent is None:
			name = self._versioned(name, None)
		return super().get_template(name, parent, globals)

	def select_template(self, names, parent=None, globals=None):
		if parent is None and not isinstance(names, str):
			names = [self._versioned(n, None) for n in names]
		return super().select_template(names, parent, globals)


ui = Blueprint('ui', __name__)


def _safe_next(target):
	"""Only a path on this site (no scheme, no host, no //evil.example)."""
	if not target:
		return None
	parts = urlsplit(target)
	if parts.scheme or parts.netloc or not target.startswith('/') or target.startswith('//') or '\\' in target:
		return None
	return target


@ui.route('/ui/switch', methods=['GET', 'POST'])
def switch_ui():
	"""Switch between the classic and the new Portal, then go back to the same page.

	Members switch with a POST (CSRF-checked), which also saves the choice on their account.
	Visitors use a plain GET link that only sets the cookie, so public pages carry no CSRF
	token, start no session and stay cacheable.
	"""
	data = request.form if request.method == 'POST' else request.args
	version = data.get('version')
	if version not in UI_VERSIONS:
		abort(400)
	if request.method == 'POST' and current_user.is_authenticated and current_user.ui_version != version:
		from SIMS_Portal import db
		from SIMS_Portal.models import Log
		current_user.ui_version = version
		label = 'the new Portal (2.0)' if version == 'v2' else 'the classic Portal'
		db.session.add(Log(message=f'[INFO] User {current_user.id} switched to {label}.', user_id=current_user.id))
		db.session.commit()
	target = _safe_next(data.get('next')) or (url_for('main.dashboard') if current_user.is_authenticated else url_for('main.index'))
	response = redirect(target)
	response.set_cookie(
		UI_COOKIE, version, max_age=UI_COOKIE_MAX_AGE, samesite='Lax', httponly=True,
		secure=current_app.config.get('SESSION_COOKIE_SECURE', False),
	)
	return response


def ui_version_counts():
	"""How many active members chose each UI ('v1', 'v2' and None for never chose)."""
	from sqlalchemy import func
	from SIMS_Portal import db
	from SIMS_Portal.models import User
	rows = db.session.query(User.ui_version, func.count(User.id)).filter(User.status == 'Active').group_by(User.ui_version).all()
	counts = {'v1': 0, 'v2': 0, None: 0}
	for version, n in rows:
		counts[version if version in UI_VERSIONS else None] += n
	return counts


def init_ui_version(app):
	app.config.setdefault('UI_DEFAULT_VERSION', 'v1')
	app.register_blueprint(ui)
	app.add_template_global(ui_version)
	app.add_template_global(ui_version_counts)
	app.add_template_global(default_ui_version)

	from SIMS_Portal.v1_compat import init_v1_compat
	init_v1_compat(app)
