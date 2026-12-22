"""Who sees the operational review link on an emergency page, in the classic Portal and
2.0, and that the form works after closeout."""
from datetime import datetime, timedelta

import pytest

from SIMS_Portal import db
from SIMS_Portal.models import Assignment, Emergency, Review
from SIMS_Portal.ui_version import UI_COOKIE
from tests.seed import MEMBER_ID

URL = '/operation_review/new/1'


def _set_up(status, coordinator=True):
	db.session.get(Emergency, 1).emergency_status = status
	if coordinator:
		db.session.add(Assignment(
			id=60, role='SIMS Remote Coordinator', user_id=MEMBER_ID, emergency_id=1, assignment_status='Active',
		))
	db.session.commit()


def _link_count(client, version):
	client.set_cookie(UI_COOKIE, version, domain='localhost')
	response = client.get('/emergency/1')
	assert response.status_code == 200
	return response.get_data(as_text=True).count(f'href="{URL}"')


@pytest.mark.parametrize('status', ['Active', 'Closed'])
def test_coordinator_sees_the_link(member_client, status):
	_set_up(status)
	assert _link_count(member_client, 'v1') == 1
	assert _link_count(member_client, 'v2') >= 1  # the menu and the Learning tab both offer it


@pytest.mark.parametrize('status', ['Active', 'Closed'])
def test_admin_who_is_not_a_coordinator_sees_the_link(admin_client, status):
	_set_up(status, coordinator=False)
	assert _link_count(admin_client, 'v1') == 1
	assert _link_count(admin_client, 'v2') >= 1
	assert admin_client.get(URL).status_code == 200


@pytest.mark.parametrize('version', ['v1', 'v2'])
@pytest.mark.parametrize('status', ['Active', 'Closed'])
def test_other_members_do_not_see_the_link(member_client, status, version):
	_set_up(status, coordinator=False)
	assert _link_count(member_client, version) == 0


@pytest.mark.parametrize('version', ['v1', 'v2'])
def test_link_goes_when_coordinator_rights_lapse_after_closeout(member_client, version):
	_set_up('Closed')
	db.session.get(Emergency, 1).closed_at = datetime.now() - timedelta(days=60)
	db.session.commit()
	assert _link_count(member_client, version) == 0
	assert member_client.get(URL).status_code == 403


def test_coordinator_can_submit_a_review_after_closeout(member_client, monkeypatch):
	monkeypatch.setattr('SIMS_Portal.reviews.routes.send_slack_dm', lambda message, user: None)
	_set_up('Closed')
	assert member_client.get(URL).status_code == 200
	response = member_client.post(URL, data={
		'category': 'Area for Improvement', 'type': 'Communication and Collaboration',
		'title': 'Share data earlier', 'description': 'It arrived late.',
	})
	assert response.status_code == 302
	assert db.session.query(Review).filter_by(emergency_id=1, title='Share data earlier').count() == 1
