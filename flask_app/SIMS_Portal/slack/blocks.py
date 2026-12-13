"""
Block Kit layouts for the Portal's Slack messages (https://docs.slack.dev/block-kit/).

Every interactive message has a ``ref`` naming what its buttons act on. The same ref is
shared by every recipient's copy (all coordinators of an emergency get the same review
request), so when one of them acts, every copy is updated to the outcome.

Button ``action_id``s are the keys of ``actions.ACTIONS``; their ``value`` carries the record
id (or, for availability, the week and the emergencies). Values are only hints: handlers
load the record again and check permissions as the clicking member.
"""
import json
from datetime import date, datetime, timedelta

from SIMS_Portal import db
from SIMS_Portal.slack import interactivity_enabled, portal_url

# action ids (see actions.ACTIONS)
PRODUCT_APPROVE = 'product_approve'
PRODUCT_REJECT = 'product_reject'
PRODUCT_REJECT_MODAL = 'product_reject_modal'  # the modal's callback_id
MEMBER_APPROVE = 'member_approve'
AVAILABILITY_WEEKDAYS = 'availability_weekdays'
AVAILABILITY_SAME = 'availability_same'
AVAILABILITY_NONE = 'availability_none'
OPEN_PORTAL = 'open_portal'  # link buttons: Slack still reports the click, which is ignored

REJECT_REASON_BLOCK = 'reason'
REJECT_REASON_INPUT = 'reason_input'
REJECT_NOTE_BLOCK = 'note'
REJECT_NOTE_INPUT = 'note_input'

WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']


def esc(text):
	"""Escape text for Slack mrkdwn (&, < and > are control characters there)."""
	return str(text or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def section(text):
	return {'type': 'section', 'text': {'type': 'mrkdwn', 'text': text[:3000]}}


def context(text):
	return {'type': 'context', 'elements': [{'type': 'mrkdwn', 'text': text[:3000]}]}


def button(label, action_id, value=None, url=None, style=None):
	b = {'type': 'button', 'text': {'type': 'plain_text', 'text': label[:75], 'emoji': False}, 'action_id': action_id}
	if value is not None:
		b['value'] = str(value)[:2000]
	if url:
		b['url'] = url
	if style:
		b['style'] = style
	return b


def actions(*elements, block_id=None):
	block = {'type': 'actions', 'elements': [e for e in elements if e]}
	if block_id:
		block['block_id'] = block_id
	return block


def stamp(when=None):
	when = when or datetime.utcnow()
	return f"{when.day} {when.strftime('%b')} at {when.strftime('%H:%M')} UTC"


def person(user):
	return esc(f'{user.firstname} {user.lastname}') if user else 'someone'


# ---- product review requests -------------------------------------------------------------

def product_ref(product_id):
	return f'product_review:{product_id}'


def _product_summary(product, emergency):
	from SIMS_Portal.models import User
	creator = db.session.get(User, product.creator_id) if product.creator_id else None
	url = portal_url('portfolios.view_portfolio', id=product.id)
	details = ' · '.join(esc(x) for x in (product.type, product.format) if x)
	if creator:
		details = f'{details} · by {person(creator)}' if details else f'by {person(creator)}'
	lines = [f'*Public sharing request · {esc(emergency.emergency_name)}*', f'*<{url}|{esc(product.title)}>*']
	if details:
		lines.append(details)
	if product.description:
		desc = product.description.strip().replace('\n', ' ')
		lines.append('> ' + esc(desc[:280] + ('…' if len(desc) > 280 else '')))
	return '\n'.join(lines), url


def product_review_blocks(product, emergency):
	"""The coordinators' request: Approve, Reject (with a reason) and Open in Portal."""
	summary, url = _product_summary(product, emergency)
	if product.product_status != 'Pending Approval':
		return product_resolved_blocks(product, emergency, product_outcome_text(product))
	return [
		section(summary),
		actions(
			button('Approve', PRODUCT_APPROVE, value=product.id, style='primary'),
			button('Reject…', PRODUCT_REJECT, value=product.id, style='danger'),
			button('Open in Portal', OPEN_PORTAL, url=url),
			block_id=f'product_review:{product.id}',
		),
		context('You can approve it here or on the Portal. Products stay visible to members either way.'),
	]


def product_outcome_text(product, reviewer=None, when=None):
	"""What happened to a review request, for every copy of the message."""
	from SIMS_Portal.models import User
	if reviewer is None and product.approver_id:
		reviewer = db.session.get(User, product.approver_id)
	by = f' by {person(reviewer)}' if reviewer else ''
	at = f' on {stamp(when)}' if when else ''
	if product.product_status == 'Approved':
		return f'Approved{by}{at}. It is now public.'
	if product.product_status == 'Removed':
		return 'This product was deleted, so there is nothing to review.'
	if product.product_status == 'Personal' and product.approver_message:
		return f'Kept members only{by}{at}. Reason: {esc(product.approver_message)}'
	if product.product_status == 'Personal':
		return f'Kept members only{by}{at}.'
	return f'Status: {esc(product.product_status)}.'


def product_resolved_blocks(product, emergency, outcome):
	summary, url = _product_summary(product, emergency)
	return [section(summary), context(outcome), actions(button('Open in Portal', OPEN_PORTAL, url=url))]


def reject_modal(product, emergency, channel=None, ts=None, response_url=None):
	"""The modal behind "Reject…": a reason from portfolios.reviews.REJECT_REASONS and an optional note."""
	from SIMS_Portal.portfolios.reviews import REJECT_REASONS
	options = [{'text': {'type': 'plain_text', 'text': label[:75]}, 'value': key} for key, label in REJECT_REASONS.items()]
	metadata = json.dumps({'product_id': product.id, 'channel': channel, 'ts': ts, 'response_url': response_url})
	return {
		'type': 'modal',
		'callback_id': PRODUCT_REJECT_MODAL,
		'private_metadata': metadata[:3000],
		'title': {'type': 'plain_text', 'text': 'Reject product'},
		'submit': {'type': 'plain_text', 'text': 'Reject'},
		'close': {'type': 'plain_text', 'text': 'Cancel'},
		'blocks': [
			section(f'*{esc(product.title)}*\n{esc(emergency.emergency_name)}'),
			{
				'type': 'input',
				'block_id': REJECT_REASON_BLOCK,
				'label': {'type': 'plain_text', 'text': 'Why is it not ready for public sharing?'},
				'element': {'type': 'static_select', 'action_id': REJECT_REASON_INPUT, 'options': options,
				            'placeholder': {'type': 'plain_text', 'text': 'Choose a reason'}},
			},
			{
				'type': 'input',
				'block_id': REJECT_NOTE_BLOCK,
				'optional': True,
				'label': {'type': 'plain_text', 'text': 'Note for the uploader'},
				'hint': {'type': 'plain_text', 'text': 'Required for "Another reason". The product stays visible to members.'},
				'element': {'type': 'plain_text_input', 'action_id': REJECT_NOTE_INPUT, 'multiline': True, 'max_length': 2000},
			},
		],
	}


# ---- member registrations -----------------------------------------------------------------

def member_ref(member_id):
	return f'member_approval:{member_id}'


def _member_summary(member):
	ns = member.national_society.ns_name if member.national_society else None
	lines = [f'*New member registration:* {person(member)}']
	if ns:
		lines.append(esc(ns))
	lines.append(f'Email: {esc(member.email)}')
	if member.slack_id:
		lines.append(f'Slack: <@{esc(member.slack_id)}>')
	return '\n'.join(lines)


def member_approval_blocks(member):
	url = portal_url('portal_admin.admin_approve_members')
	if member.status != 'Pending':
		return member_resolved_blocks(member, member_outcome_text(member))
	return [
		section(_member_summary(member)),
		actions(
			button('Approve', MEMBER_APPROVE, value=member.id, style='primary'),
			button('Open in Portal', OPEN_PORTAL, url=url),
			block_id=f'member_approval:{member.id}',
		),
		context('Check the Slack profile before approving. To decline, open the Portal.'),
	]


def member_outcome_text(member, approver=None, when=None):
	by = f' by {person(approver)}' if approver else ''
	at = f' on {stamp(when)}' if when else ''
	if member.status == 'Active':
		return f'Approved{by}{at}.'
	if member.status == 'Removed':
		return 'This registration was removed.'
	return f'Already handled: the account is {esc(member.status)}.'


def member_resolved_blocks(member, outcome):
	return [
		section(_member_summary(member)), context(outcome),
		actions(button('Open in Portal', OPEN_PORTAL, url=portal_url('portal_admin.admin_approve_members'))),
	]


# ---- weekly availability --------------------------------------------------------------------

def availability_ref(user_id, week_start):
	return f'availability:{user_id}:{week_start.isoformat()}'


def week_label(monday):
	sunday = monday + timedelta(days=6)
	if monday.month == sunday.month:
		return f"Mon {monday.day} – Sun {sunday.day} {sunday.strftime('%b')}"
	return f"Mon {monday.day} {monday.strftime('%b')} – Sun {sunday.day} {sunday.strftime('%b')}"


def days_label(days):
	"""['Monday', ..., 'Friday'] -> 'Mon–Fri'; ['Monday', 'Wednesday'] -> 'Mon, Wed'; [] -> 'not available'."""
	if not days:
		return 'not available'
	idx = sorted(WEEKDAYS.index(d) for d in days if d in WEEKDAYS)
	short = [WEEKDAYS[i][:3] for i in idx]
	if len(idx) >= 3 and idx == list(range(idx[0], idx[-1] + 1)):
		return f'{short[0]}–{short[-1]}'
	return ', '.join(short)


def names(emergencies):
	labels = [f'*{esc(e.emergency_name)}*' for e in emergencies]
	if len(labels) <= 1:
		return ''.join(labels)
	return ', '.join(labels[:-1]) + ' and ' + labels[-1]


def availability_blocks(user, monday, emergencies, this_week_days=None, saved=None):
	"""
	The weekly question, or (with `saved`, a list of weekday names) the answer it was given.
	`this_week_days` adds "Same as this week" when the member reported this week.
	"""
	value = json.dumps({'w': monday.isoformat(), 'e': [e.id for e in emergencies]}, separators=(',', ':'))
	pick_url = portal_url('availability.report_availability_next_week', disaster_id=emergencies[0].id) if emergencies else None
	if saved is None:
		head = f'*Next week ({week_label(monday)}):* when can you support {names(emergencies)}?'
	else:
		head = f'*Saved for {week_label(monday)}:* {days_label(saved)} for {names(emergencies)}. You can change it below.'
	buttons = [button('Weekdays (Mon–Fri)', AVAILABILITY_WEEKDAYS, value=value, style=None if saved is not None else 'primary')]
	if this_week_days:
		buttons.append(button(f'Same as this week ({days_label(this_week_days)})', AVAILABILITY_SAME, value=value))
	buttons.append(button('Not available', AVAILABILITY_NONE, value=value))
	if pick_url:
		buttons.append(button('Pick days…', OPEN_PORTAL, url=pick_url))
	note = 'Coordinators see what you report.'
	if this_week_days:
		note = f'This week you said: {days_label(this_week_days)}. ' + note
	note += ' To stop these weekly messages, change your notification settings on the Portal.'
	return [section(head), actions(*buttons, block_id=f'availability:{monday.isoformat()}'), context(note)]


# ---- the notification service ---------------------------------------------------------------

def _link_blocks(text, label, url):
	return [section(text), actions(button(label, OPEN_PORTAL, url=url))]


def for_notification(kind, user, msg, ctx):
	"""
	(blocks, ref) for a notify() message, or (None, None) to send the text as it is.
	Buttons are only sent when the Slack app's interactivity is configured.
	"""
	from SIMS_Portal.models import Emergency, Portfolio, User
	if not interactivity_enabled():
		return None, None
	try:
		if kind == 'product_review_requested' and ctx.get('product_id'):
			product = db.session.get(Portfolio, ctx['product_id'])
			emergency = db.session.get(Emergency, product.emergency_id) if product else None
			if product and emergency:
				return product_review_blocks(product, emergency), product_ref(product.id)
		elif kind == 'member_registered':
			member = db.session.get(User, ctx['member_id'])
			if member:
				return member_approval_blocks(member), member_ref(member.id)
		elif kind == 'availability_request':
			monday = date.fromisoformat(ctx['week_start'])
			emergencies = db.session.query(Emergency).filter(Emergency.id.in_(ctx['emergency_ids'])).order_by(Emergency.emergency_name).all()
			if emergencies:
				return (availability_blocks(user, monday, emergencies, ctx.get('this_week_days')),
				        availability_ref(user.id, monday))
		elif kind == 'account_approved':
			return _link_blocks(msg.text, 'Open the Portal', portal_url('main.dashboard')), None
		elif kind == 'product_uploaded' and ctx.get('product_id'):
			return _link_blocks(msg.text, 'View product', portal_url('portfolios.view_portfolio', id=ctx['product_id'])), None
		elif kind in ('product_approved', 'product_rejected') and ctx.get('product_id'):
			return _link_blocks(msg.text, 'View product', portal_url('portfolios.view_portfolio', id=ctx['product_id'])), None
	except Exception:  # never lose a notification over its buttons: send the text
		from flask import current_app
		current_app.logger.exception(f'Could not build Slack blocks for {kind}')
	return None, None
