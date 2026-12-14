"""The emergency pages: the operations room, the emergencies list, the team timeline,
the setup checklist, the emergency forms and response stories."""
from datetime import datetime, date

import pytest

from SIMS_Portal import db
from SIMS_Portal.models import Assignment, AssignmentSubTask, Emergency, Story
from SIMS_Portal.emergencies.utils import (
	availability_timeframes, available_weekdays, cumulative_series, role_group,
)
from tests.seed import ADMIN_ID, MEMBER_ID


# --- helpers ----------------------------------------------------------------------

def test_availability_timeframes_match_the_unpadded_keys_availability_saves():
	this_week, next_week = availability_timeframes(datetime(2026, 2, 3))  # ISO week 6
	assert '2026-6' in this_week and '2026-06' in this_week
	assert '2026-7' in next_week and '2026-07' in next_week


def test_available_weekdays_reads_the_stored_string_in_week_order():
	assert available_weekdays("['Wednesday, May 20', 'Monday, May 18']") == ['Monday', 'Wednesday']
	assert available_weekdays(None) == []


def test_role_groups():
	assert role_group('SIMS Remote Coordinator') == 'coordinator'
	assert role_group('Remote IM Support') == 'remote'
	assert role_group('IM Coordinator') == 'field'


def test_cumulative_series_counts_up_to_each_point():
	dates = [datetime(2026, 1, d) for d in (1, 2, 9)]
	series = cumulative_series(dates, datetime(2026, 1, 1), datetime(2026, 1, 9), points=3)
	assert series == [1, 2, 3]
	assert cumulative_series([], None, None) == []


# --- operations room ----------------------------------------------------------------

def test_emergency_page_has_its_tabs_and_activity(member_client):
	page = member_client.get('/emergency/1').get_data(as_text=True)
	for panel in ('panel-overview', 'panel-people', 'panel-products', 'panel-availability', 'panel-learning'):
		assert f'id="{panel}"' in page
	assert 'Test Flood' in page and 'Activated' in page
	assert 'SIMS activated for' in page  # activity timeline
	assert 'Test Map' in page


def test_field_roles_are_listed_with_the_team(member_client):
	# the seed member's role is neither coordinator nor remote support; it used to be hidden
	page = member_client.get('/emergency/1').get_data(as_text=True)
	assert 'Field and other deployments' in page
	assert 'Information Management Coordinator' in page


def test_members_do_not_see_coordinator_tools(member_client):
	page = member_client.get('/emergency/1').get_data(as_text=True)
	for href in ('/emergency/edit/1', '/assignment/new/1', '/story/create/1', '/emergency/delete/1', 'id="em-checklist"'):
		assert href not in page, href


def test_admins_get_management_tools_and_the_checklist(admin_client):
	page = admin_client.get('/emergency/1').get_data(as_text=True)
	for href in ('/emergency/edit/1', '/assignment/new/1', '/story/edit/1', 'id="em-checklist"', 'data-drawer-open="em-closeout"'):
		assert href in page, href
	assert 'Create channel' in page  # the checklist sub-task


def test_coordinator_needs_attention_lists_pending_reviews(member_client):
	from SIMS_Portal.models import Portfolio
	db.session.add(Assignment(id=10, role='SIMS Remote Coordinator', user_id=MEMBER_ID, emergency_id=1, assignment_status='Active'))
	db.session.add(Portfolio(id=80, title='Waiting map', type='Map', local_file='x.pdf', image_file='PDF.png',
	                         creator_id=MEMBER_ID, emergency_id=1, product_status='Pending Approval', external=True))
	db.session.commit()
	page = member_client.get('/emergency/1').get_data(as_text=True)
	assert 'Needs your attention' in page
	assert 'href="/portfolio/review/1"' in page


def test_closed_emergency_puts_products_and_learning_first(member_client):
	db.session.get(Emergency, 1).emergency_status = 'Closed'
	db.session.commit()
	page = member_client.get('/emergency/1').get_data(as_text=True)
	assert 'id="panel-availability"' not in page
	assert page.index('id="tab-products"') < page.index('id="tab-people"')
	assert page.index('id="tab-learning"') < page.index('id="tab-people"')


def test_unknown_emergency_is_404(member_client):
	assert member_client.get('/emergency/999').status_code == 404


# --- setup checklist (htmx) --------------------------------------------------------

SUBTASK_URL = '/emergency/manage_checklist/update/subtask/1/1/1'


def test_member_cannot_tick_a_checklist_subtask(member_client):
	assert member_client.post(SUBTASK_URL, data={'task_completed': '1'}, headers={'HX-Request': 'true'}).status_code == 403
	assert db.session.get(AssignmentSubTask, 1).task_completed is False


def test_admin_ticks_a_subtask_from_htmx_and_gets_the_card_back(admin_client):
	response = admin_client.post(SUBTASK_URL, data={'task_completed': '1', 'completed_at': '2026-03-04'}, headers={'HX-Request': 'true'})
	assert response.status_code == 200
	assert 'id="em-checklist"' in response.get_data(as_text=True)
	assert '"toast"' in response.headers['HX-Trigger']
	db.session.expire_all()
	sub = db.session.get(AssignmentSubTask, 1)
	assert sub.task_completed is True and sub.task_completed_date == datetime(2026, 3, 4)


def test_subtask_of_another_emergency_is_refused(admin_client):
	response = admin_client.post('/emergency/manage_checklist/update/subtask/2/1/1', data={'task_completed': '1'})
	assert response.status_code == 302
	db.session.expire_all()
	assert db.session.get(AssignmentSubTask, 1).task_completed is False


# --- emergencies list ---------------------------------------------------------------

def test_list_filters_by_text_and_status(member_client):
	db.session.add(Emergency(id=2, emergency_name='Old Cyclone', emergency_status='Closed', emergency_location_id=1, emergency_type_id=1))
	db.session.add(Emergency(id=3, emergency_name='Hidden Quake', emergency_status='Removed', emergency_location_id=1, emergency_type_id=1))
	db.session.commit()
	def results(url):  # the sidebar lists active emergencies too, so look at the results only
		return member_client.get(url).get_data(as_text=True).split('id="em-results"')[1]
	page = results('/emergencies/all')
	assert 'Test Flood' in page and 'Old Cyclone' in page and 'Hidden Quake' not in page
	page = results('/emergencies/all?status=Closed')
	assert 'Old Cyclone' in page and 'Test Flood' not in page
	page = results('/emergencies/all?q=cyclone')
	assert 'Old Cyclone' in page and 'Test Flood' not in page


def test_list_returns_only_results_to_htmx(member_client):
	response = member_client.get('/emergencies/all?q=flood', headers={'HX-Request': 'true'})
	body = response.get_data(as_text=True)
	assert '<html' not in body and 'Test Flood' in body
	assert 'hx-swap-oob="true"' in body


def test_only_admins_see_new_emergency(member_client, app):
	assert '/emergency/new' not in member_client.get('/emergencies/all').get_data(as_text=True)


# --- team timeline, forms, stories ----------------------------------------------------

def test_team_timeline_shows_every_role(member_client):
	db.session.add(Assignment(id=12, role='Remote IM Support', user_id=ADMIN_ID, emergency_id=1, assignment_status='Active', start_date=date.today()))
	db.session.commit()
	page = member_client.get('/emergency/gantt/1').get_data(as_text=True)
	assert 'Remote supporters' in page and 'Field and other deployments' in page
	assert page.count('class="em-gantt__bar') == 2
	assert 'no end date' in page


def test_edit_form_preselects_country_and_type(admin_client):
	page = admin_client.get('/emergency/edit/1').get_data(as_text=True)
	assert 'selected' in page.split('id="emergency_location_id"')[1].split('</select>')[0]
	assert 'selected' in page.split('id="emergency_type_id"')[1].split('</select>')[0]


def test_new_emergency_form_lists_go_events(admin_client, monkeypatch):
	monkeypatch.setattr(Emergency, 'get_latest_go_emergencies', staticmethod(lambda: [{'dis_id': 4321, 'dis_name': 'Fictionland Floods'}]))
	page = admin_client.get('/emergency/new').get_data(as_text=True)
	assert 'Fictionland Floods' in page and 'emGoPicker' in page


def test_story_is_public(client):
	response = client.get('/story/1')
	assert response.status_code == 200 and 'Story text' in response.get_data(as_text=True)


def test_story_form_with_a_bad_file_shows_the_error_instead_of_failing(admin_client):
	import io
	db.session.query(Story).delete()
	db.session.commit()
	response = admin_client.post('/story/create/1', data={'entry': 'x', 'header_image': (io.BytesIO(b'x'), 'notes.txt')}, content_type='multipart/form-data')
	assert response.status_code == 200
	assert 'aria-invalid="true"' in response.get_data(as_text=True)


@pytest.mark.parametrize('url', ['/emergency/1', '/emergencies/all', '/emergency/gantt/1', '/emergency/edit/1', '/portfolio/emergency_more/1', '/operation_review/view/1'])
def test_converted_pages_opt_in_to_v2(admin_client, url):
	page = admin_client.get(url).get_data(as_text=True)
	assert 'is-v2' in page and 'css/v2/pages/emergencies.css' in page


def test_header_links_every_coordinator_and_the_team_table_links_national_societies(member_client):
	from datetime import timedelta
	from SIMS_Portal.models import NationalSociety, User
	from tests.seed import NS_GO_ID
	today = date.today()
	db.session.get(Assignment, 1).role = 'SIMS Remote Coordinator'
	db.session.add(Assignment(role='SIMS Remote Coordinator', start_date=today - timedelta(days=2), end_date=today + timedelta(days=5),
		remote=True, assignment_status='Active', user_id=ADMIN_ID, emergency_id=1))
	db.session.commit()
	page = member_client.get('/emergency/1').get_data(as_text=True)
	member, admin = db.session.get(User, MEMBER_ID), db.session.get(User, ADMIN_ID)
	ns = NationalSociety.query.filter_by(ns_go_id=NS_GO_ID).first()
	assert 'Coordinators: ' in page
	for user in (member, admin):
		assert f'<a href="/profile/view/{user.id}">{user.firstname} {user.lastname}</a>' in page
	assert f'<a href="/national_societies/{NS_GO_ID}">{ns.ns_name}</a>' in page
