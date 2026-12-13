"""Deprecation headers on the old, unversioned JSON endpoints.

They keep working unchanged; responses gain `Deprecation` (RFC 9745), `Sunset`
(RFC 8594) and `Link` headers pointing at the /api/v1 replacement, so consumers
can find out without anything breaking. Nothing in this repository calls them
(the GitHub sync uses PyGithub directly); outside callers are unknown, so check
the access logs before the sunset date.
"""
import calendar
from datetime import datetime, timezone
from email.utils import format_datetime

from flask import request

# endpoint -> its /api/v1 successor ({name} is filled from the URL's own arguments)
LEGACY_ENDPOINTS = {
	'emergencies.api_get_emergencies': '/api/v1/emergencies',
	'portfolios.api_get_products': '/api/v1/products',
	'users.api_get_users': '/api/v1/members',
	'acronym.search_acronyms_api': '/api/v1/acronyms',
	# still read by the classic UI's own pages (the checklist admin page and the dashboard
	# map), so they stay until those pages are retired
	'main.get_user': '/api/v1/members/{user_id}',
	'main.get_active_emergencies': '/api/v1/emergencies?status=Active',
}

DEPRECATED_ON = datetime(2026, 12, 13, tzinfo=timezone.utc)
SUNSET_ON = datetime(2027, 6, 30, 23, 59, 59, tzinfo=timezone.utc)


def deprecation_headers(successor):
	base = request.host_url.rstrip('/')
	return {
		'Deprecation': f'@{calendar.timegm(DEPRECATED_ON.utctimetuple())}',
		'Sunset': format_datetime(SUNSET_ON, usegmt=True),
		'Link': f'<{base}{successor}>; rel="successor-version", <{base}/api/v1/docs>; rel="deprecation"',
	}


def init_deprecation_headers(app):
	@app.after_request
	def add_deprecation_headers(response):
		successor = LEGACY_ENDPOINTS.get(request.endpoint or '')
		if successor:
			response.headers.update(deprecation_headers(successor.format(**(request.view_args or {}))))
		return response
