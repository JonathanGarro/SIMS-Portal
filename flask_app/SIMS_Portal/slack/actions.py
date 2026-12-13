"""
What each Slack button does: a small registry, ``action_id -> handler(actor, value, payload)``.

The actor is the Portal member the clicking Slack user maps to (``slack_member``). Handlers
check ``permissions.py`` exactly as the matching web route does, load every record again
(button values are only hints), and are idempotent: the decision is taken under a row lock,
and a second click, by the same person or another, is told it is already done.

Handlers return a ``Reply``; ``routes.py`` turns it into Slack calls (made by queue jobs, so
the request is answered well inside Slack's 3 seconds). Only opening a modal happens inside
the request, because its trigger_id expires after 3 seconds.
"""
import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from flask import current_app

from SIMS_Portal import db
from SIMS_Portal.models import BLOCKED_ACCOUNT_STATUSES, Assignment, Emergency, Log, Portfolio, User
from SIMS_Portal.permissions import can_approve_members, can_review_products, can_view_emergency
from SIMS_Portal.slack import blocks as B
from SIMS_Portal.slack import portal_url

CLOSED_EMERGENCY_STATUSES = ('Closed', 'Removed')
WEEKDAYS_MON_FRI = B.WEEKDAYS[:5]


@dataclass
class Reply:
	blocks: list = None  # replace the clicked message with these
	text: str = ''  # the replacement's notification text
	ephemeral: str = None  # a note only the clicker sees; the message stays
	resolve_ref: str = None  # this request is settled: record it and update every copy
	resolved_text: str = None


ACTIONS = {}


def action(action_id):
	def register(func):
		ACTIONS[action_id] = func
		return func
	return register


def slack_member(slack_user_id):
	"""The Portal member behind a Slack user id, or None (unknown, ambiguous, pending or removed)."""
	if not slack_user_id:
		return None
	users = db.session.query(User).filter(User.slack_id == slack_user_id).limit(2).all()
	if len(users) != 1 or users[0].status in BLOCKED_ACCOUNT_STATUSES:
		return None
	return users[0]


def _int(value):
	try:
		return int(value)
	except (TypeError, ValueError):
		return None


def _name(user):
	return f'{user.firstname} {user.lastname}'


# ---- products ---------------------------------------------------------------------------

def decide_product(product_id, reviewer, approve, reason=None, via='Slack'):
	"""
	Approve or reject a product waiting for review. Returns the product if this call decided
	it, or None if it was no longer waiting (someone already did). The row is locked, so two
	coordinators clicking at once can't both decide it.
	"""
	product = db.session.query(Portfolio).filter(Portfolio.id == product_id).with_for_update().first()
	if product is None or product.product_status != 'Pending Approval':
		db.session.commit()  # release the lock
		return None
	product.product_status = 'Approved' if approve else 'Personal'
	product.approver_id = reviewer.id
	product.approver_message = None if approve else reason
	verb = 'approved' if approve else 'rejected'
	db.session.add(Log(message=f'[INFO] User {reviewer.id} {verb} product {product.id} ({product.title}) from {via}.', user_id=reviewer.id))
	db.session.commit()
	if product.creator_id:
		from SIMS_Portal.notifications import notify
		notify(product.creator_id, 'product_review_decided', product_id=product.id, title=product.title,
		       approved=approve, reviewer_name=_name(reviewer), reason=reason)
	return product


def _product_and_emergency(value):
	product = db.session.get(Portfolio, _int(value)) if _int(value) else None
	emergency = db.session.get(Emergency, product.emergency_id) if product and product.emergency_id else None
	return product, emergency


def _not_reviewer(emergency):
	return (f"You can't review products for {emergency.emergency_name}: only its SIMS Remote Coordinators "
	        'and Portal admins can.')


def _already(ref, fallback):
	"""The outcome recorded when the request was settled, or what the record says now."""
	from SIMS_Portal.models import SlackMessage
	row = db.session.query(SlackMessage).filter(SlackMessage.ref == ref, SlackMessage.resolved_text.isnot(None)) \
		.order_by(SlackMessage.resolved_at).first()
	return row.resolved_text if row else fallback


def _product_already_done(product, emergency):
	outcome = _already(B.product_ref(product.id), B.product_outcome_text(product))
	return Reply(blocks=B.product_resolved_blocks(product, emergency, outcome), text=outcome,
	             ephemeral=f'Already done: {outcome}')


@action(B.PRODUCT_APPROVE)
def approve_product(actor, value, payload):
	product, emergency = _product_and_emergency(value)
	if product is None or emergency is None:
		return Reply(ephemeral='That product is no longer on the Portal.')
	if not can_review_products(actor, emergency):
		return Reply(ephemeral=_not_reviewer(emergency))
	decided = decide_product(product.id, actor, approve=True)
	db.session.refresh(product)
	if decided is None:
		return _product_already_done(product, emergency)
	outcome = B.product_outcome_text(product, actor, datetime.utcnow())
	return Reply(blocks=B.product_resolved_blocks(product, emergency, outcome), text=outcome,
	             resolve_ref=B.product_ref(product.id), resolved_text=outcome)


@action(B.PRODUCT_REJECT)
def open_reject_form(actor, value, payload):
	"""Reject needs a reason: open a modal asking for it (submitted to reject_product below)."""
	from SIMS_Portal.slack import api
	product, emergency = _product_and_emergency(value)
	if product is None or emergency is None:
		return Reply(ephemeral='That product is no longer on the Portal.')
	if not can_review_products(actor, emergency):
		return Reply(ephemeral=_not_reviewer(emergency))
	if product.product_status != 'Pending Approval':
		return _product_already_done(product, emergency)
	container = payload.get('container') or {}
	view = B.reject_modal(product, emergency, channel=container.get('channel_id'), ts=container.get('message_ts'),
	                      response_url=payload.get('response_url'))
	try:
		api.open_view(payload.get('trigger_id'), view)
	except Exception as e:
		current_app.logger.warning(f'Slack: could not open the reject form for product {product.id}: {e}')
		url = portal_url('portfolios.review_portfolio', dis_id=emergency.id)
		return Reply(ephemeral=f'Slack could not open the form. You can reject it on the Portal: {url}')
	return Reply()


def reject_product(actor, payload):
	"""
	The reject modal was submitted. Returns (response body for Slack, Reply for the original
	message). Problems are shown in the modal, next to the reason field.
	"""
	view = payload.get('view') or {}
	try:
		meta = json.loads(view.get('private_metadata') or '{}')
	except ValueError:
		meta = {}
	values = (view.get('state') or {}).get('values') or {}
	reason = ((values.get(B.REJECT_REASON_BLOCK) or {}).get(B.REJECT_REASON_INPUT) or {}).get('value') or ''
	reason = reason.strip()

	def error(text):
		return {'response_action': 'errors', 'errors': {B.REJECT_REASON_BLOCK: text}}, None

	product, emergency = _product_and_emergency(meta.get('product_id'))
	if product is None or emergency is None:
		return error('That product is no longer on the Portal.')
	if actor is None:
		return error("Your Slack account isn't linked to an active SIMS Portal account.")
	if not can_review_products(actor, emergency):
		return error(_not_reviewer(emergency))
	if len(reason) < 3:
		return error('Please say why, so the uploader can fix it.')
	decided = decide_product(product.id, actor, approve=False, reason=reason[:1000])
	db.session.refresh(product)
	if decided is None:
		return error('Already done: ' + _already(B.product_ref(product.id), B.product_outcome_text(product)))
	outcome = B.product_outcome_text(product, actor, datetime.utcnow())
	return None, Reply(blocks=B.product_resolved_blocks(product, emergency, outcome), text=outcome,
	                   resolve_ref=B.product_ref(product.id), resolved_text=outcome)


# ---- members ------------------------------------------------------------------------------

def decide_member(member_id, approver, via='Slack'):
	"""Approve a pending registration. Returns the member if this call approved it, else None."""
	member = db.session.query(User).filter(User.id == member_id).with_for_update().first()
	if member is None or member.status != 'Pending' or not member.slack_id:
		db.session.commit()
		return None
	member.status = 'Active'
	db.session.add(Log(message=f'[INFO] The registration request for user {member.id} has been approved from {via}.', user_id=approver.id))
	db.session.commit()
	from SIMS_Portal.notifications import notify
	notify(member, 'account_approved', approver_name=_name(approver))
	return member


@action(B.MEMBER_APPROVE)
def approve_member(actor, value, payload):
	member = db.session.get(User, _int(value)) if _int(value) else None
	if member is None:
		return Reply(ephemeral='That registration is no longer on the Portal.')
	if not can_approve_members(actor):
		return Reply(ephemeral="Only Portal admins can approve new members.")
	if member.status == 'Pending' and not member.slack_id:
		return Reply(ephemeral='This member has no Slack ID on their profile yet, so they can only be approved on the Portal.')
	decided = decide_member(member.id, actor)
	db.session.refresh(member)
	if decided is None:
		outcome = _already(B.member_ref(member.id), B.member_outcome_text(member))
		return Reply(blocks=B.member_resolved_blocks(member, outcome), text=outcome, ephemeral=f'Already done: {outcome}')
	outcome = B.member_outcome_text(member, actor, datetime.utcnow())
	return Reply(blocks=B.member_resolved_blocks(member, outcome), text=outcome,
	             resolve_ref=B.member_ref(member.id), resolved_text=outcome)


# ---- availability ---------------------------------------------------------------------------

def open_assignment_emergencies(user, emergency_ids, on=None):
	"""Of these emergencies, the open ones the member is assigned to (and may see)."""
	if not emergency_ids:
		return []
	on = on or date.today()
	rows = db.session.query(Emergency).join(Assignment, Assignment.emergency_id == Emergency.id).filter(
		Emergency.id.in_(emergency_ids),
		Emergency.emergency_status.notin_(CLOSED_EMERGENCY_STATUSES),
		Assignment.user_id == user.id,
		db.or_(Assignment.assignment_status.is_(None), Assignment.assignment_status != 'Removed'),
		db.or_(Assignment.end_date.is_(None), Assignment.end_date >= on),
	).distinct().order_by(Emergency.emergency_name).all()
	return [e for e in rows if can_view_emergency(user, e)]


def _availability(actor, value, choose):
	from SIMS_Portal.availability.store import reported_days, save_week
	try:
		data = json.loads(value or '{}')
		monday = date.fromisoformat(data['w'])
		ids = [int(i) for i in data['e']][:20]
	except (ValueError, KeyError, TypeError):
		return Reply(ephemeral='That button is out of date. Report your availability on the Portal instead.')
	today = date.today()
	if monday.weekday() != 0 or monday > today + timedelta(weeks=2):
		return Reply(ephemeral='That button is out of date. Report your availability on the Portal instead.')
	if monday + timedelta(days=6) < today:
		return Reply(ephemeral='That week is over, so there is nothing to report. A new question comes on Friday.')
	emergencies = open_assignment_emergencies(actor, ids, on=monday)
	if not emergencies:
		return Reply(ephemeral='None of those responses is open for you any more, so nothing was saved.')
	this_week = None
	for e in emergencies:
		this_week = reported_days(actor.id, e.id, monday - timedelta(weeks=1))
		if this_week is not None:
			break
	days = choose(this_week)
	if days is None:
		return Reply(ephemeral="You didn't report this week, so there is nothing to copy. Pick the days instead.")
	for e in emergencies:
		save_week(actor.id, e.id, monday, days, commit=False)
	db.session.add(Log(message=f'[INFO] User {actor.id} reported availability from Slack for the week of {monday.isoformat()}: {B.days_label(days)}.', user_id=actor.id))
	db.session.commit()
	text = f'Saved for {B.week_label(monday)}: {B.days_label(days)}.'
	return Reply(blocks=B.availability_blocks(actor, monday, emergencies, this_week_days=this_week, saved=days), text=text)


@action(B.AVAILABILITY_WEEKDAYS)
def availability_weekdays(actor, value, payload):
	return _availability(actor, value, lambda this_week: list(WEEKDAYS_MON_FRI))


@action(B.AVAILABILITY_SAME)
def availability_same(actor, value, payload):
	return _availability(actor, value, lambda this_week: this_week)


@action(B.AVAILABILITY_NONE)
def availability_none(actor, value, payload):
	return _availability(actor, value, lambda this_week: [])
