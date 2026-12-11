"""Syncing an emergency's GitHub issues into the Task table (tasks.utils.get_issues)."""
from datetime import datetime

import pytest
import requests

from SIMS_Portal import db
from SIMS_Portal.models import Emergency, Task, User
from SIMS_Portal.tasks import utils as task_utils
from SIMS_Portal.tasks.utils import GitHubSyncError, get_issues


def _issue(number, title='Issue'):
	return {
		'number': number, 'title': title, 'state': 'open', 'user': {'login': 'octocat'},
		'html_url': f'https://github.com/x/y/issues/{number}', 'assignees': [],
		'created_at': '2026-01-01T00:00:00Z',
	}


class _Response:
	def __init__(self, status_code=200, issues=(), next_url=None, headers=None):
		self.status_code = status_code
		self._issues = list(issues)
		self.text = 'error body'
		self.links = {'next': {'url': next_url}} if next_url else {}
		self.headers = headers or {}

	def json(self):
		return self._issues


@pytest.fixture
def github(monkeypatch):
	"""Replace the GitHub API call. Set github.response for a one-page repo,
	github.pages (url -> response) for a paginated one, or github.error."""
	class Fake:
		response = _Response()
		pages = None
		error = None
		calls = []
	fake = Fake()

	def fake_get(url, headers=None, params=None, timeout=None):
		fake.calls.append((url, params))
		if fake.error:
			raise fake.error
		if fake.pages is not None:
			return fake.pages[url]
		return fake.response
	monkeypatch.setattr(task_utils.requests, 'get', fake_get)
	return fake


def _tasks(repo):
	return {t.task_id: t.name for t in db.session.query(Task).filter(Task.repo == repo)}


def test_issue_numbers_are_scoped_to_their_repo(app, github):
	with app.app_context():
		db.session.add(Task(task_id=7, repo='repo-a', name='A7', state='open', created_at=datetime(2026, 1, 1)))
		db.session.commit()

		github.response = _Response(issues=[_issue(7, 'B7')])
		get_issues('repo-b')

		assert _tasks('repo-a') == {7: 'A7'}  # untouched, not moved to repo-b
		assert _tasks('repo-b') == {7: 'B7'}


def test_deletions_are_scoped_to_their_repo(app, github):
	with app.app_context():
		db.session.add_all([
			Task(task_id=3, repo='repo-a', name='A3', state='open', created_at=datetime(2026, 1, 1)),
			Task(task_id=3, repo='repo-b', name='B3', state='open', created_at=datetime(2026, 1, 1)),
		])
		db.session.commit()

		github.response = _Response(issues=[])  # issue 3 closed out of repo-b
		get_issues('repo-b')

		assert _tasks('repo-a') == {3: 'A3'}
		assert _tasks('repo-b') == {}


@pytest.mark.parametrize('setup', ['no_repo', 'unreachable', 'http_error'])
def test_failures_raise_github_sync_error(app, github, setup):
	repo = None if setup == 'no_repo' else 'repo-a'
	if setup == 'unreachable':
		github.error = requests.ConnectionError('down')
	if setup == 'http_error':
		github.response = _Response(status_code=404)
	with app.app_context(), pytest.raises(GitHubSyncError):
		get_issues(repo)


def test_refresh_route_reports_failure_instead_of_erroring(admin_client, github):
	github.error = requests.ConnectionError('down')
	response = admin_client.post('/emergency/refresh_github/1', follow_redirects=True)
	assert response.status_code == 200
	assert 'Could not sync GitHub issues' in response.get_data(as_text=True)


def test_refresh_route_syncs(admin_client, github):
	db.session.query(Emergency).filter(Emergency.id == 1).update({'github_repo': 'repo-a'})
	db.session.commit()
	github.response = _Response(issues=[_issue(1, 'First')])
	response = admin_client.post('/emergency/refresh_github/1', follow_redirects=True)
	assert 'Sync with GitHub issues for this emergency successful' in response.get_data(as_text=True)
	assert _tasks('repo-a') == {1: 'First'}


FIRST_PAGE = 'https://api.github.com/repos/Surge-Information-Management-Support/repo-a/issues'


def test_reads_every_page_of_issues(app, github):
	"""Regression: only GitHub's first page (30 issues) was read, and tasks past it were deleted."""
	with app.app_context():
		db.session.add(Task(task_id=37, repo='repo-a', name='Old 37', state='open', created_at=datetime(2026, 1, 1)))
		db.session.commit()

		github.pages = {
			FIRST_PAGE: _Response(issues=[_issue(n) for n in range(1, 31)], next_url='https://api.github.com/page2'),
			'https://api.github.com/page2': _Response(issues=[_issue(n, f'Issue {n}') for n in range(31, 38)]),
		}
		result = get_issues('repo-a')

		assert set(_tasks('repo-a')) == set(range(1, 38))
		assert _tasks('repo-a')[37] == 'Issue 37'  # updated, not deleted
		assert result == {'issues': 37, 'added': 36, 'updated': 1, 'deleted': 0}
		assert github.calls[0][1] == {'state': 'all', 'per_page': 100}
		assert github.calls[1][1] is None  # the next link carries its own query string


def test_a_failed_later_page_changes_nothing(app, github):
	with app.app_context():
		db.session.add(Task(task_id=5, repo='repo-a', name='Keep me', state='open', created_at=datetime(2026, 1, 1)))
		db.session.commit()

		github.pages = {
			FIRST_PAGE: _Response(issues=[_issue(1)], next_url='https://api.github.com/page2'),
			'https://api.github.com/page2': _Response(status_code=502),
		}
		with pytest.raises(GitHubSyncError):
			get_issues('repo-a')

		assert _tasks('repo-a') == {5: 'Keep me'}


def test_pull_requests_are_not_tasks(app, github):
	with app.app_context():
		pull = {**_issue(2, 'A pull request'), 'pull_request': {'url': 'x'}}
		github.response = _Response(issues=[_issue(1, 'Real issue'), pull])
		get_issues('repo-a')
		assert _tasks('repo-a') == {1: 'Real issue'}


def test_rate_limit_is_reported(app, github):
	github.response = _Response(status_code=403, headers={'X-RateLimit-Remaining': '0'})
	with app.app_context(), pytest.raises(GitHubSyncError, match='rate limit'):
		get_issues('repo-a')


def test_issues_show_every_assignee(admin_client, github):
	"""Regression: an issue with two or more assignees showed "No User Assigned"."""
	admin = db.session.query(User).filter(User.is_admin == True).first()  # noqa: E712
	admin.github = 'MixedCaseLogin'
	db.session.query(Emergency).filter(Emergency.id == 1).update({'github_repo': 'repo-a'})
	db.session.commit()

	shared = {**_issue(1, 'Shared issue'), 'assignees': [{'login': 'mixedcaselogin'}, {'login': 'outsider'}]}
	github.response = _Response(issues=[shared, _issue(2, 'Nobody on it')])
	get_issues('repo-a')

	page = admin_client.get('/emergency/1').get_data(as_text=True)
	assert f'href="/profile/view/{admin.id}">{admin.firstname} {admin.lastname}</a>' in page
	assert '@outsider' in page
	assert 'No User Assigned' in page  # issue 2


@pytest.mark.parametrize('status, reason', [
	(401, 'access token'),
	(404, 'was not found'),
	(500, 'status 500'),
])
def test_failures_say_why(app, github, status, reason):
	github.response = _Response(status_code=status)
	with app.app_context(), pytest.raises(GitHubSyncError, match=reason):
		get_issues('repo-a')
