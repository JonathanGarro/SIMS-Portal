"""Errors as RFC 9457 problem details (application/problem+json).

Every error from /api/v1 has the same shape:

    {"type": "about:blank", "title": "Not found", "status": 404,
     "detail": "No emergency with that id.", "code": "not_found"}

`code` is a stable, machine-readable name; `title` and `detail` are for people.
"""
from flask import jsonify, request

PROBLEM_MIMETYPE = 'application/problem+json'

TITLES = {
	400: 'Bad request',
	401: 'Authentication required',
	403: 'Forbidden',
	404: 'Not found',
	405: 'Method not allowed',
	409: 'Conflict',
	415: 'Unsupported media type',
	422: 'Invalid input',
	429: 'Too many requests',
	500: 'Server error',
}

DEFAULT_CODES = {
	400: 'bad_request',
	401: 'authentication_required',
	403: 'forbidden',
	404: 'not_found',
	405: 'method_not_allowed',
	409: 'conflict',
	415: 'unsupported_media_type',
	422: 'invalid_input',
	429: 'rate_limited',
	500: 'server_error',
}

API_PREFIX = '/api/v1'


class ApiError(Exception):
	"""Raise from anywhere in an /api/v1 request to answer with a problem response."""

	def __init__(self, status, detail=None, code=None, headers=None, **extra):
		super().__init__(detail or TITLES.get(status, 'Error'))
		self.status = status
		self.detail = detail
		self.code = code or DEFAULT_CODES.get(status, 'error')
		self.headers = headers or {}
		self.extra = extra


def problem(status, detail=None, code=None, headers=None, **extra):
	body = {
		'type': 'about:blank',
		'title': TITLES.get(status, 'Error'),
		'status': status,
		'code': code or DEFAULT_CODES.get(status, 'error'),
	}
	if detail:
		body['detail'] = detail
	body.update(extra)
	response = jsonify(body)
	response.status_code = status
	response.mimetype = PROBLEM_MIMETYPE
	for key, value in (headers or {}).items():
		response.headers[key] = value
	return response


def problem_from_error(error):
	return problem(error.status, error.detail, error.code, error.headers, **error.extra)


def is_api_request():
	"""True for any URL under /api/v1, including ones that match no route."""
	path = request.path or ''
	return path == API_PREFIX or path.startswith(API_PREFIX + '/')


def problem_for_http_exception(error):
	"""A problem response for a werkzeug HTTPException (404, 405, 429...)."""
	status = getattr(error, 'code', None) or 500
	headers = {}
	if status == 405 and getattr(error, 'valid_methods', None):
		headers['Allow'] = ', '.join(sorted(error.valid_methods))
	detail = None
	if status == 404:
		detail = 'No such resource. See /api/v1/docs for the endpoints.'
	elif status == 429:
		detail = 'Rate limit reached. Wait a minute and try again.'
		retry = getattr(error, 'retry_after', None)
		if retry:
			headers['Retry-After'] = str(int(retry))
	return problem(status, detail, headers=headers)
