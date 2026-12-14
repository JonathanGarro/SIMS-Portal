"""
The worker loop behind `flask worker`: claim a job, run it, repeat; sleep when idle.

It stops cleanly on SIGTERM/SIGINT (ECS sends SIGTERM on deploys): the job in hand is
finished first, so give the task definition a stopTimeout above the longest job you
expect, or accept that an interrupted job is claimed again after JOBS_LOCK_TIMEOUT.

With `schedule=True` (SCHEDULER_IN_WORKER) the worker also runs the cron schedule in
scheduler.JOBS: when a run falls due it enqueues `run_scheduled_job` with the key
`schedule:<job id>:<fire time>`, so with two workers only one of them adds it.
"""
import os
import signal
import tempfile
import threading
import time
from datetime import datetime, timezone

from flask import current_app

from SIMS_Portal import db
from SIMS_Portal.jobs import DEFAULT_QUEUE, claim_next, enqueue, run_job, worker_name


class CronSchedule:
	"""Turns scheduler.JOBS into due `run_scheduled_job` jobs. Call tick() often."""

	def __init__(self, entries, default_timezone, now=None):
		from SIMS_Portal.scheduler import next_run_time
		self._next_run_time = next_run_time
		self.entries = list(entries)
		self.default_timezone = default_timezone
		now = now or datetime.now(timezone.utc)
		self.next_fire = {job_id: next_run_time(args, default_timezone, now) for job_id, _, args in self.entries}

	def tick(self, now=None):
		"""Enqueue every run due by `now`; returns the job ids enqueued (or found already queued)."""
		now = now or datetime.now(timezone.utc)
		enqueued = []
		for job_id, _, args in self.entries:
			fire = self.next_fire[job_id]
			if fire is None or fire > now:
				continue
			key = f'schedule:{job_id}:{fire.astimezone(timezone.utc):%Y-%m-%dT%H:%M}'
			enqueue('run_scheduled_job', idempotency_key=key, job_id=job_id)
			enqueued.append(job_id)
			# missed runs (worker down) are not caught up, as with APScheduler before
			self.next_fire[job_id] = self._next_run_time(args, self.default_timezone, now)
		return enqueued


class _Heartbeat(threading.Thread):
	"""Touches a file every 30 s while the process is alive, for an ECS container health check."""

	def __init__(self, path, interval=30):
		super().__init__(daemon=True, name='worker-heartbeat')
		self.path, self.interval = path, interval

	def run(self):
		while True:
			try:
				with open(self.path, 'a'):
					os.utime(self.path, None)
			except OSError:
				pass
			time.sleep(self.interval)


def heartbeat_path():
	return os.environ.get('JOBS_HEARTBEAT_FILE', os.path.join(tempfile.gettempdir(), 'sims-worker.alive'))


def work(queues=(DEFAULT_QUEUE,), burst=False, max_jobs=None, schedule=False, poll_interval=None, install_signals=True):
	"""
	Run jobs until stopped. burst=True stops once nothing is due (handy in tests and for a
	one-off ECS task). Returns how many jobs were run. Needs an app context.
	"""
	app = current_app._get_current_object()
	poll_interval = app.config.get('JOBS_POLL_INTERVAL', 2) if poll_interval is None else poll_interval
	name = worker_name()
	stopping = threading.Event()

	if install_signals and threading.current_thread() is threading.main_thread():
		def request_stop(signum, frame):
			app.logger.info(f'Worker {name} stopping after the current job (signal {signum}).')
			stopping.set()
		signal.signal(signal.SIGTERM, request_stop)
		signal.signal(signal.SIGINT, request_stop)

	cron = None
	if schedule:
		from SIMS_Portal.scheduler import enabled_jobs
		cron = CronSchedule(enabled_jobs(app.config), app.config['SCHEDULER_TIMEZONE'])
	if not burst:
		_Heartbeat(heartbeat_path()).start()

	app.logger.info(f'Worker {name} started on queues {", ".join(queues)}{" with the cron schedule" if cron else ""}.')
	ran = 0
	while not stopping.is_set():
		try:
			if cron:
				cron.tick()
			job_id = claim_next(worker=name, queues=queues)
		except Exception as e:  # database briefly unreachable: back off and try again
			db.session.rollback()
			app.logger.error(f'Worker {name} could not claim a job: {e}')
			job_id = None
			if burst:
				raise
		if job_id is not None:
			run_job(job_id)
			db.session.remove()
			ran += 1
			if max_jobs and ran >= max_jobs:
				break
			continue
		db.session.remove()
		if burst:
			break
		stopping.wait(poll_interval)
	app.logger.info(f'Worker {name} stopped after {ran} jobs.')
	return ran
