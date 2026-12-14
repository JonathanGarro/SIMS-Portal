"""
One way to tell a member something: `notify(user, kind, **context)`.

    from SIMS_Portal.notifications import notify
    notify(user, 'account_approved', approver_name='K. Example')

- Each kind has a message function below (`@message('kind')`) that turns the context
  into a subject and text. Context must be JSON-friendly (names, titles, ids).
- Delivery runs as a `deliver_notification` job (in the worker; inline in eager mode),
  so a slow or broken Slack never holds up a page, and transient failures are retried.
- Channels, in order: Slack DM (members with a Slack ID), then email (when MAIL_SERVER is
  configured). A member's preference (NotificationPreference: 'auto', 'slack', 'email' or
  'none', for one kind or '*' for all) can narrow that.
- Every delivery is written to notification_log: sent, skipped (and why) or failed.
"""
import re
from dataclasses import dataclass, replace

from flask import current_app

from SIMS_Portal import db
from SIMS_Portal.jobs import current_job, enqueue, task
from SIMS_Portal.models import NotificationLog, NotificationPreference, User

CHANNELS = ('slack', 'email')
PREFERENCES = ('auto', 'slack', 'email', 'none')


@dataclass(frozen=True)
class Message:
	subject: str
	text: str  # Slack mrkdwn: <url|label> links and *bold*; turned into plain text for email
	blocks: list = None  # Block Kit for Slack (SIMS_Portal/slack/blocks.py); `text` stays the fallback
	ref: str = None  # what the message's buttons act on; the sent message is recorded under it


MESSAGES = {}


def message(kind):
	def register(func):
		MESSAGES[kind] = func
		return func
	return register


# --- messages (wording unchanged from the inline Slack DMs they replace) -------------

@message('account_approved')
def _account_approved(user, approver_name):
	return Message(
		'Your SIMS Portal registration is approved',
		"Hi {}, your SIMS registration has been approved by {}. You now have full access to the SIMS Portal. "
		"I recommend logging in and updating your profile to help others learn more about you.".format(user.firstname, approver_name),
	)


@message('product_uploaded')
def _product_uploaded(user, title, public_requested, product_id=None):
	if public_requested:
		text = ('You have successfully posted {} to the portal! Since you have requested that it be publicly visible, it has been '
		        'added to the review queue for a SIMS Remote Coordinator. In the meantime, the product will be visible to logged-in '
		        'members on your profile page, on the page for this emergency, and on your individual assignment page.').format(title)
	else:
		text = ('You have successfully posted {} to the portal! It has been marked as "Personal", and is now visible to logged-in '
		        'members on your profile page, on the page for this emergency, and on your individual assignment page.').format(title)
	return Message(f'Your product {title} is on the SIMS Portal', text)


@message('product_review_requested')
def _product_review_requested(user, emergency_name, emergency_id, product_id=None):
	return Message(
		f'A product for {emergency_name} is waiting for your review',
		'A remote supporter for {} has posted a product that they have requested to be made publicly available. As a SIMS '
		'Remote Coordinator for this emergency, you are asked to review it and either approve or reject it. '
		'<https://rcrcsims.org/portfolio/review/{}|Click here to review the product.>'.format(emergency_name, emergency_id),
	)


@message('product_approved')
def _product_approved(user, title, product_id, reviewer_name, note=None):
	text = ('Good news: *{}* has been approved for public sharing by {}. It now appears on the public portfolio. '
	        '<https://rcrcsims.org/portfolio/view/{}|View the product.>').format(title, reviewer_name, product_id)
	if note:
		text += f'\nTheir note: {note}'
	return Message(f'{title} is approved for public sharing', text)


@message('product_rejected')
def _product_rejected(user, title, product_id, reviewer_name, reason, note=None):
	text = ('{} has kept *{}* visible to SIMS members only, and not on the public portfolio.\nReason: {}'
	        ).format(reviewer_name, title, reason)
	if note:
		text += f'\nTheir note: {note}'
	text += ('\nYou can make changes and ask for it to be shared again from the product page. '
	         '<https://rcrcsims.org/portfolio/view/{}|Open the product.>').format(product_id)
	return Message(f'{title} was not approved for public sharing', text)


@message('request_submitted')
def _request_submitted(user, emergency_name, title, requester, priority, url, due=None):
	due_text = f', needed by {due}' if due else ''
	return Message(
		f'New request for {emergency_name}: {title}',
		'{} asked SIMS for *{}* on {} ({} priority{}). As a SIMS Remote Coordinator for this emergency, please '
		'triage it: accept it and find someone, or decline it with a reason. <{}|Open the request.>'.format(
			requester, title, emergency_name, priority.lower(), due_text, url),
	)


@message('request_assigned')
def _request_assigned(user, emergency_name, title, assigned_by, url, due=None):
	due_text = f' It is needed by {due}.' if due else ''
	return Message(
		f'You are on a request for {emergency_name}: {title}',
		'Hi {}, {} put you on the request *{}* for {}.{} Link the product to the request when it is ready, '
		'and it is marked delivered. <{}|Open the request.>'.format(user.firstname, assigned_by, title, emergency_name, due_text, url),
	)


# what each kind is, for the notification settings page (every kind needs an entry)
KIND_LABELS = {
	'account_approved': ('Registration approved', 'When an admin approves your SIMS Portal account.'),
	'product_uploaded': ('Product uploaded', 'Confirmation when a product is uploaded for one of your assignments.'),
	'product_review_requested': ('Products to review', "When a member asks for a product to be shared publicly on an emergency you coordinate."),
	'product_approved': ('Product approved', 'When a product you made or worked on is approved for public sharing.'),
	'product_rejected': ('Product kept members only', 'When a reviewer keeps your product members only, with their reason.'),
	'request_submitted': ('New requests', 'When someone asks SIMS for help on an emergency you coordinate.'),
	'request_assigned': ('Requests you are on', 'When a coordinator puts you on a request.'),
}


# --- API --------------------------------------------------------------------------------

def notify(user, kind, idempotency_key=None, **context):
	"""Queue a notification for a member (a User or a user id). Returns the job."""
	if kind not in MESSAGES:
		raise ValueError(f'Unknown notification kind {kind!r}')
	user_id = user if isinstance(user, int) else user.id
	return enqueue('deliver_notification', idempotency_key=idempotency_key, user_id=user_id, kind=kind, context=context)


def set_preference(user_id, channel, kind='*'):
	"""How a member wants to hear about `kind` ('*' for everything): auto, slack, email or none."""
	if channel not in PREFERENCES:
		raise ValueError(f'channel must be one of {PREFERENCES}')
	pref = db.session.query(NotificationPreference).filter_by(user_id=user_id, kind=kind).first()
	if pref is None:
		pref = NotificationPreference(user_id=user_id, kind=kind, channel=channel)
		db.session.add(pref)
	pref.channel = channel
	db.session.commit()
	return pref


def clear_preference(user_id, kind):
	"""Forget a member's choice for one kind, so their '*' choice (or 'auto') applies again."""
	db.session.query(NotificationPreference).filter_by(user_id=user_id, kind=kind).delete()
	db.session.commit()


def preferences_for(user_id):
	"""A member's saved choices: {kind or '*': channel}."""
	return {p.kind: p.channel for p in db.session.query(NotificationPreference).filter(NotificationPreference.user_id == user_id)}


def preferred_channel(user_id, kind):
	prefs = {p.kind: p.channel for p in db.session.query(NotificationPreference).filter(
		NotificationPreference.user_id == user_id, NotificationPreference.kind.in_((kind, '*')))}
	return prefs.get(kind) or prefs.get('*') or 'auto'


# --- delivery ---------------------------------------------------------------------------

class Unavailable(Exception):
	"""This channel can't reach the member (no Slack ID, email not set up...): try the next."""


_SLACK_LINK = re.compile(r'<(https?://[^|>]+)\|([^>]+)>')


def plain_text(text):
	"""Slack mrkdwn to plain text: <url|label> becomes 'label (url)', *bold* loses its stars."""
	text = _SLACK_LINK.sub(lambda m: f'{m.group(2).rstrip(".")} ({m.group(1)})', text)
	return re.sub(r'\*([^*\n]+)\*', r'\1', text)


def _send_slack(user, msg):
	from SIMS_Portal.users.utils import SlackSendError, post_slack_dm
	if not user.slack_id:
		raise Unavailable('no Slack ID')
	try:
		sent = post_slack_dm(msg.text, user.slack_id, blocks=msg.blocks)
	except SlackSendError as e:
		if e.permanent:
			raise Unavailable(f'Slack: {e.error}') from None
		raise  # rate limited, Slack down: retry the job
	if msg.ref:
		from SIMS_Portal.slack.tasks import record_sent
		record_sent(msg.ref, user.id, sent)


def _send_email(user, msg):
	from SIMS_Portal.notifications.email import EmailNotConfigured, send_email
	if not user.email:
		raise Unavailable('no email address')
	try:
		send_email(user.email, msg.subject, plain_text(msg.text))
	except EmailNotConfigured:
		raise Unavailable('email is not set up (MAIL_SERVER)') from None


_SENDERS = {'slack': _send_slack, 'email': _send_email}


def _log(user_id, kind, channel, status, error=None):
	job = current_job()
	db.session.add(NotificationLog(user_id=user_id, kind=kind, channel=channel, status=status,
	                               error=error[:2000] if error else None, job_id=job.id if job else None))
	db.session.commit()


@task('deliver_notification', max_attempts=4, timeout=60, backoff_base=60)
def deliver_notification(user_id, kind, context):
	user = db.session.get(User, user_id)
	if user is None:
		return {'outcome': 'no-user'}
	if kind not in MESSAGES:
		_log(user_id, kind, 'none', 'failed', f'Unknown notification kind {kind!r}')
		return {'outcome': 'unknown-kind'}
	msg = MESSAGES[kind](user, **context)
	from SIMS_Portal.slack.blocks import for_notification
	blocks, ref = for_notification(kind, user, msg, context)  # buttons, when the Slack app allows them
	if blocks:
		msg = replace(msg, blocks=blocks, ref=ref)

	preference = preferred_channel(user_id, kind)
	if preference == 'none':
		_log(user_id, kind, 'none', 'skipped', 'turned off by the member')
		return {'outcome': 'skipped'}
	order = CHANNELS if preference == 'auto' else (preference,)

	reasons = []
	for channel in order:
		try:
			_SENDERS[channel](user, msg)
		except Unavailable as e:
			reasons.append(f'{channel}: {e}')
			continue
		except Exception as e:
			job = current_job()
			if job is None or job.is_last_attempt:
				db.session.rollback()
				_log(user_id, kind, channel, 'failed', str(e))
			raise
		_log(user_id, kind, channel, 'sent')
		return {'outcome': 'sent', 'channel': channel}

	current_app.logger.info(f'Notification {kind} for user {user_id} not sent: {"; ".join(reasons)}')
	_log(user_id, kind, 'none', 'skipped', '; '.join(reasons))
	return {'outcome': 'skipped'}
