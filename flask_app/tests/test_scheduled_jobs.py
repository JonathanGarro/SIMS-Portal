"""Recording background job runs, and the admin Scheduled Jobs page."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from SIMS_Portal import db
from SIMS_Portal.models import Emergency, JobRun
from SIMS_Portal.portal_admin import routes as portal_admin_routes
from SIMS_Portal.scheduler import JOB_DESCRIPTIONS, JOBS, next_run_time, run_and_record
from SIMS_Portal.tasks import utils as task_utils
from SIMS_Portal.tasks.utils import GitHubSyncError

EASTERN = ZoneInfo('America/New_York')


def _runs(job_id):
	return db.session.query(JobRun).filter(JobRun.job_id == job_id).order_by(JobRun.id).all()


def test_every_scheduled_job_is_described():
	assert set(JOB_DESCRIPTIONS) == {job_id for job_id, _, _ in JOBS}


def test_successful_run_is_recorded(app):
	with app.app_context():
		run_and_record('test_job', lambda: None, 'scheduled')
		[run] = _runs('test_job')
		assert (run.status, run.trigger, run.error) == ('success', 'scheduled', None)
		assert run.finished_at >= run.started_at


def test_failed_run_is_recorded_and_reraised(app):
	def broken():
		db.session.add(JobRun(job_id='half-done work', trigger='x', started_at=datetime.utcnow(), status='x'))
		raise ValueError('GO is down')

	with app.app_context():
		with pytest.raises(ValueError):
			run_and_record('test_job', broken, 'scheduled')
		[run] = _runs('test_job')
		assert run.status == 'failed'
		assert run.error == 'ValueError: GO is down'
		assert _runs('half-done work') == []  # the job's own uncommitted work was rolled back


@pytest.mark.parametrize('now_eastern, expected_eastern', [
	(datetime(2026, 12, 11, 12, 0), datetime(2026, 12, 11, 18, 0)),
	(datetime(2026, 12, 11, 19, 0), datetime(2026, 12, 12, 6, 0)),
])
def test_next_run_time_follows_the_schedule(now_eastern, expected_eastern):
	trigger_args = next(args for job_id, _, args in JOBS if job_id == 'run_github_issue_sync')
	now = now_eastern.replace(tzinfo=EASTERN)
	assert next_run_time(trigger_args, 'America/New_York', now) == expected_eastern.replace(tzinfo=EASTERN)


def test_manual_runs_are_recorded_with_who_ran_them(admin_client, monkeypatch):
	monkeypatch.setitem(portal_admin_routes.MANUAL_REFRESH_JOBS, 'big_wig', lambda: None)
	admin_client.post('/manual_refresh/big_wig')
	[run] = _runs('big_wig')
	assert (run.trigger, run.status) == ('manual', 'success')
	assert run.user_id is not None


def test_a_failing_manual_run_is_reported_not_a_server_error(admin_client, monkeypatch):
	def broken():
		raise RuntimeError('Slack is down')
	monkeypatch.setitem(portal_admin_routes.MANUAL_REFRESH_JOBS, 'big_wig', broken)
	response = admin_client.post('/manual_refresh/big_wig', follow_redirects=True)
	assert response.status_code == 200
	assert 'Big Wig failed: Slack is down' in response.get_data(as_text=True)
	assert _runs('big_wig')[0].status == 'failed'


def test_page_is_for_admins_only(member_client):
	assert member_client.get('/admin/scheduled_jobs').status_code == 403


def test_page_lists_every_job_and_recent_runs(admin_client):
	now = datetime.utcnow()
	db.session.add_all([
		JobRun(job_id='run_github_issue_sync', trigger='scheduled', status='failed', error='GitHubSyncError: 1 of 3 failed',
		       started_at=now - timedelta(minutes=5), finished_at=now - timedelta(minutes=4)),
		JobRun(job_id='run_auto_badge_assigners', trigger='scheduled', status='running', started_at=now - timedelta(hours=5)),
		JobRun(job_id='big_wig', trigger='manual', status='success', started_at=now, finished_at=now + timedelta(seconds=3)),
	])
	db.session.commit()

	page = admin_client.get('/admin/scheduled_jobs').get_data(as_text=True)
	for title, schedule in JOB_DESCRIPTIONS.values():
		assert title in page and schedule in page
	assert 'GitHubSyncError: 1 of 3 failed' in page
	assert "Didn&#39;t finish" in page or "Didn't finish" in page  # a run cut off by a restart
	assert 'Big Wig' in page and 'Manual' in page
	assert 'Not run since run history began' in page  # e.g. the surge alert refresh
	assert 'href="/admin/scheduled_jobs" aria-current="page"' in page  # the sidebar marks the current page


def test_github_refresh_all_reports_failures_after_trying_every_emergency(app, monkeypatch):
	tried = []

	def fake_get_issues(repo):
		tried.append(repo)
		if repo == 'broken-repo':
			raise GitHubSyncError('not found')

	monkeypatch.setattr(task_utils, 'get_issues', fake_get_issues)
	with app.app_context():
		db.session.query(Emergency).update({'emergency_status': 'Closed'})
		db.session.add_all([
			Emergency(emergency_name='Broken', emergency_status='Active', github_repo='broken-repo'),
			Emergency(emergency_name='Good', emergency_status='Active', github_repo='good-repo'),
			Emergency(emergency_name='No repo', emergency_status='Active', github_repo=''),
		])
		db.session.commit()

		with pytest.raises(GitHubSyncError) as raised:
			task_utils.refresh_all_active_githubs()
		assert str(raised.value) == '1 of 2 emergencies could not be synced. Broken: not found'
		assert sorted(tried) == ['broken-repo', 'good-repo']


def test_eastern_times_on_the_page_are_converted_from_utc():
	shown = portal_admin_routes._eastern(datetime(2026, 12, 11, 23, 0))
	assert shown == datetime(2026, 12, 11, 18, 0, tzinfo=EASTERN)
	assert shown.utcoffset() == timedelta(hours=-5)
	assert portal_admin_routes._eastern(None) is None
	assert shown.astimezone(timezone.utc).hour == 23
