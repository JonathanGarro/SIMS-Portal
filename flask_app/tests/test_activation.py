"""The activation wizard (start a response from IFRC GO), its setup steps and the
"setting up" panel. GO answers come from recorded fixtures; Slack and GitHub are fakes."""
import pytest
import requests

from SIMS_Portal import db
from SIMS_Portal.activation import steps as steps_module
from SIMS_Portal.go.client import clear_search_cache
from SIMS_Portal.models import (
	AssignmentChecklist, AssignmentSubTask, Emergency, EmergencySetupStep, GoEventCache, Job, RegionalFocalPoint, User,
)
from tests.conftest import _login
from tests.go_fakes import go_down, standard_go
from tests.seed import ADMIN_ID, MEMBER_ID

OTHER_ID = 3


@pytest.fixture
def go(app):
	fake = standard_go()
	app.extensions['go_session'] = fake
	clear_search_cache()
	yield fake
	app.extensions.pop('go_session', None)
	clear_search_cache()


@pytest.fixture
def config(app):
	"""Set config for one test and put it back afterwards."""
	saved = {}

	def set_(**values):
		for key, value in values.items():
			saved.setdefault(key, app.config.get(key))
			app.config[key] = value
	yield set_
	app.config.update(saved)


@pytest.fixture
def other_client(app):
	db.session.add(User(id=OTHER_ID, firstname='Olive', lastname='Other', email='other@example.org', password='x', status='Active', is_admin=False, password_compliant=True))
	db.session.commit()
	return _login(app.test_client(), OTHER_ID)


def form(**overrides):
	data = {
		'go_event_id': '7421', 'emergency_name': 'Fictionland River Floods 2026', 'emergency_location_id': '1',
		'emergency_type_id': '1', 'emergency_glide': 'FL-2026-000123-TST', 'activation_details': 'IFRC asked for remote mapping support.',
		'setup_slack': 'y', 'slack_name': '2026_tst_flood', 'setup_github': 'y', 'github_name': '2026-tst-flood',
		'setup_dropbox': 'y', 'dropbox_name': '2026 TST Flood', 'setup_checklist': 'y', 'checklist_ids': ['1'],
	}
	data.update(overrides)
	return {k: v for k, v in data.items() if v is not None}


def created():
	return Emergency.query.filter_by(emergency_go_id=7421).order_by(Emergency.id.desc()).first()


def steps_of(emergency):
	return {s.step: s for s in EmergencySetupStep.query.filter_by(emergency_id=emergency.id)}


# --- who may activate ---------------------------------------------------------------------

def test_visitors_are_sent_to_sign_in(client):
	response = client.get('/emergency/activate')
	assert response.status_code == 302 and '/login' in response.headers['Location']
	assert client.post('/emergency/activate', data=form()).status_code == 302
	assert Emergency.query.filter_by(emergency_go_id=7421).count() == 0


def test_regional_focal_points_may_activate(member_client, go):
	# the seeded member is a regional focal point
	page = member_client.get('/emergency/activate').get_data(as_text=True)
	assert 'Start a response' in page and 'actWizard' in page and 'activation.css' in page
	response = member_client.post('/emergency/activate', data=form())
	assert response.status_code == 302 and created() is not None


def test_other_members_may_not_activate(member_client, go):
	RegionalFocalPoint.query.filter_by(focal_point_id=MEMBER_ID).delete()
	db.session.commit()
	assert member_client.get('/emergency/activate').status_code == 403
	assert member_client.post('/emergency/activate', data=form()).status_code == 403
	assert member_client.get('/emergency/activate/search?q=flood').status_code == 403
	assert member_client.get('/emergency/new').status_code == 403
	assert created() is None
	assert '/emergency/activate' not in member_client.get('/emergencies/all').get_data(as_text=True)


def test_admins_may_activate(admin_client, go):
	assert admin_client.get('/emergency/activate').status_code == 200
	assert 'Start a response' in admin_client.get('/emergencies/all').get_data(as_text=True)


# --- step 1: search -----------------------------------------------------------------------

def test_search_lists_go_events_and_marks_linked_ones(admin_client, go):
	db.session.add(Emergency(emergency_name='Earlier record', emergency_status='Active', emergency_go_id=7400, emergency_location_id=1, emergency_type_id=1))
	db.session.commit()
	body = admin_client.get('/emergency/activate/search?q=flood', headers={'HX-Request': 'true'}).get_data(as_text=True)
	assert '<html' not in body
	assert 'TST: Flood - 12-2026 - Fictionland River Floods' in body and '/emergency/activate?go_event=7421' in body
	assert 'MDRTS001' in body and body.count('Has a record') == 1


def test_search_when_go_is_down_says_so(admin_client, app):
	app.extensions['go_session'] = go_down()
	clear_search_cache()
	try:
		body = admin_client.get('/emergency/activate/search?q=flood').get_data(as_text=True)
	finally:
		app.extensions.pop('go_session', None)
	assert 'IFRC GO did not answer' in body


def test_search_when_go_is_turned_off(admin_client, config):
	config(GO_API_BASE_URL='')
	assert 'not connected' in admin_client.get('/emergency/activate/search?q=x').get_data(as_text=True)
	assert 'IFRC GO is not connected' in admin_client.get('/emergency/activate').get_data(as_text=True)


# --- step 2: prefill ------------------------------------------------------------------------

def test_picking_an_event_prefills_the_form(admin_client, go):
	page = admin_client.get('/emergency/activate?go_event=7421').get_data(as_text=True)
	assert 'value="TST: Flood - 12-2026 - Fictionland River Floods"' in page
	assert 'value="FL-2026-000123-TST"' in page
	country = page.split('id="emergency_location_id"')[1].split('</select>')[0]
	etype = page.split('id="emergency_type_id"')[1].split('</select>')[0]
	assert '<option selected value="1">Testland</option>' in country.replace('\n', '')
	assert 'selected' in etype and 'Flood' in etype
	assert 'value="2026_tst_flood"' not in page or 'slack_name' in page
	assert 'tst_flood' in page and 'tst-flood' in page and 'TST Flood' in page
	assert 'MDRTS001' in page and 'DREF' in page
	assert 'actWizard(&#34;details&#34;)' in page or 'actWizard("details")' in page


def test_unknown_or_unreachable_event_explains(admin_client, go, app):
	assert 'has no event 99' in admin_client.get('/emergency/activate?go_event=99').get_data(as_text=True)
	app.extensions['go_session'] = go_down()
	clear_search_cache()
	page = admin_client.get('/emergency/activate?go_event=7421').get_data(as_text=True)
	assert 'did not answer' in page and 'name="emergency_name"' in page  # can still activate


# --- creating -------------------------------------------------------------------------------

def test_activate_creates_the_emergency_and_runs_the_steps(admin_client, go):
	response = admin_client.post('/emergency/activate', data=form())
	emergency = created()
	assert response.status_code == 302 and response.headers['Location'].endswith(f'/emergency/{emergency.id}/setup')
	assert emergency.emergency_name == 'Fictionland River Floods 2026' and emergency.emergency_location_id == 1
	assert emergency.emergency_glide == 'FL-2026-000123-TST' and emergency.emergency_status == 'Active'
	s = steps_of(emergency)
	# no Slack, GitHub or Dropbox credentials in tests: skipped, with the reason
	assert s['slack'].status == 'skipped' and 'Slack is not connected' in s['slack'].detail
	assert s['github'].status == 'skipped' and s['dropbox'].status == 'skipped'
	assert s['checklist'].status == 'done' and s['checklist'].started_by == ADMIN_ID
	ac = AssignmentChecklist.query.filter_by(emergency_id=emergency.id).one()
	assert AssignmentSubTask.query.filter_by(assignment_checklist_id=ac.id).count() == 1
	# the GO sync ran (eager jobs) and filled the cache with documents
	cache = GoEventCache.query.filter_by(go_event_id=7421).one()
	assert cache.event['appeal_codes'] == ['MDRTS001'] and len(cache.documents) == 4
	page = admin_client.get(response.headers['Location']).get_data(as_text=True)
	assert 'Workspace setup' in page and 'Skipped' in page and 'Done' in page and 'Run now' in page


def test_unticked_steps_are_recorded_as_not_chosen(admin_client, go):
	admin_client.post('/emergency/activate', data=form(setup_slack=None, setup_github=None, setup_dropbox=None, setup_checklist=None))
	s = steps_of(created())
	assert {x.status for x in s.values()} == {'skipped'}
	assert all('Not chosen' in x.detail for x in s.values())
	assert Job.query.filter_by(name='emergency_setup_step').count() == 0


def test_missing_fields_reopen_the_details_step(admin_client, go):
	page = admin_client.post('/emergency/activate', data=form(activation_details='', emergency_location_id='__None')).get_data(as_text=True)
	assert created() is None and 'Not created yet' in page
	assert 'aria-invalid="true"' in page and ('actWizard(&#34;details&#34;)' in page or 'actWizard("details")' in page)


def test_a_second_record_for_the_same_event_needs_confirmation(admin_client, go):
	admin_client.post('/emergency/activate', data=form())
	page = admin_client.post('/emergency/activate', data=form()).get_data(as_text=True)
	assert Emergency.query.filter_by(emergency_go_id=7421).count() == 1
	assert 'already has a record' in page and 'Tick the box' in page
	admin_client.post('/emergency/activate', data=form(confirm_duplicate='y'))
	assert Emergency.query.filter_by(emergency_go_id=7421).count() == 2


def test_go_down_at_submit_still_creates_the_emergency(admin_client, app):
	app.extensions['go_session'] = go_down()
	clear_search_cache()
	try:
		response = admin_client.post('/emergency/activate', data=form())
	finally:
		app.extensions.pop('go_session', None)
	emergency = created()
	assert response.status_code == 302 and emergency is not None
	cache = GoEventCache.query.filter_by(go_event_id=7421).one()
	assert cache.failures == 1 and cache.event == {}


# --- the setting-up panel: permissions --------------------------------------------------------

def test_setup_panel_is_for_the_activator_coordinators_and_admins(app, go, other_client):
	member = _login(app.test_client(), MEMBER_ID)
	member.post('/emergency/activate', data=form())
	emergency = created()
	assert member.get(f'/emergency/{emergency.id}/setup').status_code == 200
	assert member.get(f'/emergency/{emergency.id}/setup/status').status_code == 200
	assert other_client.get(f'/emergency/{emergency.id}/setup').status_code == 403
	assert other_client.post(f'/emergency/{emergency.id}/setup/slack/run').status_code == 403
	assert _login(app.test_client(), ADMIN_ID).get(f'/emergency/{emergency.id}/setup').status_code == 200


def test_setup_panel_for_an_emergency_without_steps(app, admin_client):
	member_client = _login(app.test_client(), MEMBER_ID)
	assert 'not started from the activation wizard' in admin_client.get('/emergency/1/setup').get_data(as_text=True)
	assert member_client.get('/emergency/1/setup').status_code == 403
	assert admin_client.get('/emergency/999/setup').status_code == 404


def test_polling_stops_once_nothing_is_pending(admin_client, go):
	admin_client.post('/emergency/activate', data=form())
	emergency = created()
	body = admin_client.get(f'/emergency/{emergency.id}/setup/status').get_data(as_text=True)
	assert 'hx-trigger="every 3s"' not in body
	steps_of(emergency)['github'].status = 'running'
	db.session.commit()
	assert 'hx-trigger="every 3s"' in admin_client.get(f'/emergency/{emergency.id}/setup/status').get_data(as_text=True)


# --- the steps themselves ----------------------------------------------------------------------

class FakeSlack:
	"""slack_sdk.WebClient stand-in: `taken` names fail with name_taken; `errors` are raised in turn."""
	created, invited, errors, taken = [], [], [], set()

	def __init__(self, token=None):
		self.token = token

	def conversations_create(self, name, is_private):
		from slack_sdk.errors import SlackApiError
		if FakeSlack.errors:
			raise SlackApiError('error', {'ok': False, 'error': FakeSlack.errors.pop(0)})
		if name in FakeSlack.taken:
			raise SlackApiError('taken', {'ok': False, 'error': 'name_taken'})
		FakeSlack.created.append(name)
		return {'channel': {'id': 'CNEW' + str(len(FakeSlack.created))}}

	def conversations_invite(self, channel, users):
		FakeSlack.invited.append((channel, users))


@pytest.fixture
def slack(monkeypatch, config):
	import slack_sdk
	FakeSlack.created, FakeSlack.invited, FakeSlack.errors, FakeSlack.taken = [], [], [], set()
	monkeypatch.setattr(slack_sdk, 'WebClient', FakeSlack)
	config(SIMS_PORTAL_SLACK_BOT='xoxb-test')
	return FakeSlack


def test_slack_step_avoids_a_taken_name_and_invites_the_activator(admin_client, go, slack):
	db.session.get(User, ADMIN_ID).slack_id = 'UADMIN'
	db.session.commit()
	slack.taken = {'2026_tst_flood'}
	admin_client.post('/emergency/activate', data=form())
	emergency = created()
	step = steps_of(emergency)['slack']
	assert step.status == 'done' and step.detail == 'Created #2026_tst_flood_2.'
	assert emergency.slack_channel == 'CNEW1' and step.result_url.endswith('/CNEW1')
	assert slack.invited == [('CNEW1', 'UADMIN')]


def test_a_failing_step_is_retried_and_never_loses_the_emergency(admin_client, go, slack):
	slack.errors = ['ratelimited']
	admin_client.post('/emergency/activate', data=form())
	emergency = created()
	step = steps_of(emergency)['slack']
	assert emergency.id and emergency.slack_channel is None
	assert step.status == 'retrying' and 'ratelimited' in step.detail
	waiting = db.session.get(Job, step.job_id)
	assert waiting.status == 'queued' and waiting.attempts == 1  # the queue will try again with backoff
	page = admin_client.get(f'/emergency/{emergency.id}/setup').get_data(as_text=True)
	assert 'Retrying' in page and 'Try again' in page
	# "Try again" now: the waiting job is cancelled and a new one runs
	response = admin_client.post(f'/emergency/{emergency.id}/setup/slack/run', headers={'HX-Request': 'true'})
	assert response.status_code == 200 and 'toast' in response.headers['HX-Trigger']
	assert db.session.get(Job, waiting.id).status == 'cancelled'
	step = steps_of(emergency)['slack']
	assert step.status == 'done' and db.session.get(Emergency, emergency.id).slack_channel == 'CNEW1'
	assert 'Done' in response.get_data(as_text=True)


def test_a_step_fails_for_good_after_its_last_attempt(app, go, slack):
	slack.errors = ['ratelimited'] * 5
	client = _login(app.test_client(), ADMIN_ID)
	client.post('/emergency/activate', data=form())
	step = steps_of(created())['slack']
	job = db.session.get(Job, step.job_id)
	from SIMS_Portal.jobs import _start, run_job
	for _ in range(2):  # attempts 2 and 3 (of 3), as the worker would
		_start(job.id, 'test')
		run_job(job.id, use_alarm=False)
	step = db.session.get(EmergencySetupStep, step.id)
	assert db.session.get(Job, job.id).status == 'failed'
	assert step.status == 'failed' and 'Trying again' not in step.detail
	assert 'Try again' in client.get(f'/emergency/{step.emergency_id}/setup').get_data(as_text=True)


def test_slack_auth_errors_fail_without_retrying(admin_client, go, slack):
	slack.errors = ['invalid_auth']
	admin_client.post('/emergency/activate', data=form())
	step = steps_of(created())['slack']
	assert step.status == 'failed' and 'invalid_auth' in step.detail
	assert db.session.get(Job, step.job_id).status == 'failed'


def test_steps_are_idempotent(admin_client, go, slack):
	admin_client.post('/emergency/activate', data=form())
	emergency = created()
	admin_client.post(f'/emergency/{emergency.id}/setup/slack/run')
	admin_client.post(f'/emergency/{emergency.id}/setup/checklist/run')
	s = steps_of(emergency)
	assert slack.created == ['2026_tst_flood'] and s['slack'].detail == 'Already linked to a Slack channel.'
	assert AssignmentChecklist.query.filter_by(emergency_id=emergency.id).count() == 1
	assert 'already assigned' in s['checklist'].detail


class FakeGitHub:
	def __init__(self, status=201, exists=False):
		self.status, self.exists, self.posts = status, exists, []

	def post(self, url, json=None, headers=None, timeout=None):
		from tests.go_fakes import FakeResponse
		self.posts.append((url, json))
		if self.status == 'down':
			raise requests.ConnectionError('down')
		if self.exists:
			return FakeResponse(422, {'message': 'Repository creation failed.', 'errors': [{'message': 'name already exists on this account'}]})
		return FakeResponse(self.status, {'html_url': f"https://github.com/org/{json['name']}"})

	def get(self, url, headers=None, timeout=None):
		from tests.go_fakes import FakeResponse
		return FakeResponse(200, {'html_url': 'https://github.com/org/existing'})


@pytest.mark.parametrize('template', [None, 'Surge-Information-Management-Support/sims-response-template'])
def test_github_step_creates_the_repo(admin_client, go, monkeypatch, config, template):
	fake = FakeGitHub()
	monkeypatch.setattr(steps_module.requests, 'post', fake.post)
	config(GITHUB_TOKEN='ghp-test', GITHUB_TEMPLATE_REPO=template)
	admin_client.post('/emergency/activate', data=form())
	emergency = created()
	step = steps_of(emergency)['github']
	assert step.status == 'done' and emergency.github_repo == '2026-tst-flood'
	url, body = fake.posts[0]
	if template:
		assert url.endswith(f'/repos/{template}/generate') and body['owner'] == 'Surge-Information-Management-Support'
	else:
		assert url.endswith('/orgs/Surge-Information-Management-Support/repos')
	assert body['private'] is True


def test_github_step_links_a_repo_that_already_exists(admin_client, go, monkeypatch, config):
	fake = FakeGitHub(exists=True)
	monkeypatch.setattr(steps_module.requests, 'post', fake.post)
	monkeypatch.setattr(steps_module.requests, 'get', fake.get)
	config(GITHUB_TOKEN='ghp-test')
	admin_client.post('/emergency/activate', data=form())
	step = steps_of(created())['github']
	assert step.status == 'done' and 'already existed' in step.detail and created().github_repo == '2026-tst-flood'


def test_github_unreachable_is_retried(admin_client, go, monkeypatch, config):
	monkeypatch.setattr(steps_module.requests, 'post', FakeGitHub(status='down').post)
	config(GITHUB_TOKEN='ghp-test')
	admin_client.post('/emergency/activate', data=form())
	assert steps_of(created())['github'].status == 'retrying'


def test_dropbox_step(admin_client, go, monkeypatch, config):
	made = []

	class Link:
		url = 'https://www.dropbox.com/scl/fo/example'

	class FakeDropbox:
		def files_create_folder_v2(self, path):
			made.append(path)

		def sharing_create_shared_link(self, path):
			return Link()

	import SIMS_Portal.portfolios.tasks as ptasks
	monkeypatch.setattr(ptasks, '_dropbox_client', lambda: FakeDropbox())
	config(DROPBOX_BOT='token')
	admin_client.post('/emergency/activate', data=form(dropbox_name='2026 TST Flood / main'))
	emergency = created()
	assert made == ['/SIMS Portal/Emergencies/2026 TST Flood   main']
	assert steps_of(emergency)['dropbox'].status == 'done' and emergency.dropbox_url == Link.url


def test_default_names_follow_todays_slack_pattern():
	names = steps_module.default_names(db.session.get(Emergency, 1), year=2026)
	assert names == {'slack': '2026_tst_flood', 'github': '2026-tst-flood', 'dropbox': '2026 TST Flood'}
	assert steps_module.clean_slack_name('My Channel!') == 'my_channel'
	assert steps_module.clean_github_name(' a b/c ') == 'a-b-c'


# --- entry points ---------------------------------------------------------------------------

def test_admins_get_the_wizard_from_the_emergencies_list(admin_client):
	assert '/emergency/activate' in admin_client.get('/emergencies/all').get_data(as_text=True)


def test_blank_form_points_to_the_wizard(admin_client, monkeypatch):
	monkeypatch.setattr(Emergency, 'get_latest_go_emergencies', staticmethod(lambda: []))
	assert '/emergency/activate' in admin_client.get('/emergency/new').get_data(as_text=True)


# --- from the GDACS watch board -------------------------------------------------------------

def _watch_event():
	from SIMS_Portal.watch.models import WatchEvent
	event = WatchEvent(source='gdacs', source_id='FL1000123', hazard='FL', name='Flood in Fictionland',
	                   alert_level='Orange', glide='FL-2026-000123-TST', iso3s=['TST'], countries=[])
	db.session.add(event)
	db.session.commit()
	return event


def test_start_a_response_from_the_watch_board_links_the_new_emergency(admin_client, go):
	from SIMS_Portal.watch.models import WatchEvent
	_watch_event()
	page = admin_client.get('/emergency/activate?gdacs=FL1000123').get_data(as_text=True)
	# the GO search starts from the event's GLIDE number
	assert 'FL-2026-000123-TST' in page
	admin_client.post('/emergency/activate', data=form())
	emergency = created()
	assert db.session.query(WatchEvent).filter_by(source_id='FL1000123').one().emergency_id == emergency.id
	# the link is used once: the next activation is not linked to the same event
	admin_client.post('/emergency/activate', data=form(emergency_name='Another', confirm_duplicate='y'))
	assert created().id != emergency.id
	assert db.session.query(WatchEvent).filter_by(source_id='FL1000123').one().emergency_id == emergency.id


def test_an_unknown_watch_event_is_ignored(admin_client, go):
	response = admin_client.get('/emergency/activate?gdacs=XX999')
	assert response.status_code == 200
	with admin_client.session_transaction() as s:
		assert 'activate_gdacs' not in s
