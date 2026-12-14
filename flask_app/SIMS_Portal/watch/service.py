"""
Watch board logic: store feed events, poll with backoff, match, notify, digest.

Events are keyed by (source, source_id), so every poll updates the same row: a GDACS
event keeps its row through all its episodes, and an older episode never overwrites a
newer one. A ReliefWeb disaster with the same GLIDE number as a GDACS event is folded
into it (kept as a link), so the board shows one row per hazard.

Notifications: a member hears about a GDACS event when it is Orange or Red, one of
their watch rules matches it, and they have not yet been told about this level or a
higher one (WatchNotice). So an event that goes Orange, then Red, notifies twice;
staying Red, or dropping back, notifies no more. Rules only catch levels reached after
the rule was made, so following a region doesn't replay its past alerts.
"""
import os
from datetime import datetime, timedelta

from flask import current_app
from sqlalchemy import func, or_

from SIMS_Portal import db
from SIMS_Portal.models import Emergency, NationalSociety, User
from SIMS_Portal.notifications import KIND_LABELS, Message, message, notify
from SIMS_Portal.watch import feeds
from SIMS_Portal.watch.models import WatchEvent, WatchNotice, WatchRule, WatchSource
from SIMS_Portal.watch.regions import (
	ALERT_LEVELS, HAZARD_GO_TYPES, HAZARDS, NOTIFY_LEVELS, RANK, REGION_COUNTRIES, REGIONS, hazard_label, region_of,
)

RULE_KINDS = ('hazard', 'region', 'country')
# backoff after a failed poll: 30 min, 1 h, 2 h ... at most 6 h between tries
BACKOFF_BASE = timedelta(minutes=30)
BACKOFF_MAX = timedelta(hours=6)
NOTIFY_LOOKBACK = timedelta(days=7)

_UPDATABLE = ('hazard', 'name', 'alert_level', 'alert_score', 'episode_id', 'population', 'population_text',
              'severity_text', 'glide', 'url', 'latitude', 'longitude', 'from_date', 'to_date', 'is_current',
              'source_modified_at')


def utcnow():
	return datetime.utcnow()


# --- storing events ---------------------------------------------------------------

def _set_countries(event, countries):
	event.countries = countries
	event.iso3s = [c['iso3'] for c in countries]


def _fold_reliefweb_into(gdacs_event):
	"""A ReliefWeb row with the GDACS event's GLIDE becomes a link on the GDACS row."""
	if not gdacs_event.glide:
		return
	for rw in db.session.query(WatchEvent).filter(WatchEvent.source == 'reliefweb', WatchEvent.glide == gdacs_event.glide):
		gdacs_event.links = {**(gdacs_event.links or {}), 'reliefweb': rw.url}
		if rw.emergency_id and not gdacs_event.emergency_id:
			gdacs_event.emergency_id = rw.emergency_id
		db.session.delete(rw)


def upsert_events(events, now=None, complete_countries=True):
	"""
	Store parsed events. New GDACS events are kept only at Orange or Red; known ones are
	updated at any level (so downgrades show). `complete_countries=False` (the RSS feed,
	which names one country) only fills in countries for an event that has none.
	Returns (created, level_changed): lists of WatchEvent.
	"""
	now = now or utcnow()
	created, changed = [], []
	for data in events:
		source, source_id = data['source'], data['source_id']
		if source == 'reliefweb' and data.get('glide'):
			twin = db.session.query(WatchEvent).filter_by(source='gdacs', glide=data['glide']).first()
			if twin is not None:
				twin.links = {**(twin.links or {}), 'reliefweb': data.get('url')}
				twin.last_seen_at = now
				continue
		event = db.session.query(WatchEvent).filter_by(source=source, source_id=source_id).first()
		if event is None:
			if source == 'gdacs' and data.get('alert_level') not in NOTIFY_LEVELS:
				continue
			event = WatchEvent(source=source, source_id=source_id, first_seen_at=now, level_changed_at=now,
			                   countries=[], iso3s=[], links={})
			db.session.add(event)
			created.append(event)
		elif (data.get('source_modified_at') and event.source_modified_at
		      and data['source_modified_at'] < event.source_modified_at):
			# an older copy (the other GDACS feed lags behind): keep what we have,
			# but take what only this feed carries
			for field in ('population', 'population_text'):
				if data.get(field) and not getattr(event, field):
					setattr(event, field, data[field])
			event.last_seen_at = now
			continue

		old_level = event.alert_level
		for field in _UPDATABLE:
			if field in data and data[field] is not None:
				setattr(event, field, data[field])
		if data.get('countries') and (complete_countries or not event.iso3s):
			_set_countries(event, data['countries'])
		event.last_seen_at = now
		if event not in created and event.alert_level != old_level:
			event.level_changed_at = now
			changed.append(event)
		if source == 'gdacs':
			db.session.flush()
			_fold_reliefweb_into(event)
	db.session.commit()
	return created, changed


# --- polling, with backoff -----------------------------------------------------------

def _source_state(name):
	state = db.session.get(WatchSource, name)
	if state is None:
		state = WatchSource(source=name, failures=0)
		db.session.add(state)
	return state


def _poll_gdacs(now):
	"""Both GDACS feeds. The event list is required; the RSS (population, downgrades) is a bonus."""
	listed = feeds.fetch_gdacs_event_list(today=now.date())
	upsert_events(listed, now)
	note = None
	try:
		upsert_events(feeds.fetch_gdacs_rss(), now, complete_countries=False)
	except feeds.FeedError as e:
		note = f'RSS skipped: {e}'
		current_app.logger.warning(f'GDACS RSS could not be read: {e}')
	return len(listed), note


def _poll_reliefweb(now):
	events = feeds.fetch_reliefweb(_reliefweb_appname())
	upsert_events(events, now)
	return len(events), None


def _reliefweb_appname():
	return current_app.config.get('RELIEFWEB_APPNAME') or os.environ.get('RELIEFWEB_APPNAME') or None


POLLERS = {'gdacs': _poll_gdacs, 'reliefweb': _poll_reliefweb}


def poll_source(name, now=None, force=False):
	"""Poll one feed unless it is backing off. Returns 'ok', 'skipped' or 'failed'."""
	now = now or utcnow()
	state = _source_state(name)
	if not force and state.next_attempt_at and state.next_attempt_at > now:
		db.session.commit()
		return 'skipped'
	state.last_attempt_at = now
	db.session.commit()
	try:
		seen, note = POLLERS[name](now)
	except Exception as e:  # feed down, bad data, bug: back off and say why
		db.session.rollback()
		state = _source_state(name)
		state.failures = (state.failures or 0) + 1
		state.next_attempt_at = now + min(BACKOFF_MAX, BACKOFF_BASE * (2 ** (state.failures - 1)))
		state.last_error = f'{type(e).__name__}: {e}'[:2000]
		db.session.commit()
		current_app.logger.warning(f'Watch feed {name} failed ({state.failures} in a row): {e}')
		return 'failed'
	state = _source_state(name)
	state.failures, state.next_attempt_at, state.last_error = 0, None, note
	state.last_success_at, state.events_seen = now, seen
	db.session.commit()
	return 'ok'


def refresh_watch(now=None):
	"""The scheduled job: poll the feeds, then notify followers. Raises if a feed failed,
	so the run shows as failed on the Scheduled Jobs page."""
	now = now or utcnow()
	results = {'gdacs': poll_source('gdacs', now)}
	if _reliefweb_appname():
		results['reliefweb'] = poll_source('reliefweb', now)
	sent = notify_followers(now)
	failed = [name for name, result in results.items() if result == 'failed']
	if failed:
		raise RuntimeError(f'Watch feeds failed: {", ".join(failed)} (backing off; see watch_source)')
	return {'results': results, 'notified': sent}


# --- rules and notifications ----------------------------------------------------------

def rule_label(kind, value):
	if kind == 'hazard':
		return hazard_label(value)
	if kind == 'region':
		return REGIONS.get(value, value)
	ns = db.session.query(NationalSociety.country_name).filter(NationalSociety.iso3 == value).first()
	return ns[0] if ns else value


def valid_rule(kind, value):
	if kind == 'hazard':
		return value in HAZARDS and value != 'OT'
	if kind == 'region':
		return value in REGIONS
	if kind == 'country':
		return len(value) == 3 and value.isalpha()
	return False


def rule_matches(rule, event):
	if rule.kind == 'hazard':
		return event.hazard == rule.value
	if rule.kind == 'country':
		return rule.value in (event.iso3s or [])
	if rule.kind == 'region':
		return bool(REGION_COUNTRIES.get(rule.value, frozenset()) & set(event.iso3s or []))
	return False


def _countries_text(event, limit=4):
	names = [c.get('name') or c.get('iso3') for c in (event.countries or [])]
	if len(names) > limit:
		return ', '.join(names[:limit]) + f' and {len(names) - limit} more'
	return ', '.join(names)


def _root_url():
	return (current_app.config.get('ROOT_URL') or '').rstrip('/')


def notify_followers(now=None):
	"""Notify members whose rules match Orange/Red GDACS events, once per level. Returns the count."""
	now = now or utcnow()
	rules = (db.session.query(WatchRule).join(User, User.id == WatchRule.user_id)
	         .filter(User.status == 'Active').all())
	if not rules:
		return 0
	events = (db.session.query(WatchEvent)
	          .filter(WatchEvent.source == 'gdacs', WatchEvent.alert_level.in_(NOTIFY_LEVELS),
	                  WatchEvent.level_changed_at >= now - NOTIFY_LOOKBACK).all())
	sent = 0
	for event in events:
		followers = {}
		for rule in rules:
			if rule_matches(rule, event) and (rule.created_at or now) <= event.level_changed_at:
				followers.setdefault(rule.user_id, []).append(rule)
		for user_id, matched in followers.items():
			notice = db.session.query(WatchNotice).filter_by(event_id=event.id, user_id=user_id).first()
			if notice is not None and RANK[notice.alert_level] >= RANK[event.alert_level]:
				continue
			if notice is None:
				notice = WatchNotice(event_id=event.id, user_id=user_id, alert_level=event.alert_level, notified_at=now)
				db.session.add(notice)
			else:
				notice.alert_level, notice.notified_at = event.alert_level, now
			db.session.commit()
			notify(user_id, 'watch_alert', idempotency_key=f'watch:{event.id}:{event.alert_level}:{user_id}',
			       event_id=event.id, name=event.name, level=event.alert_level, hazard=hazard_label(event.hazard),
			       countries=_countries_text(event), population=event.population, severity=event.severity_text,
			       source_url=event.url, because=sorted({rule_label(r.kind, r.value) for r in matched}))
			sent += 1
	return sent


@message('watch_alert')
def _watch_alert(user, event_id, name, level, hazard, countries, population=None, severity=None,
                 source_url=None, because=()):
	where = f' ({countries})' if countries else ''
	lines = [f'*{level} alert* from GDACS: {name}{where}.']
	if severity:
		lines.append(severity + '.')
	if population:
		lines.append(f'About {population:,} people exposed.')
	if because:
		lines.append(f'You follow {", ".join(because)}.')
	board = f'{_root_url()}/watch#watch-event-{event_id}'
	lines.append(f'<{board}|Open the watch board> to see matching national societies and start a response.')
	if source_url:
		lines.append(f'<{source_url}|GDACS report>')
	return Message(f'{level} {hazard.lower()} alert: {name}{where}', ' '.join(lines))


# --- the admins' digest --------------------------------------------------------------

def digest_events(since):
	"""Orange and Red events first seen, or whose level changed, since `since` (highest first)."""
	return (db.session.query(WatchEvent)
	        .filter(WatchEvent.alert_level.in_(NOTIFY_LEVELS),
	                or_(WatchEvent.first_seen_at >= since, WatchEvent.level_changed_at >= since))
	        .order_by(WatchEvent.alert_score.desc().nullslast(), WatchEvent.level_changed_at.desc()).all())


def send_watch_digest(now=None):
	"""Daily: tell each active admin what reached Orange or Red in the last day (nothing if quiet)."""
	now = now or utcnow()
	events = digest_events(now - timedelta(days=1))
	if not events:
		return 0
	items = [{'id': e.id, 'name': e.name, 'level': e.alert_level, 'countries': _countries_text(e, 3),
	          'new': e.first_seen_at >= now - timedelta(days=1)} for e in events[:20]]
	admins = db.session.query(User.id).filter(User.is_admin == True, User.status == 'Active').all()  # noqa: E712
	for (admin_id,) in admins:
		notify(admin_id, 'watch_digest', idempotency_key=f'watch_digest:{now:%Y-%m-%d}:{admin_id}',
		       events=items, total=len(events))
	return len(admins)


@message('watch_digest')
def _watch_digest(user, events, total):
	lines = [f'*Watch board, last 24 hours:* {total} Orange or Red {"alert" if total == 1 else "alerts"}.']
	for e in events:
		lines.append(f'• {e["level"]}: {e["name"]}' + (f' ({e["countries"]})' if e.get('countries') else '')
		             + (' (new)' if e.get('new') else ''))
	if total > len(events):
		lines.append(f'…and {total - len(events)} more.')
	lines.append(f'<{_root_url()}/watch|Open the watch board>')
	return Message(f'Watch board: {total} Orange or Red {"alert" if total == 1 else "alerts"} in the last day', '\n'.join(lines))


# for the notification settings page (every kind needs an entry)
KIND_LABELS.update({
	'watch_alert': ('Watch board alerts', 'When a GDACS event matching a hazard, region or country you follow reaches Orange or Red.'),
	'watch_digest': ('Watch board digest (admins)', 'A daily summary of Orange and Red alerts from the last 24 hours.'),
})


# --- matching for the page -------------------------------------------------------------

def can_start_response(user):
	"""Who sees "Start a response": the same rule as the activation wizard (admins and
	regional focal points)."""
	from SIMS_Portal.permissions import can_activate_emergency
	return can_activate_emergency(user)


def start_response_url(event):
	if event.source == 'gdacs':
		return f'/emergency/activate?gdacs={event.source_id}'
	return None


def link_emergency(source, source_id, emergency_id):
	"""For the activation wizard: record that an emergency was started for this event."""
	event = db.session.query(WatchEvent).filter_by(source=source, source_id=str(source_id)).first()
	if event is not None:
		event.emergency_id = emergency_id
		db.session.commit()
	return event


def national_societies_by_iso3(iso3s):
	if not iso3s:
		return {}
	rows = db.session.query(NationalSociety).filter(NationalSociety.iso3.in_(sorted(set(iso3s)))).order_by(NationalSociety.ns_name).all()
	out = {}
	for ns in rows:
		out.setdefault(ns.iso3, []).append(ns)
	return out


def _emergency_rows(include_removed):
	query = (db.session.query(Emergency.id, Emergency.emergency_name, Emergency.emergency_status, Emergency.emergency_glide,
	                          Emergency.emergency_type_id, Emergency.created_at, NationalSociety.iso3)
	         .outerjoin(NationalSociety, NationalSociety.ns_go_id == Emergency.emergency_location_id))
	if not include_removed:
		query = query.filter(Emergency.emergency_status != 'Removed')
	return query.all()


def match_emergencies(events, include_removed=False):
	"""{event id: [(row, 'linked' | 'possible')]}: SIMS emergencies for each event.
	Linked: the wizard recorded it, or the GLIDE numbers agree. Possible: same country,
	a compatible type, and activated from a week before the event to 60 days after it."""
	rows = _emergency_rows(include_removed)
	out = {}
	for event in events:
		found = []
		types = HAZARD_GO_TYPES.get(event.hazard)
		start = (event.from_date or event.first_seen_at) - timedelta(days=7)
		end = max(filter(None, (event.to_date, event.from_date, event.first_seen_at))) + timedelta(days=60)
		for row in rows:
			if row.id == event.emergency_id or (event.glide and row.emergency_glide and row.emergency_glide.strip() == event.glide):
				found.append((row, 'linked'))
			elif (row.iso3 and row.iso3 in (event.iso3s or []) and row.created_at and start <= row.created_at <= end
			      and (not types or row.emergency_type_id is None or row.emergency_type_id in types)):
				found.append((row, 'possible'))
		found.sort(key=lambda m: (m[1] != 'linked', -(m[0].created_at or datetime.min).timestamp()))
		out[event.id] = found
	return out


# --- the page's query -------------------------------------------------------------------

LEVEL_FILTERS = {'red': ('Red',), 'orange': ('Orange', 'Red'), 'all': None}
WINDOWS = (7, 30, 90)


def board_events(hazard=None, region=None, level='orange', days=30, q=None, now=None):
	now = now or utcnow()
	recency = func.coalesce(WatchEvent.source_modified_at, WatchEvent.last_seen_at)
	query = db.session.query(WatchEvent).filter(recency >= now - timedelta(days=days))
	if q:
		like = f'%{q}%'
		query = query.filter(or_(WatchEvent.name.ilike(like), func.cast(WatchEvent.countries, db.Text).ilike(like),
		                         WatchEvent.glide.ilike(like), WatchEvent.source_id.ilike(like)))
	if hazard:
		query = query.filter(WatchEvent.hazard == hazard)
	if region in REGION_COUNTRIES:
		query = query.filter(WatchEvent.iso3s.overlap(sorted(REGION_COUNTRIES[region])))
	levels = LEVEL_FILTERS.get(level, LEVEL_FILTERS['orange'])
	if levels:
		matching = WatchEvent.alert_level.in_(levels)
		if level != 'red':
			# ReliefWeb has no GDACS colour, but it only lists disasters its editors flagged
			# (alert or current), so they belong in the default view; "Red only" stays GDACS Red
			matching = or_(matching, (WatchEvent.source == 'reliefweb') & WatchEvent.alert_level.is_(None))
		query = query.filter(matching)
	return query.order_by(recency.desc(), WatchEvent.id.desc()).all()


def group_by_level(events):
	"""[(level or None, [events])], Red first; ReliefWeb events (no level) last."""
	groups = {}
	for e in events:
		groups.setdefault(e.alert_level, []).append(e)
	order = list(reversed(ALERT_LEVELS)) + [None]
	return [(level, groups[level]) for level in order if level in groups]


def regions_of(event):
	return sorted({r for r in (region_of(i) for i in (event.iso3s or [])) if r})


def source_status():
	return {s.source: s for s in db.session.query(WatchSource).all()}
