"""The GO sync: cache table, conditional requests, backoff, scheduling."""
from datetime import datetime, timedelta

import pytest

from SIMS_Portal import db
from SIMS_Portal.go import sync
from SIMS_Portal.go.client import clear_search_cache
from SIMS_Portal.models import Emergency, GoEventCache
from SIMS_Portal.scheduler import JOB_DESCRIPTIONS, JOBS
from tests.go_fakes import FakeGo, fixture, go_down, standard_go

NOW = datetime(2026, 12, 13, 12, 0)


@pytest.fixture
def go(app):
	fake = standard_go()
	app.extensions['go_session'] = fake
	clear_search_cache()
	yield fake
	app.extensions.pop('go_session', None)


def test_first_sync_stores_event_and_documents(go):
	assert sync.sync_event(7421, now=NOW) == 'updated'
	row = sync.get_cache(7421)
	assert row.event['name'].startswith('TST: Flood') and row.event['field_reports_count'] == 2
	assert row.etag == '"v1"' and row.last_modified.startswith('Sun')
	assert row.fetched_at == row.checked_at == NOW and row.failures == 0
	assert len(row.documents) == 4
	appeal_call = next(c for c in go.calls if c['path'] == 'appeal_document/')
	assert appeal_call['params']['appeal'] == 9001
	assert 'If-None-Match' not in go.calls[0]['headers']


def test_recent_check_is_skipped_then_conditional(app, go):
	sync.sync_event(7421, now=NOW)
	assert sync.sync_event(7421, now=NOW + timedelta(minutes=5)) == 'skipped'
	go.routes['event/7421/'] = [FakeGo().add('x', status=304).routes['x'][0]]
	later = NOW + timedelta(minutes=app.config['GO_SYNC_MIN_INTERVAL_MINUTES'] + 1)
	assert sync.sync_event(7421, now=later) == 'not-modified'
	assert go.calls[-1]['headers']['If-None-Match'] == '"v1"'
	row = sync.get_cache(7421)
	assert row.checked_at == later and row.fetched_at == NOW and len(row.documents) == 4


def test_failure_keeps_snapshot_and_backs_off(app, go):
	sync.sync_event(7421, now=NOW)
	app.extensions['go_session'] = go_down()
	later = NOW + timedelta(hours=2)
	assert sync.sync_event(7421, now=later) == 'failed'
	row = sync.get_cache(7421)
	assert row.failures == 1 and 'Could not reach' in row.last_error
	assert row.next_attempt_at == later + timedelta(minutes=15)
	assert row.event['name'].startswith('TST')  # last good snapshot kept
	assert sync.sync_event(7421, now=later + timedelta(minutes=10)) == 'skipped'
	assert sync.sync_event(7421, now=later + timedelta(minutes=16)) == 'failed'
	assert sync.get_cache(7421).failures == 2
	assert sync.get_cache(7421).next_attempt_at == later + timedelta(minutes=16 + 30)
	app.extensions['go_session'] = standard_go()
	assert sync.sync_event(7421, now=later + timedelta(hours=3)) == 'updated'
	row = sync.get_cache(7421)
	assert row.failures == 0 and row.last_error is None and row.next_attempt_at is None


def test_backoff_schedule():
	assert [sync.backoff_minutes(n) for n in (1, 2, 3, 4)] == [15, 30, 60, 120]
	assert sync.backoff_minutes(20) == 24 * 60
	assert sync.backoff_minutes(1, retry_after_seconds=3600) == 60


def test_unknown_event_is_recorded(go):
	assert sync.sync_event(5, now=NOW) == 'failed'
	row = sync.get_cache(5)
	assert row.last_error == 'GO has no event with this id.' and row.event == {}


def test_disabled_without_base_url(app):
	original = app.config['GO_API_BASE_URL']
	app.config['GO_API_BASE_URL'] = ''
	try:
		assert sync.sync_event(7421) == 'disabled'
		assert sync.sync_all() == {'disabled': 1}
		assert sync.go_panel(db.session.get(Emergency, 1))['state'] == 'disabled'
	finally:
		app.config['GO_API_BASE_URL'] = original


def test_sync_all_covers_active_linked_emergencies(go):
	db.session.add_all([
		Emergency(emergency_name='Fictionland River Floods', emergency_status='Active', emergency_go_id=7421, emergency_location_id=1, emergency_type_id=1),
		Emergency(emergency_name='Old closed one', emergency_status='Closed', emergency_go_id=7400, emergency_location_id=1, emergency_type_id=1),
	])
	db.session.commit()
	assert sync.linked_go_event_ids() == [1, 7421]
	outcomes = sync.sync_all(now=NOW)
	assert outcomes == {'failed': 1, 'updated': 1}  # seeded GO id 1 is not in the fixtures
	assert GoEventCache.query.filter_by(go_event_id=7400).first() is None


def test_sync_all_raises_when_go_is_down_for_everything(app):
	app.extensions['go_session'] = go_down()
	try:
		with pytest.raises(RuntimeError, match='failed for all'):
			sync.sync_all(now=NOW)
	finally:
		app.extensions.pop('go_session', None)


def test_sync_job_and_schedule(go):
	from SIMS_Portal.jobs import enqueue
	job = enqueue('sync_go_event', go_event_id=7421, force=True)
	assert job.status == 'succeeded' and job.result == {'go_event_id': 7421, 'outcome': 'updated'}
	assert 'run_go_sync' in {name for name, _, _ in JOBS} and 'run_go_sync' in JOB_DESCRIPTIONS


def test_go_panel_reads_the_cache_only(app):
	app.extensions['go_session'] = __import__('tests.go_fakes', fromlist=['NoGo']).NoGo()
	try:
		emergency = Emergency(emergency_name='x', emergency_go_id=7421)
		assert sync.go_panel(emergency)['state'] == 'pending'
		from SIMS_Portal.go.client import normalise_event
		sync.store_snapshot(7421, normalise_event(fixture('event_detail.json')), [], now=NOW)
		db.session.commit()
		panel = sync.go_panel(emergency, now=NOW + timedelta(hours=7))
		assert panel['state'] == 'ok' and panel['stale']
		labels = [f['label'] for f in panel['figures']]
		assert labels[:3] == ['IFRC severity', 'People affected', 'Field reports'] and 'districts flooded' in labels
		assert panel['appeals'][0]['coverage'] == 40 and panel['appeals'][0]['requested_label'] == '750K'
		assert sync.go_panel(Emergency(emergency_name='y'))['state'] == 'none'
	finally:
		app.extensions.pop('go_session', None)
