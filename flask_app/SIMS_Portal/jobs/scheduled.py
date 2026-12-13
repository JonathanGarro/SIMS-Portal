"""The cron jobs in scheduler.JOBS, as a queue task, for when the worker runs the schedule."""
from SIMS_Portal.jobs import PermanentError, task


# one attempt: a failed run is recorded on the Scheduled Jobs page and the next run retries,
# as with APScheduler; an hour is enough for the slowest (GO surge alert recheck)
@task('run_scheduled_job', max_attempts=1, timeout=3600)
def run_scheduled_job(job_id):
	from SIMS_Portal.scheduler import JOBS, run_and_record
	funcs = {name: func for name, func, _ in JOBS}
	if job_id not in funcs:
		raise PermanentError(f'No scheduled job called {job_id!r}')
	run_and_record(job_id, funcs[job_id], 'scheduled')
	return {'job_id': job_id}
