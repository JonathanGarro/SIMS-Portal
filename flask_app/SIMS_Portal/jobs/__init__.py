"""
Background jobs: a small queue kept in Postgres, so no Redis or SQS is needed.

    from SIMS_Portal.jobs import task, enqueue

    @task('generate_cover', max_attempts=3, timeout=120)
    def generate_cover(product_id):
        ...

    enqueue('generate_cover', product_id=product.id)

- Jobs are rows in the `job` table. A worker (`flask worker`, run as its own ECS service
  from the same image) claims one with `SELECT ... FOR UPDATE SKIP LOCKED`, so several
  workers never take the same job and never wait on each other.
- A job that raises is retried with exponential backoff (plus jitter) until it has used
  `max_attempts`; then it is `failed`, with the error kept in `last_error`. Raise
  `PermanentError` to fail at once without retrying.
- `idempotency_key`: enqueueing a second job with a key already used returns the first
  job instead of adding another (scheduled runs use it so two workers can't double-run).
- A job left `running` longer than JOBS_LOCK_TIMEOUT (its worker died) is claimed again.
- With JOBS_EAGER on (tests, local dev) `enqueue()` runs the job straight away in the
  same process, through the same bookkeeping, so no worker is needed.

Keyword arguments must be JSON-friendly (ids and strings, not model objects): the task
runs later, maybe in another process, and should load what it needs itself.
"""
import contextvars
import importlib
import json
import os
import random
import signal
import socket
import threading
import traceback
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Callable

from flask import current_app
from sqlalchemy import bindparam, select, text
from sqlalchemy.dialects.postgresql import insert

from SIMS_Portal import db
from SIMS_Portal.models import Job

# modules whose @task functions must be registered in every process (web and worker)
TASK_MODULES = (
	'SIMS_Portal.jobs.scheduled',
	'SIMS_Portal.portfolios.tasks',
	'SIMS_Portal.notifications',
	'SIMS_Portal.slack.tasks',
	'SIMS_Portal.go.sync',
	'SIMS_Portal.activation.steps',
)

DEFAULT_QUEUE = 'default'


@dataclass(frozen=True)
class TaskSpec:
	name: str
	func: Callable
	max_attempts: int = 5
	timeout: int = 300          # seconds; enforced in the worker
	queue: str = DEFAULT_QUEUE
	backoff_base: int = 30      # first retry after about this many seconds, then doubling
	backoff_max: int = 3600


TASKS = {}


class UnknownTask(KeyError):
	pass


class PermanentError(Exception):
	"""Raise from a task to fail the job without retrying (bad input, missing record)."""


class JobTimeout(Exception):
	"""The task ran longer than its timeout."""


@dataclass(frozen=True)
class CurrentJob:
	id: int
	name: str
	attempts: int
	max_attempts: int

	@property
	def is_last_attempt(self):
		return self.attempts >= self.max_attempts


_current_job = contextvars.ContextVar('sims_current_job', default=None)


def current_job():
	"""The job being run (a CurrentJob), or None outside a job."""
	return _current_job.get()


def task(name=None, *, max_attempts=5, timeout=300, queue=DEFAULT_QUEUE, backoff_base=30, backoff_max=3600):
	"""Register a function as a task that `enqueue(name, ...)` can run."""
	def register(func):
		task_name = name or func.__name__
		existing = TASKS.get(task_name)
		if existing is not None and existing.func.__qualname__ != func.__qualname__:
			raise ValueError(f'Task {task_name!r} is already registered by {existing.func.__module__}')
		TASKS[task_name] = TaskSpec(task_name, func, max_attempts, timeout, queue, backoff_base, backoff_max)
		func.task_name = task_name
		return func
	return register


def load_tasks():
	for module in TASK_MODULES:
		importlib.import_module(module)


def utcnow():
	# naive UTC, like the rest of the schema (job_run.started_at etc.)
	return datetime.utcnow()


def worker_name():
	return f'{socket.gethostname()}:{os.getpid()}'


def backoff_seconds(attempt, base=30, cap=3600, rng=random):
	"""Delay before retry number `attempt` (1-based): base, 2x base, 4x base... capped, +-20%."""
	delay = min(cap, base * (2 ** max(0, attempt - 1)))
	return delay * rng.uniform(0.8, 1.2)


def enqueue(name, *, run_at=None, delay=None, idempotency_key=None, max_attempts=None, queue=None,
            commit=True, **kwargs):
	"""
	Add a job and return its Job row. With an idempotency_key that was used before, the
	earlier job is returned and nothing is added.

	commit=True (the default) commits the session, so a worker can see the job at once.
	Pass commit=False to add the job in the caller's transaction (it then only exists if
	the caller commits). In eager mode a job due now runs before this returns.
	"""
	spec = TASKS.get(name)
	if spec is None:
		raise UnknownTask(name)
	try:
		json.dumps(kwargs)
	except TypeError as e:
		raise TypeError(f'Arguments for job {name!r} must be JSON-friendly (pass ids, not objects): {e}') from None

	now = utcnow()
	when = run_at or (now + timedelta(seconds=delay) if delay else now)
	stmt = insert(Job).values(
		name=name, queue=queue or spec.queue, payload=kwargs, status='queued', attempts=0,
		max_attempts=max_attempts or spec.max_attempts, run_at=when, idempotency_key=idempotency_key,
		created_at=now,
	)
	if idempotency_key:
		stmt = stmt.on_conflict_do_nothing(constraint='uq_job_idempotency_key')
	job_id = db.session.execute(stmt.returning(Job.id)).scalar()
	created = job_id is not None
	if not created:
		job_id = db.session.execute(select(Job.id).where(Job.idempotency_key == idempotency_key)).scalar()
	if commit:
		db.session.commit()

	if created and when <= now and current_app.config.get('JOBS_EAGER'):
		_start(job_id, 'eager')
		run_job(job_id, use_alarm=False)
	return db.session.get(Job, job_id)


# --- claiming and running -----------------------------------------------------------

_CLAIM_SQL = text("""
	UPDATE job SET status = 'running', attempts = attempts + 1, locked_at = :now, locked_by = :worker
	WHERE id = (
		SELECT id FROM job
		WHERE queue IN :queues
		  AND ((status = 'queued' AND run_at <= :now) OR (status = 'running' AND locked_at < :stale))
		ORDER BY run_at, id
		LIMIT 1
		FOR UPDATE SKIP LOCKED
	)
	RETURNING id
""").bindparams(bindparam('queues', expanding=True))


def claim_next(session=None, worker=None, queues=(DEFAULT_QUEUE,), now=None, lock_timeout=None, commit=True):
	"""
	Claim the next due job for this worker and return its id, or None. Jobs another
	transaction has locked are skipped, not waited on. Commits the claim unless commit=False
	(tests use that to hold the row lock while a second session tries).
	"""
	session = session or db.session
	now = now or utcnow()
	if lock_timeout is None:
		lock_timeout = current_app.config.get('JOBS_LOCK_TIMEOUT', 1800)
	job_id = session.execute(_CLAIM_SQL, {
		'now': now, 'worker': worker or worker_name(), 'queues': list(queues),
		'stale': now - timedelta(seconds=lock_timeout),
	}).scalar()
	if commit:
		session.commit()
	return job_id


def _start(job_id, worker):
	job = db.session.get(Job, job_id)
	job.status, job.attempts, job.locked_at, job.locked_by = 'running', job.attempts + 1, utcnow(), worker
	db.session.commit()


def _json_result(value):
	try:
		json.dumps(value)
	except (TypeError, ValueError):
		return None
	return value


def run_job(job_id, use_alarm=True):
	"""Run a claimed job (status 'running') and record how it went. Never raises."""
	job = db.session.get(Job, job_id)
	spec = TASKS.get(job.name)
	if spec is None:
		return _finish(job_id, 'failed', error=f'Unknown task {job.name!r} (not registered in this process)')
	if job.attempts > job.max_attempts:
		# a worker died with it and the lock expired once too often
		return _finish(job_id, 'failed', error=job.last_error or 'The worker stopped mid-job and no attempts are left.')

	token = _current_job.set(CurrentJob(job.id, job.name, job.attempts, job.max_attempts))
	payload = dict(job.payload or {})
	attempts, max_attempts = job.attempts, job.max_attempts
	try:
		with _time_limit(spec.timeout if use_alarm else None):
			result = spec.func(**payload)
	except PermanentError as e:
		db.session.rollback()
		_finish(job_id, 'failed', error=_describe(e))
	except Exception as e:
		db.session.rollback()
		error = _describe(e, with_trace=True)
		if attempts >= max_attempts:
			current_app.logger.error(f'Job {job_id} ({spec.name}) failed for good after {attempts} attempts: {_describe(e)}')
			_finish(job_id, 'failed', error=error)
		else:
			retry_in = backoff_seconds(attempts, spec.backoff_base, spec.backoff_max)
			current_app.logger.warning(f'Job {job_id} ({spec.name}) attempt {attempts} failed, retrying in {retry_in:.0f}s: {_describe(e)}')
			_finish(job_id, 'queued', error=error, run_at=utcnow() + timedelta(seconds=retry_in))
	else:
		_finish(job_id, 'succeeded', result=_json_result(result))
	finally:
		_current_job.reset(token)


def _describe(e, with_trace=False):
	if with_trace:
		return ''.join(traceback.format_exception(type(e), e, e.__traceback__))[-4000:]
	return ''.join(traceback.format_exception_only(type(e), e)).strip()[:2000]


def _finish(job_id, status, error=None, result=None, run_at=None):
	job = db.session.get(Job, job_id)
	job.status = status
	job.locked_at = job.locked_by = None
	if error is not None:
		job.last_error = error
	if status in ('succeeded', 'failed'):
		job.finished_at = utcnow()
		job.result = result
	if run_at is not None:
		job.run_at = run_at
	db.session.commit()


@contextmanager
def _time_limit(seconds):
	"""Raise JobTimeout in the task after `seconds` (worker main thread on Unix only)."""
	if not seconds or not hasattr(signal, 'SIGALRM') or threading.current_thread() is not threading.main_thread():
		yield
		return

	def on_alarm(signum, frame):
		raise JobTimeout(f'Job ran longer than {seconds}s')

	previous = signal.signal(signal.SIGALRM, on_alarm)
	signal.alarm(int(seconds))
	try:
		yield
	finally:
		signal.alarm(0)
		signal.signal(signal.SIGALRM, previous)


def retry_job(job_id):
	"""Queue a failed or cancelled job again, now, with its attempts reset."""
	job = db.session.get(Job, job_id)
	if job is None:
		raise LookupError(job_id)
	job.status, job.attempts, job.run_at, job.finished_at = 'queued', 0, utcnow(), None
	db.session.commit()
	return job


def prune_jobs(older_than_days=30):
	"""Delete finished jobs (succeeded, failed, cancelled) older than this. Returns how many."""
	cutoff = utcnow() - timedelta(days=older_than_days)
	deleted = db.session.query(Job).filter(
		Job.status.in_(('succeeded', 'failed', 'cancelled')), Job.finished_at < cutoff,
	).delete(synchronize_session=False)
	db.session.commit()
	return deleted


def init_jobs(app):
	"""Register every task and the `flask worker` / `flask jobs` / `flask backfill-covers` commands."""
	load_tasks()
	from SIMS_Portal.jobs.cli import init_jobs_cli
	init_jobs_cli(app)
