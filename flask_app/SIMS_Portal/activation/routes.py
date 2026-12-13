"""
The activation wizard and the "setting up" panel.

GET  /emergency/activate                 step 1: search GO events (results via htmx)
GET  /emergency/activate?go_event=<id>   steps 2-4: details prefilled from GO, workspace, review
POST /emergency/activate                 create the emergency, queue its setup steps and GO sync
GET  /emergency/activate/search?q=       the event results fragment
GET  /emergency/<id>/setup               the setting-up panel (a page)
GET  /emergency/<id>/setup/status        its fragment, polled while steps are pending
POST /emergency/<id>/setup/<step>/run    run (or retry) one step

Other pages can link here with ?go_event=<GO event id> (the GDACS watch board, surge alerts).
"""
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required

from SIMS_Portal import db
from SIMS_Portal.activation.forms import ActivationForm
from SIMS_Portal.activation.steps import (
	STEP_LABELS, clean_dropbox_name, clean_github_name, clean_slack_name, default_names, plan_steps, setup_summary,
	start_step, steps_for,
)
from SIMS_Portal.go.client import GoNotFound, GoUnavailable, cached_search, go_enabled
from SIMS_Portal.go.sync import store_snapshot
from SIMS_Portal.jobs import enqueue
from SIMS_Portal.models import Emergency, EmergencySetupStep, EmergencyType, Log, NationalSociety
from SIMS_Portal.permissions import can_activate_emergency, can_manage_emergency_setup, deny

activation = Blueprint('activation', __name__)

WIZARD_STEPS = ('event', 'details', 'workspace', 'review')


def _go_event(go_event_id):
	"""(event, error message): a normalised GO event via the short search cache."""
	if not go_enabled():
		return None, 'IFRC GO is not connected on this Portal.'
	try:
		results = cached_search(str(int(go_event_id)), limit=1)
	except GoNotFound:
		results = []
	except GoUnavailable as e:
		current_app.logger.warning(f'GO event {go_event_id} for the activation wizard: {e}')
		return None, 'IFRC GO did not answer, so the event could not be loaded. Try again in a minute, or use the blank form.'
	event = next((e for e in results if e.get('id') == int(go_event_id)), None)
	if event is None:
		return None, f'IFRC GO has no event {int(go_event_id)}.'
	return event, None


def _match_country(event):
	"""The Portal's NationalSociety for the event's first country (by GO id, then ISO3)."""
	for country in event.get('countries') or []:
		ns = None
		if country.get('id') is not None:
			ns = NationalSociety.query.filter_by(ns_go_id=country['id']).first()
		if ns is None and country.get('iso3'):
			ns = NationalSociety.query.filter(db.func.upper(NationalSociety.iso3) == country['iso3']).first()
		if ns is not None:
			return ns
	return None


def _match_type(event):
	if event.get('dtype_id') is not None:
		etype = EmergencyType.query.filter_by(emergency_type_go_id=event['dtype_id']).first()
		if etype is not None:
			return etype
	if event.get('dtype_name'):
		return EmergencyType.query.filter(db.func.lower(EmergencyType.emergency_type_name) == event['dtype_name'].lower()).first()
	return None


def _existing(go_event_id):
	if not go_event_id:
		return []
	return Emergency.query.filter(Emergency.emergency_go_id == int(go_event_id), Emergency.emergency_status != 'Removed').all()


def _prefill(form, event):
	ns, etype = _match_country(event), _match_type(event)
	form.go_event_id.data = event['id']
	form.emergency_name.data = event.get('name')
	form.emergency_location_id.data = ns
	form.emergency_type_id.data = etype
	form.emergency_glide.data = event.get('glide')
	form.checklist_ids.data = [c for c, _ in form.checklist_ids.choices]
	return ns, etype


class _Draft:
	"""Enough of an Emergency for default_names() before it exists."""
	def __init__(self, ns, etype):
		self.emergency_location_id = ns.ns_go_id if ns else None
		self.emergency_type_id = etype.emergency_type_go_id if etype else None


GDACS_SESSION_KEY = 'activate_gdacs'


def _watch_event(source_id):
	"""The GDACS watch board event a 'Start a response' link names (e.g. 'TC1000001'), or None."""
	from SIMS_Portal.watch.models import WatchEvent
	return db.session.query(WatchEvent).filter_by(source='gdacs', source_id=str(source_id)[:50]).first()


@activation.route('/emergency/activate', methods=['GET', 'POST'])
@login_required
def activate():
	if not can_activate_emergency(current_user):
		return deny()
	form = ActivationForm()
	search_q = request.args.get('q', '')
	if request.method == 'GET' and request.args.get('gdacs'):
		# from the GDACS watch board: remember the event so the new emergency is linked back
		# to it, and start the GO search from its GLIDE number (or name)
		watch_event = _watch_event(request.args['gdacs'])
		if watch_event is not None:
			session[GDACS_SESSION_KEY] = watch_event.source_id
			search_q = search_q or watch_event.glide or watch_event.name
	go_event_id = request.args.get('go_event', type=int) if request.method == 'GET' else form.go_event_id.data
	event = error = None
	if go_event_id:
		event, error = _go_event(go_event_id)
	existing = _existing(go_event_id)

	if request.method == 'POST' and form.validate_on_submit():
		if existing and not form.confirm_duplicate.data:
			form.confirm_duplicate.errors = ['This GO event already has a record. Tick the box to create another anyway.']
		else:
			return _create(form, event)

	start_step_name = 'event'
	names = {}
	if request.method == 'GET' and go_event_id and not event and go_enabled() and not error.startswith('IFRC GO has no'):
		# GO is unreachable: the form still opens (by hand), and the sync fills GO data in later
		form.go_event_id.data = go_event_id
		form.checklist_ids.data = [c for c, _ in form.checklist_ids.choices]
		start_step_name = 'details'
	if request.method == 'GET' and event:
		ns, etype = _prefill(form, event)
		names = default_names(_Draft(ns, etype))
		form.slack_name.data, form.github_name.data, form.dropbox_name.data = names['slack'], names['github'], names['dropbox']
		start_step_name = 'details'
	elif request.method == 'POST':
		start_step_name = form.step.data if form.step.data in WIZARD_STEPS else 'details'
		if form.errors:
			# open the first part that has a problem
			if any(k in form.errors for k in ('emergency_name', 'emergency_location_id', 'emergency_type_id', 'emergency_glide', 'activation_details', 'go_event_id')):
				start_step_name = 'details'
			elif form.confirm_duplicate.errors:
				start_step_name = 'review'
			else:
				start_step_name = 'workspace'
	return render_template(
		'emergencies/activate.html', title='Start a response', form=form, event=event, go_error=error,
		existing=existing, go_on=go_enabled(), start_step=start_step_name, q=search_q,
	)


def _create(form, event):
	emergency = Emergency(
		emergency_name=form.emergency_name.data.strip(),
		emergency_location_id=form.emergency_location_id.data.ns_go_id,
		emergency_type_id=form.emergency_type_id.data.emergency_type_go_id,
		emergency_glide=(form.emergency_glide.data or '').strip() or None,
		emergency_go_id=form.go_event_id.data,
		activation_details=form.activation_details.data.strip(),
	)
	db.session.add(emergency)
	db.session.flush()
	if event:
		# what the wizard showed; the sync job adds the documents
		store_snapshot(emergency.emergency_go_id, event, documents=None)
	chosen = {key for key in ('slack', 'github', 'dropbox', 'checklist') if getattr(form, f'setup_{key}').data}
	options = {
		'slack': {'name': clean_slack_name(form.slack_name.data)},
		'github': {'name': clean_github_name(form.github_name.data)},
		'dropbox': {'name': clean_dropbox_name(form.dropbox_name.data)},
		'checklist': {'checklist_ids': form.checklist_ids.data or []},
	}
	steps = plan_steps(emergency, chosen, options, current_user.id)
	db.session.add(Log(message=f'[INFO] User {current_user.id} activated emergency {emergency.emergency_name} from GO event {emergency.emergency_go_id}.', user_id=current_user.id))
	# the emergency is saved before any setup step runs, so a failing step never loses it
	db.session.commit()
	gdacs_id = session.pop(GDACS_SESSION_KEY, None)
	if gdacs_id:
		from SIMS_Portal.watch.service import link_emergency
		link_emergency('gdacs', gdacs_id, emergency.id)

	from SIMS_Portal.main import map_data
	map_data.invalidate_response_history()

	for step in steps:
		if step.status == 'queued':
			try:
				start_step(step)
			except Exception as e:  # never let a queue problem lose the emergency
				db.session.rollback()
				current_app.logger.error(f'Could not queue setup step {step.step} for emergency {emergency.id}: {e}')
				step = db.session.get(EmergencySetupStep, step.id)
				step.status, step.detail = 'failed', 'Could not be queued. Run it again.'
				db.session.commit()
	try:
		enqueue('sync_go_event', go_event_id=emergency.emergency_go_id, force=True)
	except Exception as e:
		db.session.rollback()
		current_app.logger.error(f'Could not queue the GO sync for emergency {emergency.id}: {e}')
	flash('Emergency created. Its workspace is being set up.', 'success')
	return redirect(url_for('activation.setup', id=emergency.id))


@activation.route('/emergency/activate/search')
@login_required
def search():
	if not can_activate_emergency(current_user):
		return deny()
	q = (request.args.get('q') or '').strip()[:100]
	results, error = [], None
	if not go_enabled():
		error = 'IFRC GO is not connected on this Portal.'
	else:
		try:
			results = cached_search(q, limit=12)
		except GoUnavailable as e:
			current_app.logger.warning(f'GO event search failed: {e}')
			error = 'IFRC GO did not answer. Try again in a minute, or use the blank form.'
	linked = {}
	ids = [r['id'] for r in results if r.get('id')]
	if ids:
		for e in Emergency.query.filter(Emergency.emergency_go_id.in_(ids), Emergency.emergency_status != 'Removed'):
			linked.setdefault(e.emergency_go_id, e)
	return render_template('emergencies/_go_results.html', results=results, error=error, q=q, linked=linked)


def _load(id):
	emergency = db.session.get(Emergency, id)
	if emergency is None:
		abort(404)
	summary = setup_summary(id)
	if not can_manage_emergency_setup(current_user, emergency, summary['started_by'] if summary else None):
		return emergency, summary, deny()
	return emergency, summary, None


@activation.route('/emergency/<int:id>/setup')
@login_required
def setup(id):
	emergency, summary, refused = _load(id)
	if refused is not None:
		return refused
	return render_template('emergencies/setup.html', title=f'Setting up {emergency.emergency_name}',
	                       emergency=emergency, setup=summary, labels=STEP_LABELS)


@activation.route('/emergency/<int:id>/setup/status')
@login_required
def setup_status(id):
	emergency, summary, refused = _load(id)
	if refused is not None:
		return refused
	return render_template('emergencies/_setup_steps.html', emergency=emergency, setup=summary, labels=STEP_LABELS)


@activation.route('/emergency/<int:id>/setup/<step>/run', methods=['POST'])
@login_required
def run_step(id, step):
	emergency, summary, refused = _load(id)
	if refused is not None:
		return refused
	if step not in STEP_LABELS:
		abort(404)
	row = next((r for r in (summary['steps'] if summary else []) if r.step == step), None)
	if row is None:
		row = EmergencySetupStep(emergency_id=id, step=step, status='queued', started_by=current_user.id, options={})
		db.session.add(row)
		db.session.commit()
	if row.status == 'running':
		message, tone = f'{STEP_LABELS[step]} is already running.', 'info'
	else:
		start_step(row)
		message, tone = f'{STEP_LABELS[step]}: started again.', 'success'
	if request.headers.get('HX-Request'):
		import json
		response = current_app.make_response(render_template(
			'emergencies/_setup_steps.html', emergency=db.session.get(Emergency, id), setup=setup_summary(id), labels=STEP_LABELS))
		response.headers['HX-Trigger'] = json.dumps({'toast': {'message': message, 'tone': tone}})
		return response
	flash(message, tone)
	return redirect(url_for('activation.setup', id=id))


def emergency_setup_rail(emergency):
	"""Template global for the ops room: the setup summary when steps are pending or failed."""
	summary = setup_summary(emergency.id)
	if summary is None or not (summary['pending'] or summary['failed']):
		return None
	if not can_manage_emergency_setup(current_user, emergency, summary['started_by']):
		return None
	return summary


def init_activation(app):
	app.add_template_global(emergency_setup_rail, 'emergency_setup_rail')
	app.add_template_global(steps_for, 'emergency_setup_steps')
