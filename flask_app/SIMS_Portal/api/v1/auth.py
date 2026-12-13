"""Authentication for /api/v1.

Two ways in:

* **Session** (the site's own JavaScript): the normal Flask-Login cookie. Writes
  (POST, PUT, PATCH, DELETE) must send the page's CSRF token in an `X-CSRFToken`
  header, which `static/js/v2/app.js` already does for htmx; `fetch` callers read
  it from `<meta name="csrf-token">`.
* **Personal API token** (`Authorization: Bearer sims_pat_...`): for scripts and
  partner tools. No CSRF (a browser never adds that header on its own), but each
  token only has the scopes it was created with.

A request with an Authorization header is judged on that header alone, even if it
also carries a session cookie. A bad or expired token is a 401, never a silent
fall back to anonymous access.
"""
import hashlib
from dataclasses import dataclass, field
from functools import wraps

from flask import current_app, g, request
from flask_limiter.util import get_remote_address
from flask_login import current_user
from flask_wtf.csrf import CSRFError, validate_csrf
from wtforms.validators import ValidationError

from SIMS_Portal.api.tokens import SCOPES, find_usable_token, touch_token
from SIMS_Portal.api.v1.problems import ApiError

SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS')
ALL_SCOPES = frozenset(SCOPES)
REALM = 'SIMS Portal API'

DEFAULT_LIMITS = {
	'API_RATELIMIT_ANONYMOUS': '60 per minute;1000 per hour',
	'API_RATELIMIT_AUTHENTICATED': '300 per minute;5000 per hour',
	# per IP, counting only requests whose Authorization header was refused (bad, expired tokens)
	'API_RATELIMIT_FAILED_AUTH': '20 per minute;100 per hour',
}


@dataclass
class Principal:
	"""Who is calling: a member through a session or a token, or nobody."""
	user: object = None
	via: str = None  # 'session', 'token' or None
	scopes: frozenset = field(default_factory=frozenset)
	token: object = None

	@property
	def is_authenticated(self):
		return self.user is not None

	@property
	def is_admin(self):
		# admin rights only through a browser session, never through a token
		return self.via == 'session' and bool(getattr(self.user, 'is_admin', False))

	def has_scope(self, scope):
		return self.is_authenticated and scope in self.scopes


ANONYMOUS = Principal()


def current_principal():
	return g.get('api_principal', ANONYMOUS)


def _www_authenticate(error=None, description=None, scope=None):
	value = f'Bearer realm="{REALM}"'
	if error:
		value += f', error="{error}"'
	if description:
		value += f', error_description="{description}"'
	if scope:
		value += f', scope="{scope}"'
	return {'WWW-Authenticate': value}


def _bearer_value():
	header = request.headers.get('Authorization')
	if header is None:
		return None
	scheme, _, value = header.strip().partition(' ')
	if scheme.lower() != 'bearer' or not value.strip():
		raise ApiError(401, 'Send a personal API token as "Authorization: Bearer <token>".', code='invalid_request',
			headers=_www_authenticate('invalid_request'))
	return value.strip()


def resolve_principal():
	raw = _bearer_value()
	if raw is not None:
		token = find_usable_token(raw)
		if token is None:
			# the same answer for unknown, revoked and expired tokens
			raise ApiError(401, 'The API token is not valid. It may have expired or been revoked.', code='invalid_token',
				headers=_www_authenticate('invalid_token'))
		touch_token(token)
		return Principal(user=token.owner, via='token', scopes=frozenset(token.scope_list), token=token)
	if current_user.is_authenticated:
		return Principal(user=current_user._get_current_object(), via='session', scopes=ALL_SCOPES)
	return ANONYMOUS


def check_csrf(principal):
	"""Session writes need the CSRF token; token-authenticated writes don't."""
	if request.method in SAFE_METHODS or principal.via != 'session':
		return
	if not current_app.config.get('WTF_CSRF_ENABLED', True):
		return
	value = request.headers.get('X-CSRFToken') or request.headers.get('X-CSRF-Token')
	try:
		validate_csrf(value)
	except (ValidationError, CSRFError):
		raise ApiError(403, 'Missing or invalid CSRF token. Send it in the X-CSRFToken header.', code='csrf_failed')


def authenticate():
	"""before_request for the API blueprint."""
	principal = resolve_principal()
	g.api_principal = principal
	check_csrf(principal)


def require(member=False, scope='read'):
	"""Decorator for API views.

	member: the endpoint is for signed-in members only (401 for anonymous callers).
	scope: the token scope needed; sessions have every scope. Anonymous callers of a
	public endpoint need no scope.
	"""
	def decorator(view):
		@wraps(view)
		def wrapped(*args, **kwargs):
			principal = current_principal()
			if not principal.is_authenticated:
				if member or scope != 'read':
					raise ApiError(401, 'Sign in, or send a personal API token.', headers=_www_authenticate())
			elif not principal.has_scope(scope):
				raise ApiError(403, f'This token needs the "{scope}" scope.', code='insufficient_scope',
					headers=_www_authenticate('insufficient_scope', scope=scope))
			return view(*args, **kwargs)
		wrapped.api_access = {'member': member or scope != 'read', 'scope': scope}
		return wrapped
	return decorator


# ---------- rate limiting (Flask-Limiter runs before the blueprint's before_request) ----------

def _has_bearer():
	return (request.headers.get('Authorization') or '').strip().lower().startswith('bearer ')


def rate_limit_key():
	if _has_bearer():
		raw = request.headers['Authorization'].strip()[7:].strip()
		return 'api-token:' + hashlib.sha256(raw.encode('utf-8')).hexdigest()[:32]
	if current_user.is_authenticated:
		return f'api-user:{current_user.get_id()}'
	return 'api-ip:' + (get_remote_address() or 'unknown')


def _limit(name):
	return current_app.config.get(name) or DEFAULT_LIMITS[name]


def rate_limit_value():
	authenticated = _has_bearer() or current_user.is_authenticated
	return _limit('API_RATELIMIT_AUTHENTICATED' if authenticated else 'API_RATELIMIT_ANONYMOUS')


def failed_auth_limit_value():
	return _limit('API_RATELIMIT_FAILED_AUTH')


def failed_auth_key():
	return 'api-failed-auth:' + (get_remote_address() or 'unknown')


def is_failed_auth(response):
	"""A rejected Authorization header (anonymous calls to member endpoints don't count)."""
	return response.status_code == 401 and 'Authorization' in request.headers
