"""
Keep linked emergencies' GO data in go_event_cache.

- sync_event(go_event_id): fetch event/<id>/ (conditional with ETag / If-Modified-Since
  when GO gave them last time), then its appeal documents and situation reports, and
  store the normalised snapshot. A failure keeps the last snapshot, counts the failure
  and backs off (15 min, 30, 1 h, ... up to 24 h, or GO's Retry-After) before trying
  that event again.
- run_go_sync(): the hourly scheduled job; syncs every Active emergency with a GO id.
- `sync_go_event` job: the same for one event, enqueued when the wizard creates an
  emergency (so the panels fill within a minute).
- go_panel(emergency): what the ops room panels show, from the cache only.
"""
from datetime import timedelta

from flask import current_app

from SIMS_Portal import db
from SIMS_Portal.go.client import GoClient, GoNotFound, GoUnavailable, go_enabled, normalise_documents, normalise_event
from SIMS_Portal.jobs import task, utcnow
from SIMS_Portal.models import Emergency, GoEventCache

BACKOFF_BASE_MINUTES = 15
BACKOFF_MAX_MINUTES = 24 * 60
STALE_AFTER = timedelta(hours=6)


def backoff_minutes(failures, retry_after_seconds=None):
	"""Wait after `failures` consecutive failures: 15, 30, 60 ... minutes, at most a day."""
	minutes = min(BACKOFF_MAX_MINUTES, BACKOFF_BASE_MINUTES * (2 ** max(0, failures - 1)))
	if retry_after_seconds:
		minutes = max(minutes, retry_after_seconds / 60)
	return minutes


def get_cache(go_event_id):
	return GoEventCache.query.filter_by(go_event_id=int(go_event_id)).first()


def store_snapshot(go_event_id, event, documents=None, etag=None, last_modified=None, now=None):
	"""Save a normalised event (and documents) as the cached snapshot; returns the row."""
	now = now or utcnow()
	row = get_cache(go_event_id)
	if row is None:
		row = GoEventCache(go_event_id=int(go_event_id))
		db.session.add(row)
	row.event = event
	if documents is not None:
		row.documents = documents
	row.etag, row.last_modified = etag, last_modified
	row.fetched_at = row.checked_at = now
	row.failures, row.last_error, row.next_attempt_at = 0, None, None
	return row


def sync_event(go_event_id, force=False, client=None, now=None):
	"""
	Refresh one event's cache row. Returns 'updated', 'not-modified', 'skipped'
	(fresh enough, or backing off), 'disabled' or 'failed'. Never raises for GO trouble.
	"""
	if not go_enabled():
		return 'disabled'
	now = now or utcnow()
	row = get_cache(go_event_id)
	if row is not None and not force:
		if row.next_attempt_at and row.next_attempt_at > now:
			return 'skipped'
		min_interval = timedelta(minutes=current_app.config.get('GO_SYNC_MIN_INTERVAL_MINUTES', 30))
		if row.checked_at and now - row.checked_at < min_interval:
			return 'skipped'
	try:
		client = client or GoClient.from_config()
		conditional = row is not None and row.event and not force
		response = client.event_response(
			go_event_id,
			etag=row.etag if conditional else None,
			last_modified=row.last_modified if conditional else None,
		)
		if response.not_modified:
			row.checked_at = now
			row.failures, row.last_error, row.next_attempt_at = 0, None, None
			row.etag, row.last_modified = response.etag, response.last_modified
			db.session.commit()
			return 'not-modified'
		event = normalise_event(response.data)
		appeal_ids = [a['id'] for a in event['appeals'] if a.get('id')]
		appeal_docs = client.appeal_documents(appeal_ids) if appeal_ids else []
		try:
			sitreps = client.situation_reports(go_event_id)
		except GoUnavailable as e:
			# situation reports are a nice-to-have; some GO setups need a token for them
			current_app.logger.info(f'GO situation reports for event {go_event_id} unavailable: {e}')
			sitreps = []
		documents = normalise_documents(event, appeal_docs, sitreps)
		store_snapshot(go_event_id, event, documents, response.etag, response.last_modified, now)
		db.session.commit()
		return 'updated'
	except GoUnavailable as e:
		db.session.rollback()
		row = get_cache(go_event_id)
		if row is None:
			row = GoEventCache(go_event_id=int(go_event_id))
			db.session.add(row)
		row.failures = (row.failures or 0) + 1
		row.last_error = ('GO has no event with this id.' if isinstance(e, GoNotFound) else str(e))[:2000]
		row.next_attempt_at = now + timedelta(minutes=backoff_minutes(row.failures, e.retry_after))
		db.session.commit()
		current_app.logger.warning(f'GO sync for event {go_event_id} failed ({row.failures} in a row): {e}')
		return 'failed'


def linked_go_event_ids():
	"""GO ids of Active emergencies (each once)."""
	rows = db.session.query(Emergency.emergency_go_id).filter(
		Emergency.emergency_status == 'Active', Emergency.emergency_go_id.isnot(None), Emergency.emergency_go_id > 0,
	).distinct().all()
	return sorted({r[0] for r in rows})


def sync_all(client=None, now=None):
	"""Sync every linked event; returns {outcome: count}. Raises if GO failed for all of them."""
	outcomes = {}
	if not go_enabled():
		return {'disabled': 1}
	ids = linked_go_event_ids()
	for go_id in ids:
		outcome = sync_event(go_id, client=client, now=now)
		outcomes[outcome] = outcomes.get(outcome, 0) + 1
	attempted = sum(n for k, n in outcomes.items() if k != 'skipped')
	if attempted and outcomes.get('failed') == attempted:
		raise RuntimeError(f'IFRC GO sync failed for all {attempted} events it tried.')
	return outcomes


def run_go_sync():
	"""Scheduled job (scheduler.JOBS): refresh GO data for active emergencies."""
	outcomes = sync_all()
	current_app.logger.info(f'GO sync: {outcomes}')


@task('sync_go_event', max_attempts=3, timeout=120, backoff_base=60)
def sync_go_event(go_event_id, force=False):
	return {'go_event_id': go_event_id, 'outcome': sync_event(go_event_id, force=force)}


# --- what the ops room shows ----------------------------------------------------------------

def _amount(value):
	if value is None:
		return None
	for size, suffix in ((1_000_000_000, 'B'), (1_000_000, 'M'), (1_000, 'K')):
		if abs(value) >= size:
			return f'{value / size:.1f}'.rstrip('0').rstrip('.') + suffix
	return f'{value:,.0f}'


def go_panel(emergency, now=None):
	"""
	The GO panels' data for an emergency, from the cache only (never calls GO):
	{'state': 'none'|'disabled'|'pending'|'ok', 'figures', 'documents', 'appeals', ...}.
	"""
	go_id = getattr(emergency, 'emergency_go_id', None)
	if not go_id:
		return {'state': 'none'}
	if not go_enabled():
		return {'state': 'disabled', 'go_id': go_id}
	row = get_cache(go_id)
	if row is None or not row.event:
		return {'state': 'pending', 'go_id': go_id, 'error': row.last_error if row else None}
	now = now or utcnow()
	event = row.event
	figures = []
	if event.get('severity'):
		figures.append({'label': 'IFRC severity', 'value': event['severity'], 'source': 'GO'})
	if event.get('num_affected'):
		figures.append({'label': 'People affected', 'value': f"{event['num_affected']:,}", 'source': 'GO'})
	figures.append({'label': 'Field reports', 'value': str(event.get('field_reports_count') or 0),
	                'source': ('latest ' + event['field_reports_latest']) if event.get('field_reports_latest') else 'GO'})
	for k in event.get('key_figures') or []:
		figures.append({'label': k.get('label'), 'value': k.get('number'), 'source': k.get('source')})
	appeals = []
	for a in event.get('appeals') or []:
		requested, funded = a.get('amount_requested'), a.get('amount_funded')
		coverage = round(funded * 100 / requested) if requested and funded is not None else None
		appeals.append({**a, 'requested_label': _amount(requested), 'funded_label': _amount(funded), 'coverage': coverage})
	checked = row.checked_at or row.fetched_at
	return {
		'state': 'ok',
		'go_id': go_id,
		'event': event,
		'figures': figures,
		'appeals': appeals,
		'documents': row.documents or [],
		'checked_at': checked,
		'stale': bool(checked and now - checked > STALE_AFTER),
		'error': row.last_error,
	}


def init_go(app):
	app.add_template_global(go_panel, 'go_panel')
