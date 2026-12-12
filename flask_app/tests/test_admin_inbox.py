"""The admin inbox (/admin/inbox) and the filterable activity log (/admin/view_logs)."""
from datetime import datetime, timedelta

import pytest

from SIMS_Portal import db
from SIMS_Portal.models import Acronym, JobRun, Log, Portfolio, Review, User
from SIMS_Portal.portal_admin.inbox import admin_inbox, admin_inbox_count, wait_in_words
from tests.seed import ADMIN_ID, MEMBER_ID, NS_GO_ID


def _queues():
	return {q['key']: q for q in admin_inbox()}


@pytest.fixture
def waiting_work():
	"""One item in every admin queue, each waiting a known time."""
	now = datetime.utcnow()
	db.session.add_all([
		User(id=50, firstname='Kay', lastname='Example', email='k.example@example.org', password='x',
		     status='Pending', ns_id=NS_GO_ID, created_at=now - timedelta(days=2)),
		Review(id=50, category='Coordination', type='Success', title='Open review item', description='d',
		       status='Open', emergency_id=1, created_at=now - timedelta(days=9)),
		Acronym(id=50, acronym_eng='PNDX', def_eng='Pending example', added_by=MEMBER_ID, approved_by=None,
		        date_added=now - timedelta(hours=3)),
		Portfolio(id=50, title='Waiting map', type='Map', product_status='Pending Approval', local_file='w.pdf',
		          creator_id=MEMBER_ID, emergency_id=1, created_at=now - timedelta(days=1)),
		JobRun(job_id='run_github_issue_sync', trigger='scheduled', status='failed', error='GitHubSyncError: boom',
		       started_at=now - timedelta(hours=1), finished_at=now - timedelta(minutes=59)),
		Log(id=50, message='[ERROR] Something broke', user_id=0, timestamp=now - timedelta(hours=2)),
	])
	db.session.commit()


# --- access ---------------------------------------------------------------------------

@pytest.mark.parametrize('url', ['/admin/inbox', '/admin/inbox/_queues'])
def test_inbox_is_admin_only(client, member_client, url):
	assert member_client.get(url).status_code == 403
	assert client.get(url).status_code in (302, 401, 403)  # visitors never see it


def test_inbox_renders_for_admins(admin_client):
	html = admin_client.get('/admin/inbox').get_data(as_text=True)
	assert 'Admin inbox' in html
	assert 'hx-get="/admin/inbox/_queues"' in html  # refreshes itself


# --- the queues -------------------------------------------------------------------------

def test_empty_queues_are_all_clear(admin_client):
	queues = _queues()
	assert queues['members']['count'] == 0
	assert queues['acronyms']['count'] == 0
	assert queues['jobs']['count'] == 0
	html = admin_client.get('/admin/inbox/_queues').get_data(as_text=True)
	assert 'All clear' in html and 'No registrations waiting.' in html


def test_every_queue_counts_its_waiting_items(admin_client, waiting_work):
	queues = _queues()
	assert queues['members']['count'] == 1
	assert queues['reviews']['count'] == 1
	assert queues['acronyms']['count'] == 1
	assert queues['products']['count'] == 1
	assert queues['jobs']['count'] == 1
	assert queues['errors']['count'] == 1
	# logged errors are information, not work, so they stay out of the total
	assert admin_inbox_count() == 5

	html = admin_client.get('/admin/inbox').get_data(as_text=True)
	for text in ('Kay Example', 'Open review item', 'PNDX', 'GitHub Issue Sync', 'GitHubSyncError: boom'):
		assert text in html, text
	assert '/portfolio/review/1' in html  # products link to their emergency's review page
	assert '<strong class="u-num">5</strong> items need an admin' in html


def test_oldest_wait_and_staleness(waiting_work):
	queues = _queues()
	assert queues['reviews']['age'] == '9 days'
	assert queues['reviews']['tone'] == 'attention'  # waiting past five days
	assert queues['members']['age'] == '2 days'
	assert queues['members']['tone'] is None
	assert queues['acronyms']['age'] == '3 h'


def test_a_job_that_succeeded_after_failing_is_not_listed(waiting_work):
	db.session.add(JobRun(job_id='run_github_issue_sync', trigger='scheduled', status='success',
	                      started_at=datetime.utcnow(), finished_at=datetime.utcnow()))
	db.session.commit()
	assert _queues()['jobs']['count'] == 0


def test_a_run_cut_off_by_a_restart_counts_as_failed():
	db.session.add(JobRun(job_id='run_surge_alert_refresh', trigger='scheduled', status='running',
	                      started_at=datetime.utcnow() - timedelta(hours=5)))
	db.session.commit()
	jobs = _queues()['jobs']
	assert jobs['count'] == 1
	assert "Didn't finish" in jobs['items'][0]['sub']


def test_wait_in_words():
	now = datetime(2026, 12, 12, 12, 0)
	assert wait_in_words(None) is None
	assert wait_in_words(now, now) == 'just now'
	assert wait_in_words(now - timedelta(minutes=5), now) == '5 min'
	assert wait_in_words(now - timedelta(hours=5), now) == '5 h'
	assert wait_in_words(now - timedelta(days=1), now) == '1 day'
	assert wait_in_words(now - timedelta(days=90), now) == '3 months'
	assert wait_in_words(now - timedelta(days=800), now) == '2 years'


def test_inbox_does_not_change_anything(admin_client, waiting_work):
	admin_client.get('/admin/inbox')
	db.session.expire_all()
	assert db.session.get(User, 50).status == 'Pending'
	assert db.session.get(Acronym, 50).approved_by is None


# --- activity log filters ---------------------------------------------------------------

@pytest.fixture
def logs():
	now = datetime.utcnow()
	db.session.add_all([
		Log(id=60, message='[ERROR] disk is full', user_id=0, timestamp=now - timedelta(hours=1)),
		Log(id=61, message='[WARNING] slow sync', user_id=0, timestamp=now - timedelta(hours=2)),
		Log(id=62, message='[INFO] Max logged in', user_id=MEMBER_ID, timestamp=now - timedelta(hours=3)),
		Log(id=63, message='[INFO] ancient entry', user_id=ADMIN_ID, timestamp=now - timedelta(days=90)),
	])
	db.session.commit()


def test_logs_are_admin_only(member_client):
	assert member_client.get('/admin/view_logs').status_code == 403


def test_logs_filter_by_severity(admin_client, logs):
	html = admin_client.get('/admin/view_logs?severity=error').get_data(as_text=True)
	assert 'disk is full' in html
	assert 'slow sync' not in html and 'Max logged in' not in html


def test_logs_default_to_the_last_30_days(admin_client, logs):
	assert 'ancient entry' not in admin_client.get('/admin/view_logs').get_data(as_text=True)
	assert 'ancient entry' in admin_client.get('/admin/view_logs?days=all').get_data(as_text=True)


def test_logs_search_and_who(admin_client, logs):
	html = admin_client.get('/admin/view_logs?q=logged').get_data(as_text=True)
	assert 'Max logged in' in html and 'disk is full' not in html
	html = admin_client.get('/admin/view_logs?who=system').get_data(as_text=True)
	assert 'disk is full' in html and 'Max logged in' not in html
	html = admin_client.get('/admin/view_logs?who=members').get_data(as_text=True)
	assert 'Max logged in' in html and 'disk is full' not in html


def test_logs_search_treats_wildcards_literally(admin_client, logs):
	html = admin_client.get('/admin/view_logs?q=%25').get_data(as_text=True)
	assert 'No log entries match.' in html


def test_logs_ignore_unknown_filter_values(admin_client, logs):
	response = admin_client.get('/admin/view_logs?severity=bogus&days=bogus&who=bogus&page=bogus')
	assert response.status_code == 200
	assert 'disk is full' in response.get_data(as_text=True)


def test_logs_htmx_returns_fragments(admin_client, logs):
	results = admin_client.get('/admin/view_logs?severity=ERROR', headers={'HX-Request': 'true'}).get_data(as_text=True)
	assert results.lstrip().startswith('<div id="adm-log-results"') and '<html' not in results
	rows = admin_client.get('/admin/view_logs?fragment=rows', headers={'HX-Request': 'true'}).get_data(as_text=True)
	assert '<tr>' in rows and 'adm-log-results' not in rows


def test_logs_page_through_results(admin_client, monkeypatch, logs):
	from SIMS_Portal.portal_admin import routes
	monkeypatch.setattr(routes, 'LOG_PAGE_SIZE', 2)
	first = admin_client.get('/admin/view_logs').get_data(as_text=True)
	assert 'disk is full' in first and 'Max logged in' not in first
	assert 'page=2' in first  # a "Show more" button for the rest
	second = admin_client.get('/admin/view_logs?page=2&fragment=rows', headers={'HX-Request': 'true'}).get_data(as_text=True)
	assert 'Max logged in' in second


def test_logs_export_as_csv_with_the_filters_applied(admin_client, logs):
	response = admin_client.get('/admin/view_logs?severity=ERROR&format=csv')
	assert response.mimetype == 'text/csv'
	body = response.get_data(as_text=True)
	assert body.splitlines()[0] == 'timestamp,severity,message,user_id,user'
	assert 'disk is full' in body and 'slow sync' not in body


def test_logs_csv_is_admin_only(member_client):
	assert member_client.get('/admin/view_logs?format=csv').status_code == 403
