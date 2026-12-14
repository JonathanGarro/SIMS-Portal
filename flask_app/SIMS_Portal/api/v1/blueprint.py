"""The /api/v1 blueprint: authentication, rate limits, CSRF, errors and caching headers."""
from flask import Blueprint, current_app, request
from werkzeug.exceptions import HTTPException

from SIMS_Portal import limiter
from SIMS_Portal.api.v1 import auth
from SIMS_Portal.api.v1.problems import ApiError, problem, problem_for_http_exception, problem_from_error

api_v1 = Blueprint('api_v1', __name__, url_prefix='/api/v1')

# every request: a per-caller limit (token, member, or IP for anonymous callers) ...
limiter.limit(auth.rate_limit_value, key_func=auth.rate_limit_key)(api_v1)
# ... and a per-IP limit on failed authentication, so guessing tokens is slow
limiter.limit(auth.failed_auth_limit_value, key_func=auth.failed_auth_key, deduct_when=auth.is_failed_auth)(api_v1)


@api_v1.before_request
def _authenticate():
	auth.authenticate()


@api_v1.after_request
def _headers(response):
	# answers differ by who is asking, so shared caches must key on these
	response.vary.add('Authorization')
	response.vary.add('Cookie')
	if request.method == 'GET' and response.status_code == 200 and response.mimetype == 'application/json':
		response.add_etag()
		response.make_conditional(request)
	return response


@api_v1.errorhandler(ApiError)
def _api_error(error):
	return problem_from_error(error)


def _http_error(error):
	return problem_for_http_exception(error)


# Flask picks a handler registered for a status code (the site's HTML error pages in
# errors/handlers.py) over one registered for an exception class, so register by code too.
api_v1.register_error_handler(HTTPException, _http_error)
for _code in (400, 401, 403, 404, 405, 413, 415, 429):
	api_v1.register_error_handler(_code, _http_error)


@api_v1.errorhandler(Exception)
def _server_error(error):
	current_app.logger.exception('Unhandled error in %s %s', request.method, request.path)
	return problem(500, 'Something went wrong on our side. It has been logged.')
