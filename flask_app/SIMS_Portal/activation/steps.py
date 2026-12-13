"""
Setup steps for a new emergency. Each step is a row in emergency_setup_step and runs as
an `emergency_setup_step` job, so a slow or failing Slack, GitHub or Dropbox never holds
up the page or loses the emergency (it is committed before any step starts).

Status: queued -> running -> done | skipped (not configured, or not chosen) | retrying
(a transient failure; the job queue tries again with backoff) | failed (out of attempts,
or a failure a retry won't fix). Anyone who may manage the setup can run a step again.

Every step is idempotent: it first checks whether the emergency already has the thing
(a channel id, repo, folder link, checklist task) and only links what exists.
"""
import re
from datetime import datetime

import requests
from flask import current_app

from SIMS_Portal import db
from SIMS_Portal.jobs import PermanentError, current_job, enqueue, task
from SIMS_Portal.models import (
	AssignmentChecklist, AssignmentSubTask, Checklist, Emergency, EmergencySetupStep, EmergencyType, Job,
	NationalSociety, User,
)

STEPS = (
	('slack', 'Slack channel'),
	('github', 'GitHub repository'),
	('dropbox', 'Dropbox folder'),
	('checklist', 'Setup checklist'),
)
STEP_LABELS = dict(STEPS)
PENDING = ('queued', 'running', 'retrying')
GITHUB_API = 'https://api.github.com'
SLACK_WORKSPACE_URL = 'https://sims-ifrc.slack.com/archives/'


class StepSkipped(Exception):
	"""The step can't run here (the integration isn't configured); not an error."""


# --- default names ---------------------------------------------------------------------

def _parts(emergency, year=None):
	iso3 = db.session.query(NationalSociety.iso3).filter(NationalSociety.ns_go_id == emergency.emergency_location_id).scalar() or 'xxx'
	etype = db.session.query(EmergencyType.emergency_type_name).filter(EmergencyType.emergency_type_go_id == emergency.emergency_type_id).scalar() or 'emergency'
	return str(year or datetime.utcnow().year), iso3, etype


def _slug(value, sep):
	return re.sub(r'[^a-z0-9]+', sep, value.lower()).strip(sep)


def default_names(emergency, year=None):
	"""Suggested names: Slack `2026_tst_flood` (today's pattern), GitHub `2026-tst-flood`,
	Dropbox `2026 TST Flood`."""
	year, iso3, etype = _parts(emergency, year)
	return {
		'slack': _slug(f'{year}_{iso3}_{etype}', '_')[:80],
		'github': _slug(f'{year}-{iso3}-{etype}', '-')[:100],
		'dropbox': f'{year} {iso3.upper()} {etype}'.strip(),
	}


def clean_slack_name(value):
	return _slug(value or '', '_')[:80]


def clean_github_name(value):
	return re.sub(r'[^A-Za-z0-9._-]+', '-', (value or '').strip()).strip('-.')[:100]


def clean_dropbox_name(value):
	return re.sub(r'[\\/:*?"<>|]+', ' ', (value or '')).strip()[:200]


# --- creating and running steps ------------------------------------------------------------

def plan_steps(emergency, chosen, options, started_by):
	"""Add a row per step: queued when chosen, skipped otherwise. Caller commits."""
	rows = []
	for key, label in STEPS:
		row = EmergencySetupStep(
			emergency_id=emergency.id, step=key, options=options.get(key) or {}, started_by=started_by,
			status='queued' if key in chosen else 'skipped',
			detail=None if key in chosen else 'Not chosen when the emergency was activated.',
		)
		db.session.add(row)
		rows.append(row)
	return rows


def start_step(step):
	"""Queue a job for this step (any earlier job still waiting to retry is cancelled)."""
	if step.job_id:
		old = db.session.get(Job, step.job_id)
		if old is not None and old.status == 'queued':
			old.status = 'cancelled'
	step.status, step.detail = 'queued', None
	db.session.commit()
	job = enqueue('emergency_setup_step', step_id=step.id)
	if step.job_id != job.id:
		step = db.session.get(EmergencySetupStep, step.id)
		if step.status == 'queued':
			step.job_id = job.id
			db.session.commit()
	return job


def steps_for(emergency_id):
	order = {key: i for i, (key, _) in enumerate(STEPS)}
	rows = EmergencySetupStep.query.filter_by(emergency_id=emergency_id).all()
	return sorted(rows, key=lambda r: order.get(r.step, 99))


def setup_summary(emergency_id):
	"""{'steps', 'pending', 'failed', 'started_by'} for the setup panel, or None if none."""
	rows = steps_for(emergency_id)
	if not rows:
		return None
	return {
		'steps': rows,
		'pending': any(r.status in PENDING for r in rows),
		'failed': [r for r in rows if r.status == 'failed'],
		'started_by': next((r.started_by for r in rows if r.started_by), None),
	}


@task('emergency_setup_step', max_attempts=3, timeout=300, backoff_base=60)
def emergency_setup_step(step_id):
	step = db.session.get(EmergencySetupStep, step_id)
	if step is None:
		raise PermanentError(f'No setup step {step_id}')
	emergency = db.session.get(Emergency, step.emergency_id)
	if emergency is None:
		raise PermanentError(f'No emergency {step.emergency_id}')
	job = current_job()
	step.status = 'running'
	step.job_id = job.id if job else step.job_id
	db.session.commit()
	handler = HANDLERS[step.step]
	try:
		detail, url = handler(step, emergency)
	except StepSkipped as e:
		db.session.rollback()
		_record(step_id, 'skipped', str(e))
		return {'step': step.step, 'outcome': 'skipped'}
	except PermanentError as e:
		db.session.rollback()
		_record(step_id, 'failed', str(e))
		raise
	except Exception as e:
		db.session.rollback()
		last = job is None or job.is_last_attempt
		message = _friendly(e)
		_record(step_id, 'failed' if last else 'retrying', message + ('' if last else ' Trying again shortly.'))
		raise
	_record(step_id, 'done', detail, url)
	return {'step': step.step, 'outcome': 'done'}


def _record(step_id, status, detail, url=None):
	step = db.session.get(EmergencySetupStep, step_id)
	step.status, step.detail = status, (detail or '')[:2000] or None
	if url:
		step.result_url = url[:500]
	db.session.commit()


def _friendly(e):
	text = str(e).strip() or e.__class__.__name__
	return text[:500]


# --- the steps --------------------------------------------------------------------------------

def setup_slack(step, emergency):
	if emergency.slack_channel:
		return 'Already linked to a Slack channel.', SLACK_WORKSPACE_URL + emergency.slack_channel
	token = current_app.config.get('SIMS_PORTAL_SLACK_BOT')
	if not token:
		raise StepSkipped('Slack is not connected on this Portal. Create the channel in Slack and add its ID on the edit page.')
	from slack_sdk import WebClient
	from slack_sdk.errors import SlackApiError

	client = WebClient(token=token)
	base = clean_slack_name(step.options.get('name')) or default_names(emergency)['slack']
	channel_id = name = None
	# the same type in the same country in the same year: _2, _3 ... instead of failing
	for n in range(1, 10):
		name = base if n == 1 else f'{base[:77]}_{n}'
		try:
			response = client.conversations_create(name=name, is_private=False)
		except SlackApiError as e:
			if (e.response or {}).get('error') == 'name_taken':
				continue
			error = (e.response or {}).get('error') or str(e)
			if error in ('invalid_auth', 'not_authed', 'missing_scope', 'restricted_action', 'invalid_name'):
				raise PermanentError(f'Slack refused to create #{name}: {error}.') from e
			raise RuntimeError(f'Slack could not create #{name}: {error}.') from e
		channel_id = response['channel']['id']
		break
	if channel_id is None:
		raise PermanentError(f'Slack channels {base} to {base}_9 all exist. Pick another name and run this step again.')
	emergency.slack_channel = channel_id
	db.session.commit()
	starter = db.session.get(User, step.started_by) if step.started_by else None
	if starter is not None and starter.slack_id:
		try:
			client.conversations_invite(channel=channel_id, users=starter.slack_id)
		except SlackApiError as e:
			current_app.logger.info(f'Could not invite the activating member to #{name}: {e}')
	return f'Created #{name}.', SLACK_WORKSPACE_URL + channel_id


def _github_headers():
	return {
		'Authorization': f"Bearer {current_app.config['GITHUB_TOKEN']}",
		'Accept': 'application/vnd.github+json',
		'X-GitHub-Api-Version': '2022-11-28',
	}


def setup_github(step, emergency):
	org = current_app.config.get('GITHUB_ORGANIZATION') or 'Surge-Information-Management-Support'
	if emergency.github_repo:
		return 'Already linked to a GitHub repository.', f'https://github.com/{org}/{emergency.github_repo}'
	if not current_app.config.get('GITHUB_TOKEN'):
		raise StepSkipped('GitHub is not connected on this Portal. Create the repository on GitHub and add its name on the edit page.')
	name = clean_github_name(step.options.get('name')) or default_names(emergency)['github']
	template = current_app.config.get('GITHUB_TEMPLATE_REPO')
	body = {'name': name, 'description': f'SIMS remote support: {emergency.emergency_name}'[:350], 'private': True}
	if template:
		url = f'{GITHUB_API}/repos/{template}/generate'
		body['owner'] = org
	else:
		url = f'{GITHUB_API}/orgs/{org}/repos'
		body['has_issues'] = True
	try:
		response = requests.post(url, json=body, headers=_github_headers(), timeout=30)
	except requests.RequestException as e:
		raise RuntimeError(f'Could not reach GitHub: {e.__class__.__name__}.') from e
	if response.status_code == 422 and 'already exists' in response.text.lower():
		# a retry after GitHub made it but the answer was lost, or a repo made by hand
		existing = requests.get(f'{GITHUB_API}/repos/{org}/{name}', headers=_github_headers(), timeout=30)
		if existing.status_code == 200:
			emergency.github_repo = name
			db.session.commit()
			return f'{name} already existed in {org}; linked it.', existing.json().get('html_url') or f'https://github.com/{org}/{name}'
	if response.status_code in (401, 403, 404, 422):
		raise PermanentError(f'GitHub refused to create {name} (status {response.status_code}). Check the token, template and name, then run this step again.')
	if response.status_code >= 300:
		raise RuntimeError(f'GitHub answered {response.status_code} creating {name}.')
	emergency.github_repo = name
	db.session.commit()
	return f'Created {name}' + (f' from {template}.' if template else '.'), response.json().get('html_url') or f'https://github.com/{org}/{name}'


def setup_dropbox(step, emergency):
	if emergency.dropbox_url:
		return 'Already linked to a Dropbox folder.', emergency.dropbox_url
	if not current_app.config.get('DROPBOX_BOT'):
		raise StepSkipped('Dropbox is not connected on this Portal. Make the folder in Dropbox and add its link on the edit page.')
	from dropbox.exceptions import ApiError

	from SIMS_Portal.portfolios.tasks import _dropbox_client

	root = (current_app.config.get('DROPBOX_EMERGENCY_ROOT') or '/SIMS Portal/Emergencies').rstrip('/')
	folder = clean_dropbox_name(step.options.get('name')) or default_names(emergency)['dropbox']
	path = f'{root}/{folder}'
	client = _dropbox_client()
	created = True
	try:
		client.files_create_folder_v2(path)
	except ApiError as e:
		if 'conflict' not in repr(e.error).lower():
			raise
		created = False  # it exists already (a retry, or made by hand): link it
	# returns the existing link when there is one (as product uploads use it)
	link = client.sharing_create_shared_link(path).url
	emergency.dropbox_url = link
	db.session.commit()
	return (f'Created {path} and shared it by link.' if created else f'{path} already existed; linked it.'), link


def setup_checklist(step, emergency):
	wanted = [int(i) for i in step.options.get('checklist_ids') or []]
	query = Checklist.query.order_by(Checklist.id)
	checklists = query.filter(Checklist.id.in_(wanted)).all() if wanted else query.all()
	if not checklists:
		raise StepSkipped('There are no checklist tasks to assign yet. Admins set them up under Admin > Checklists.')
	have = {ac.checklist_id for ac in AssignmentChecklist.query.filter_by(emergency_id=emergency.id)}
	added = 0
	for checklist in checklists:
		if checklist.id in have:
			continue
		ac = AssignmentChecklist(emergency_id=emergency.id, checklist_id=checklist.id, task_completed=False)
		db.session.add(ac)
		db.session.flush()
		for sub_task in checklist.sub_tasks:
			db.session.add(AssignmentSubTask(assignment_checklist_id=ac.id, sub_task_id=sub_task.id, task_completed=False))
		added += 1
	db.session.commit()
	total = len(checklists)
	if not added:
		return f'All {total} checklist tasks were already assigned.', None
	return f'Assigned {added} checklist task{"s" if added != 1 else ""}.', None


HANDLERS = {'slack': setup_slack, 'github': setup_github, 'dropbox': setup_dropbox, 'checklist': setup_checklist}
