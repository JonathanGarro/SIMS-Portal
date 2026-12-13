"""
Slack as a front door (SIMS_Portal/slack): request signing, button permissions, idempotency,
messages updated in place, the weekly availability question and Sign in with Slack.
Slack is faked throughout; nothing leaves the machine.
"""
import base64
import json
import time
from datetime import date, timedelta
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from SIMS_Portal import db
from SIMS_Portal.availability.store import next_monday, reported_days, save_week, week_keys
from SIMS_Portal.emergencies.utils import availability_timeframes, available_weekdays
from SIMS_Portal.jobs import enqueue
from SIMS_Portal.models import Assignment, Availability, Emergency, Log, NotificationLog, Portfolio, SlackMessage, User
from SIMS_Portal.notifications import notify, set_preference
from SIMS_Portal.slack import blocks as B
from SIMS_Portal.slack.signature import InvalidSignature, sign, verify
from tests.conftest import _login
from tests.seed import ADMIN_ID, MEMBER_ID

SECRET = 'test-signing-secret'
TEAM = 'T0SIMS'
COORD_ID = 61
OLD_COORD_ID = 62
PRODUCT_ID = 501
RESPONSE_URL = 'https://hooks.slack.com/actions/T0SIMS/1/abc'


class FakeSlack:
	"""Stands in for requests.post to every Slack endpoint the Portal uses."""

	def __init__(self):
		self.calls = []
		self.next_ts = 1000

	def __call__(self, url, data=None, json=None, timeout=None, headers=None):
		self.calls.append((url, data, json))
		reply = {'ok': True}
		if url.endswith('chat.postMessage'):
			self.next_ts += 1
			reply = {'ok': True, 'channel': 'D' + data['channel'], 'ts': f'{self.next_ts}.0001'}
		elif url.endswith('openid.connect.token'):
			reply = self.token_reply

		class Response:
			status_code = 200

			@staticmethod
			def json():
				return reply
		return Response()

	def to(self, suffix):
		return [c for c in self.calls if c[0].endswith(suffix) or c[0].startswith(suffix)]


@pytest.fixture
def slack(app, monkeypatch):
	for key, value in (('SIMS_PORTAL_SLACK_BOT', 'xoxb-test'), ('SLACK_SIGNING_SECRET', SECRET), ('SLACK_TEAM_ID', TEAM)):
		monkeypatch.setitem(app.config, key, value)
	fake = FakeSlack()
	monkeypatch.setattr('requests.post', fake)
	return fake


@pytest.fixture
def people(app):
	"""A coordinator of emergency 1 (61), a coordinator whose rights ran out (62), Slack IDs for all."""
	member = db.session.get(User, MEMBER_ID)
	member.slack_id = 'U0MEMBER'
	db.session.get(User, ADMIN_ID).slack_id = 'U0ADMIN'
	for uid, slack_id, name in ((COORD_ID, 'U0CORA', 'Cora'), (OLD_COORD_ID, 'U0OTTO', 'Otto')):
		db.session.add(User(id=uid, firstname=name, lastname='Example', email=f'{name.lower()}@example.org',
		                    password=member.password, status='Active', slack_id=slack_id, password_compliant=True))
	db.session.flush()
	today = date.today()
	db.session.add_all([
		Assignment(role='SIMS Remote Coordinator', start_date=today - timedelta(days=10), end_date=today + timedelta(days=30),
		           remote=True, assignment_status='Active', user_id=COORD_ID, emergency_id=1),
		Assignment(role='SIMS Remote Coordinator', start_date=today - timedelta(days=400), end_date=today - timedelta(days=300),
		           remote=True, assignment_status='Active', user_id=OLD_COORD_ID, emergency_id=1),
		Portfolio(id=PRODUCT_ID, title='Flood Extent Map', type='Map', format='PDF', description='Day 3',
		          product_status='Pending Approval', external=True, local_file='x.pdf', creator_id=MEMBER_ID, emergency_id=1),
	])
	db.session.commit()


def _post(client, payload, secret=SECRET, ts=None, body=None, signature=None):
	body = body if body is not None else urlencode({'payload': json.dumps(payload)})
	ts = str(int(time.time())) if ts is None else ts
	headers = {'X-Slack-Request-Timestamp': ts, 'X-Slack-Signature': signature or sign(secret, ts, body)}
	return client.post('/slack/interactions', data=body, content_type='application/x-www-form-urlencoded', headers=headers)


def _click(action_id, value, slack_user='U0CORA', team=TEAM, channel='D0CORA', ts='1.1'):
	return {
		'type': 'block_actions', 'team': {'id': team}, 'user': {'id': slack_user, 'team_id': team},
		'trigger_id': 'trig-1', 'response_url': RESPONSE_URL,
		'container': {'type': 'message', 'channel_id': channel, 'message_ts': ts},
		'actions': [{'action_id': action_id, 'value': str(value), 'type': 'button'}],
	}


def _responses(fake):
	return [c[2] for c in fake.to('https://hooks.slack.com/')]


def _status(product_id=PRODUCT_ID):
	db.session.expire_all()
	return db.session.get(Portfolio, product_id).product_status


# ---- signatures ----------------------------------------------------------------------------

def test_signature_accepts_slacks_own_example():
	# the worked example in Slack's "Verifying requests" docs
	body = ('token=xyzz0WbapA4vBCDEFasx0q6G&team_id=T1DC2JH3J&team_domain=testteamnow&channel_id=G8PSS9T3V'
	        '&channel_name=foobar&user_id=U2CERLKJA&user_name=roadrunner&command=%2Fwebhook-collect&text='
	        '&response_url=https%3A%2F%2Fhooks.slack.com%2Fcommands%2FT1DC2JH3J%2F397700885554%2F96rGlfmibIGlgcZRskXaIFfN'
	        '&trigger_id=398738663015.47445629121.803a0bc887a14d10d2c447fce8b6703c')
	verify('8f742231b10e8888abcd99yyyzzz85a5', '1531420618',
	       'v0=a2114d57b48eac39b9ad189dd8316235a7b4a8d21a10bd27519666489c69b503', body, now=1531420618 + 10)


@pytest.mark.parametrize('case', ['wrong secret', 'tampered body', 'old', 'future', 'missing', 'not a number', 'unicode digits', 'no secret'])
def test_signature_refusals(case):
	now = 1_800_000_000
	ts, body, secret = str(now), b'payload=%7B%7D', SECRET
	sig = sign(secret, ts, body)
	args = {'secret': secret, 'timestamp': ts, 'signature': sig, 'body': body, 'now': now}
	if case == 'wrong secret':
		args['signature'] = sign('other', ts, body)
	elif case == 'tampered body':
		args['body'] = b'payload=%7B%22x%22%7D'
	elif case == 'old':  # a captured request replayed six minutes later
		args['now'] = now + 360
	elif case == 'future':
		args['now'] = now - 360
	elif case == 'missing':
		args['signature'] = None
	elif case == 'not a number':
		args['timestamp'] = 'abc'
	elif case == 'unicode digits':
		args['timestamp'] = '١٢٣'
	elif case == 'no secret':
		args['secret'] = None
	with pytest.raises(InvalidSignature):
		verify(**args)


def test_endpoint_is_off_without_a_signing_secret(app, client):
	assert _post(client, {'type': 'block_actions'}).status_code == 404


@pytest.mark.parametrize('how', ['forged', 'replayed late', 'body swapped', 'no headers'])
def test_endpoint_refuses_unsigned_and_stale_requests(app, client, slack, people, how):
	payload = _click(B.PRODUCT_APPROVE, PRODUCT_ID)
	if how == 'forged':
		resp = _post(client, payload, secret='guessed')
	elif how == 'replayed late':
		resp = _post(client, payload, ts=str(int(time.time()) - 600))
	elif how == 'body swapped':
		ts = str(int(time.time()))
		good = sign(SECRET, ts, urlencode({'payload': json.dumps(_click(B.PRODUCT_APPROVE, 1))}))
		resp = _post(client, payload, ts=ts, signature=good)
	else:
		resp = client.post('/slack/interactions', data={'payload': json.dumps(payload)})
	assert resp.status_code == 401
	assert _status() == 'Pending Approval' and _responses(slack) == []


def test_endpoint_refuses_another_workspace(app, client, slack, people):
	assert _post(client, _click(B.PRODUCT_APPROVE, PRODUCT_ID, team='T0OTHER')).status_code == 403
	assert _status() == 'Pending Approval'


def test_endpoint_needs_no_csrf_token_but_a_bad_payload_is_a_400(app, client, slack):
	assert _post(client, None, body='payload=not-json').status_code == 400
	assert _post(client, None, body='').status_code == 400


# ---- product approvals: permissions ----------------------------------------------------------

@pytest.mark.parametrize('slack_user, allowed', [
	('U0CORA', True),     # a coordinator of the emergency
	('U0ADMIN', True),    # admins act as coordinators everywhere
	('U0MEMBER', False),  # the uploader, a plain member
	('U0OTTO', False),    # a coordinator whose rights ran out
	('U0NOBODY', False),  # a Slack user with no Portal account
])
def test_who_can_approve_from_slack(app, client, slack, people, slack_user, allowed):
	assert _post(client, _click(B.PRODUCT_APPROVE, PRODUCT_ID, slack_user=slack_user)).status_code == 200
	if allowed:
		assert _status() == 'Approved'
		[reply] = _responses(slack)
		assert reply['replace_original'] is True and 'Approved by' in reply['text']
		assert db.session.get(Portfolio, PRODUCT_ID).approver_id == {'U0CORA': COORD_ID, 'U0ADMIN': ADMIN_ID}[slack_user]
	else:
		assert _status() == 'Pending Approval'
		[reply] = _responses(slack)
		assert reply['response_type'] == 'ephemeral' and reply['replace_original'] is False
		if slack_user == 'U0NOBODY':
			assert "isn't linked" in reply['text']
		else:
			assert "can't review products for Test Flood" in reply['text']


@pytest.mark.parametrize('status', ['Pending', 'Removed'])
def test_blocked_accounts_cannot_act(app, client, slack, people, status):
	db.session.get(User, COORD_ID).status = status
	db.session.commit()
	_post(client, _click(B.PRODUCT_APPROVE, PRODUCT_ID))
	assert _status() == 'Pending Approval'
	assert "isn't linked" in _responses(slack)[0]['text']


def test_a_slack_id_shared_by_two_accounts_maps_to_nobody(app, client, slack, people):
	db.session.get(User, ADMIN_ID).slack_id = 'U0CORA'
	db.session.commit()
	_post(client, _click(B.PRODUCT_APPROVE, PRODUCT_ID))
	assert _status() == 'Pending Approval'


# ---- idempotency and updates in place --------------------------------------------------------

def test_a_second_click_says_it_is_already_done(app, client, slack, people):
	_post(client, _click(B.PRODUCT_APPROVE, PRODUCT_ID))
	logs = db.session.query(Log).filter(Log.message.like('%approved product%')).count()
	slack.calls.clear()
	_post(client, _click(B.PRODUCT_APPROVE, PRODUCT_ID, slack_user='U0ADMIN', channel='D0ADMIN'))
	assert _status() == 'Approved'
	assert db.session.get(Portfolio, PRODUCT_ID).approver_id == COORD_ID  # not taken over by the second click
	assert db.session.query(Log).filter(Log.message.like('%approved product%')).count() == logs
	replaced, note = _responses(slack)
	assert 'Approved by Cora Example' in replaced['text']
	assert note['response_type'] == 'ephemeral' and note['text'].startswith('Already done: Approved by Cora Example')


def test_replaying_the_same_signed_request_changes_nothing_more(app, client, slack, people):
	body = urlencode({'payload': json.dumps(_click(B.PRODUCT_APPROVE, PRODUCT_ID))})
	ts = str(int(time.time()))
	for _ in range(2):
		assert _post(client, None, body=body, ts=ts).status_code == 200
	assert db.session.query(Log).filter(Log.message.like(f'%approved product {PRODUCT_ID}%')).count() == 1


def test_reject_after_approve_is_already_done(app, client, slack, people, monkeypatch):
	opened = []
	monkeypatch.setattr('SIMS_Portal.slack.api.open_view', lambda trigger, view: opened.append(view))
	_post(client, _click(B.PRODUCT_APPROVE, PRODUCT_ID))
	_post(client, _click(B.PRODUCT_REJECT, PRODUCT_ID, slack_user='U0ADMIN'))
	assert opened == [] and _status() == 'Approved'


def test_every_coordinators_copy_is_updated(app, client, slack, people, monkeypatch):
	# the upload asks every active coordinator, with buttons, and records where each copy went
	admin_coord = Assignment(role='SIMS Remote Coordinator', start_date=date.today(), remote=True,
	                         assignment_status='Active', user_id=ADMIN_ID, emergency_id=1)
	db.session.add(admin_coord)
	db.session.commit()
	from SIMS_Portal.permissions import active_coordinators
	for coordinator in active_coordinators(db.session.get(Emergency, 1)):
		notify(coordinator, 'product_review_requested', emergency_name='Test Flood', emergency_id=1, product_id=PRODUCT_ID)
	posted = slack.to('chat.postMessage')
	assert sorted(c[1]['channel'] for c in posted) == ['U0ADMIN', 'U0CORA']
	blocks = json.loads(posted[0][1]['blocks'])
	assert [e['action_id'] for e in blocks[1]['elements']] == [B.PRODUCT_APPROVE, B.PRODUCT_REJECT, B.OPEN_PORTAL]
	copies = {m.channel: m.ts for m in db.session.query(SlackMessage).filter_by(ref=B.product_ref(PRODUCT_ID))}
	assert set(copies) == {'DU0ADMIN', 'DU0CORA'}

	slack.calls.clear()
	_post(client, _click(B.PRODUCT_APPROVE, PRODUCT_ID, channel='DU0CORA', ts=copies['DU0CORA']))
	updates = [c[2] for c in slack.to('chat.update')]
	assert [(u['channel'], u['ts']) for u in updates] == [('DU0ADMIN', copies['DU0ADMIN'])]  # the clicked one went by response_url
	assert 'Approved by Cora Example' in json.dumps(updates[0]['blocks'])
	assert all(m.resolved_by_id == COORD_ID for m in db.session.query(SlackMessage).filter_by(ref=B.product_ref(PRODUCT_ID)))


def test_without_interactivity_messages_stay_plain_text(app, client, slack, people, monkeypatch):
	monkeypatch.setitem(app.config, 'SLACK_SIGNING_SECRET', None)
	notify(COORD_ID, 'product_review_requested', emergency_name='Test Flood', emergency_id=1, product_id=PRODUCT_ID)
	[call] = slack.to('chat.postMessage')
	assert 'blocks' not in call[1]
	assert db.session.query(SlackMessage).count() == 0


# ---- reject with a reason -----------------------------------------------------------------------

def _submission(product_id, reason, note=None, slack_user='U0CORA', channel='D0CORA', ts='1.1'):
	return {
		'type': 'view_submission', 'team': {'id': TEAM}, 'user': {'id': slack_user},
		'view': {
			'callback_id': B.PRODUCT_REJECT_MODAL,
			'private_metadata': json.dumps({'product_id': product_id, 'channel': channel, 'ts': ts, 'response_url': None}),
			'state': {'values': {
				B.REJECT_REASON_BLOCK: {B.REJECT_REASON_INPUT: {'type': 'static_select', 'selected_option': {'value': reason} if reason else None}},
				B.REJECT_NOTE_BLOCK: {B.REJECT_NOTE_INPUT: {'type': 'plain_text_input', 'value': note}},
			}},
		},
	}


def test_reject_opens_a_modal_and_needs_a_reason(app, client, slack, people, monkeypatch):
	monkeypatch.setitem(app.config, 'NOTIFY_PRODUCT_DECISIONS', True)
	opened = []
	monkeypatch.setattr('SIMS_Portal.slack.api.open_view', lambda trigger, view: opened.append((trigger, view)))
	_post(client, _click(B.PRODUCT_REJECT, PRODUCT_ID))
	[(trigger, view)] = opened
	assert trigger == 'trig-1' and view['callback_id'] == B.PRODUCT_REJECT_MODAL
	assert json.loads(view['private_metadata'])['product_id'] == PRODUCT_ID
	from SIMS_Portal.portfolios.reviews import REJECT_REASONS
	assert [o['value'] for o in view['blocks'][1]['element']['options']] == list(REJECT_REASONS)

	resp = _post(client, _submission(PRODUCT_ID, None))
	assert resp.get_json()['response_action'] == 'errors' and _status() == 'Pending Approval'
	# 'other' needs a note (portfolios.reviews' rule), shown next to the note field
	resp = _post(client, _submission(PRODUCT_ID, 'other'))
	assert B.REJECT_NOTE_BLOCK in resp.get_json()['errors'] and _status() == 'Pending Approval'

	resp = _post(client, _submission(PRODUCT_ID, 'corrections', note='The legend covers the admin boundaries.'))
	assert resp.status_code == 200 and not resp.data
	db.session.expire_all()
	product = db.session.get(Portfolio, PRODUCT_ID)
	assert product.product_status == 'Personal' and product.approver_id == COORD_ID
	assert product.approver_message.endswith(': The legend covers the admin boundaries.')
	from SIMS_Portal.models import ProductReviewEvent
	event = db.session.query(ProductReviewEvent).filter_by(product_id=PRODUCT_ID).one()
	assert (event.action, event.reason, event.via) == ('rejected', 'corrections', 'slack')
	# the original message is updated through chat.update (the modal has no response_url)
	[update] = [c[2] for c in slack.to('chat.update')]
	assert (update['channel'], update['ts']) == ('D0CORA', '1.1') and 'The legend covers' in json.dumps(update['blocks'])
	# the uploader hears why (logged: the member has a Slack ID, so it went by DM)
	assert db.session.query(NotificationLog).filter_by(user_id=MEMBER_ID, kind='product_rejected', status='sent').count() == 1

	again = _post(client, _submission(PRODUCT_ID, 'not_final', slack_user='U0ADMIN'))
	assert again.get_json()['errors'][B.REJECT_REASON_BLOCK].startswith('Already done: Kept members only')


def test_reject_modal_checks_permission_on_submit(app, client, slack, people):
	resp = _post(client, _submission(PRODUCT_ID, 'not_final', slack_user='U0MEMBER'))
	assert "can't review products" in resp.get_json()['errors'][B.REJECT_REASON_BLOCK]
	assert _status() == 'Pending Approval'


def test_member_cannot_open_the_reject_form(app, client, slack, people, monkeypatch):
	opened = []
	monkeypatch.setattr('SIMS_Portal.slack.api.open_view', lambda trigger, view: opened.append(view))
	_post(client, _click(B.PRODUCT_REJECT, PRODUCT_ID, slack_user='U0MEMBER'))
	assert opened == []


# ---- member approvals -------------------------------------------------------------------------

@pytest.fixture
def pending(app, people):
	member = db.session.get(User, MEMBER_ID)
	db.session.add(User(id=70, firstname='Lina', lastname='Demo', email='lina@example.org', password=member.password,
	                    status='Pending', slack_id='U0LINA', ns_id=member.ns_id, password_compliant=True))
	db.session.commit()
	return 70


def test_registration_tells_admins_with_an_approve_button(app, client, slack, people, monkeypatch):
	monkeypatch.setattr('SIMS_Portal.users.routes.check_valid_slack_ids', lambda slack_id: True)
	from SIMS_Portal.models import NationalSociety
	ns = db.session.query(NationalSociety).first()
	resp = client.post('/register', data={
		'firstname': 'Tess', 'lastname': 'Sample', 'email': 'tess@example.org', 'ns_id': ns.id, 'slack_id': 'U0TESS',
		'password': 'a-long-enough-password-1', 'confirm_password': 'a-long-enough-password-1',
	})
	assert resp.status_code == 302, resp.data[:2000]
	[call] = slack.to('chat.postMessage')
	assert call[1]['channel'] == 'U0ADMIN'
	blocks = json.loads(call[1]['blocks'])
	assert blocks[1]['elements'][0]['action_id'] == B.MEMBER_APPROVE


@pytest.mark.parametrize('slack_user, allowed', [('U0ADMIN', True), ('U0CORA', False), ('U0MEMBER', False)])
def test_who_can_approve_members(app, client, slack, pending, slack_user, allowed):
	_post(client, _click(B.MEMBER_APPROVE, pending, slack_user=slack_user))
	db.session.expire_all()
	assert db.session.get(User, pending).status == ('Active' if allowed else 'Pending')
	if allowed:
		# the new member gets the usual "you're approved" DM
		assert db.session.query(NotificationLog).filter_by(user_id=pending, kind='account_approved').count() == 1
	else:
		assert 'Only Portal admins' in _responses(slack)[0]['text']


def test_member_approval_is_idempotent(app, client, slack, pending):
	_post(client, _click(B.MEMBER_APPROVE, pending, slack_user='U0ADMIN'))
	slack.calls.clear()
	_post(client, _click(B.MEMBER_APPROVE, pending, slack_user='U0ADMIN'))
	assert db.session.query(NotificationLog).filter_by(user_id=pending, kind='account_approved').count() == 1
	assert _responses(slack)[-1]['text'].startswith('Already done: Approved by Ada Admin')


# ---- availability ----------------------------------------------------------------------------

def test_store_writes_what_the_site_reads(app):
	monday = next_monday() - timedelta(weeks=1)  # this week
	save_week(MEMBER_ID, 1, monday, ['Wednesday', 'Monday'])
	row = db.session.query(Availability).filter_by(user_id=MEMBER_ID, emergency_id=1).filter(
		Availability.timeframe.in_(availability_timeframes()[0])).one()
	assert available_weekdays(row.dates) == ['Monday', 'Wednesday']
	assert row.dates.startswith("['Monday, ")
	assert reported_days(MEMBER_ID, 1, monday) == ['Monday', 'Wednesday']
	save_week(MEMBER_ID, 1, monday, [])
	assert reported_days(MEMBER_ID, 1, monday) == []
	assert db.session.query(Availability).filter(Availability.user_id == MEMBER_ID,
	                                             Availability.timeframe.in_(week_keys(monday))).count() == 1


def test_weekly_prompt_goes_to_members_on_open_responses(app, slack, people):
	job = enqueue('send_availability_prompts')
	assert job.result['asked'] >= 1
	posted = {c[1]['channel']: c[1] for c in slack.to('chat.postMessage')}
	assert 'U0MEMBER' in posted
	blocks = json.loads(posted['U0MEMBER']['blocks'])
	assert 'Test Flood' in blocks[0]['text']['text']
	ids = [e['action_id'] for e in blocks[1]['elements']]
	assert ids[0] == B.AVAILABILITY_WEEKDAYS and B.AVAILABILITY_NONE in ids
	assert B.AVAILABILITY_SAME not in ids  # nothing reported this week
	# a second run the same week sends nothing new
	slack.calls.clear()
	enqueue('send_availability_prompts', week_start=next_monday().isoformat())
	assert 'U0MEMBER' not in [c[1]['channel'] for c in slack.to('chat.postMessage')]


def test_weekly_prompt_respects_opt_out(app, slack, people):
	set_preference(MEMBER_ID, 'none', kind='availability_request')
	enqueue('send_availability_prompts')
	assert 'U0MEMBER' not in [c[1]['channel'] for c in slack.to('chat.postMessage')]
	log = db.session.query(NotificationLog).filter_by(user_id=MEMBER_ID, kind='availability_request').one()
	assert log.status == 'skipped'


def test_weekly_prompt_skips_closed_emergencies(app, slack, people):
	db.session.get(Emergency, 1).emergency_status = 'Closed'
	db.session.commit()
	assert enqueue('send_availability_prompts').result['asked'] == 0


def test_scheduled_job_can_be_turned_off(app, slack, people, monkeypatch):
	from SIMS_Portal.slack.tasks import run_availability_prompts
	monkeypatch.setitem(app.config, 'SLACK_AVAILABILITY_PROMPTS', False)
	run_availability_prompts()
	assert slack.to('chat.postMessage') == []


def _avail_value(monday, ids=(1,)):
	return json.dumps({'w': monday.isoformat(), 'e': list(ids)})


@pytest.mark.parametrize('action_id, expected', [
	(B.AVAILABILITY_WEEKDAYS, ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']),
	(B.AVAILABILITY_NONE, []),
])
def test_one_tap_availability(app, client, slack, people, action_id, expected):
	monday = next_monday()
	_post(client, _click(action_id, _avail_value(monday), slack_user='U0MEMBER'))
	assert reported_days(MEMBER_ID, 1, monday) == expected
	[reply] = _responses(slack)
	assert reply['replace_original'] is True and reply['text'].startswith('Saved for')
	# clicking again (or another button) just replaces it
	_post(client, _click(B.AVAILABILITY_NONE, _avail_value(monday), slack_user='U0MEMBER'))
	assert reported_days(MEMBER_ID, 1, monday) == []


def test_same_as_this_week(app, client, slack, people):
	monday = next_monday()
	save_week(MEMBER_ID, 1, monday - timedelta(weeks=1), ['Monday', 'Tuesday'])
	_post(client, _click(B.AVAILABILITY_SAME, _avail_value(monday), slack_user='U0MEMBER'))
	assert reported_days(MEMBER_ID, 1, monday) == ['Monday', 'Tuesday']


def test_same_as_this_week_with_nothing_to_copy(app, client, slack, people):
	_post(client, _click(B.AVAILABILITY_SAME, _avail_value(next_monday()), slack_user='U0MEMBER'))
	assert reported_days(MEMBER_ID, 1, next_monday()) is None
	assert "didn't report this week" in _responses(slack)[0]['text']


@pytest.mark.parametrize('case', ['not assigned', 'closed', 'past week', 'garbage'])
def test_availability_refusals(app, client, slack, people, case):
	monday, slack_user = next_monday(), 'U0MEMBER'
	value = _avail_value(monday)
	if case == 'not assigned':
		slack_user = 'U0OTTO'  # only an expired coordinator assignment, ended long ago
	elif case == 'closed':
		db.session.get(Emergency, 1).emergency_status = 'Closed'
		db.session.commit()
	elif case == 'past week':
		value = _avail_value(monday - timedelta(weeks=3))
	else:
		value = '{"w": "nope"}'
	_post(client, _click(B.AVAILABILITY_WEEKDAYS, value, slack_user=slack_user))
	assert db.session.query(Availability).filter(Availability.timeframe.in_(week_keys(monday)),
	                                             Availability.user_id.in_([MEMBER_ID, OLD_COORD_ID])).count() == 0
	assert _responses(slack)[0]['response_type'] == 'ephemeral'


# ---- Sign in with Slack ---------------------------------------------------------------------

@pytest.fixture
def oidc(app, slack, monkeypatch):
	monkeypatch.setitem(app.config, 'SLACK_CLIENT_ID', 'client-123')
	monkeypatch.setitem(app.config, 'SLACK_CLIENT_SECRET', 'shh')
	return slack


def _jwt(claims):
	enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip('=')  # noqa: E731
	return f'{enc({"alg": "RS256"})}.{enc(claims)}.sig'


def _start(client):
	resp = client.get('/login/slack?next=/emergencies')
	assert resp.status_code == 302
	url = urlsplit(resp.headers['Location'])
	assert (url.netloc, url.path) == ('slack.com', '/openid/connect/authorize')
	return {k: v[0] for k, v in parse_qs(url.query).items()}


def _finish(client, fake, params, **overrides):
	claims = {
		'iss': 'https://slack.com', 'aud': 'client-123', 'exp': time.time() + 300, 'nonce': params['nonce'],
		'sub': 'U0MEMBER', 'https://slack.com/user_id': 'U0MEMBER', 'https://slack.com/team_id': TEAM,
		'email': 'member@example.org', 'email_verified': True, 'given_name': 'Max', 'family_name': 'Member',
	}
	claims.update(overrides)
	claims = {k: v for k, v in claims.items() if v is not None}
	fake.token_reply = {'ok': True, 'access_token': 'xoxp', 'id_token': _jwt(claims)}
	return client.get(f'/login/slack/callback?code=abc&state={params["state"]}')


def _signed_in_as(client):
	with client.session_transaction() as sess:
		return sess.get('_user_id')


def test_sign_in_is_hidden_until_configured(app, client):
	assert b'Sign in with Slack' not in client.get('/login').data
	assert client.get('/login/slack').status_code == 404
	assert client.get('/login/slack/callback?code=x&state=y').status_code == 404


def test_sign_in_button_shows_when_configured(app, client, oidc):
	assert b'Sign in with Slack' in client.get('/login').data
	params = _start(client)
	assert params['team'] == TEAM and params['client_id'] == 'client-123' and 'openid' in params['scope']
	assert params['redirect_uri'].endswith('/login/slack/callback')


def test_sign_in_by_slack_id(app, client, oidc, people):
	params = _start(client)
	resp = _finish(client, oidc, params)
	assert resp.status_code == 302 and resp.headers['Location'].endswith('/emergencies')
	assert _signed_in_as(client) == str(MEMBER_ID)
	assert db.session.query(Log).filter(Log.message == f'[INFO] User {MEMBER_ID} logged in with Slack.').count() == 1
	[token_call] = oidc.to('openid.connect.token')
	assert token_call[1]['code'] == 'abc' and token_call[1]['client_secret'] == 'shh'


def test_sign_in_by_verified_email_links_the_slack_id(app, client, oidc):
	params = _start(client)
	_finish(client, oidc, params, sub='U0NEWID', **{'https://slack.com/user_id': 'U0NEWID', 'email': 'MEMBER@example.org'})
	assert _signed_in_as(client) == str(MEMBER_ID)
	db.session.expire_all()
	assert db.session.get(User, MEMBER_ID).slack_id == 'U0NEWID'


def test_unverified_email_is_not_trusted(app, client, oidc):
	params = _start(client)
	resp = _finish(client, oidc, params, sub='U0NEWID', email_verified=False, **{'https://slack.com/user_id': 'U0NEWID'})
	assert _signed_in_as(client) is None and resp.headers['Location'].endswith('/register')
	assert db.session.get(User, MEMBER_ID).slack_id is None


def test_email_linked_to_another_slack_account_is_refused(app, client, oidc, people):
	params = _start(client)
	_finish(client, oidc, params, sub='U0IMPOSTOR', **{'https://slack.com/user_id': 'U0IMPOSTOR'})
	assert _signed_in_as(client) is None


def test_unknown_people_are_sent_to_registration_not_created(app, client, oidc):
	users = db.session.query(User).count()
	params = _start(client)
	resp = _finish(client, oidc, params, sub='U0TESS', email='tess@example.org', given_name='Tess', family_name='Sample',
	               **{'https://slack.com/user_id': 'U0TESS'})
	assert resp.headers['Location'].endswith('/register')
	assert db.session.query(User).count() == users and _signed_in_as(client) is None
	page = client.get('/register').get_data(as_text=True)
	assert 'value="Tess"' in page and 'value="tess@example.org"' in page and 'value="U0TESS"' in page


@pytest.mark.parametrize('override', [
	{'https://slack.com/team_id': 'T0OTHER'},
	{'aud': 'someone-else'},
	{'iss': 'https://evil.example'},
	{'exp': time.time() - 3600},
	{'nonce': 'replayed'},
])
def test_bad_tokens_are_refused(app, client, oidc, people, override):
	params = _start(client)
	resp = _finish(client, oidc, params, **override)
	assert _signed_in_as(client) is None and resp.headers['Location'].endswith('/login')


def test_state_must_match_and_is_single_use(app, client, oidc, people):
	params = _start(client)
	assert _finish(client, oidc, {**params, 'state': 'forged'}).headers['Location'].endswith('/login')
	assert _signed_in_as(client) is None
	# the flow was used up by the failed attempt
	assert _finish(client, oidc, params).headers['Location'].endswith('/login')
	assert _signed_in_as(client) is None


@pytest.mark.parametrize('status, signed_in', [('Pending', False), ('Removed', False), ('Inactive', True)])
def test_account_status_on_slack_sign_in(app, client, oidc, people, status, signed_in):
	db.session.get(User, MEMBER_ID).status = status
	db.session.commit()
	_finish(client, oidc, _start(client))
	assert (_signed_in_as(client) == str(MEMBER_ID)) is signed_in
	if status == 'Inactive':
		db.session.expire_all()
		assert db.session.get(User, MEMBER_ID).status == 'Active'


def test_slack_error_or_cancel_goes_back_to_login(app, client, oidc, people):
	_start(client)
	assert client.get('/login/slack/callback?error=access_denied').headers['Location'].endswith('/login')
	params = _start(client)
	oidc.token_reply = {'ok': False, 'error': 'invalid_code'}
	assert client.get(f'/login/slack/callback?code=abc&state={params["state"]}').headers['Location'].endswith('/login')
	assert _signed_in_as(client) is None


def test_already_signed_in_members_skip_slack(app, client, oidc):
	_login(client, MEMBER_ID)
	assert client.get('/login/slack').headers['Location'].endswith('/dashboard')
