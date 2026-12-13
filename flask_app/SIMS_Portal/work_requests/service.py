"""The request lifecycle, in one place: the pages, the htmx actions and /api/v1 all call
these functions, so a transition is checked the same way wherever it comes from.

Each action takes the acting user (a User, or a user-like object; see api's no-admin
wrapper) and raises RequestError when it is not allowed or not possible. They add an
activity event, and commit. See docs/v2/11-requests.md for the lifecycle.
"""
import statistics
from datetime import date, datetime

from flask import current_app, url_for
from sqlalchemy import case, func

from SIMS_Portal import db
from SIMS_Portal import permissions as perm
from SIMS_Portal.models import Emergency, Portfolio, User
from SIMS_Portal.work_requests.models import (
	DONE_STATUSES, OPEN_STATUSES, PRIORITIES, PRIORITY_LABELS, PRODUCT_TYPES, REQUESTER_TYPE_LABELS, REQUESTER_TYPES,
	STATUS_LABELS, RequestIntakeLink, WorkRequest, WorkRequestAssignee, WorkRequestEvent,
)

# statuses an action may set directly (assigned comes from assigning, delivered from linking a product)
SETTABLE_STATUSES = ('triaged', 'in_progress', 'closed', 'declined')
LISTED_MEMBER_STATUSES = ('Active', 'Inactive')
MAX_TITLE = 200
MAX_TEXT = 5000


class RequestError(Exception):
	"""An action that isn't allowed (status 403) or isn't possible now (409, 422)."""

	def __init__(self, message, status=409, code='invalid_transition', field=None):
		super().__init__(message)
		self.message = message
		self.status = status
		self.code = code
		self.field = field


def _forbidden(message='You can not do that on this request.'):
	return RequestError(message, status=403, code='forbidden')


def _now():
	return datetime.utcnow()


def _name(user):
	return f'{user.firstname} {user.lastname}' if user else None


def _event(req, user, kind, **fields):
	event = WorkRequestEvent(request=req, user_id=getattr(user, 'id', None), kind=kind, **fields)
	db.session.add(event)
	return event


def _set_status(req, user, to_status, reason=None):
	from_status = req.status
	if from_status == to_status:
		return
	req.status = to_status
	now = _now()
	if to_status == 'triaged' and req.triaged_at is None:
		req.triaged_at = now
	if to_status in ('closed', 'declined'):
		req.closed_at = now
		req.status_reason = reason or None
	elif from_status in ('closed', 'declined'):
		req.closed_at = None
		req.status_reason = None
	if to_status == 'delivered' and req.delivered_at is None:
		req.delivered_at = now
	_event(req, user, 'status', from_status=from_status, to_status=to_status, body=reason or None)


def request_url(req, external=True):
	return url_for('work_requests.view_request', request_id=req.id, _external=external)


# ---------- creating ----------

def clean_fields(title, details=None, product_type=None, priority='normal', due_date=None,
		requester_name=None, requester_org_type=None, requester_org=None, requester_email=None):
	"""Validate request fields. Returns (values, errors) where errors maps field -> message."""
	errors = {}
	title = (title or '').strip()
	if not title:
		errors['title'] = 'Say what you need, in a few words.'
	elif len(title) > MAX_TITLE:
		errors['title'] = f'Keep the title under {MAX_TITLE} characters; put the rest in the details.'
	details = (details or '').strip() or None
	if details and len(details) > MAX_TEXT:
		errors['details'] = f'Keep the details under {MAX_TEXT} characters.'
	product_type = (product_type or '').strip() or None
	if product_type and product_type not in PRODUCT_TYPES:
		errors['product_type'] = 'Choose a product type from the list.'
	priority = (priority or 'normal').strip()
	if priority not in PRIORITIES:
		errors['priority'] = 'Choose urgent, high, normal or low.'
	if isinstance(due_date, str):
		due_date = due_date.strip()
		try:
			due_date = date.fromisoformat(due_date) if due_date else None
		except ValueError:
			errors['due_date'] = 'Give the date as YYYY-MM-DD.'
			due_date = None
	requester_org_type = (requester_org_type or '').strip() or None
	if requester_org_type and requester_org_type not in REQUESTER_TYPES:
		errors['requester_org_type'] = 'Choose who you are asking for.'
	requester_email = (requester_email or '').strip() or None
	if requester_email and ('@' not in requester_email or len(requester_email) > 200 or ' ' in requester_email):
		errors['requester_email'] = 'Give an email address like name@example.org.'
	values = dict(
		title=title, details=details, product_type=product_type, priority=priority, due_date=due_date,
		requester_name=((requester_name or '').strip() or None), requester_org_type=requester_org_type,
		requester_org=((requester_org or '').strip() or None), requester_email=requester_email,
	)
	for key in ('requester_name', 'requester_org'):
		if values[key] and len(values[key]) > 200:
			errors[key] = 'Keep it under 200 characters.'
	return values, errors


def create_request(emergency, values, user=None, source='portal', intake_link=None):
	"""A new request on `emergency` from a member (`user`) or through an intake link."""
	if user is not None:
		if not perm.can_submit_request(user, emergency):
			raise _forbidden('Requests can only be made for an emergency that is still running.')
		values = dict(values)
		values['requester_name'] = values.get('requester_name') or _name(user)
		values['requester_email'] = values.get('requester_email') or user.email
	req = WorkRequest(emergency_id=emergency.id, requester_id=getattr(user, 'id', None), source=source,
		intake_link_id=getattr(intake_link, 'id', None), status='new', **values)
	db.session.add(req)
	db.session.flush()
	_event(req, user, 'created', to_status='new')
	db.session.commit()
	notify_coordinators(req, emergency)
	return req


def notify_coordinators(req, emergency=None):
	"""Tell the emergency's active coordinators about a new request (never the one who asked)."""
	from SIMS_Portal.notifications import notify
	emergency = emergency or db.session.get(Emergency, req.emergency_id)
	who = req.requester_name or 'Someone'
	if req.requester_org:
		who += f' ({req.requester_org})'
	sent = 0
	for coordinator in perm.active_coordinators(emergency):
		if coordinator.id == req.requester_id:
			continue
		try:
			notify(coordinator, 'request_submitted', idempotency_key=f'request-submitted:{req.id}:{coordinator.id}',
				emergency_name=emergency.emergency_name, title=req.title, requester=who,
				priority=req.priority_label, due=_due_text(req.due_date), url=request_url(req))
			sent += 1
		except Exception:  # a notice must never lose the request itself
			current_app.logger.exception('Could not queue request_submitted for request %s', req.id)
	return sent


def _due_text(day):
	return f'{day.day} {day.strftime("%b %Y")}' if day else None


# ---------- status ----------

def change_status(req, user, to_status, reason=None):
	"""Move a request to `to_status` (one of SETTABLE_STATUSES), checking the transition and who asks."""
	reason = (reason or '').strip() or None
	if reason and len(reason) > MAX_TEXT:
		raise RequestError(f'Keep the reason under {MAX_TEXT} characters.', status=422, code='invalid_input', field='reason')
	if not perm.can_view_request(user, req):
		raise _forbidden()
	current = req.status
	if to_status == 'assigned':
		raise RequestError('Assign someone to the request instead: that sets it to assigned.', status=422, code='invalid_input', field='status')
	if to_status == 'delivered':
		raise RequestError('Link the product that answers the request: that marks it delivered.', status=422, code='invalid_input', field='status')
	if to_status not in SETTABLE_STATUSES:
		raise RequestError(f'Unknown status. Use one of: {", ".join(SETTABLE_STATUSES)}.', status=422, code='invalid_input', field='status')

	if to_status == 'triaged':
		if current == 'new':
			_need(perm.can_triage_request(user, req), 'Only the coordinators of this emergency can triage requests.')
			_set_status(req, user, 'triaged')
		elif current in DONE_STATUSES:
			_need(perm.can_triage_request(user, req), 'Only the coordinators of this emergency can reopen requests.')
			_set_status(req, user, 'assigned' if req.assignees else 'triaged')
		else:
			raise RequestError('This request is already triaged.')
	elif to_status == 'in_progress':
		_need(perm.can_work_on_request(user, req), 'Only the people on this request and its coordinators can start it.')
		if current not in ('assigned', 'delivered'):
			raise RequestError('Someone has to be on the request before work starts.' if current in ('new', 'triaged')
				else f'A {STATUS_LABELS[current].lower()} request can not be started.')
		_set_status(req, user, 'in_progress')
	elif to_status == 'closed':
		_need(perm.can_triage_request(user, req), 'Only the coordinators of this emergency can close requests.')
		if current in ('closed', 'declined'):
			raise RequestError(f'This request is already {current}.')
		if current != 'delivered' and not reason:
			raise RequestError('Say why the request is closed without a delivery.', status=422, code='invalid_input', field='reason')
		_set_status(req, user, 'closed', reason)
	elif to_status == 'declined':
		_need(perm.can_triage_request(user, req), 'Only the coordinators of this emergency can decline requests.')
		if current not in OPEN_STATUSES:
			raise RequestError(f'A {STATUS_LABELS[current].lower()} request can not be declined.')
		if not reason:
			raise RequestError('Say why the request is declined, so the requester can be told.', status=422, code='invalid_input', field='reason')
		_set_status(req, user, 'declined', reason)
	db.session.commit()
	return req


def _need(allowed, message):
	if not allowed:
		raise _forbidden(message)


def update_triage(req, user, priority=None, due_date=None, product_type=None):
	"""Set priority, due date and product type (coordinators). A new request becomes triaged."""
	_need(perm.can_triage_request(user, req), 'Only the coordinators of this emergency can triage requests.')
	values, errors = clean_fields(req.title, product_type=product_type, priority=priority or req.priority, due_date=due_date)
	errors = {k: v for k, v in errors.items() if k in ('priority', 'due_date', 'product_type')}
	if errors:
		field, message = next(iter(errors.items()))
		raise RequestError(message, status=422, code='invalid_input', field=field)
	changes = []
	for key in ('priority', 'due_date', 'product_type'):
		if getattr(req, key) != values[key]:
			setattr(req, key, values[key])
			changes.append(key)
	if changes:
		parts = []
		if 'priority' in changes:
			parts.append(f'priority {PRIORITY_LABELS[req.priority].lower()}')
		if 'due_date' in changes:
			parts.append(f'due {_due_text(req.due_date)}' if req.due_date else 'no due date')
		if 'product_type' in changes:
			parts.append(f'type {req.product_type}' if req.product_type else 'no product type')
		_event(req, user, 'triage', body='Set ' + ', '.join(parts))
	if req.status == 'new':
		_set_status(req, user, 'triaged')
	db.session.commit()
	return req


# ---------- people ----------

def assignable_members(req):
	"""Who a coordinator can put on a request: the emergency's team first, then everyone listed."""
	from SIMS_Portal.models import Assignment
	team = db.session.query(User).join(Assignment, Assignment.user_id == User.id).filter(
		Assignment.emergency_id == req.emergency_id, Assignment.assignment_status == 'Active',
		User.status.in_(LISTED_MEMBER_STATUSES),
	).distinct().order_by(User.firstname, User.lastname).all()
	taken = req.assignee_ids
	return [u for u in team if u.id not in taken]


def assign(req, user, member):
	"""A coordinator puts `member` on the request."""
	_need(perm.can_triage_request(user, req), 'Only the coordinators of this emergency can assign requests.')
	if member is None or member.status not in LISTED_MEMBER_STATUSES:
		raise RequestError('No member with that id.', status=422, code='invalid_input', field='user_id')
	if req.status in DONE_STATUSES:
		raise RequestError(f'Reopen the request before assigning it: it is {req.status_label.lower()}.')
	if member.id in req.assignee_ids:
		raise RequestError(f'{_name(member)} is already on this request.')
	_add_assignee(req, user, member, volunteered=False)
	db.session.commit()
	if member.id != getattr(user, 'id', None):
		from SIMS_Portal.notifications import notify
		emergency = db.session.get(Emergency, req.emergency_id)
		try:
			notify(member, 'request_assigned', emergency_name=emergency.emergency_name, title=req.title,
				assigned_by=_name(user) or 'A coordinator', due=_due_text(req.due_date), url=request_url(req))
		except Exception:
			current_app.logger.exception('Could not queue request_assigned for request %s', req.id)
	return req


def volunteer(req, user):
	"""A member takes on a triaged request nobody is on yet."""
	if not perm.can_volunteer_for_request(user, req):
		if req.assignees:
			raise RequestError('Someone is already on this request.')
		if req.status != 'triaged':
			raise RequestError('You can volunteer once a coordinator has triaged the request.' if req.status == 'new'
				else f'This request is {req.status_label.lower()}.')
		raise _forbidden()
	_add_assignee(req, user, user, volunteered=True)
	db.session.commit()
	return req


def _add_assignee(req, actor, member, volunteered):
	req.assignees.append(WorkRequestAssignee(user_id=member.id, added_by_id=getattr(actor, 'id', None), volunteered=volunteered))
	_event(req, actor, 'volunteered' if volunteered else 'assigned', subject_user_id=member.id)
	if req.status in ('new', 'triaged'):
		if req.triaged_at is None:
			req.triaged_at = _now()
		_set_status(req, actor, 'assigned')


def unassign(req, user, member_id):
	"""Take someone off the request: coordinators, or the member leaving it themselves."""
	link = next((a for a in req.assignees if a.user_id == member_id), None)
	if link is None:
		raise RequestError('That member is not on this request.', status=404, code='not_found')
	if not (perm.can_triage_request(user, req) or (perm.is_self(user, member_id) and perm.can_view_request(user, req))):
		raise _forbidden('Only coordinators can take someone else off a request.')
	req.assignees.remove(link)
	_event(req, user, 'unassigned', subject_user_id=member_id)
	if not req.assignees and req.status in ('assigned', 'in_progress'):
		_set_status(req, user, 'triaged')
	db.session.commit()
	return req


# ---------- delivery ----------

def linkable_products(req, user):
	"""The emergency's products that could answer this request, newest first."""
	from SIMS_Portal.portfolios.utils import emergency_products_query
	linked = {p.id for p in req.products}
	products = emergency_products_query(req.emergency_id).order_by(Portfolio.created_at.desc().nullslast(), Portfolio.id.desc()).limit(100).all()
	return [p for p in products if p.id not in linked and perm.can_view_product(user, p)]


def link_product(req, user, product):
	"""Link the product that answers the request. An open request becomes delivered."""
	_need(perm.can_work_on_request(user, req), 'Only the people on this request and its coordinators can deliver it.')
	if product is None or not perm.can_view_product(user, product) or product.product_status == 'Removed':
		raise RequestError('No product with that id.', status=422, code='invalid_input', field='product_id')
	if product.emergency_id != req.emergency_id:
		raise RequestError('Link a product made for this emergency.', status=422, code='invalid_input', field='product_id')
	if req.status == 'declined':
		raise RequestError('Reopen the request before delivering it: it was declined.')
	if product in req.products:
		raise RequestError(f'{product.title} is already linked.')
	req.products.append(product)
	_event(req, user, 'product', product_id=product.id)
	if req.status in OPEN_STATUSES:
		_set_status(req, user, 'delivered')
	db.session.commit()
	return req


# ---------- comments ----------

def add_comment(req, user, body):
	if not perm.can_comment_on_request(user, req):
		raise _forbidden()
	body = (body or '').strip()
	if not body:
		raise RequestError('Write a comment first.', status=422, code='invalid_input', field='body')
	if len(body) > MAX_TEXT:
		raise RequestError(f'Keep comments under {MAX_TEXT} characters.', status=422, code='invalid_input', field='body')
	event = _event(req, user, 'comment', body=body)
	db.session.commit()
	return event


# ---------- intake links ----------

def live_intake_link(emergency_id):
	return db.session.query(RequestIntakeLink).filter(
		RequestIntakeLink.emergency_id == emergency_id, RequestIntakeLink.revoked_at.is_(None),
	).order_by(RequestIntakeLink.id.desc()).first()


def new_intake_link(emergency, user):
	"""Make the emergency's intake link, revoking any earlier one."""
	import secrets
	_need(perm.can_manage_request_intake(user, emergency), 'Only the coordinators of this emergency can share an intake link.')
	if emergency.emergency_status in ('Closed', 'Removed'):
		raise RequestError('This emergency is closed: it no longer takes requests.')
	_revoke_all(emergency.id, user)
	raw = secrets.token_urlsafe(24)
	link = RequestIntakeLink(emergency_id=emergency.id, token_hash=hash_intake_token(raw), created_by_id=user.id)
	db.session.add(link)
	db.session.commit()
	link.raw_token = raw
	return link


def hash_intake_token(raw):
	from SIMS_Portal.api.tokens import hash_token
	return hash_token(raw)


def revoke_intake_link(emergency, user):
	_need(perm.can_manage_request_intake(user, emergency), 'Only the coordinators of this emergency can revoke the intake link.')
	n = _revoke_all(emergency.id, user)
	db.session.commit()
	return n


def _revoke_all(emergency_id, user):
	now = _now()
	links = db.session.query(RequestIntakeLink).filter(
		RequestIntakeLink.emergency_id == emergency_id, RequestIntakeLink.revoked_at.is_(None)).all()
	for link in links:
		link.revoked_at = now
		link.revoked_by_id = user.id
	return len(links)


def usable_intake_link(token):
	"""The live link for this token on an emergency still taking requests, or None. Every
	failure looks the same to the caller."""
	if not token or len(token) > 64:
		return None
	link = db.session.query(RequestIntakeLink).filter(RequestIntakeLink.token_hash == hash_intake_token(token)).first()
	if link is None or link.revoked_at is not None:
		return None
	emergency = db.session.get(Emergency, link.emergency_id)
	if emergency is None or emergency.emergency_status in ('Closed', 'Removed'):
		return None
	return link


def intake_used_today(link):
	from datetime import timedelta
	return db.session.query(func.count(WorkRequest.id)).filter(
		WorkRequest.intake_link_id == link.id, WorkRequest.created_at >= _now() - timedelta(days=1)).scalar()


# ---------- reading ----------

PRIORITY_ORDER = case({p: i for i, p in enumerate(PRIORITIES)}, value=WorkRequest.priority, else_=len(PRIORITIES))
STATUS_ORDER = case({s: i for i, s in enumerate(('in_progress', 'assigned', 'triaged', 'new', 'delivered', 'closed', 'declined'))},
	value=WorkRequest.status, else_=9)


def emergency_requests(emergency_id):
	"""All of an emergency's requests: open first (most urgent, soonest due), then done ones, newest first."""
	return db.session.query(WorkRequest).filter(WorkRequest.emergency_id == emergency_id).order_by(
		case((WorkRequest.status.in_(OPEN_STATUSES), 0), else_=1),
		case((WorkRequest.status.in_(OPEN_STATUSES), PRIORITY_ORDER), else_=0),
		case((WorkRequest.status.in_(OPEN_STATUSES), WorkRequest.due_date), else_=None).asc().nullslast(),
		WorkRequest.created_at.desc(), WorkRequest.id.desc(),
	).all()


def delivery_metrics(requests_list):
	"""received, delivered, open, overdue and the median time from asking to first delivery."""
	today = date.today()
	delivered = [r for r in requests_list if r.delivered_at and r.created_at]
	hours = [max((r.delivered_at - r.created_at).total_seconds() / 3600, 0) for r in delivered]
	median = statistics.median(hours) if hours else None
	open_ = [r for r in requests_list if r.status in OPEN_STATUSES]
	return {
		'received': len(requests_list),
		'delivered': len(delivered),
		'open': len(open_),
		'new': sum(1 for r in open_ if r.status == 'new'),
		'overdue': sum(1 for r in open_ if r.due_date and r.due_date < today),
		'declined': sum(1 for r in requests_list if r.status == 'declined'),
		'median_hours': median,
		'median_label': duration_label(median),
	}


def duration_label(hours):
	if hours is None:
		return None
	if hours < 1:
		return 'under 1 hour'
	if hours < 36:
		n = round(hours)
		return f'{n} hour{"s" if n != 1 else ""}'
	days = hours / 24
	text = f'{days:.1f}'.rstrip('0').rstrip('.')
	return f'{text} days'


NEW_INTAKE_SESSION_KEY = 'rq_new_intake_link'


def remember_new_intake_link(link):
	"""Keep a just-made link's address for the next page only (after a plain, non-htmx POST)."""
	from flask import session
	session[NEW_INTAKE_SESSION_KEY] = {'emergency_id': link.emergency_id, 'token': link.raw_token}


def _take_new_intake_token(emergency_id):
	from flask import has_request_context, session
	if not has_request_context():
		return None
	kept = session.get(NEW_INTAKE_SESSION_KEY)
	if not kept or kept.get('emergency_id') != emergency_id:
		return None
	session.pop(NEW_INTAKE_SESSION_KEY, None)
	return kept.get('token')


def board_context(emergency, user, new_token=None):
	"""What the operations room's Requests tab needs. new_token: the token of a link made
	in this request, the only time its address can be shown."""
	items = emergency_requests(emergency.id)
	can_manage = perm.can_manage_request_intake(user, emergency)
	if can_manage and new_token is None:
		new_token = _take_new_intake_token(emergency.id)
	return {
		'new_intake_token': new_token if can_manage else None,
		'requests': items,
		'metrics': delivery_metrics(items),
		'intake_link': live_intake_link(emergency.id) if perm.can_manage_request_intake(user, emergency) else None,
		'can_submit': perm.can_submit_request(user, emergency),
		'can_manage_intake': perm.can_manage_request_intake(user, emergency),
		'today': date.today(),
	}


def my_open_requests(user, limit=20):
	"""Open requests the member is on, on emergencies they can see: overdue and soonest due first."""
	query = db.session.query(WorkRequest, Emergency).join(Emergency, Emergency.id == WorkRequest.emergency_id) \
		.join(WorkRequestAssignee, WorkRequestAssignee.request_id == WorkRequest.id) \
		.filter(WorkRequestAssignee.user_id == user.id, WorkRequest.status.in_(OPEN_STATUSES))
	if not perm.is_admin(user):
		query = query.filter(Emergency.emergency_status != 'Removed')
	return query.order_by(WorkRequest.due_date.asc().nullslast(), PRIORITY_ORDER, WorkRequest.created_at).limit(limit).all()


def triage_queue(user):
	"""(emergency, number of new requests) for emergencies the user coordinates (all, for admins)."""
	query = db.session.query(Emergency, func.count(WorkRequest.id)).join(WorkRequest, WorkRequest.emergency_id == Emergency.id) \
		.filter(WorkRequest.status == 'new', Emergency.emergency_status != 'Removed')
	if not perm.is_admin(user):
		query = query.filter(Emergency.id.in_(list(perm.coordinated_emergency_ids(user)) or [-1]))
	return query.group_by(Emergency.id).order_by(func.count(WorkRequest.id).desc()).all()


def open_requests_for_volunteers(emergency_ids):
	"""Triaged requests nobody is on yet, on these emergencies (for "you could help")."""
	if not emergency_ids:
		return []
	unassigned = ~WorkRequest.assignees.any()
	return db.session.query(WorkRequest).filter(WorkRequest.emergency_id.in_(emergency_ids),
		WorkRequest.status == 'triaged', unassigned).order_by(PRIORITY_ORDER, WorkRequest.due_date.asc().nullslast()).limit(5).all()


LABELS = {
	'status': STATUS_LABELS, 'priority': PRIORITY_LABELS, 'requester_type': REQUESTER_TYPE_LABELS,
	'product_types': PRODUCT_TYPES, 'priorities': PRIORITIES, 'requester_types': REQUESTER_TYPES,
}
