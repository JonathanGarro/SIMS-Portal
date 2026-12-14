"""ReliefWeb documents for an emergency, matched on its GLIDE number (the emergency page's
"On ReliefWeb" section). Needs RELIEFWEB_APPNAME; without it, or without a GLIDE, there is
nothing to show. Results are cached for a few hours, so a busy response page costs ReliefWeb
two calls per worker per CACHE_SECONDS. API: https://apidoc.reliefweb.int/
"""
import os
import re
from datetime import datetime

from flask import current_app

from SIMS_Portal import cache

REPORTS_URL = 'https://api.reliefweb.int/v2/reports'
CACHE_SECONDS = 3 * 60 * 60
VISUAL_FORMATS = ('Map', 'Infographic')
DOCUMENT_FORMATS = ('Situation Report', 'Appeal', 'Assessment', 'Analysis')
VISUALS, DOCUMENTS = 4, 5
FIELDS = ['title', 'format.name', 'source.shortname', 'date.original', 'url_alias', 'url', 'file.preview.url-small']
GLIDE_RE = re.compile(r'^[A-Z]{2}-\d{4}-\d{6}-[A-Z]{3}$')


def appname():
	return current_app.config.get('RELIEFWEB_APPNAME') or os.environ.get('RELIEFWEB_APPNAME') or None


def clean_glide(glide):
	glide = (glide or '').strip().upper()
	return glide if GLIDE_RE.match(glide) else None


def _query(glide, formats, limit):
	return {
		'limit': limit,
		'filter': {'operator': 'AND', 'conditions': [
			{'field': 'disaster.glide', 'value': glide},
			{'field': 'format.name', 'value': list(formats)},
		]},
		'fields': {'include': FIELDS},
		'sort': ['date.original:desc'],
	}


def parse_reports(data):
	"""A /v2/reports response -> (total, [{title, format, source, date, url, thumb}])."""
	if not isinstance(data, dict) or not isinstance(data.get('data'), list):
		raise ValueError('ReliefWeb: unexpected response')
	items = []
	for row in data['data']:
		f = row.get('fields') or {}
		url = f.get('url_alias') or f.get('url')
		if not f.get('title') or not (url or '').startswith('https://reliefweb.int/'):
			continue
		thumb = next((((x.get('preview') or {}).get('url-small')) for x in f.get('file') or []
		              if ((x.get('preview') or {}).get('url-small') or '').startswith('https://reliefweb.int/')), None)
		try:
			when = datetime.fromisoformat(((f.get('date') or {}).get('original') or '')[:19])
		except ValueError:
			when = None
		items.append({
			'title': f['title'][:300],
			'format': ((f.get('format') or [{}])[0].get('name') or 'Report')[:60],
			'source': ', '.join(s.get('shortname') for s in (f.get('source') or [])[:2] if s.get('shortname'))[:80],
			'date': when, 'url': url, 'thumb': thumb,
		})
	return int(data.get('totalCount') or 0), items


def _fetch(glide, name):
	from SIMS_Portal.watch.feeds import get
	formats, limit = (VISUAL_FORMATS, VISUALS) if name == 'visuals' else (DOCUMENT_FORMATS, DOCUMENTS)
	response = get(REPORTS_URL, params={'appname': appname()}, method='POST', json=_query(glide, formats, limit),
	               retries=2, base_delay=1)
	return parse_reports(response.json())


def documents_for(glide):
	"""{'glide', 'visuals', 'documents', 'total', 'all_url'} for a GLIDE, or None when there is
	no appname or GLIDE, or ReliefWeb could not be read (the section then just stays away)."""
	glide = clean_glide(glide)
	if not glide or not appname():
		return None
	key = f'reliefweb-docs:{glide}'
	found = cache.get(key)
	if found is not None:
		return found
	try:
		visual_total, visuals = _fetch(glide, 'visuals')
		document_total, documents = _fetch(glide, 'documents')
	except Exception as e:  # down, slow, changed: leave the section out, try again later
		current_app.logger.warning(f'ReliefWeb documents for {glide} could not be read: {e}')
		return None
	found = {
		'glide': glide, 'visuals': visuals, 'documents': documents,
		'visual_total': visual_total, 'document_total': document_total,
		'all_url': f'https://reliefweb.int/disaster/{glide.lower()}',
	}
	cache.set(key, found, timeout=CACHE_SECONDS)
	return found
