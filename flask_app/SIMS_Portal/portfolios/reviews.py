"""
Product reviews for public sharing: decisions with reasons, a history, and resubmission.

One entry point per action, with no request or form handling, so the web routes, the
Slack buttons and any API share the same rules and the same record:

    from SIMS_Portal.portfolios.reviews import decide_product_review, ReviewError
    decide_product_review(product, reviewer, 'approved')
    decide_product_review(product, reviewer, 'rejected', reason='personal_data', note='Page 2 shows names.')
    resubmit_product_review(product, member, note='Removed the names on page 2.')

Both check permissions (permissions.can_review_products / can_edit_product) themselves
and raise a ReviewError subclass with a message fit to show the person when something
is wrong. They commit.

What a decision does:

* Approve: the product becomes 'Approved' (public if it was shared externally).
* Reject: it goes back to 'Personal' (members only), as before; a reason from
  REJECT_REASONS is required, and 'other' needs a note.
* Either way: approver_id and approver_message are set, a ProductReviewEvent records the
  reviewer, the time, the outcome, the reason and how long the request waited, and the
  Log gets a line.
* The uploader is told (product_approved / product_rejected; on approval the
  collaborators too) only while NOTIFY_PRODUCT_DECISIONS is on. It is off by default,
  because today nobody is told; see config.py.

Resubmission (the uploader or an admin): a members-only product goes back to 'Pending
Approval' with a note on what changed. The review wait starts again from then
(Portfolio.review_requested_at). With NOTIFY_PRODUCT_DECISIONS on, the emergency's
active coordinators are asked to review it.
"""
from datetime import datetime

from flask import current_app

from SIMS_Portal import db
from SIMS_Portal.models import Emergency, Log, Portfolio, ProductReviewEvent, User
from SIMS_Portal.permissions import active_coordinators, can_edit_product, can_review_products

PENDING = 'Pending Approval'
APPROVED = 'Approved'
PERSONAL = 'Personal'
OUTCOMES = ('approved', 'rejected')

# rejection reasons: key -> what the reviewer picks and the uploader reads
REJECT_REASONS = {
	'personal_data': 'Shows personal or sensitive data',
	'not_final': 'Draft or not yet final',
	'audience': 'Not suitable for people outside the network',
	'corrections': 'Needs corrections (errors, sources, logos or credits)',
	'duplicate': 'Duplicate or replaced by a newer product',
	'other': 'Another reason (explained below)',
}
NOTE_MAX_LENGTH = 2000

# a request is overdue for a reminder after this long, and escalates to admins after
# ESCALATE_AFTER (04-workflows §5.2); shown in the review pages and the admin inbox
REMIND_AFTER_HOURS = 48
ESCALATE_AFTER_DAYS = 5


class ReviewError(ValueError):
	"""A review action that can't be done; str(error) is the message for the person."""


class ReviewNotAllowed(ReviewError):
	pass


class ReviewConflict(ReviewError):
	"""The product isn't (or is no longer) in a state this action applies to."""


def notify_decisions_enabled():
	return bool(current_app.config.get('NOTIFY_PRODUCT_DECISIONS', False))


def review_waiting_since(product):
	"""When the product's current request for public sharing was made (naive UTC), or None."""
	if product is None or product.product_status != PENDING:
		return None
	return product.review_requested_at or product.created_at


def is_review_overdue(product, now=None):
	since = review_waiting_since(product)
	if since is None:
		return False
	return ((now or datetime.utcnow()) - since).total_seconds() > REMIND_AFTER_HOURS * 3600


def wait_seconds_in_words(seconds):
	"""A recorded wait in words ('5 h', '3 days')."""
	from datetime import timedelta
	from SIMS_Portal.portal_admin.inbox import wait_in_words
	if seconds is None:
		return None
	now = datetime.utcnow()
	return wait_in_words(now - timedelta(seconds=seconds), now)


def review_history(product_id):
	"""The product's review events, oldest first, each with its actor (or None): [(event, user)]."""
	return (db.session.query(ProductReviewEvent, User)
	        .outerjoin(User, User.id == ProductReviewEvent.actor_id)
	        .filter(ProductReviewEvent.product_id == product_id)
	        .order_by(ProductReviewEvent.created_at, ProductReviewEvent.id).all())


def last_decision(product_id):
	"""The latest approve or reject event for a product, or None."""
	return (db.session.query(ProductReviewEvent)
	        .filter(ProductReviewEvent.product_id == product_id, ProductReviewEvent.action.in_(OUTCOMES))
	        .order_by(ProductReviewEvent.created_at.desc(), ProductReviewEvent.id.desc()).first())


def reason_label(reason):
	return REJECT_REASONS.get(reason or '', reason or '')


def _clean_note(note):
	note = (note or '').strip()
	if len(note) > NOTE_MAX_LENGTH:
		raise ReviewError(f'Keep the note to {NOTE_MAX_LENGTH} characters.')
	return note or None


def _locked(product):
	"""The product row, locked for this transaction so two reviewers can't both decide."""
	product_id = getattr(product, 'id', product)
	row = db.session.query(Portfolio).filter(Portfolio.id == product_id).with_for_update().first()
	if row is None:
		raise ReviewConflict('That product no longer exists.')
	return row


def _name(user):
	return ' '.join(p for p in (user.firstname, user.lastname) if p) or 'A reviewer'


def _collaborator_ids(product):
	ids = []
	for part in str(product.collaborator_ids or '').split(','):
		part = part.strip()
		if part.isdigit() and int(part) > 0 and int(part) not in ids:
			ids.append(int(part))
	return ids


def decide_product_review(product, reviewer, outcome, reason=None, note=None, via='web'):
	"""
	Approve or reject a product's request for public sharing. `product` is a Portfolio or
	its id; `reviewer` a User; `outcome` 'approved' or 'rejected'; `reason` a key of
	REJECT_REASONS (required to reject); `note` free text (required with reason 'other').
	`via` records where the decision came from ('web' or 'slack').

	Returns the ProductReviewEvent. Raises ReviewNotAllowed, ReviewConflict (not pending
	any more, e.g. another reviewer got there first) or ReviewError (bad input). Commits.
	"""
	if outcome not in OUTCOMES:
		raise ReviewError('Choose approve or reject.')
	note = _clean_note(note)
	if outcome == 'rejected':
		if reason not in REJECT_REASONS:
			raise ReviewError('Choose a reason for keeping it members only.')
		if reason == 'other' and not note:
			raise ReviewError('Explain the reason in the note, so the member knows what to change.')
	else:
		reason = None

	row = _locked(product)
	if not can_review_products(reviewer, row.emergency_id):
		db.session.rollback()
		raise ReviewNotAllowed("Only this emergency's SIMS Remote Coordinators and admins can review its products.")
	if row.product_status != PENDING:
		db.session.rollback()
		raise ReviewConflict(f'{row.title} is not waiting for review any more.')

	now = datetime.utcnow()
	since = row.review_requested_at or row.created_at
	waited = int((now - since).total_seconds()) if since else None
	if outcome == 'approved':
		row.product_status = APPROVED
		row.approver_message = note
	else:
		row.product_status = PERSONAL
		row.approver_message = reason_label(reason) + (f': {note}' if note else '')
	row.approver_id = reviewer.id
	event = ProductReviewEvent(product_id=row.id, action=outcome, actor_id=reviewer.id, reason=reason,
	                           note=note, waited_seconds=waited, via=via, created_at=now)
	db.session.add(event)
	verb = 'approved' if outcome == 'approved' else f'rejected ({reason})'
	db.session.add(Log(message=f'[INFO] User {reviewer.id} {verb} product {row.id} ({row.title}) for public sharing via {via}.', user_id=reviewer.id))
	db.session.commit()

	if notify_decisions_enabled():
		_tell_uploader(row, reviewer, outcome, reason, note)
	return event


def _tell_uploader(product, reviewer, outcome, reason, note):
	from SIMS_Portal.notifications import notify

	context = dict(title=product.title, product_id=product.id, reviewer_name=_name(reviewer), note=note)
	if outcome == 'approved':
		recipients = ([product.creator_id] if product.creator_id else []) + _collaborator_ids(product)
		kind = 'product_approved'
	else:
		recipients = [product.creator_id] if product.creator_id else []
		kind = 'product_rejected'
		context['reason'] = reason_label(reason)
	seen = set()
	for user_id in recipients:
		# no "you just did X" message to the reviewer (04 §14)
		if user_id in seen or user_id == reviewer.id:
			continue
		seen.add(user_id)
		notify(user_id, kind, **context)


def can_resubmit(user, product):
	"""The uploader (or an admin) may ask again for a members-only product to be shared publicly."""
	if product is None or product.product_status != PERSONAL or product.emergency_id is None:
		return False
	return can_edit_product(user, product)


def resubmit_product_review(product, user, note=None, via='web'):
	"""
	Ask for public sharing again (after a rejection, or for the first time) for a
	members-only product. Returns the ProductReviewEvent. Raises ReviewNotAllowed,
	ReviewConflict or ReviewError. Commits.
	"""
	note = _clean_note(note)
	row = _locked(product)
	if not can_edit_product(user, row):
		db.session.rollback()
		raise ReviewNotAllowed('Only the member who uploaded this product, or an admin, can ask for it to be shared.')
	if not can_resubmit(user, row):
		db.session.rollback()
		raise ReviewConflict(f'{row.title} is already shared publicly or waiting for review.')
	emergency = db.session.get(Emergency, row.emergency_id)
	if emergency is None or emergency.emergency_status == 'Removed':
		db.session.rollback()
		raise ReviewConflict('Products of a removed emergency cannot be shared.')

	rejected_before = last_decision(row.id) is not None
	now = datetime.utcnow()
	row.product_status = PENDING
	row.external = True
	row.review_requested_at = now
	row.approver_id = None
	row.approver_message = None
	event = ProductReviewEvent(product_id=row.id, action='resubmitted' if rejected_before else 'requested',
	                           actor_id=user.id, note=note, via=via, created_at=now)
	db.session.add(event)
	db.session.add(Log(message=f'[INFO] User {user.id} asked for product {row.id} ({row.title}) to be shared publicly{" again" if rejected_before else ""}.', user_id=user.id))
	db.session.commit()

	if notify_decisions_enabled():
		from SIMS_Portal.notifications import notify
		for coordinator in active_coordinators(emergency):
			if coordinator.id != user.id:
				notify(coordinator, 'product_review_requested', emergency_name=emergency.emergency_name, emergency_id=emergency.id)
	return event
