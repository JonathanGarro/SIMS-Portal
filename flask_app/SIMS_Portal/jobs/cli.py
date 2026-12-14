"""`flask worker`, `flask jobs ...` and `flask backfill-covers`."""
import click
from sqlalchemy import func

from SIMS_Portal.jobs import DEFAULT_QUEUE


def init_jobs_cli(app):
	@app.cli.command('worker')
	@click.option('--queue', '-q', 'queues', multiple=True, default=[DEFAULT_QUEUE], show_default=True,
	              help='Queue to take jobs from (repeat for several).')
	@click.option('--burst', is_flag=True, help='Stop once no job is due, instead of waiting for more.')
	@click.option('--max-jobs', type=int, default=None, help='Stop after this many jobs.')
	@click.option('--schedule/--no-schedule', default=None,
	              help='Also run the cron schedule (scheduler.JOBS). Default: the SCHEDULER_IN_WORKER setting.')
	def worker(queues, burst, max_jobs, schedule):
		"""Run background jobs from the job table until stopped (SIGTERM finishes the current job)."""
		from flask import current_app
		from SIMS_Portal.jobs.worker import work
		if schedule is None:
			schedule = bool(current_app.config.get('SCHEDULER_IN_WORKER'))
		ran = work(queues=tuple(queues), burst=burst, max_jobs=max_jobs, schedule=schedule)
		click.echo(f'Ran {ran} jobs.')

	@app.cli.group('jobs')
	def jobs_group():
		"""Look after the background job queue."""

	@jobs_group.command('status')
	def jobs_status():
		"""Count jobs by task and status, and show the latest failures."""
		from SIMS_Portal import db
		from SIMS_Portal.models import Job
		rows = db.session.query(Job.name, Job.status, func.count()).group_by(Job.name, Job.status).order_by(Job.name, Job.status).all()
		if not rows:
			click.echo('No jobs.')
		for name, status, n in rows:
			click.echo(f'{name:32} {status:10} {n}')
		failed = db.session.query(Job).filter(Job.status == 'failed').order_by(Job.finished_at.desc()).limit(5).all()
		for job in failed:
			last_line = (job.last_error or '').strip().splitlines()[-1:] or ['']
			click.echo(f'failed #{job.id} {job.name} {job.payload}: {last_line[0][:200]}')

	@jobs_group.command('retry')
	@click.argument('job_id', type=int)
	def jobs_retry(job_id):
		"""Queue a failed job again."""
		from SIMS_Portal.jobs import retry_job
		job = retry_job(job_id)
		click.echo(f'Job {job.id} ({job.name}) queued again.')

	@jobs_group.command('prune')
	@click.option('--days', type=int, default=30, show_default=True)
	def jobs_prune(days):
		"""Delete finished jobs older than --days."""
		from SIMS_Portal.jobs import prune_jobs
		click.echo(f'Deleted {prune_jobs(days)} finished jobs.')

	@app.cli.command('backfill-covers')
	@click.option('--dry-run', is_flag=True, help='Only count the products without a cover.')
	@click.option('--limit', type=int, default=None, help='Only the newest N of them.')
	def backfill_covers_command(dry_run, limit):
		"""
		Make covers for older products that only have the per-format placeholder: enqueues a
		backfill_covers job (the worker then queues one generate_cover job per product). Each
		file is read from storage, the old local folder, or its Dropbox link.
		"""
		from SIMS_Portal.jobs import enqueue
		from SIMS_Portal.portfolios.tasks import backfill_candidates
		ids = backfill_candidates(limit)
		if dry_run:
			click.echo(f'{len(ids)} products have no cover.')
			return
		job = enqueue('backfill_covers', limit=limit)
		click.echo(f'Queued backfill job {job.id} for {len(ids)} products. Run `flask jobs status` to follow it.')
