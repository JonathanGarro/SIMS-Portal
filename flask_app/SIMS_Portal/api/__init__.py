"""JSON API: /api/v1 (api/v1/), personal API tokens (tokens.py, token_views.py) and the
deprecation headers on the old unversioned endpoints (deprecation.py)."""


def init_api(app):
	from SIMS_Portal import csrf
	from SIMS_Portal.api.deprecation import init_deprecation_headers
	from SIMS_Portal.api.token_views import api_tokens
	from SIMS_Portal.api.v1 import api_v1

	# The API checks CSRF itself, and only for session-authenticated writes: a request
	# with a bearer token can't be forged by another site. See api/v1/auth.py.
	csrf.exempt(api_v1)
	app.register_blueprint(api_v1)
	app.register_blueprint(api_tokens)
	init_deprecation_headers(app)
