"""The notification service: Slack DM first, email fallback, preferences, the log, and the wired-up spots."""
import io
from datetime import date, datetime, timedelta

import pytest

from SIMS_Portal import db
from SIMS_Portal.jobs import claim_next, run_job
from SIMS_Portal.models import Assignment, Job, Log, NotificationLog, User
from SIMS_Portal.notifications import notify, plain_text, set_preference
from SIMS_Portal.users import utils as users_utils
from tests.conftest import _login
from tests.seed import ADMIN_ID, MEMBER_ID


class FakeSlack:
	"""Stands in for requests.post to chat.postMessage; answers with `reply` (or raises it)."""

	def __init__(self, reply=None):
		self.sent = []
		self.reply = reply or {'ok': True}

	def __call__(self, url, data, timeout):
		assert url == 'https://slack.com/api/chat.postMessage'
		if isinstance(self.reply, Exception):
			raise self.reply
		self.sent.append((data['channel'], data['text']))

		class Response:
			status_code = 200
			json = staticmethod(lambda: self.reply)
		return Response()


class FakeSMTP:
	sent = []

	def __init__(self, host, port, timeout):
		self.host = host

	def __enter__(self):
		return self

	def __exit__(self, *exc):
		return False

	def starttls(self):
		pass

	def login(self, user, password):
		pass

	def send_message(self, msg):
		FakeSMTP.sent.append(msg)


@pytest.fixture
def slack(app, monkeypatch):
	monkeypatch.setitem(app.config, 'SIMS_PORTAL_SLACK_BOT', 'xoxb-test')
	fake = FakeSlack()
	monkeypatch.setattr(users_utils.requests, 'post', fake)
	return fake


@pytest.fixture
def mail(app, monkeypatch):
	monkeypatch.setitem(app.config, 'MAIL_SERVER', 'smtp.example.org')
	FakeSMTP.sent = []
	monkeypatch.setattr('SIMS_Portal.notifications.email.smtplib.SMTP', FakeSMTP)
	return FakeSMTP.sent


def _set_slack_id(user_id, slack_id):
	db.session.get(User, user_id).slack_id = slack_id
	db.session.commit()


def _logs(user_id=MEMBER_ID):
	db.session.expire_all()
	return [(n.kind, n.channel, n.status) for n in db.session.query(NotificationLog).filter_by(user_id=user_id).order_by(NotificationLog.id)]


def test_unknown_kinds_are_refused(app):
	with pytest.raises(ValueError):
		notify(MEMBER_ID, 'no_such_kind')


def test_members_with_slack_get_a_dm(app, slack):
	_set_slack_id(MEMBER_ID, 'U0MEMBER')
	job = notify(MEMBER_ID, 'account_approved', approver_name='K. Example')
	assert job.name == 'deliver_notification' and job.status == 'succeeded'
	assert slack.sent == [('U0MEMBER', 'Hi Max, your SIMS registration has been approved by K. Example. You now have full access '
	                                   'to the SIMS Portal. I recommend logging in and updating your profile to help others learn more about you.')]
	assert _logs() == [('account_approved', 'slack', 'sent')]
	assert db.session.query(NotificationLog).filter_by(user_id=MEMBER_ID).one().job_id == job.id


def test_members_without_slack_get_an_email(app, slack, mail):
	notify(MEMBER_ID, 'product_review_requested', emergency_name='Cyclone Ilse 2026', emergency_id=7)
	assert slack.sent == []
	[msg] = mail
	assert msg['To'] == 'member@example.org' and msg['Subject'] == 'A product for Cyclone Ilse 2026 is waiting for your review'
	body = msg.get_content()
	assert 'Click here to review the product (https://rcrcsims.org/portfolio/review/7)' in body and '<https' not in body
	assert _logs() == [('product_review_requested', 'email', 'sent')]


def test_nothing_configured_is_logged_as_skipped(app):
	notify(MEMBER_ID, 'product_uploaded', title='Flood map', public_requested=False)
	[log] = db.session.query(NotificationLog).filter_by(user_id=MEMBER_ID).all()
	assert (log.channel, log.status) == ('none', 'skipped')
	assert 'no Slack ID' in log.error and 'MAIL_SERVER' in log.error


def test_slack_errors_that_retrying_cannot_fix_fall_back_to_email(app, slack, mail):
	_set_slack_id(MEMBER_ID, 'U0GONE')
	slack.reply = {'ok': False, 'error': 'user_not_found'}
	notify(MEMBER_ID, 'product_uploaded', title='Flood map', public_requested=True)
	assert len(mail) == 1 and 'review queue' in mail[0].get_content()
	assert _logs() == [('product_uploaded', 'email', 'sent')]


def test_slack_outages_are_retried_and_logged_once_they_give_up(app, slack, monkeypatch):
	monkeypatch.setitem(app.config, 'JOBS_EAGER', False)
	_set_slack_id(MEMBER_ID, 'U0MEMBER')
	slack.reply = {'ok': False, 'error': 'ratelimited'}
	job = notify(MEMBER_ID, 'account_approved', approver_name='K. Example')
	for attempt in range(1, job.max_attempts + 1):
		db.session.query(Job).filter_by(id=job.id).update({'run_at': datetime.utcnow() - timedelta(seconds=1)})
		db.session.commit()
		assert claim_next() == job.id
		run_job(job.id)
		db.session.expire_all()
		expected = [] if attempt < job.max_attempts else [('account_approved', 'slack', 'failed')]
		assert _logs() == expected
	assert db.session.get(Job, job.id).status == 'failed'


def test_network_errors_are_retried(app, slack, monkeypatch):
	monkeypatch.setitem(app.config, 'JOBS_EAGER', False)
	_set_slack_id(MEMBER_ID, 'U0MEMBER')
	slack.reply = ConnectionError('no route to slack.com')
	job = notify(MEMBER_ID, 'account_approved', approver_name='K. Example')
	claim_next()
	run_job(job.id)
	db.session.expire_all()
	job = db.session.get(Job, job.id)
	assert job.status == 'queued' and 'no route' in job.last_error


def test_preferences(app, slack, mail):
	_set_slack_id(MEMBER_ID, 'U0MEMBER')
	set_preference(MEMBER_ID, 'none', kind='product_uploaded')
	set_preference(MEMBER_ID, 'email')  # everything else by email
	notify(MEMBER_ID, 'product_uploaded', title='Flood map', public_requested=False)
	notify(MEMBER_ID, 'account_approved', approver_name='K. Example')
	assert slack.sent == [] and len(mail) == 1
	assert _logs() == [('product_uploaded', 'none', 'skipped'), ('account_approved', 'email', 'sent')]
	set_preference(MEMBER_ID, 'auto')
	notify(MEMBER_ID, 'account_approved', approver_name='K. Example')
	assert len(slack.sent) == 1
	with pytest.raises(ValueError):
		set_preference(MEMBER_ID, 'carrier pigeon')


def test_plain_text_for_email():
	assert plain_text('See *this* <https://rcrcsims.org/x|the page.>') == 'See this the page (https://rcrcsims.org/x)'


# --- the old helper still works the same ---------------------------------------------------

def test_send_slack_dm_still_returns_false_and_logs_on_errors(app, slack):
	assert users_utils.send_slack_dm('hello', 'U0MEMBER') is True
	slack.reply = {'ok': False, 'error': 'channel_not_found'}
	assert users_utils.send_slack_dm('hello', 'U0NOPE') is False
	assert db.session.query(Log).filter(Log.message == '[ERROR] send_slack_dm() failed: channel_not_found').count() == 1


# --- wired-up spots ---------------------------------------------------------------------

def test_approving_a_registration_notifies_the_member(app, admin_client, slack):
	pending = User(id=60, firstname='Kay', lastname='Example', email='kay@example.org', password='x', status='Pending',
	               slack_id='U0KAY', is_admin=False, password_compliant=True)
	db.session.add(pending)
	db.session.commit()
	assert admin_client.post('/user/approve/60').status_code == 302
	assert slack.sent == [('U0KAY', 'Hi Kay, your SIMS registration has been approved by Ada Admin. You now have full access to the '
	                                'SIMS Portal. I recommend logging in and updating your profile to help others learn more about you.')]
	assert _logs(60) == [('account_approved', 'slack', 'sent')]


def test_uploading_a_public_product_tells_the_member_and_asks_the_coordinator(app, client, slack):
	member = db.session.get(User, MEMBER_ID)
	member.slack_id = 'U0MEMBER'
	db.session.add(User(id=61, firstname='Cora', lastname='Example', email='cora@example.org', password=member.password,
	                    status='Active', slack_id='U0CORA', is_admin=False, password_compliant=True))
	db.session.flush()
	db.session.add(Assignment(role='SIMS Remote Coordinator', start_date=date.today() - timedelta(days=3),
	                          end_date=date.today() + timedelta(days=3), remote=True, assignment_status='Active', user_id=61, emergency_id=1))
	db.session.commit()

	_login(client, MEMBER_ID)
	response = client.post(f'/portfolio/new_from_assignment/1/{MEMBER_ID}/1', data={
		'title': 'Flood Extent Map', 'description': 'Day 3', 'type': 'Map', 'format': 'PDF', 'external': 'y',
		'file': (io.BytesIO(b'%PDF-1.4'), 'map.pdf'),
	}, content_type='multipart/form-data')
	assert response.status_code == 302
	sent = dict(slack.sent)
	assert sent['U0MEMBER'].startswith('You have successfully posted Flood Extent Map to the portal! Since you have requested')
	assert sent['U0CORA'].startswith('A remote supporter for Test Flood has posted a product')
	assert sent['U0CORA'].endswith('<https://rcrcsims.org/portfolio/review/1|Click here to review the product.>')
	assert _logs(MEMBER_ID) == [('product_uploaded', 'slack', 'sent')]
	assert _logs(61) == [('product_review_requested', 'slack', 'sent')]


def test_a_personal_upload_does_not_ask_for_a_review(app, member_client, slack):
	_set_slack_id(MEMBER_ID, 'U0MEMBER')
	member_client.post(f'/portfolio/new_from_assignment/1/{MEMBER_ID}/1', data={
		'title': 'Flood Extent Map', 'description': 'Day 3', 'type': 'Map', 'format': 'PDF',
		'file': (io.BytesIO(b'%PDF-1.4'), 'map.pdf'),
	}, content_type='multipart/form-data')
	assert [channel for channel, _ in slack.sent] == ['U0MEMBER']
	assert 'marked as "Personal"' in slack.sent[0][1]
	assert db.session.query(NotificationLog).filter(NotificationLog.user_id == ADMIN_ID).count() == 0


def test_a_coordinator_whose_rights_expired_is_not_asked_to_review(app, client, slack):
	# the coordinator assignment ended well past the grace period, so their rights are gone
	member = db.session.get(User, MEMBER_ID)
	member.slack_id = 'U0MEMBER'
	db.session.add(User(id=62, firstname='Otto', lastname='Example', email='otto@example.org', password=member.password,
	                    status='Active', slack_id='U0OTTO', is_admin=False, password_compliant=True))
	db.session.flush()
	db.session.add(Assignment(role='SIMS Remote Coordinator', start_date=date.today() - timedelta(days=400),
	                          end_date=date.today() - timedelta(days=300), remote=True, assignment_status='Active', user_id=62, emergency_id=1))
	db.session.commit()

	_login(client, MEMBER_ID)
	client.post(f'/portfolio/new_from_assignment/1/{MEMBER_ID}/1', data={
		'title': 'Flood Extent Map', 'description': 'Day 3', 'type': 'Map', 'format': 'PDF', 'external': 'y',
		'file': (io.BytesIO(b'%PDF-1.4'), 'map.pdf'),
	}, content_type='multipart/form-data')
	assert 'U0OTTO' not in dict(slack.sent)
	assert _logs(62) == []
