"""
Queue jobs for the Slack front door, and the bookkeeping of interactive messages.

- ``record_sent``: called by the notification service after a DM with buttons goes out.
- ``mark_resolved`` + ``slack_update_copies``: once someone acts, every copy of the request
  (each coordinator's DM) is updated in place to the outcome.
- ``slack_respond``: answer a click through its response_url.
- ``send_availability_prompts``: the weekly availability DM (``scheduler.JOBS``).
"""
from datetime import date, datetime, timedelta

from flask import current_app

from SIMS_Portal import db
from SIMS_Portal.jobs import PermanentError, enqueue, task
from SIMS_Portal.models import Assignment, Emergency, Portfolio, SlackMessage, User
from SIMS_Portal.slack import blocks as B
from SIMS_Portal.slack import messages  # noqa: F401  (registers the notification kinds)
from SIMS_Portal.users.utils import SlackSendError


def record_sent(ref, user_id, sent):
	"""Remember where a message with buttons went (Slack's channel and ts), under its ref."""
	channel, ts = (sent or {}).get('channel'), (sent or {}).get('ts')
	if not channel or not ts:
		return None
	row = db.session.query(SlackMessage).filter_by(channel=channel, ts=ts).first()
	if row is None:
		row = SlackMessage(ref=ref, user_id=user_id, channel=channel, ts=ts)
		db.session.add(row)
	return row


def mark_resolved(ref, actor, text):
	db.session.query(SlackMessage).filter(SlackMessage.ref == ref, SlackMessage.resolved_at.is_(None)).update(
		{'resolved_at': datetime.utcnow(), 'resolved_by_id': actor.id if actor else None, 'resolved_text': text},
		synchronize_session=False)
	db.session.commit()


def resolved_blocks(ref):
	"""(text, blocks) showing the outcome of a settled request, or (None, None)."""
	kind, _, raw_id = ref.partition(':')
	row = db.session.query(SlackMessage).filter(SlackMessage.ref == ref, SlackMessage.resolved_text.isnot(None)).first()
	if kind == 'product_review':
		product = db.session.get(Portfolio, int(raw_id))
		emergency = db.session.get(Emergency, product.emergency_id) if product else None
		if product and emergency:
			text = row.resolved_text if row else B.product_outcome_text(product)
			return text, B.product_resolved_blocks(product, emergency, text)
	elif kind == 'member_approval':
		member = db.session.get(User, int(raw_id))
		if member:
			text = row.resolved_text if row else B.member_outcome_text(member)
			return text, B.member_resolved_blocks(member, text)
	return None, None


@task('slack_update_copies', max_attempts=4, timeout=120, backoff_base=30)
def slack_update_copies(ref, skip=None, also=None):
	"""
	Update every recorded copy of a settled request (plus `also`, [[channel, ts]...]) to show
	its outcome, except `skip` (the clicked one, already replaced through its response_url).
	"""
	from SIMS_Portal.slack import api
	text, blocks = resolved_blocks(ref)
	if blocks is None:
		raise PermanentError(f'Nothing to show for {ref}')
	targets = {(m.channel, m.ts) for m in db.session.query(SlackMessage).filter(SlackMessage.ref == ref)}
	targets |= {tuple(t) for t in (also or []) if t and all(t)}
	targets -= {tuple(skip)} if skip else set()
	updated, gone, retry = 0, 0, None
	for channel, ts in sorted(targets):
		try:
			api.update_message(channel, ts, text, blocks)
			updated += 1
		except SlackSendError as e:
			if e.permanent:
				gone += 1
			else:
				retry = e
	if retry is not None:
		raise retry  # rate limited or Slack down: try again (updates are idempotent)
	return {'updated': updated, 'gone': gone}


@task('slack_respond', max_attempts=3, timeout=30, backoff_base=5)
def slack_respond(response_url, payload):
	from SIMS_Portal.slack import api
	try:
		api.respond(response_url, payload)
	except SlackSendError as e:
		if e.permanent:
			raise PermanentError(e.error) from None
		raise
	return {'ok': True}


# ---- the weekly availability question -------------------------------------------------------

def members_to_ask(monday):
	"""{user: [emergency, ...]}: active members with an assignment on an open emergency running into that week."""
	from SIMS_Portal.slack.actions import CLOSED_EMERGENCY_STATUSES
	rows = db.session.query(User, Emergency).join(Assignment, Assignment.user_id == User.id) \
		.join(Emergency, Emergency.id == Assignment.emergency_id).filter(
			User.status == 'Active',
			Emergency.emergency_status.notin_(CLOSED_EMERGENCY_STATUSES),
			db.or_(Assignment.assignment_status.is_(None), Assignment.assignment_status != 'Removed'),
			db.or_(Assignment.end_date.is_(None), Assignment.end_date >= monday),
			db.or_(Assignment.start_date.is_(None), Assignment.start_date <= monday + timedelta(days=6)),
		).order_by(User.id, Emergency.emergency_name).all()
	members = {}
	for user, emergency in rows:
		members.setdefault(user, [])
		if emergency not in members[user]:
			members[user].append(emergency)
	return members


@task('send_availability_prompts', max_attempts=1, timeout=1800)
def send_availability_prompts(week_start=None):
	"""
	Ask every member on an open response when they can support next week. Each member gets
	one message (per week: the idempotency key stops a second run sending it twice), through
	notify(), so their notification preferences apply: 'none' for 'availability_request'
	(or everything) turns it off, 'email' sends an email with links instead.
	"""
	from SIMS_Portal.availability.store import next_monday, reported_days
	from SIMS_Portal.notifications import notify
	monday = date.fromisoformat(week_start) if week_start else next_monday()
	asked = 0
	for user, emergencies in members_to_ask(monday).items():
		this_week = None
		for e in emergencies:
			this_week = reported_days(user.id, e.id, monday - timedelta(weeks=1))
			if this_week is not None:
				break
		notify(user, 'availability_request', idempotency_key=f'availability_request:{user.id}:{monday.isoformat()}',
		       week_start=monday.isoformat(), emergency_ids=[e.id for e in emergencies], this_week_days=this_week)
		asked += 1
	current_app.logger.info(f'Availability prompts queued for {asked} members (week of {monday.isoformat()}).')
	return {'asked': asked, 'week_start': monday.isoformat()}


def run_availability_prompts():
	"""The scheduled job (scheduler.JOBS): queue the prompts, unless turned off."""
	if not current_app.config.get('SLACK_AVAILABILITY_PROMPTS', True):
		current_app.logger.info('SLACK_AVAILABILITY_PROMPTS is off; no availability prompts sent.')
		return
	enqueue('send_availability_prompts', idempotency_key=f'send_availability_prompts:{date.today().isoformat()}')
