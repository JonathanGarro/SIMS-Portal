"""/api/v1/requests: work asked of the SIMS network (docs/v2/11-requests.md).

Access comes from SIMS_Portal/permissions.py, and changes go through
work_requests/service.py, the same code the pages use. A token never carries admin
rights: an admin's token acts with the rights the admin has as a member or coordinator.
"""
from flask import url_for

from SIMS_Portal import db
from SIMS_Portal import permissions as perm
from SIMS_Portal.api.v1.auth import current_principal, require
from SIMS_Portal.api.v1.blueprint import api_v1
from SIMS_Portal.api.v1.pagination import (
	changed_since, choice_arg, collection, int_arg, item, paginate_query, updated_since_arg,
)
from SIMS_Portal.api.v1.problems import ApiError
from SIMS_Portal.api.v1.serializers import emergency_ref, iso_date, iso_time, person_ref
from SIMS_Portal.models import Emergency
from SIMS_Portal.work_requests import service
from SIMS_Portal.work_requests.models import OPEN_STATUSES, PRIORITIES, STATUSES, WorkRequest, WorkRequestAssignee

STATUS_FILTERS = STATUSES + ('open', 'done')


class _WithoutAdmin:
	"""The token owner, minus admin rights (permissions.is_admin reads .is_admin)."""
	is_admin = False

	def __init__(self, user):
		self._user = user

	def __getattr__(self, name):
		return getattr(self._user, name)


def acting_user():
	viewer = current_principal()
	if viewer.user is None:
		return None
	return viewer.user if viewer.is_admin or not viewer.user.is_admin else _WithoutAdmin(viewer.user)


def serialize(req, actor):
	viewer = current_principal()
	requester = {
		'name': req.requester_name,
		'org_type': req.requester_org_type,
		'org': req.requester_org,
		'member': person_ref(req.requester) if req.requester else None,
	}
	if perm.can_view_requester_contact(actor, req) and (viewer.via == 'session' or viewer.has_scope('contacts')):
		requester['email'] = req.requester_email
	return {
		'id': req.id,
		'title': req.title,
		'details': req.details,
		'product_type': req.product_type,
		'priority': req.priority,
		'due_date': iso_date(req.due_date),
		'status': req.status,
		'status_reason': req.status_reason,
		'emergency': emergency_ref(req.emergency),
		'requester': requester,
		'source': req.source,
		'assignees': [dict(person_ref(a.user), volunteered=bool(a.volunteered)) for a in req.assignees],
		'products': [{'id': p.id, 'title': p.title} for p in req.products if perm.can_view_product(actor, p)],
		'created_at': iso_time(req.created_at),
		'updated_at': iso_time(req.updated_at),
		'triaged_at': iso_time(req.triaged_at),
		'delivered_at': iso_time(req.delivered_at),
		'closed_at': iso_time(req.closed_at),
		'url': url_for('work_requests.view_request', request_id=req.id, _external=True),
	}


def _visible(query):
	query = query.join(Emergency, Emergency.id == WorkRequest.emergency_id)
	if not current_principal().is_admin:
		query = query.filter(Emergency.emergency_status != 'Removed')
	return query


def _request_or_404(request_id, actor):
	req = db.session.get(WorkRequest, request_id)
	if req is None or not perm.can_view_request(actor, req):
		raise ApiError(404, 'No request with that id.')
	return req


@api_v1.route('/requests')
@require(member=True)
def list_requests():
	actor = acting_user()
	query = _visible(db.session.query(WorkRequest))
	status = choice_arg('status', STATUS_FILTERS)
	if status == 'open':
		query = query.filter(WorkRequest.status.in_(OPEN_STATUSES))
	elif status == 'done':
		query = query.filter(WorkRequest.status.notin_(OPEN_STATUSES))
	elif status:
		query = query.filter(WorkRequest.status == status)
	priority = choice_arg('priority', PRIORITIES)
	if priority:
		query = query.filter(WorkRequest.priority == priority)
	emergency_id = int_arg('emergency_id')
	if emergency_id is not None:
		query = query.filter(WorkRequest.emergency_id == emergency_id)
	assignee_id = int_arg('assignee_id')
	if assignee_id is not None:
		query = query.filter(WorkRequest.assignees.any(WorkRequestAssignee.user_id == assignee_id))
	since = updated_since_arg()
	if since:
		query = query.filter(changed_since(WorkRequest, since))
	rows, count, next_cursor = paginate_query(query, WorkRequest.id)
	return collection(rows, lambda r: serialize(r, actor), count, next_cursor)


@api_v1.route('/requests/<int:request_id>')
@require(member=True)
def get_request(request_id):
	actor = acting_user()
	return item(serialize(_request_or_404(request_id, actor), actor))


@api_v1.route('/requests/<int:request_id>/status', methods=['POST'])
@require(member=True, scope='write')
def update_request_status(request_id):
	from SIMS_Portal.api.v1.routes import _json_body
	actor = acting_user()
	req = _request_or_404(request_id, actor)
	body = _json_body()
	status = body.get('status')
	reason = body.get('reason')
	if not isinstance(status, str):
		raise ApiError(422, 'Some fields are not valid.', errors={'status': f'Required: one of {", ".join(service.SETTABLE_STATUSES)}.'})
	if reason is not None and not isinstance(reason, str):
		raise ApiError(422, 'Some fields are not valid.', errors={'reason': 'Text, or leave it out.'})
	try:
		service.change_status(req, actor, status, reason)
	except service.RequestError as error:
		db.session.rollback()
		if error.field:
			raise ApiError(error.status, error.message, code=error.code, errors={error.field: error.message})
		raise ApiError(error.status, error.message, code=error.code)
	return item(serialize(req, actor))
