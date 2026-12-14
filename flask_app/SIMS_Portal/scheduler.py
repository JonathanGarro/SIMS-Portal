"""
Background jobs (APScheduler), run in production only.

Production runs gunicorn with several worker processes, and each one builds its
own app. Without coordination every worker started its own scheduler, so every
job (surge alert refresh, badge assignment, inactive-member Slack alerts, GitHub
issue sync) ran once per worker. A non-blocking lock on SCHEDULER_LOCK_FILE makes sure exactly one
process per host runs the scheduler. When that worker exits (e.g. gunicorn's
--max-requests recycling), the lock is released and its replacement takes over.
"""
import traceback
from datetime import datetime, timezone

from apscheduler.triggers.cron import CronTrigger
from flask_apscheduler import APScheduler

try:
	import fcntl
except ImportError:  # Windows: no flock; fall back to one scheduler per process
	fcntl = None

# open lock-file handles are kept here so the lock lives as long as the process
_held_locks = []


def _acquire_scheduler_lock(path):
	if fcntl is None:
		return True
	handle = open(path, 'w')
	try:
		fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
	except OSError:
		handle.close()
		return False
	_held_locks.append(handle)
	return True


def run_surge_alert_refresh():
	from SIMS_Portal.alerts.utils import refresh_open_alert_statuses, refresh_surge_alerts_latest, repair_missing_alert_statuses
	from SIMS_Portal.main.utils import heartbeats
	from flask import current_app

	latest_ok = refresh_surge_alerts_latest()
	repair_missing_alert_statuses()
	recheck_ok = refresh_open_alert_statuses()
	# only report healthy if GO was actually read, so a long GO outage shows up in
	# Better Stack as a missed heartbeat rather than a green check
	if latest_ok and recheck_ok:
		heartbeats('run_surge_alert_refresh', current_app.config['HEARTBEAT_URL_SURGE_ALERTS'])
	else:
		current_app.logger.warning('Surge alert refresh could not reach GO; skipping its heartbeat.')
		# raise so the run is recorded as failed on the Scheduled Jobs page
		raise RuntimeError('Could not reach GO for the surge alert refresh.')


def run_auto_badge_assigners():
	from flask import current_app
	from SIMS_Portal.main import utils

	for name in (
		'maiden_voyage', 'big_wig', 'self_promoter', 'polyglot', 'autobiographer', 'edward_tufte',
		'world_traveler', 'old_salt', 'eratosthenes', 'super_scholar', 'teaching_moment',
	):
		getattr(utils, f'auto_badge_assigner_{name}')()
	utils.heartbeats('run_auto_badge_assigners', current_app.config['HEARTBEAT_URL_BADGES'])


def run_alert_inactive_members():
	from SIMS_Portal.users.utils import alert_inactive_members
	alert_inactive_members()


def run_process_inactive_members():
	from SIMS_Portal.users.utils import process_inactive_members
	process_inactive_members()


def run_slack_availability_prompts():
	from SIMS_Portal.slack.tasks import run_availability_prompts
	run_availability_prompts()


def run_go_sync():
	from SIMS_Portal.go.sync import run_go_sync as sync
	sync()


def run_watch_refresh():
	from SIMS_Portal.watch.service import refresh_watch
	refresh_watch()


def run_watch_digest():
	from SIMS_Portal.watch.service import send_watch_digest
	send_watch_digest()


def run_github_issue_sync():
	from SIMS_Portal.tasks.utils import refresh_all_active_githubs
	refresh_all_active_githubs()


# (job id, function, trigger arguments). Times use SCHEDULER_TIMEZONE unless set.
JOBS = [
	('run_surge_alert_refresh', run_surge_alert_refresh, {'trigger': 'cron', 'hour': '1,4,7,10,13,16'}),
	('run_auto_badge_assigners', run_auto_badge_assigners, {'trigger': 'cron', 'hour': '17'}),
	('run_set_user_inactive', run_alert_inactive_members, {'trigger': 'cron', 'day_of_week': 'thu', 'hour': 9, 'timezone': 'America/New_York'}),
	('run_process_inactive_members', run_process_inactive_members, {'trigger': 'cron', 'day_of_week': 'tue', 'hour': 9, 'timezone': 'America/New_York'}),
	('run_github_issue_sync', run_github_issue_sync, {'trigger': 'cron', 'hour': '6,18'}),
	('run_slack_availability_prompts', run_slack_availability_prompts, {'trigger': 'cron', 'day_of_week': 'fri', 'hour': 10, 'timezone': 'America/New_York'}),
	('run_go_sync', run_go_sync, {'trigger': 'cron', 'minute': '20'}),
	('run_watch_refresh', run_watch_refresh, {'trigger': 'cron', 'minute': '5,35'}),
	('run_watch_digest', run_watch_digest, {'trigger': 'cron', 'hour': '7', 'minute': '15'}),
]


def enabled_jobs(config):
	"""JOBS, less any left out by the SCHEDULED_JOBS setting."""
	allowed = config.get('SCHEDULED_JOBS')
	if not allowed:
		return list(JOBS)
	return [job for job in JOBS if job[0] in allowed]


# What the admin Scheduled Jobs page shows for each job in JOBS: (title, schedule in words)
JOB_DESCRIPTIONS = {
	'run_surge_alert_refresh': ('Surge Alert Refresh', 'Every three hours, 1 AM to 4 PM Eastern'),
	'run_auto_badge_assigners': ('Automatic Badge Assigners', 'Every day at 5 PM Eastern'),
	'run_set_user_inactive': ('Alert Inactive Members', 'Thursdays at 9 AM Eastern'),
	'run_process_inactive_members': ('Mark Inactive Members', 'Tuesdays at 9 AM Eastern'),
	'run_github_issue_sync': ('GitHub Issue Sync', '6 AM and 6 PM Eastern'),
	'run_slack_availability_prompts': ('Weekly Availability Question (Slack)', 'Fridays at 10 AM Eastern'),
	'run_go_sync': ('IFRC GO Sync', 'Every hour at 20 past (GO data for active emergencies)'),
	'run_watch_refresh': ('GDACS Watch Refresh', 'Every 30 minutes (backs off when GDACS is down)'),
	'run_watch_digest': ('Watch Board Digest for Admins', 'Every day at 7:15 AM Eastern'),
}


def next_run_time(trigger_args, default_timezone, now=None):
	"""When a job with these JOBS trigger arguments next runs (an aware datetime).

	Worked out from the schedule itself rather than asked of the scheduler, which
	only runs in one worker process: the page may be served by another."""
	args = {k: v for k, v in trigger_args.items() if k != 'trigger'}
	args.setdefault('timezone', default_timezone)
	now = now or datetime.now(timezone.utc)
	return CronTrigger(**args).get_next_fire_time(None, now)


def run_and_record(job_id, func, trigger, user_id=None):
	"""Run a job, recording its start, finish and result in the job_run table.
	Needs an app context. A job's exception is recorded and then re-raised."""
	from SIMS_Portal import db
	from SIMS_Portal.models import JobRun

	run = JobRun(job_id=job_id, trigger=trigger, user_id=user_id,
	             started_at=datetime.utcnow(), status='running')
	db.session.add(run)
	db.session.commit()
	run_id = run.id

	try:
		func()
	except Exception as e:
		db.session.rollback()
		_finish_run(run_id, 'failed', ''.join(traceback.format_exception_only(type(e), e)).strip()[:2000])
		raise
	_finish_run(run_id, 'success')


def _finish_run(run_id, status, error=None):
	from SIMS_Portal import db
	from SIMS_Portal.models import JobRun

	run = db.session.get(JobRun, run_id)
	run.status, run.error, run.finished_at = status, error, datetime.utcnow()
	db.session.commit()


def init_scheduler(app):
	"""Start the scheduler if enabled and this process wins the lock. Returns it, or None."""
	if not app.config.get('SCHEDULER_ENABLED', not app.config['DEBUG']):
		return None
	if app.config.get('SCHEDULER_IN_WORKER'):
		# `flask worker` runs these JOBS through the job queue instead (SIMS_Portal/jobs/worker.py)
		app.logger.info('Scheduler runs in the worker service (SCHEDULER_IN_WORKER); not starting one here.')
		return None
	if not _acquire_scheduler_lock(app.config['SCHEDULER_LOCK_FILE']):
		app.logger.info('Scheduler is running in another worker process; not starting one here.')
		return None

	scheduler = APScheduler()
	scheduler.init_app(app)

	def recorded(job_id, func):
		def job():
			with app.app_context():
				run_and_record(job_id, func, 'scheduled')
		job.__name__ = func.__name__
		return job

	for job_id, func, trigger_args in enabled_jobs(app.config):
		scheduler.add_job(id=job_id, func=recorded(job_id, func), **trigger_args)

	scheduler.start()
	app.logger.info('Scheduler started in this worker process.')
	return scheduler
