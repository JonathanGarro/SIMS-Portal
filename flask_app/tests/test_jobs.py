"""The Postgres-backed job queue: enqueueing, claiming with SKIP LOCKED, retries, the worker and the schedule."""
import time
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from SIMS_Portal import db, jobs
from SIMS_Portal.jobs import PermanentError, claim_next, enqueue, run_job, task
from SIMS_Portal.jobs.worker import CronSchedule, work
from SIMS_Portal.models import Job, JobRun

CALLS = []


@task('test_ok')
def _ok(n=1):
	CALLS.append(n)
	return {'doubled': n * 2}


@task('test_flaky', max_attempts=3, backoff_base=10, backoff_max=100)
def _flaky():
	raise RuntimeError('GO is down')


@task('test_bad_input')
def _bad_input():
	raise PermanentError('No such product')


@task('test_slow', timeout=1)
def _slow():
	time.sleep(3)


@pytest.fixture(autouse=True)
def _reset_calls():
	CALLS.clear()


@pytest.fixture
def queued(app, monkeypatch):
	"""Turn eager mode off, as in production: jobs wait for a worker."""
	monkeypatch.setitem(app.config, 'JOBS_EAGER', False)


def _job(job_id):
	db.session.expire_all()
	return db.session.get(Job, job_id)


# --- enqueue -------------------------------------------------------------------------

def test_unknown_tasks_and_objects_as_arguments_are_refused(app):
	with pytest.raises(jobs.UnknownTask):
		enqueue('no_such_task')
	with pytest.raises(TypeError, match='JSON-friendly'):
		enqueue('test_ok', n=object())


def test_eager_mode_runs_the_job_at_once(app):
	job = enqueue('test_ok', n=4)
	assert CALLS == [4]
	job = _job(job.id)
	assert job.status == 'succeeded' and job.attempts == 1 and job.result == {'doubled': 8}
	assert job.locked_by is None and job.finished_at is not None


def test_queued_mode_waits_for_a_worker(app, queued):
	job = enqueue('test_ok', n=3)
	assert CALLS == [] and _job(job.id).status == 'queued'
	assert claim_next(worker='w1') == job.id
	claimed = _job(job.id)
	assert claimed.status == 'running' and claimed.locked_by == 'w1' and claimed.attempts == 1
	run_job(job.id)
	assert CALLS == [3] and _job(job.id).status == 'succeeded'
	assert claim_next(worker='w1') is None


def test_idempotency_key_returns_the_first_job(app, queued):
	first = enqueue('test_ok', idempotency_key='cover:1', n=1)
	second = enqueue('test_ok', idempotency_key='cover:1', n=2)
	assert first.id == second.id
	assert db.session.query(Job).filter(Job.idempotency_key == 'cover:1').count() == 1
	assert _job(first.id).payload == {'n': 1}


def test_delayed_jobs_wait_for_their_time(app, queued):
	job = enqueue('test_ok', delay=600)
	assert claim_next() is None
	assert claim_next(now=datetime.utcnow() + timedelta(minutes=11)) == job.id


def test_eager_mode_leaves_delayed_jobs_for_a_worker(app):
	job = enqueue('test_ok', delay=600)
	assert CALLS == [] and _job(job.id).status == 'queued'


def test_jobs_are_claimed_oldest_first_and_only_from_their_queue(app, queued):
	other = enqueue('test_ok', queue='heavy')
	first = enqueue('test_ok', run_at=datetime.utcnow() - timedelta(minutes=5))
	second = enqueue('test_ok')
	assert [claim_next(), claim_next(), claim_next()] == [first.id, second.id, None]
	assert claim_next(queues=('heavy',)) == other.id


# --- failures and retries ------------------------------------------------------------

def test_failures_are_retried_with_backoff_then_fail(app, queued):
	job = enqueue('test_flaky')
	before = datetime.utcnow()
	assert claim_next() == job.id
	run_job(job.id)
	job = _job(job.id)
	assert job.status == 'queued' and job.attempts == 1 and 'GO is down' in job.last_error
	# first retry about backoff_base (10 s, +-20%) later
	assert before + timedelta(seconds=7) < job.run_at < datetime.utcnow() + timedelta(seconds=13)
	assert claim_next() is None  # not before its retry time

	later = job.run_at + timedelta(seconds=1)
	assert claim_next(now=later) == job.id
	run_job(job.id)
	job = _job(job.id)
	assert job.status == 'queued' and job.attempts == 2
	assert job.run_at > datetime.utcnow() + timedelta(seconds=15)  # second retry about 20 s after the failure

	assert claim_next(now=job.run_at + timedelta(seconds=1)) == job.id
	run_job(job.id)
	job = _job(job.id)
	assert job.status == 'failed' and job.attempts == 3 and job.finished_at is not None
	assert 'RuntimeError: GO is down' in job.last_error


def test_backoff_doubles_and_is_capped():
	class Fixed:
		@staticmethod
		def uniform(a, b):
			return 1.0
	assert [jobs.backoff_seconds(n, 30, 3600, Fixed) for n in (1, 2, 3, 4, 10)] == [30, 60, 120, 240, 3600]
	assert all(24 <= jobs.backoff_seconds(1, 30, 3600) <= 36 for _ in range(50))


def test_permanent_errors_are_not_retried(app):
	job = _job(enqueue('test_bad_input').id)
	assert job.status == 'failed' and job.attempts == 1 and 'No such product' in job.last_error


def test_slow_jobs_are_stopped_at_their_timeout(app, queued):
	job = enqueue('test_slow')
	claim_next()
	started = time.monotonic()
	run_job(job.id)
	assert time.monotonic() - started < 2.5
	job = _job(job.id)
	assert job.status == 'queued' and 'JobTimeout' in job.last_error


def test_a_job_whose_worker_died_is_claimed_again(app, queued):
	job = enqueue('test_ok')
	claim_next(worker='dead-worker')
	assert claim_next(worker='w2') is None  # still locked by the first worker
	much_later = datetime.utcnow() + timedelta(seconds=app.config['JOBS_LOCK_TIMEOUT'] + 60)
	assert claim_next(worker='w2', now=much_later) == job.id
	assert _job(job.id).attempts == 2 and _job(job.id).locked_by == 'w2'


def test_a_job_that_keeps_killing_its_worker_ends_up_failed(app, queued):
	job = enqueue('test_ok', max_attempts=1)
	claim_next(worker='dead-worker')
	claim_next(now=datetime.utcnow() + timedelta(hours=2))
	run_job(job.id)
	assert _job(job.id).status == 'failed' and CALLS == []


def test_retry_and_prune(app):
	job = enqueue('test_bad_input')
	assert _job(job.id).status == 'failed'
	jobs.retry_job(job.id)
	job = _job(job.id)
	assert job.status == 'queued' and job.attempts == 0 and job.finished_at is None  # a worker runs it again
	db.session.query(Job).filter(Job.id == job.id).update({'status': 'succeeded', 'finished_at': datetime.utcnow() - timedelta(days=40)})
	db.session.commit()
	assert jobs.prune_jobs(30) == 1


# --- SKIP LOCKED across connections -----------------------------------------------------

@pytest.fixture
def committed_jobs(app):
	"""Two jobs committed for real (outside the test's rolled-back transaction), removed afterwards."""
	ids = []
	with db.engine.begin() as conn:
		for n in (1, 2):
			ids.append(conn.execute(text(
				"INSERT INTO job (name, queue, payload, status, attempts, max_attempts, run_at, created_at) "
				"VALUES ('test_ok', 'locktest', CAST(:p AS jsonb), 'queued', 0, 5, :now, :now) RETURNING id"
			), {'p': f'{{"n": {n}}}', 'now': datetime.utcnow() - timedelta(seconds=n)}).scalar())
	yield sorted(ids)
	with db.engine.begin() as conn:
		conn.execute(text('DELETE FROM job WHERE id = ANY(:ids)'), {'ids': ids})


def test_two_workers_never_claim_the_same_job(app, committed_jobs):
	conn_a, conn_b = db.engine.connect(), db.engine.connect()
	a, b = Session(bind=conn_a), Session(bind=conn_b)
	try:
		# A claims and keeps its transaction open, so the row stays locked
		got_a = claim_next(a, worker='a', queues=('locktest',), commit=False)
		started = time.monotonic()
		got_b = claim_next(b, worker='b', queues=('locktest',), commit=False)
		assert time.monotonic() - started < 1  # B skipped the locked row instead of waiting
		assert {got_a, got_b} == set(committed_jobs)
		# with both rows locked, a third claim finds nothing
		c = Session(bind=db.engine.connect())
		assert claim_next(c, worker='c', queues=('locktest',), commit=False) is None
		c.rollback()
		c.close()
		# once A gives up its claim (rolls back), its job is available again
		a.rollback()
		assert claim_next(a, worker='a2', queues=('locktest',)) == got_a
		b.commit()
	finally:
		a.close()
		b.close()
		conn_a.close()
		conn_b.close()


# --- worker and schedule ----------------------------------------------------------------

def test_worker_burst_runs_everything_due(app, queued):
	enqueue('test_ok', n=1)
	enqueue('test_ok', n=2)
	enqueue('test_ok', n=3, delay=3600)
	assert work(burst=True, install_signals=False) == 2
	assert sorted(CALLS) == [1, 2]


def test_worker_cli(app, queued):
	enqueue('test_ok', n=5)
	result = app.test_cli_runner().invoke(args=['worker', '--burst', '--no-schedule'])
	assert result.exit_code == 0, result.output
	assert 'Ran 1 jobs' in result.output and CALLS == [5]
	status = app.test_cli_runner().invoke(args=['jobs', 'status'])
	assert 'test_ok' in status.output and 'succeeded' in status.output


def test_cron_schedule_enqueues_each_run_once_even_with_two_workers(app, queued, monkeypatch):
	ran = []
	entries = [('run_hourly_thing', lambda: ran.append(1), {'trigger': 'cron', 'minute': 0})]
	start = datetime(2026, 12, 13, 9, 30, tzinfo=timezone.utc)
	worker_a = CronSchedule(entries, 'UTC', now=start)
	worker_b = CronSchedule(entries, 'UTC', now=start)
	assert worker_a.tick(start + timedelta(minutes=10)) == []  # not due yet
	due = start + timedelta(minutes=31)
	assert worker_a.tick(due) == ['run_hourly_thing'] and worker_b.tick(due) == ['run_hourly_thing']
	scheduled = db.session.query(Job).filter(Job.name == 'run_scheduled_job').all()
	assert len(scheduled) == 1
	assert scheduled[0].idempotency_key == 'schedule:run_hourly_thing:2026-12-13T10:00'
	assert worker_a.tick(due + timedelta(minutes=5)) == []  # next one is 11:00

	# the job runs the function through run_and_record, so the Scheduled Jobs page sees it
	from SIMS_Portal import scheduler
	monkeypatch.setattr(scheduler, 'JOBS', entries)
	assert claim_next() == scheduled[0].id
	run_job(scheduled[0].id)
	assert ran == [1] and _job(scheduled[0].id).status == 'succeeded'
	run = db.session.query(JobRun).filter(JobRun.job_id == 'run_hourly_thing').one()
	assert run.status == 'success' and run.trigger == 'scheduled'


def test_the_web_process_leaves_the_schedule_to_the_worker(app, monkeypatch):
	from SIMS_Portal.scheduler import init_scheduler
	monkeypatch.setitem(app.config, 'SCHEDULER_ENABLED', True)
	monkeypatch.setitem(app.config, 'SCHEDULER_IN_WORKER', True)
	monkeypatch.setattr('SIMS_Portal.scheduler._acquire_scheduler_lock', lambda path: pytest.fail('should not try'))
	assert init_scheduler(app) is None


def test_every_scheduled_job_is_known_to_the_scheduled_task():
	from SIMS_Portal.scheduler import JOBS
	assert 'run_scheduled_job' in jobs.TASKS
	assert {job_id for job_id, _, _ in JOBS} == {'run_surge_alert_refresh', 'run_auto_badge_assigners', 'run_set_user_inactive',
	                                             'run_process_inactive_members', 'run_github_issue_sync', 'run_slack_availability_prompts', 'run_go_sync',
	                                             'run_watch_refresh', 'run_watch_digest'}


def test_unknown_scheduled_job_fails_without_retrying(app):
	job = _job(enqueue('run_scheduled_job', job_id='nope').id)
	assert job.status == 'failed' and 'nope' in job.last_error
