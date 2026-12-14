"""Requests: the operations room's board and its htmx actions, a request's page, the
member form and the field intake form (docs/v2/11-requests.md).

Every action POSTs (CSRF from the form, or the X-CSRFToken header htmx sends). From htmx
an action answers with the refreshed fragment and a toast; without JavaScript it
redirects to the request's page with a flashed message.
"""
import json
from datetime import date

from flask import Blueprint, abort, flash, make_response, redirect, render_template, request, url_for
from flask_limiter.util import get_remote_address
from flask_login import current_user, login_required

from SIMS_Portal import db, limiter
from SIMS_Portal import permissions as perm
from SIMS_Portal.models import Emergency, Portfolio, User
from SIMS_Portal.work_requests import service
from SIMS_Portal.work_requests.models import WorkRequest

work_requests = Blueprint('work_requests', __name__)

BOARD_ID = 'rq-board'
DETAIL_ID = 'rq-drawer-body'


def _is_htmx():
	return bool(request.headers.get('HX-Request'))


def _emergency_or_404(emergency_id):
	emergency = db.session.get(Emergency, emergency_id)
	if emergency is None or not perm.can_view_emergency(current_user, emergency):
		abort(404)
	return emergency


def _request_or_404(request_id):
	req = db.session.get(WorkRequest, request_id)
	if req is None or not perm.can_view_request(current_user, req):
		abort(404)
	return req


def _board_html(emergency, oob=False, new_token=None):
	return render_template('requests/_board.html', emergency=emergency, oob=oob,
		ctx=service.board_context(emergency, current_user, new_token=new_token))


def _detail_context(req, error=None):
	can_work = perm.can_work_on_request(current_user, req)
	can_triage = perm.can_triage_request(current_user, req)
	return dict(
		req=req, emergency=req.emergency, error=error, today=date.today(),
		labels=service.LABELS,
		assignable=service.assignable_members(req) if can_triage and req.is_open else [],
		linkable=service.linkable_products(req, current_user) if can_work and req.status != 'declined' else [],
	)


def _toast(response, message, tone='success'):
	response.headers['HX-Trigger'] = json.dumps({'toast': {'message': message, 'tone': tone}})
	return response


def _respond(req, message, tone='success'):
	"""After an action: the fragment the caller swaps (the board, or the request's detail plus
	the board out of band when it is open in the ops room drawer), or a redirect."""
	if not _is_htmx():
		flash(message, tone)
		return redirect(url_for('work_requests.view_request', request_id=req.id))
	emergency = req.emergency
	if request.headers.get('HX-Target') == BOARD_ID:
		html = _board_html(emergency)
	else:
		html = render_template('requests/_detail.html', **_detail_context(req))
		if '/emergency/' in (request.headers.get('HX-Current-URL') or ''):
			html += _board_html(emergency, oob=True)
	return _toast(make_response(html), message, tone)


def _refuse(req, error):
	"""A RequestError: 403s go through htmx's error toast; the rest re-render with the message."""
	if not _is_htmx():
		flash(error.message, 'danger')
		return redirect(url_for('work_requests.view_request', request_id=req.id))
	if error.status == 403:
		return _toast(make_response(error.message, 403), error.message, 'danger')
	if request.headers.get('HX-Target') == BOARD_ID:
		html = _board_html(req.emergency)
	else:
		html = render_template('requests/_detail.html', **_detail_context(req, error=error))
	return _toast(make_response(html), error.message, 'danger')


# ---------- the board (ops room tab) ----------

@work_requests.route('/emergency/<int:emergency_id>/requests')
@login_required
def board(emergency_id):
	"""The Requests tab's board, for htmx refreshes; the page itself is the emergency page."""
	emergency = _emergency_or_404(emergency_id)
	if not _is_htmx():
		return redirect(url_for('emergencies.view_emergency', id=emergency.id, _anchor='requests'))
	return _board_html(emergency)


# ---------- one request ----------

@work_requests.route('/requests/<int:request_id>')
@login_required
def view_request(request_id):
	req = _request_or_404(request_id)
	if _is_htmx():
		return render_template('requests/_detail.html', **_detail_context(req))
	return render_template('requests/view.html', title=req.title, **_detail_context(req))


def _action(request_id, fn, message):
	req = _request_or_404(request_id)
	try:
		result = fn(req)
	except service.RequestError as error:
		db.session.rollback()
		return _refuse(req, error)
	return _respond(req, result or message)


@work_requests.route('/requests/<int:request_id>/status', methods=['POST'])
@login_required
def set_status(request_id):
	to_status = request.form.get('status', '')
	messages = {'triaged': 'Request triaged.', 'in_progress': 'Marked in progress.', 'closed': 'Request closed.', 'declined': 'Request declined.'}

	def run(req):
		reopening = to_status == 'triaged' and req.status in ('delivered', 'closed', 'declined')
		service.change_status(req, current_user, to_status, request.form.get('reason'))
		return 'Request reopened.' if reopening else messages.get(to_status)
	return _action(request_id, run, 'Status changed.')


@work_requests.route('/requests/<int:request_id>/triage', methods=['POST'])
@login_required
def triage(request_id):
	return _action(request_id, lambda req: service.update_triage(
		req, current_user, priority=request.form.get('priority'), due_date=request.form.get('due_date', ''),
		product_type=request.form.get('product_type')) and None, 'Request triaged.')


@work_requests.route('/requests/<int:request_id>/assign', methods=['POST'])
@login_required
def assign(request_id):
	member = db.session.get(User, request.form.get('user_id', type=int) or 0)

	def run(req):
		service.assign(req, current_user, member)
		return f'{member.firstname} {member.lastname} is on the request.'
	return _action(request_id, run, 'Assigned.')


@work_requests.route('/requests/<int:request_id>/unassign/<int:user_id>', methods=['POST'])
@login_required
def unassign(request_id, user_id):
	def run(req):
		service.unassign(req, current_user, user_id)
		return 'You left the request.' if user_id == current_user.id else 'Taken off the request.'
	return _action(request_id, run, 'Unassigned.')


@work_requests.route('/requests/<int:request_id>/volunteer', methods=['POST'])
@login_required
def volunteer(request_id):
	return _action(request_id, lambda req: service.volunteer(req, current_user) and None, 'Thanks: you are on the request.')


@work_requests.route('/requests/<int:request_id>/products', methods=['POST'])
@login_required
def link_product(request_id):
	product = db.session.get(Portfolio, request.form.get('product_id', type=int) or 0)

	def run(req):
		was_open = req.is_open
		service.link_product(req, current_user, product)
		return 'Product linked: the request is delivered.' if was_open else 'Product linked.'
	return _action(request_id, run, 'Product linked.')


@work_requests.route('/requests/<int:request_id>/comments', methods=['POST'])
@login_required
def comment(request_id):
	return _action(request_id, lambda req: service.add_comment(req, current_user, request.form.get('body')) and None, 'Comment added.')


# ---------- asking: members ----------

def _form_values():
	f = request.form
	return service.clean_fields(
		f.get('title'), f.get('details'), f.get('product_type'), f.get('priority', 'normal'), f.get('due_date', ''),
		f.get('requester_name'), f.get('requester_org_type'), f.get('requester_org'), f.get('requester_email'),
	)


@work_requests.route('/emergency/<int:emergency_id>/requests/new', methods=['GET', 'POST'])
@login_required
@limiter.limit('10 per minute;60 per hour', methods=['POST'], key_func=lambda: f'request-new:{current_user.get_id()}')
def new_request(emergency_id):
	emergency = _emergency_or_404(emergency_id)
	if not perm.can_submit_request(current_user, emergency):
		flash('This emergency is closed: it no longer takes requests.', 'warning')
		return redirect(url_for('emergencies.view_emergency', id=emergency.id))
	values, errors = {}, {}
	if request.method == 'POST':
		values, errors = _form_values()
		if not errors:
			req = service.create_request(emergency, values, user=current_user, source='portal')
			flash('Request added. The coordinators of this emergency have been told.', 'success')
			return redirect(url_for('emergencies.view_emergency', id=emergency.id, _anchor='requests') if not request.form.get('then_view')
				else url_for('work_requests.view_request', request_id=req.id))
	return render_template('requests/new.html', title='New request', emergency=emergency, values=values, errors=errors,
		labels=service.LABELS, intake=False, today=date.today()), (422 if errors else 200)


# ---------- asking: the field intake link (no account) ----------

def _intake_link_key():
	return 'request-intake-link:' + (request.view_args or {}).get('token', '')[:64]


@work_requests.route('/ask/<token>', methods=['GET', 'POST'])
@limiter.limit('5 per minute;20 per hour', methods=['POST'], key_func=get_remote_address)
@limiter.limit('60 per day', methods=['POST'], key_func=_intake_link_key)
def intake(token):
	link = service.usable_intake_link(token)
	if link is None:
		return render_template('requests/intake_gone.html', title='This link no longer works'), 404
	emergency = link.emergency
	values, errors = {}, {}
	if request.method == 'POST':
		if request.form.get('website'):  # honeypot: people never see this field
			return render_template('requests/intake_done.html', title='Request sent', emergency=emergency)
		values, errors = _form_values()
		if not values.get('requester_name'):
			errors['requester_name'] = 'Tell us who is asking, so we can follow up.'
		if not values.get('requester_email'):
			errors['requester_email'] = errors.get('requester_email') or 'Give an email address so the team can reach you.'
		if not errors:
			user = current_user if perm.is_signed_in(current_user) else None
			if user is not None and not perm.can_submit_request(user, emergency):
				user = None
			service.create_request(emergency, values, user=user, source='intake', intake_link=link)
			link.use_count = (link.use_count or 0) + 1
			link.last_used_at = service._now()
			db.session.commit()
			return render_template('requests/intake_done.html', title='Request sent', emergency=emergency)
	return render_template('requests/new.html', title='Ask SIMS for support', emergency=emergency, values=values, errors=errors,
		labels=service.LABELS, intake=True, token=token, today=date.today()), (422 if errors else 200)


@work_requests.route('/emergency/<int:emergency_id>/requests/intake-link', methods=['POST'])
@login_required
def make_intake_link(emergency_id):
	emergency = _emergency_or_404(emergency_id)
	try:
		link = service.new_intake_link(emergency, current_user)
	except service.RequestError as error:
		return _intake_answer(emergency, error.message, 'danger', error.status)
	message = 'New intake link made. Copy it now: it is shown only once. Any earlier link stopped working.'
	if not _is_htmx():
		service.remember_new_intake_link(link)
		return _intake_answer(emergency, message)
	return _toast(make_response(_board_html(emergency, new_token=link.raw_token)), message)


@work_requests.route('/emergency/<int:emergency_id>/requests/intake-link/revoke', methods=['POST'])
@login_required
def revoke_intake_link(emergency_id):
	emergency = _emergency_or_404(emergency_id)
	try:
		service.revoke_intake_link(emergency, current_user)
	except service.RequestError as error:
		return _intake_answer(emergency, error.message, 'danger', error.status)
	return _intake_answer(emergency, 'Intake link turned off. It no longer accepts requests.')


def _intake_answer(emergency, message, tone='success', status=200):
	if not _is_htmx():
		flash(message, tone)
		return redirect(url_for('emergencies.view_emergency', id=emergency.id, _anchor='requests'))
	if status == 403:
		return _toast(make_response(message, 403), message, 'danger')
	return _toast(make_response(_board_html(emergency)), message, tone)
