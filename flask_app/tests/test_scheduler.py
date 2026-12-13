"""The production scheduler setup."""
import flask_apscheduler
import pytest

from SIMS_Portal import create_app, scheduler as scheduler_module
from tests.conftest import TestConfig

EXPECTED_JOBS = {
	'run_surge_alert_refresh', 'run_auto_badge_assigners', 'run_set_user_inactive',
	'run_process_inactive_members', 'run_github_issue_sync', 'run_slack_availability_prompts', 'run_go_sync', 'run_watch_refresh', 'run_watch_digest',
}


@pytest.fixture
def make_production_like_app(monkeypatch, tmp_path):
	"""Build apps the way production does (scheduler enabled), sharing one lock file."""
	# register the jobs and routes, but don't start the background thread
	monkeypatch.setattr(flask_apscheduler.APScheduler, 'start', lambda self, paused=False: None)
	monkeypatch.setattr(scheduler_module, '_held_locks', [])

	class ProductionLikeConfig(TestConfig):
		SCHEDULER_ENABLED = True
		SCHEDULER_LOCK_FILE = str(tmp_path / 'scheduler.lock')

	created = []

	def make():
		app = create_app(ProductionLikeConfig)
		created.append(app)
		return app

	yield make
	for handle in scheduler_module._held_locks:
		handle.close()


def test_scheduler_rest_api_is_not_exposed(make_production_like_app):
	app = make_production_like_app()
	assert [r.rule for r in app.url_map.iter_rules() if r.rule.startswith('/scheduler')] == []
	client = app.test_client()
	assert client.get('/scheduler/jobs').status_code == 404
	assert client.post('/scheduler/jobs', json={'id': 'x', 'func': 'os:getcwd'}).status_code == 404


def test_all_jobs_are_registered(make_production_like_app):
	app = make_production_like_app()
	assert {job.id for job in app.apscheduler.get_jobs()} == EXPECTED_JOBS


def test_only_one_worker_runs_the_scheduler(make_production_like_app):
	# simulates gunicorn workers: each builds an app, but only the first gets the lock
	first, second, third = make_production_like_app(), make_production_like_app(), make_production_like_app()
	assert hasattr(first, 'apscheduler')
	assert not hasattr(second, 'apscheduler')
	assert not hasattr(third, 'apscheduler')


def test_lock_is_released_when_the_holder_exits(make_production_like_app):
	make_production_like_app()
	for handle in scheduler_module._held_locks:
		handle.close()  # what happens when the worker process exits
	assert hasattr(make_production_like_app(), 'apscheduler')


def test_scheduler_disabled_in_tests_and_debug(app):
	assert not hasattr(app, 'apscheduler')


def test_jobs_run_inside_an_app_context(make_production_like_app, monkeypatch):
	ran = []
	monkeypatch.setattr('SIMS_Portal.users.utils.process_inactive_members', lambda: ran.append(__import__('flask').current_app.name))
	job = make_production_like_app().apscheduler.get_job('run_process_inactive_members')
	job.func()
	assert ran == ['SIMS_Portal']


def test_scheduled_jobs_setting_limits_which_jobs_run():
	from SIMS_Portal.scheduler import JOBS, enabled_jobs
	assert enabled_jobs({}) == list(JOBS)
	assert enabled_jobs({'SCHEDULED_JOBS': None}) == list(JOBS)
	kept = enabled_jobs({'SCHEDULED_JOBS': ['run_watch_refresh', 'run_go_sync', 'not_a_job']})
	assert [job[0] for job in kept] == ['run_go_sync', 'run_watch_refresh']


def test_upload_bucket_and_scheduled_jobs_come_from_the_environment(monkeypatch):
	import importlib
	from SIMS_Portal import config as config_module
	monkeypatch.setenv('UPLOAD_BUCKET', 'staging-bucket')
	monkeypatch.delenv('STORAGE_BUCKET', raising=False)
	monkeypatch.setenv('SCHEDULED_JOBS', 'run_watch_refresh, run_go_sync')
	try:
		reloaded = importlib.reload(config_module).Config
		assert reloaded.UPLOAD_BUCKET == 'staging-bucket' and reloaded.STORAGE_BUCKET == 'staging-bucket'
		assert reloaded.SCHEDULED_JOBS == ['run_watch_refresh', 'run_go_sync']
	finally:
		monkeypatch.undo()
		importlib.reload(config_module)


@pytest.mark.parametrize('environment, banner', [('production', False), ('staging', True)])
def test_non_production_environments_show_a_banner_and_ask_not_to_be_indexed(environment, banner):
	from SIMS_Portal import create_app
	from tests.conftest import TestConfig

	class EnvConfig(TestConfig):
		SIMS_ENVIRONMENT = environment

	app = create_app(EnvConfig)
	response = app.test_client().get('/about')
	html = response.get_data(as_text=True)
	assert ('a test copy of the SIMS Portal' in html) is banner
	assert ('X-Robots-Tag' in response.headers) is banner
