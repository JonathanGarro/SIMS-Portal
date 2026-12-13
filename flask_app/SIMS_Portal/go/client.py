"""
A read-only client for the IFRC GO API (https://goadmin.ifrc.org/api/v2/).

GO's API is Django REST Framework: lists are `{count, next, previous, results}` with
`limit`/`offset`, and `search=` works on the event list. The event *list* gives `dtype`
as an object ({id, name}); the event *detail* gives it as a bare id, so normalise_event()
accepts both. Event detail adds key_figures, featured_documents, links and contacts.
`appeal_document/` ignores `event=` (checked 2026-12), so documents are asked for by
appeal and then filtered here by appeal code or event id.

`session` is anything with requests.Session's `get()`; tests pass a fake that serves
recorded responses (tests/fixtures/go), so nothing reaches GO at test time.
"""
import html
import re
import time
from dataclasses import dataclass
from datetime import datetime

import requests
from flask import current_app

USER_AGENT = 'SIMS-Portal (+https://rcrcsims.org)'
RETRYABLE = {429, 500, 502, 503, 504}


class GoUnavailable(Exception):
	"""GO is turned off, unreachable, or answered with an error."""

	def __init__(self, message, status=None, retry_after=None):
		super().__init__(message)
		self.status = status
		self.retry_after = retry_after


class GoNotFound(GoUnavailable):
	"""GO has no such record (404)."""


@dataclass
class GoResponse:
	status: int
	data: object = None
	etag: str = None
	last_modified: str = None

	@property
	def not_modified(self):
		return self.status == 304


def go_enabled(app=None):
	app = app or current_app
	return bool(app.config.get('GO_API_BASE_URL'))


class GoClient:
	def __init__(self, base_url, token=None, timeout=15, session=None):
		if not base_url:
			raise GoUnavailable('IFRC GO is not configured (GO_API_BASE_URL is empty).')
		self.base_url = base_url.rstrip('/')
		self.token = token
		self.timeout = timeout
		self.session = session or requests.Session()

	@classmethod
	def from_config(cls, session=None):
		config = current_app.config
		session = session or current_app.extensions.get('go_session')
		return cls(config.get('GO_API_BASE_URL'), config.get('GO_API_TOKEN'), config.get('GO_API_TIMEOUT', 15), session)

	def url(self, path):
		return f"{self.base_url}/{path.lstrip('/')}"

	def get(self, path, params=None, etag=None, last_modified=None):
		"""GET a GO path. Conditional when etag / last_modified are given (304 -> not_modified)."""
		headers = {'Accept': 'application/json', 'User-Agent': USER_AGENT}
		if self.token:
			headers['Authorization'] = f'Token {self.token}'
		if etag:
			headers['If-None-Match'] = etag
		if last_modified:
			headers['If-Modified-Since'] = last_modified
		try:
			response = self.session.get(self.url(path), params=params or {}, headers=headers, timeout=self.timeout)
		except requests.RequestException as e:
			raise GoUnavailable(f'Could not reach IFRC GO: {e.__class__.__name__}') from e
		except OSError as e:  # a blocked or refused socket outside requests' wrapping
			raise GoUnavailable(f'Could not reach IFRC GO: {e.__class__.__name__}') from e
		status = response.status_code
		resp_headers = response.headers or {}
		if status == 304:
			return GoResponse(304, None, resp_headers.get('ETag') or etag, resp_headers.get('Last-Modified') or last_modified)
		if status == 404:
			raise GoNotFound('IFRC GO has no such record.', status=404)
		if status in RETRYABLE:
			raise GoUnavailable(f'IFRC GO answered {status}.', status=status, retry_after=_retry_after(resp_headers))
		if status in (401, 403):
			raise GoUnavailable(f'IFRC GO refused the request ({status}); check GO_API_TOKEN.', status=status)
		if status >= 400:
			raise GoUnavailable(f'IFRC GO answered {status}.', status=status)
		try:
			data = response.json()
		except ValueError as e:
			raise GoUnavailable('IFRC GO sent something that is not JSON.', status=status) from e
		return GoResponse(status, data, resp_headers.get('ETag'), resp_headers.get('Last-Modified'))

	# --- reads --------------------------------------------------------------------------

	def search_events(self, q='', limit=10):
		"""Events matching `q` (a name, country or GLIDE; a number is taken as a GO id),
		newest disaster first. Normalised dicts."""
		q = (q or '').strip()
		if q.isdigit():
			try:
				return [self.event(int(q))]
			except GoNotFound:
				pass
		params = {'limit': limit, 'ordering': '-disaster_start_date'}
		if q:
			params['search'] = q
		data = self.get('event/', params).data or {}
		return [normalise_event(e) for e in (data.get('results') or []) if isinstance(e, dict)]

	def event(self, event_id, etag=None, last_modified=None):
		"""One event, normalised (or the GoResponse when 304)."""
		response = self.event_response(event_id, etag, last_modified)
		return normalise_event(response.data)

	def event_response(self, event_id, etag=None, last_modified=None):
		return self.get(f'event/{int(event_id)}/', etag=etag, last_modified=last_modified)

	def appeal_documents(self, appeal_ids, limit=50):
		"""Appeal documents for these GO appeal ids, raw."""
		documents = []
		for appeal_id in appeal_ids:
			data = self.get('appeal_document/', {'appeal': appeal_id, 'limit': limit, 'ordering': '-created_at'}).data or {}
			documents.extend(d for d in (data.get('results') or []) if isinstance(d, dict))
		return documents

	def situation_reports(self, event_id, limit=50):
		data = self.get('situation_report/', {'event': int(event_id), 'limit': limit, 'ordering': '-created_at'}).data or {}
		return [d for d in (data.get('results') or []) if isinstance(d, dict)]


def _retry_after(headers):
	value = headers.get('Retry-After') if headers else None
	try:
		return int(value) if value is not None else None
	except (TypeError, ValueError):
		return None


# --- normalising ------------------------------------------------------------------------

_TAGS = re.compile(r'<[^>]+>')
_SPACE = re.compile(r'\s+')


def plain_text(value, limit=None):
	"""GO summaries are often HTML; this gives plain text."""
	text = _SPACE.sub(' ', html.unescape(_TAGS.sub(' ', value or ''))).strip()
	if limit and len(text) > limit:
		text = text[:limit - 1].rsplit(' ', 1)[0] + '…'
	return text


def go_date(value):
	"""'2026-12-10T00:00:00Z' -> '2026-12-10' (None if missing or unreadable)."""
	if not value or not isinstance(value, str):
		return None
	try:
		return datetime.fromisoformat(value.replace('Z', '+00:00')).date().isoformat()
	except ValueError:
		return value[:10] if re.match(r'\d{4}-\d{2}-\d{2}', value) else None


def _number(value):
	if value is None or value == '':
		return None
	try:
		n = float(value)
	except (TypeError, ValueError):
		return None
	return int(n) if n.is_integer() else n


def normalise_event(raw):
	"""The fields the Portal uses from a GO event (list or detail), JSON-friendly."""
	raw = raw or {}
	dtype = raw.get('dtype')
	if isinstance(dtype, dict):
		dtype_id, dtype_name = dtype.get('id'), dtype.get('name')
	else:
		dtype_id, dtype_name = dtype, None
	countries = [
		{'id': c.get('id'), 'iso3': (c.get('iso3') or '').upper() or None, 'name': c.get('name'), 'society_name': c.get('society_name')}
		for c in (raw.get('countries') or []) if isinstance(c, dict)
	]
	appeals = []
	for a in raw.get('appeals') or []:
		if not isinstance(a, dict):
			continue
		appeals.append({
			'id': a.get('id'), 'code': a.get('code'), 'type': a.get('atype_display') or _appeal_type(a.get('atype')),
			'status': a.get('status_display') or a.get('status'), 'start_date': go_date(a.get('start_date')),
			'end_date': go_date(a.get('end_date')),
			'amount_requested': _number(a.get('amount_requested')), 'amount_funded': _number(a.get('amount_funded')),
			'num_beneficiaries': _number(a.get('num_beneficiaries')),
		})
	key_figures = [
		{'number': str(k.get('number') or '').strip(), 'label': (k.get('deck') or '').strip(), 'source': (k.get('source') or '').strip()}
		for k in (raw.get('key_figures') or []) if isinstance(k, dict) and (k.get('number') or k.get('deck'))
	]
	featured = [
		{'title': d.get('title'), 'url': d.get('file') or d.get('url'), 'description': plain_text(d.get('description'), 200)}
		for d in (raw.get('featured_documents') or []) if isinstance(d, dict) and (d.get('file') or d.get('url'))
	]
	links = [
		{'title': d.get('title'), 'url': d.get('url'), 'description': plain_text(d.get('description'), 200)}
		for d in (raw.get('links') or []) if isinstance(d, dict) and d.get('url')
	]
	field_reports = [f for f in (raw.get('field_reports') or []) if isinstance(f, dict)]
	latest_report = max((f.get('updated_at') or f.get('created_at') or '' for f in field_reports), default='') or None
	return {
		'id': raw.get('id'),
		'name': (raw.get('name') or '').strip(),
		'dtype_id': dtype_id,
		'dtype_name': dtype_name,
		'countries': countries,
		'glide': (raw.get('glide') or '').strip() or None,
		'disaster_start_date': go_date(raw.get('disaster_start_date')),
		'created_at': raw.get('created_at'),
		'updated_at': raw.get('updated_at'),
		'severity': raw.get('ifrc_severity_level_display'),
		'num_affected': _number(raw.get('num_affected')),
		'summary': plain_text(raw.get('summary'), 600),
		'appeals': appeals,
		'appeal_codes': [a['code'] for a in appeals if a.get('code')],
		'field_reports_count': len(field_reports),
		'field_reports_latest': go_date(latest_report),
		'key_figures': key_figures,
		'featured_documents': featured,
		'links': links,
	}


# GO's AppealType enum: 0 DREF, 1 Emergency Appeal, 2 International Appeal, 3 Forecast Based Action
_APPEAL_TYPES = {0: 'DREF', 1: 'Emergency Appeal', 2: 'International Appeal', 3: 'Forecast Based Action'}


def _appeal_type(value):
	return _APPEAL_TYPES.get(value) if isinstance(value, int) else value


def normalise_documents(event, appeal_documents=(), situation_reports=(), limit=40):
	"""
	One list of GO documents for an event, newest first: featured documents, appeal
	documents (kept only when they belong to one of the event's appeals) and situation
	reports (kept only when they are for this event). Each is {title, url, type, date, source}.
	"""
	codes = {c for c in event.get('appeal_codes') or []}
	appeal_ids = {a.get('id') for a in event.get('appeals') or [] if a.get('id')}
	seen, docs = set(), []

	def add(title, url, kind, date, source):
		if not url or url in seen:
			return
		seen.add(url)
		docs.append({'title': (title or '').strip() or 'Untitled document', 'url': url, 'type': kind, 'date': date, 'source': source})

	for d in appeal_documents:
		appeal = d.get('appeal') if isinstance(d.get('appeal'), dict) else {}
		appeal_event = appeal.get('event') if isinstance(appeal.get('event'), dict) else {}
		if appeal.get('code') in codes or appeal.get('id') in appeal_ids or (appeal_event.get('id') and appeal_event.get('id') == event.get('id')):
			add(d.get('name'), d.get('document_url') or d.get('document'), d.get('type') or 'Appeal document', go_date(d.get('created_at')), 'appeal')
	for d in situation_reports:
		report_event = d.get('event')
		report_event_id = report_event.get('id') if isinstance(report_event, dict) else report_event
		if report_event_id not in (None, event.get('id')):
			continue
		kind = d.get('type')
		kind = kind.get('type') if isinstance(kind, dict) else kind
		add(d.get('name'), d.get('document_url') or d.get('document'), kind or 'Situation report', go_date(d.get('created_at')), 'sitrep')
	for d in event.get('featured_documents') or []:
		add(d.get('title'), d.get('url'), 'Featured', None, 'featured')
	docs.sort(key=lambda d: d['date'] or '', reverse=True)
	return docs[:limit]


# --- a small in-process cache for searches ------------------------------------------------

_search_cache = {}


def cached_search(q, limit=10, client=None, now=None):
	"""search_events through a short in-memory cache (GO_SEARCH_CACHE_SECONDS)."""
	ttl = current_app.config.get('GO_SEARCH_CACHE_SECONDS', 600)
	now = now if now is not None else time.monotonic()
	key = (current_app.config.get('GO_API_BASE_URL'), (q or '').strip().lower(), limit)
	hit = _search_cache.get(key)
	if hit and ttl and now - hit[0] < ttl:
		return hit[1]
	client = client or GoClient.from_config()
	results = client.search_events(q, limit)
	if len(_search_cache) > 500:
		_search_cache.clear()
	_search_cache[key] = (now, results)
	return results


def clear_search_cache():
	_search_cache.clear()
