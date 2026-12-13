"""GO panels and the setup rail on the ops room. They read the cache only."""
from datetime import datetime, timedelta

import pytest

from SIMS_Portal import db
from SIMS_Portal.go.client import normalise_documents, normalise_event
from SIMS_Portal.go.sync import store_snapshot
from SIMS_Portal.models import EmergencySetupStep, GoEventCache
from tests.go_fakes import NoGo, fixture
from tests.seed import MEMBER_ID


@pytest.fixture(autouse=True)
def no_go(app):
	app.extensions['go_session'] = NoGo()
	yield
	app.extensions.pop('go_session', None)


def cache_event_1(**overrides):
	raw = dict(fixture('event_detail.json'), id=1)
	event = normalise_event(raw)
	docs = normalise_documents(dict(event, id=7421), fixture('appeal_documents.json')['results'], fixture('situation_reports.json')['results'])
	row = store_snapshot(1, event, docs, now=datetime.utcnow())
	for key, value in overrides.items():
		setattr(row, key, value)
	db.session.commit()
	return row


def test_panels_show_cached_figures_and_documents(member_client):
	cache_event_1()
	page = member_client.get('/emergency/1').get_data(as_text=True)
	assert 'Situational data' in page and 'GO documents' in page
	assert 'districts flooded' in page and '150,000' in page and 'Orange' in page
	assert 'MDRTS001' in page and '40%' in page and '750K' in page
	assert 'Operations update 1' in page and 'situation report 2' in page and 'Another event entirely' not in page
	assert 'From IFRC GO, checked' in page


def test_pending_and_failing_states(member_client):
	page = member_client.get('/emergency/1').get_data(as_text=True)
	assert 'GO data has not been fetched yet' in page
	db.session.add(GoEventCache(go_event_id=1, last_error='IFRC GO answered 503.', failures=2))
	db.session.commit()
	assert 'IFRC GO answered 503.' in member_client.get('/emergency/1').get_data(as_text=True)


def test_stale_and_errored_snapshot_is_flagged(member_client):
	cache_event_1(checked_at=datetime.utcnow() - timedelta(hours=8), last_error='IFRC GO answered 502.')
	page = member_client.get('/emergency/1').get_data(as_text=True)
	assert 'may be out of date' in page and 'more than six hours ago' in page


def test_no_panel_without_a_go_id(member_client):
	from SIMS_Portal.models import Emergency
	db.session.get(Emergency, 1).emergency_go_id = None
	db.session.commit()
	assert 'Situational data' not in member_client.get('/emergency/1').get_data(as_text=True)


def test_go_turned_off(member_client, app):
	original = app.config['GO_API_BASE_URL']
	app.config['GO_API_BASE_URL'] = ''
	try:
		assert 'GO is not connected on this Portal' in member_client.get('/emergency/1').get_data(as_text=True)
	finally:
		app.config['GO_API_BASE_URL'] = original


def test_setup_rail_shows_failed_steps_to_those_who_can_fix_them(app, admin_client):
	from tests.conftest import _login
	member_client = _login(app.test_client(), MEMBER_ID)
	db.session.add(EmergencySetupStep(emergency_id=1, step='slack', status='failed', detail='x', started_by=None))
	db.session.commit()
	page = admin_client.get('/emergency/1').get_data(as_text=True)
	assert 'Workspace setup' in page and '1 step failed' in page and '/emergency/1/setup' in page
	assert '/emergency/1/setup' not in member_client.get('/emergency/1').get_data(as_text=True)


def test_setup_rail_for_the_member_who_activated(member_client):
	db.session.add(EmergencySetupStep(emergency_id=1, step='github', status='running', started_by=MEMBER_ID))
	db.session.commit()
	assert 'Still setting up' in member_client.get('/emergency/1').get_data(as_text=True)
