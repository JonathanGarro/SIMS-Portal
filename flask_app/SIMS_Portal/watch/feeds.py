"""
Read outside hazard feeds into plain dicts (one per event) that service.upsert_events stores.

GDACS (no key needed; https://www.gdacs.org, API notes:
https://data.gdacs.org/Documents/2025/GDACS_API_quickstart_v1.pdf):

- the event list API, `gdacsapi/api/events/geteventlist/SEARCH`, a GeoJSON FeatureCollection
  filtered by type, alert level and dates (at most 100 events a search). It gives every
  affected country (`affectedcountries`), so it is where new Orange and Red events come from.
- the RSS feed, `xml/rss.xml`: every current event, any level, with `gdacs:population`
  (people exposed) that the event list leaves out. It updates events we already hold
  (including downgrades to Green) and fills in population.

ReliefWeb disasters (https://apidoc.reliefweb.int/): needs a pre-approved appname
(RELIEFWEB_APPNAME). Without one it is skipped.

Every parser takes the decoded body, so tests feed recorded fixtures and never touch the
network. `get()` retries timeouts, 429 and 5xx with exponential backoff, honouring Retry-After.
"""
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import requests

from SIMS_Portal.watch.regions import HAZARDS, RELIEFWEB_TYPES

GDACS_EVENT_LIST_URL = 'https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH'
GDACS_RSS_URL = 'https://www.gdacs.org/xml/rss.xml'
GDACS_REPORT_URL = 'https://www.gdacs.org/report.aspx?eventtype={type}&eventid={id}'
RELIEFWEB_DISASTERS_URL = 'https://api.reliefweb.int/v2/disasters'

GDACS_TYPES = ('EQ', 'TC', 'FL', 'VO', 'DR', 'WF', 'TS')
# what the event list is asked for. Not TS: since late 2026 a query naming it times out on
# GDACS's side (HTTP 400) or comes back empty, and GDACS reports tsunami risk on the
# earthquake event anyway. TS stays in GDACS_TYPES for events the RSS feed carries.
GDACS_QUERY_TYPES = tuple(t for t in GDACS_TYPES if t != 'TS')
USER_AGENT = 'SIMS-Portal-watch/1.0'
TIMEOUT = 30
RETRIES = 3

# swapped in tests so retries don't wait
sleep = time.sleep


class FeedError(Exception):
	"""A feed could not be read (after retries) or did not parse."""


def _retry_after(response, attempt, base):
	value = response.headers.get('Retry-After') if response is not None else None
	if value and value.isdigit():
		return min(int(value), 300)
	return base * (2 ** attempt)


def get(url, *, params=None, method='GET', json=None, retries=RETRIES, base_delay=2):
	"""Fetch a URL; retry timeouts, connection errors, 429 and 5xx. Raises FeedError."""
	last = None
	for attempt in range(retries):
		response = None
		try:
			response = requests.request(method, url, params=params, json=json, timeout=TIMEOUT,
			                            headers={'User-Agent': USER_AGENT, 'Accept': '*/*'})
		except (requests.Timeout, requests.ConnectionError) as e:
			last = f'{type(e).__name__}: {e}'
		else:
			if response.status_code < 400:
				return response
			last = f'HTTP {response.status_code}'
			if response.status_code != 429 and response.status_code < 500:
				break  # 4xx other than 429: retrying won't help
		if attempt < retries - 1:
			sleep(_retry_after(response, attempt, base_delay))
	raise FeedError(f'{url}: {last}')


# --- helpers ------------------------------------------------------------------

def _clean(text, limit=300):
	text = re.sub(r'\s+', ' ', (text or '')).strip()
	text = re.sub(r'(,\s*)+,', ',', text).strip(' ,')
	return text[:limit] or None


def _iso_datetime(value):
	"""GDACS event list dates: '2026-12-11T00:00:00' (UTC)."""
	if not value:
		return None
	try:
		parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
	except ValueError:
		return None
	if parsed.tzinfo is not None:
		parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
	return parsed


def _rfc822(value):
	"""RSS dates: 'Fri, 11 Dec 2026 18:00:00 GMT' -> naive UTC."""
	if not value:
		return None
	try:
		parsed = parsedate_to_datetime(value)
	except (TypeError, ValueError):
		return None
	if parsed.tzinfo is not None:
		parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
	return parsed


def _float(value):
	try:
		return float(value)
	except (TypeError, ValueError):
		return None


def _int(value):
	try:
		return int(float(value))
	except (TypeError, ValueError):
		return None


def _level(value):
	value = (value or '').strip().capitalize()
	return value if value in ('Green', 'Orange', 'Red') else None


def _bool(value, default=True):
	if value is None:
		return default
	return str(value).strip().lower() == 'true'


def _hazard(code):
	code = (code or '').upper()
	return code if code in HAZARDS else 'OT'


def _gdacs_name(hazard, name, eventname):
	if hazard == 'DR' and eventname:
		return _clean(f'Drought: {eventname}')
	return _clean(name) or _clean(eventname) or HAZARDS.get(hazard, 'Event')


# --- GDACS event list (GeoJSON) ----------------------------------------------------

def gdacs_event_list_params(today=None, days=30, levels=('Orange', 'Red')):
	today = today or date.today()
	return {
		'eventlist': ';'.join(GDACS_QUERY_TYPES),
		'alertlevel': ';'.join(levels),
		'fromDate': (today - timedelta(days=days)).isoformat(),
		'toDate': (today + timedelta(days=1)).isoformat(),
	}


def parse_gdacs_geojson(data):
	"""A geteventlist FeatureCollection (decoded JSON) -> event dicts. Skips malformed features."""
	if not isinstance(data, dict) or not isinstance(data.get('features'), list):
		raise FeedError('GDACS event list: not a FeatureCollection')
	events = []
	for feature in data['features']:
		try:
			p = feature['properties']
			hazard = _hazard(p['eventtype'])
			event_id = int(p['eventid'])
		except (KeyError, TypeError, ValueError):
			continue
		countries = []
		for c in p.get('affectedcountries') or []:
			iso3 = (c.get('iso3') or '').upper()
			if len(iso3) == 3 and iso3 not in {x['iso3'] for x in countries}:
				countries.append({'iso3': iso3, 'name': _clean(c.get('countryname'), 120) or iso3})
		if not countries and len(p.get('iso3') or '') == 3:
			countries.append({'iso3': p['iso3'].upper(), 'name': _clean(p.get('country'), 120) or p['iso3'].upper()})
		coords = ((feature.get('geometry') or {}).get('coordinates') or [None, None])
		severity = p.get('severitydata') or {}
		events.append({
			'source': 'gdacs',
			'source_id': f'{p["eventtype"].upper()}{event_id}',
			'hazard': hazard,
			'name': _gdacs_name(hazard, p.get('name'), p.get('eventname')),
			'alert_level': _level(p.get('alertlevel')),
			'alert_score': _float(p.get('alertscore')),
			'episode_id': _int(p.get('episodeid')),
			'countries': countries,
			'severity_text': _clean(severity.get('severitytext')),
			'glide': _clean(p.get('glide'), 40),
			'url': GDACS_REPORT_URL.format(type=p['eventtype'].upper(), id=event_id),
			'latitude': _float(coords[1]) if isinstance(coords, list) and len(coords) >= 2 and not isinstance(coords[0], list) else None,
			'longitude': _float(coords[0]) if isinstance(coords, list) and len(coords) >= 2 and not isinstance(coords[0], list) else None,
			'from_date': _iso_datetime(p.get('fromdate')),
			'to_date': _iso_datetime(p.get('todate')),
			'is_current': _bool(p.get('iscurrent')),
			'source_modified_at': _iso_datetime(p.get('datemodified')),
		})
	return events


def fetch_gdacs_event_list(today=None):
	response = get(GDACS_EVENT_LIST_URL, params=gdacs_event_list_params(today))
	if response.status_code == 204 or not response.content.strip():
		return []  # GDACS answers 204 No Content when nothing matches
	try:
		data = response.json()
	except ValueError as e:
		raise FeedError(f'GDACS event list: not JSON ({e})') from None
	return parse_gdacs_geojson(data)


def _rss_name(hazard, eventname, country):
	"""Names in the event list's style: 'Tropical Cyclone YANI-26', 'Earthquake in Chile'."""
	label = HAZARDS.get(hazard, 'Event')
	if hazard == 'DR' and eventname:
		return _clean(f'Drought: {eventname}')
	if hazard == 'TC' and eventname:
		return _clean(f'Tropical Cyclone {eventname}')
	return _clean(f'{label} in {country}') if country else label


# --- GDACS RSS ----------------------------------------------------------------------

_NS = {'gdacs': 'http://www.gdacs.org', 'geo': 'http://www.w3.org/2003/01/geo/wgs84_pos#'}


def parse_gdacs_rss(text):
	"""The GDACS RSS feed (text) -> event dicts. Countries: only the primary one (the RSS
	gives one ISO3), so the event list's fuller list wins when both have an event."""
	if isinstance(text, bytes):
		text = text.decode('utf-8-sig', errors='replace')
	text = text.lstrip('﻿')
	if '<!DOCTYPE' in text or '<!ENTITY' in text:
		raise FeedError('GDACS RSS: refusing a document with a DTD')
	try:
		root = ET.fromstring(text)
	except ET.ParseError as e:
		raise FeedError(f'GDACS RSS: does not parse ({e})') from None
	events = []
	for item in root.iter('item'):
		def g(tag):
			el = item.find(f'gdacs:{tag}', _NS)
			return el.text.strip() if el is not None and el.text else None

		def attr(tag, name):
			el = item.find(f'gdacs:{tag}', _NS)
			return el.get(name) if el is not None else None

		etype, eid = (g('eventtype') or '').upper(), _int(g('eventid'))
		if not etype or eid is None:
			continue
		hazard = _hazard(etype)
		iso3 = (g('iso3') or '').upper()
		population = _int(attr('population', 'value'))
		pop_el = item.find('gdacs:population', _NS)
		lat, lon = item.find('geo:Point/geo:lat', _NS), item.find('geo:Point/geo:long', _NS)
		events.append({
			'source': 'gdacs',
			'source_id': f'{etype}{eid}',
			'hazard': hazard,
			'name': _rss_name(hazard, g('eventname'), g('country')),
			'alert_level': _level(g('alertlevel')),
			'alert_score': _float(g('alertscore')),
			'episode_id': _int(g('episodeid')),
			'countries': [{'iso3': iso3, 'name': _clean(g('country'), 120) or iso3}] if len(iso3) == 3 else [],
			'population': population if population else None,
			'population_text': _clean(pop_el.text) if population and pop_el is not None and pop_el.text else None,
			'severity_text': _clean(g('severity')),
			'glide': _clean(g('glide'), 40),
			'url': GDACS_REPORT_URL.format(type=etype, id=eid),
			'latitude': _float(lat.text) if lat is not None else None,
			'longitude': _float(lon.text) if lon is not None else None,
			'from_date': _rfc822(g('fromdate')),
			'to_date': _rfc822(g('todate')),
			'is_current': _bool(g('iscurrent')),
			'source_modified_at': _rfc822(g('datemodified')),
		})
	return events


def fetch_gdacs_rss():
	return parse_gdacs_rss(get(GDACS_RSS_URL).content)


# --- ReliefWeb disasters ------------------------------------------------------------

def reliefweb_query(limit=50):
	return {
		'profile': 'full',
		'preset': 'latest',
		'limit': limit,
		'filter': {'field': 'status', 'value': ['alert', 'current']},
		'fields': {'include': ['id', 'name', 'status', 'glide', 'date.event', 'date.changed', 'country.iso3',
		                       'country.name', 'country.primary', 'primary_type.code', 'url_alias', 'url']},
	}


def parse_reliefweb(data):
	"""A ReliefWeb /v2/disasters response (decoded JSON) -> event dicts (no alert level)."""
	if not isinstance(data, dict) or not isinstance(data.get('data'), list):
		raise FeedError('ReliefWeb: unexpected response')
	events = []
	for row in data['data']:
		fields = row.get('fields') or {}
		rid = fields.get('id') or row.get('id')
		if rid is None or not fields.get('name'):
			continue
		countries = []
		for c in sorted(fields.get('country') or [], key=lambda c: not c.get('primary')):
			iso3 = (c.get('iso3') or '').upper()
			if len(iso3) == 3 and iso3 not in {x['iso3'] for x in countries}:
				countries.append({'iso3': iso3, 'name': _clean(c.get('name'), 120) or iso3})
		code = ((fields.get('primary_type') or {}).get('code') or '').upper()
		dates = fields.get('date') or {}
		events.append({
			'source': 'reliefweb',
			'source_id': str(rid),
			'hazard': RELIEFWEB_TYPES.get(code, 'OT'),
			'name': _clean(fields['name']),
			'alert_level': None,
			'countries': countries,
			'glide': _clean(fields.get('glide'), 40),
			'url': fields.get('url_alias') or fields.get('url'),
			'from_date': _iso_datetime(dates.get('event')),
			'is_current': fields.get('status') in ('alert', 'current'),
			'source_modified_at': _iso_datetime(dates.get('changed')),
		})
	return events


def fetch_reliefweb(appname):
	response = get(RELIEFWEB_DISASTERS_URL, params={'appname': appname}, method='POST', json=reliefweb_query())
	try:
		data = response.json()
	except ValueError as e:
		raise FeedError(f'ReliefWeb: not JSON ({e})') from None
	return parse_reliefweb(data)
