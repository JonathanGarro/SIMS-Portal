"""The watch board: GDACS/ReliefWeb parsing from recorded fixtures, dedupe, backoff,
notify-once semantics, the digest, the page and its permissions. No network."""
import json
import pathlib
from datetime import datetime, timedelta

import pytest
import requests

from SIMS_Portal import db
from SIMS_Portal.models import Emergency, EmergencyType, Job, NotificationLog, User
from SIMS_Portal.notifications import MESSAGES
from SIMS_Portal.watch import feeds, service
from SIMS_Portal.watch.models import WatchEvent, WatchNotice, WatchRule, WatchSource
from tests.seed import ADMIN_ID, MEMBER_ID

FIXTURES = pathlib.Path(__file__).parent / 'fixtures' / 'watch'
NOW = datetime(2026, 12, 12, 18, 0)


def _fixture(name):
	return (FIXTURES / name).read_bytes()


class FakeResponse:
	def __init__(self, status=200, body=b'', headers=None):
		self.status_code, self.content, self.headers = status, body, headers or {}

	def json(self):
		return json.loads(self.content)


class FakeHTTP:
	"""Stands in for requests.request; answers by URL from the recorded fixtures."""

	def __init__(self, responses=None):
		self.calls = []
		self.responses = responses or {
			feeds.GDACS_EVENT_LIST_URL: [FakeResponse(body=_fixture('gdacs_events.json'))],
			feeds.GDACS_RSS_URL: [FakeResponse(body=_fixture('gdacs_rss.xml'))],
			feeds.RELIEFWEB_DISASTERS_URL: [FakeResponse(body=_fixture('reliefweb_disasters.json'))],
		}

	def __call__(self, method, url, params=None, json=None, timeout=None, headers=None):
		self.calls.append((method, url, params))
		queue = self.responses[url]
		answer = queue.pop(0) if len(queue) > 1 else queue[0]
		if isinstance(answer, Exception):
			raise answer
		return answer


@pytest.fixture
def http(monkeypatch):
	fake = FakeHTTP()
	monkeypatch.setattr(feeds.requests, 'request', fake)
	monkeypatch.setattr(feeds, 'sleep', lambda s: None)
	monkeypatch.setattr(service, 'utcnow', lambda: NOW)
	return fake


def _events():
	db.session.expire_all()
	return {e.source_id: e for e in db.session.query(WatchEvent)}


def _follow(user_id, kind, value, created_at=NOW - timedelta(days=30)):
	rule = WatchRule(user_id=user_id, kind=kind, value=value, created_at=created_at)
	db.session.add(rule)
	db.session.commit()
	return rule


def _watch_jobs():
	return db.session.query(Job).filter(Job.name == 'deliver_notification',
	                                    Job.payload['kind'].astext.in_(('watch_alert', 'watch_digest'))).all()


# --- parsing --------------------------------------------------------------------------

def test_geojson_parses_every_well_formed_feature():
	events = feeds.parse_gdacs_geojson(json.loads(_fixture('gdacs_events.json')))
	assert [e['source_id'] for e in events] == ['TC1000001', 'FL1100002', 'EQ1200003', 'DR1300004']
	tc = events[0]
	assert tc['hazard'] == 'TC' and tc['alert_level'] == 'Orange' and tc['alert_score'] == 2
	assert [c['iso3'] for c in tc['countries']] == ['PHL', 'TST']
	assert tc['url'] == 'https://www.gdacs.org/report.aspx?eventtype=TC&eventid=1000001'
	assert tc['from_date'] == datetime(2026, 12, 10, 6) and tc['source_modified_at'] == datetime(2026, 12, 12, 10)
	assert (tc['latitude'], tc['longitude']) == (11.2, 125.1)
	assert events[1]['glide'] == 'FL-2026-000001-TST'
	assert events[3]['name'] == 'Drought: Sample Basin-2026'


def test_rss_parses_population_and_dates():
	events = {e['source_id']: e for e in feeds.parse_gdacs_rss(_fixture('gdacs_rss.xml'))}
	tc = events['TC1000001']
	assert tc['alert_level'] == 'Red' and tc['population'] == 125000
	assert tc['source_modified_at'] == datetime(2026, 12, 12, 16)
	assert tc['name'] == 'Tropical Cyclone ILSE-26'
	assert events['WF1034999']['population'] is None


def test_rss_with_a_dtd_is_refused():
	with pytest.raises(feeds.FeedError):
		feeds.parse_gdacs_rss('<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><rss/>')


def test_reliefweb_parses_disasters():
	events = feeds.parse_reliefweb(json.loads(_fixture('reliefweb_disasters.json')))
	assert events[0]['source_id'] == '52001' and events[0]['hazard'] == 'FL' and events[0]['countries'][0]['iso3'] == 'TST'
	assert events[1]['hazard'] == 'OT' and events[1]['alert_level'] is None


def test_get_retries_server_errors_and_honours_retry_after(monkeypatch):
	slept = []
	fake = FakeHTTP({'https://x.example/': [FakeResponse(503, headers={'Retry-After': '7'}), requests.Timeout('slow'),
	                                        FakeResponse(200, b'ok')]})
	monkeypatch.setattr(feeds.requests, 'request', fake)
	monkeypatch.setattr(feeds, 'sleep', slept.append)
	assert feeds.get('https://x.example/').content == b'ok'
	assert len(fake.calls) == 3 and slept[0] == 7


def test_get_gives_up_on_client_errors(monkeypatch):
	fake = FakeHTTP({'https://x.example/': [FakeResponse(404)]})
	monkeypatch.setattr(feeds.requests, 'request', fake)
	monkeypatch.setattr(feeds, 'sleep', lambda s: None)
	with pytest.raises(feeds.FeedError, match='HTTP 404'):
		feeds.get('https://x.example/')
	assert len(fake.calls) == 1


# --- storing and dedupe ------------------------------------------------------------------

def test_refresh_stores_orange_and_red_and_merges_the_rss(http):
	service.refresh_watch()
	events = _events()
	assert set(events) == {'TC1000001', 'FL1100002', 'EQ1200003'}  # the Green drought is not new-worthy
	tc = events['TC1000001']
	# the RSS copy is newer: escalated to Red, with population; the event list's countries stay
	assert tc.alert_level == 'Red' and tc.population == 125000 and tc.episode_id == 8
	assert tc.iso3s == ['PHL', 'TST']
	eq = events['EQ1200003']
	# the RSS copy is older: its Green level is ignored, its population is taken
	assert eq.alert_level == 'Orange' and eq.population == 48000
	state = db.session.get(WatchSource, 'gdacs')
	assert state.failures == 0 and state.last_success_at == NOW and state.events_seen == 4


def test_polling_twice_keeps_one_row_per_event(http):
	service.refresh_watch()
	service.refresh_watch()
	assert db.session.query(WatchEvent).count() == 3


def test_known_events_follow_downgrades():
	service.upsert_events([{'source': 'gdacs', 'source_id': 'EQ1', 'hazard': 'EQ', 'name': 'Earthquake in Fiji', 'alert_level': 'Red',
	                        'countries': [{'iso3': 'FJI', 'name': 'Fiji'}], 'source_modified_at': NOW}], NOW)
	later = NOW + timedelta(hours=1)
	_, changed = service.upsert_events([{'source': 'gdacs', 'source_id': 'EQ1', 'hazard': 'EQ', 'name': 'Earthquake in Fiji',
	                                     'alert_level': 'Green', 'source_modified_at': later}], later)
	assert [e.source_id for e in changed] == ['EQ1']
	event = _events()['EQ1']
	assert event.alert_level == 'Green' and event.level_changed_at == later and event.first_seen_at == NOW


def test_reliefweb_with_a_gdacs_glide_becomes_a_link(http, app, monkeypatch):
	monkeypatch.setitem(app.config, 'RELIEFWEB_APPNAME', 'sims-test')
	service.refresh_watch()
	events = _events()
	assert events['FL1100002'].links == {'reliefweb': 'https://reliefweb.int/disaster/fl-2026-000001-tst'}
	assert '52001' not in events and events['52002'].source == 'reliefweb'
	assert any(c[1] == feeds.RELIEFWEB_DISASTERS_URL and c[2] == {'appname': 'sims-test'} for c in http.calls)


def test_reliefweb_skipped_without_an_appname(http):
	service.refresh_watch()
	assert not any(c[1] == feeds.RELIEFWEB_DISASTERS_URL for c in http.calls)


def test_a_later_gdacs_glide_folds_in_an_earlier_reliefweb_row():
	service.upsert_events([{'source': 'reliefweb', 'source_id': '9', 'hazard': 'FL', 'name': 'Testland: Floods', 'glide': 'FL-X',
	                        'url': 'https://reliefweb.int/disaster/x', 'countries': []}], NOW)
	service.upsert_events([{'source': 'gdacs', 'source_id': 'FL9', 'hazard': 'FL', 'name': 'Flood', 'alert_level': 'Orange',
	                        'glide': 'FL-X'}], NOW)
	events = _events()
	assert set(events) == {'FL9'} and events['FL9'].links == {'reliefweb': 'https://reliefweb.int/disaster/x'}


# --- backoff -----------------------------------------------------------------------------

def test_a_failing_feed_backs_off_and_recovers(monkeypatch):
	fake = FakeHTTP({feeds.GDACS_EVENT_LIST_URL: [FakeResponse(500)], feeds.GDACS_RSS_URL: [FakeResponse(500)]})
	monkeypatch.setattr(feeds.requests, 'request', fake)
	monkeypatch.setattr(feeds, 'sleep', lambda s: None)

	with pytest.raises(RuntimeError, match='gdacs'):
		service.refresh_watch(NOW)
	state = db.session.get(WatchSource, 'gdacs')
	assert state.failures == 1 and state.next_attempt_at == NOW + timedelta(minutes=30) and 'HTTP 500' in state.last_error

	calls = len(fake.calls)
	assert service.poll_source('gdacs', NOW + timedelta(minutes=10)) == 'skipped'
	assert len(fake.calls) == calls

	assert service.poll_source('gdacs', NOW + timedelta(minutes=31)) == 'failed'
	assert db.session.get(WatchSource, 'gdacs').next_attempt_at == NOW + timedelta(minutes=91)  # then an hour

	fake.responses = FakeHTTP().responses
	assert service.poll_source('gdacs', NOW + timedelta(hours=2)) == 'ok'
	state = db.session.get(WatchSource, 'gdacs')
	assert state.failures == 0 and state.next_attempt_at is None and state.last_error is None


def test_an_rss_outage_alone_is_not_a_failure(monkeypatch):
	fake = FakeHTTP()
	fake.responses[feeds.GDACS_RSS_URL] = [FakeResponse(502)]
	monkeypatch.setattr(feeds.requests, 'request', fake)
	monkeypatch.setattr(feeds, 'sleep', lambda s: None)
	assert service.poll_source('gdacs', NOW) == 'ok'
	assert 'RSS skipped' in db.session.get(WatchSource, 'gdacs').last_error
	assert _events()['TC1000001'].alert_level == 'Orange'


def test_scheduled_job_is_registered():
	from SIMS_Portal.scheduler import JOB_DESCRIPTIONS, JOBS
	ids = {job_id for job_id, _, _ in JOBS}
	assert {'run_watch_refresh', 'run_watch_digest'} <= ids <= set(JOB_DESCRIPTIONS)


# --- notifications --------------------------------------------------------------------------

def _gdacs(level, at, source_id='TC77', iso3s=('PHL',)):
	return {'source': 'gdacs', 'source_id': source_id, 'hazard': 'TC', 'name': 'Tropical Cyclone ILSE-26', 'alert_level': level,
	        'countries': [{'iso3': i, 'name': i} for i in iso3s], 'source_modified_at': at, 'population': 1000}


def test_followers_hear_once_per_level(app):
	_follow(MEMBER_ID, 'region', 'asia_pacific')
	service.upsert_events([_gdacs('Orange', NOW)], NOW)
	assert service.notify_followers(NOW) == 1
	assert service.notify_followers(NOW + timedelta(minutes=30)) == 0  # same level: nothing new

	t2 = NOW + timedelta(hours=1)
	service.upsert_events([_gdacs('Red', t2)], t2)
	assert service.notify_followers(t2) == 1  # escalated
	t3 = NOW + timedelta(hours=2)
	service.upsert_events([_gdacs('Orange', t3)], t3)
	assert service.notify_followers(t3) == 0  # dropped back: already told about Red
	t4 = NOW + timedelta(hours=3)
	service.upsert_events([_gdacs('Red', t4)], t4)
	assert service.notify_followers(t4) == 0  # back to Red: still told once

	jobs = _watch_jobs()
	assert sorted(j.payload['context']['level'] for j in jobs) == ['Orange', 'Red']
	assert db.session.query(WatchNotice).one().alert_level == 'Red'


def test_only_matching_rules_and_active_members_hear(app):
	_follow(MEMBER_ID, 'hazard', 'EQ')  # wrong hazard
	_follow(ADMIN_ID, 'country', 'PHL')
	service.upsert_events([_gdacs('Red', NOW)], NOW)
	assert service.notify_followers(NOW) == 1
	assert [j.payload['user_id'] for j in _watch_jobs()] == [ADMIN_ID]

	db.session.get(User, MEMBER_ID).status = 'Inactive'
	_follow(MEMBER_ID, 'country', 'PHL')
	service.upsert_events([_gdacs('Red', NOW, source_id='TC78')], NOW)
	service.notify_followers(NOW)
	assert MEMBER_ID not in [j.payload['user_id'] for j in _watch_jobs()]


def test_new_rules_do_not_replay_old_alerts():
	service.upsert_events([_gdacs('Red', NOW)], NOW)
	_follow(MEMBER_ID, 'country', 'PHL', created_at=NOW + timedelta(hours=1))
	assert service.notify_followers(NOW + timedelta(hours=2)) == 0


def test_green_and_reliefweb_events_never_notify():
	_follow(MEMBER_ID, 'country', 'PHL')
	service.upsert_events([{'source': 'reliefweb', 'source_id': '1', 'hazard': 'TC', 'name': 'Philippines: Typhoon',
	                        'countries': [{'iso3': 'PHL', 'name': 'Philippines'}]}], NOW)
	assert service.notify_followers(NOW) == 0


def test_watch_alert_message_is_delivered_by_slack(app, monkeypatch):
	from SIMS_Portal.users import utils as users_utils
	sent = []

	class OK:
		status_code = 200
		json = staticmethod(lambda: {'ok': True})

	monkeypatch.setitem(app.config, 'SIMS_PORTAL_SLACK_BOT', 'xoxb-test')
	monkeypatch.setattr(users_utils.requests, 'post', lambda url, data, timeout: sent.append(data['text']) or OK())
	db.session.get(User, MEMBER_ID).slack_id = 'U0TEST'
	_follow(MEMBER_ID, 'hazard', 'TC')
	service.upsert_events([_gdacs('Red', NOW)], NOW)
	service.notify_followers(NOW)
	assert len(sent) == 1 and 'Red alert' in sent[0] and 'Tropical cyclone' in sent[0] and '/watch#watch-event-' in sent[0]
	assert db.session.query(NotificationLog).filter_by(user_id=MEMBER_ID, kind='watch_alert', status='sent').count() == 1


def test_digest_goes_to_admins_once_a_day():
	assert service.send_watch_digest(NOW) == 0  # quiet day: nothing sent
	service.upsert_events([_gdacs('Red', NOW)], NOW)
	assert service.send_watch_digest(NOW) == 1
	service.send_watch_digest(NOW + timedelta(hours=1))  # same day: the idempotency key holds
	jobs = _watch_jobs()
	assert [j.payload['user_id'] for j in jobs] == [ADMIN_ID] and jobs[0].payload['context']['total'] == 1
	msg = MESSAGES['watch_digest'](db.session.get(User, ADMIN_ID), **jobs[0].payload['context'])
	assert 'Tropical Cyclone ILSE-26' in msg.text


# --- matching -----------------------------------------------------------------------------

def test_matches_emergencies_by_glide_and_by_country_and_dates():
	service.upsert_events([
		{'source': 'gdacs', 'source_id': 'FL1', 'hazard': 'FL', 'name': 'Flood', 'alert_level': 'Red', 'glide': 'FL-2026-000001-TST',
		 'countries': [{'iso3': 'TST', 'name': 'Testland'}], 'from_date': datetime(2020, 1, 1)},
		{'source': 'gdacs', 'source_id': 'EQ1', 'hazard': 'EQ', 'name': 'Quake', 'alert_level': 'Red',
		 'countries': [{'iso3': 'TST', 'name': 'Testland'}], 'from_date': datetime(2020, 1, 1)},
	], NOW)
	db.session.add(EmergencyType(id=2, emergency_type_go_id=2, emergency_type_name='Earthquake'))
	db.session.flush()
	em = db.session.get(Emergency, 1)
	em.created_at = datetime(2020, 1, 5)
	em.emergency_type_id = 2  # earthquake
	db.session.commit()
	events = _events()
	matches = service.match_emergencies(events.values())
	assert [(r.id, kind) for r, kind in matches[events['FL1'].id]] == [(1, 'linked')]
	assert [(r.id, kind) for r, kind in matches[events['EQ1'].id]] == [(1, 'possible')]

	em.emergency_status = 'Removed'
	db.session.commit()
	assert service.match_emergencies(events.values())[events['FL1'].id] == []
	assert service.match_emergencies(events.values(), include_removed=True)[events['FL1'].id]


def test_link_emergency_records_the_wizard_link():
	service.upsert_events([_gdacs('Red', NOW)], NOW)
	service.link_emergency('gdacs', 'TC77', 1)
	event = _events()['TC77']
	assert service.match_emergencies([event])[event.id][0][1] == 'linked'


# --- the page ----------------------------------------------------------------------------

def test_board_needs_sign_in(client):
	response = client.get('/watch')
	assert response.status_code == 302 and '/login' in response.headers['Location']


def test_board_lists_events_by_level_with_national_societies(member_client, http):
	service.refresh_watch()
	html = member_client.get('/watch').get_data(as_text=True)
	assert 'Red alerts' in html and 'Orange alerts' in html
	assert html.index('Tropical Cyclone ILSE-26') < html.index('Earthquake in Fiji')  # Red group first
	assert 'Test Red Cross' in html  # Testland's national society
	assert 'Test Flood' in html and 'responding' in html  # GLIDE match to the seeded emergency
	assert '125,000' in html
	assert 'Admin digest' not in html
	# the seeded member is a regional focal point, so may start a response
	assert '/emergency/activate?gdacs=' in html


def test_members_who_cannot_activate_get_no_start_button(member_client, http):
	from SIMS_Portal.models import RegionalFocalPoint
	RegionalFocalPoint.query.filter_by(focal_point_id=MEMBER_ID).delete()
	db.session.commit()
	service.refresh_watch()
	assert '/emergency/activate' not in member_client.get('/watch').get_data(as_text=True)


def test_admins_get_start_a_response_and_the_digest(admin_client, http):
	service.refresh_watch()
	html = admin_client.get('/watch').get_data(as_text=True)
	assert '/emergency/activate?gdacs=TC1000001' in html
	assert '/emergency/activate?gdacs=FL1100002' not in html  # already responding
	assert 'Admin digest' in html


def test_start_button_follows_can_create_emergency_when_it_exists(member_client, http, monkeypatch):
	from SIMS_Portal import permissions
	monkeypatch.setattr(permissions, 'can_create_emergency', lambda user: True, raising=False)
	service.refresh_watch()
	assert '/emergency/activate?gdacs=TC1000001' in member_client.get('/watch').get_data(as_text=True)


@pytest.mark.parametrize('query, shown, hidden', [
	('hazard=EQ', 'Earthquake in Fiji', 'Tropical Cyclone ILSE-26'),
	('region=asia_pacific', 'Tropical Cyclone ILSE-26', 'Flood in Testland'),
	('level=red', 'Flood in Testland', 'Earthquake in Fiji'),
	('q=fiji', 'Earthquake in Fiji', 'Flood in Testland'),
])
def test_board_filters(member_client, http, query, shown, hidden):
	service.refresh_watch()
	html = member_client.get(f'/watch?{query}', headers={'HX-Request': 'true'}).get_data(as_text=True)
	assert shown in html and hidden not in html
	assert '<html' not in html  # just the results fragment


def test_old_events_drop_out_of_the_window(member_client, http):
	service.refresh_watch()
	db.session.query(WatchEvent).update({WatchEvent.source_modified_at: NOW - timedelta(days=45)})
	db.session.commit()
	assert 'Nothing on the watch board' in member_client.get('/watch').get_data(as_text=True)
	assert 'Earthquake in Fiji' in member_client.get('/watch?days=90').get_data(as_text=True)


def test_members_manage_their_own_rules(member_client):
	assert member_client.post('/watch/rules', data={'kind': 'hazard', 'hazard': 'TC'}).status_code == 302
	member_client.post('/watch/rules', data={'kind': 'hazard', 'hazard': 'TC'})  # twice: still one rule
	member_client.post('/watch/rules', data={'kind': 'country', 'country': 'tst'})
	member_client.post('/watch/rules', data={'kind': 'region', 'region': 'nowhere'})  # invalid
	rules = db.session.query(WatchRule).filter_by(user_id=MEMBER_ID).all()
	assert sorted((r.kind, r.value) for r in rules) == [('country', 'TST'), ('hazard', 'TC')]
	html = member_client.get('/watch').get_data(as_text=True)
	assert 'Stop following Tropical cyclone' in html and 'Stop following Testland' in html

	rule = rules[0]
	assert member_client.post(f'/watch/rules/{rule.id}/delete').status_code == 302
	assert db.session.get(WatchRule, rule.id) is None


def test_members_cannot_delete_someone_elses_rule(member_client):
	rule = _follow(ADMIN_ID, 'hazard', 'EQ')
	assert member_client.post(f'/watch/rules/{rule.id}/delete').status_code == 404
	assert db.session.get(WatchRule, rule.id) is not None


def test_rules_need_sign_in(client):
	assert client.post('/watch/rules', data={'kind': 'hazard', 'hazard': 'TC'}).status_code == 302
	assert db.session.query(WatchRule).count() == 0


def test_rules_are_post_only(member_client):
	assert member_client.get('/watch/rules').status_code == 405


def test_watch_is_in_the_sidebar(member_client):
	html = member_client.get('/dashboard').get_data(as_text=True)
	assert 'href="/watch"' in html


def test_empty_board_before_gdacs_was_ever_read(member_client):
	html = member_client.get('/watch').get_data(as_text=True)
	assert 'No GDACS data yet.' in html and 'after the first GDACS check' in html
	assert 'had no Orange or Red alert' not in html


def test_empty_board_while_gdacs_has_never_been_reached(member_client):
	db.session.add(WatchSource(source='gdacs', last_attempt_at=NOW, failures=1, last_error='HTTP 503',
	                           next_attempt_at=NOW + timedelta(minutes=30)))
	db.session.commit()
	html = member_client.get('/watch').get_data(as_text=True)
	assert 'No GDACS data yet.' in html and 'The last try failed' in html
	assert 'Nothing has been read from it yet' in html and 'shows what was last read' not in html
	assert 'had no Orange or Red alert' not in html


def test_empty_board_after_a_successful_read_says_gdacs_had_nothing(member_client):
	db.session.add(WatchSource(source='gdacs', last_attempt_at=NOW, last_success_at=NOW, failures=0, events_seen=0))
	db.session.commit()
	html = member_client.get('/watch').get_data(as_text=True)
	assert 'Nothing on the watch board' in html and 'had no Orange or Red alert in this window when it was last read' in html


def test_gdacs_query_leaves_out_tsunami_which_breaks_the_event_list():
	params = feeds.gdacs_event_list_params()
	assert 'TS' not in params['eventlist'].split(';')
	assert params['eventlist'].split(';') == ['EQ', 'TC', 'FL', 'VO', 'DR', 'WF']


def test_gdacs_no_content_means_no_events_not_a_failure(http):
	http.responses[feeds.GDACS_EVENT_LIST_URL] = [FakeResponse(status=204, body=b'')]
	assert feeds.fetch_gdacs_event_list() == []
	service.refresh_watch()
	state = db.session.get(WatchSource, 'gdacs')
	assert state.failures == 0 and state.last_success_at is not None


def test_reliefweb_disasters_show_by_default_but_not_under_red_only():
	service.upsert_events([{'source': 'reliefweb', 'source_id': '77', 'hazard': 'FL', 'name': 'Testland: Floods',
	                        'countries': [], 'url': 'https://reliefweb.int/disaster/77'}], NOW)
	names = lambda level: [e.name for e in service.board_events(level=level, now=NOW)]  # noqa: E731
	assert 'Testland: Floods' in names('orange')
	assert 'Testland: Floods' in names('all')
	assert 'Testland: Floods' not in names('red')
