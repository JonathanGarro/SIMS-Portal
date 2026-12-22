"""Who sees the Review Operation link on an emergency page, and that the form works after closeout."""
import pytest

from SIMS_Portal import db
from SIMS_Portal.models import Assignment, Emergency, Review
from tests.seed import MEMBER_ID

URL = '/operation_review/new/1'


def _set_up(status, coordinator=True):
	db.session.get(Emergency, 1).emergency_status = status
	if coordinator:
		db.session.add(Assignment(
			id=60, role='SIMS Remote Coordinator', user_id=MEMBER_ID, emergency_id=1, assignment_status='Active',
		))
	db.session.commit()


def _link_count(client):
	response = client.get('/emergency/1')
	assert response.status_code == 200
	return response.get_data(as_text=True).count(f'href="{URL}"')


@pytest.mark.parametrize('status,links', [('Active', 1), ('Closed', 1), ('Removed', 0)])
def test_coordinator_sees_the_link_once(member_client, status, links):
	_set_up(status)
	assert _link_count(member_client) == links


@pytest.mark.parametrize('status', ['Active', 'Closed'])
def test_other_members_do_not_see_the_link(member_client, status):
	_set_up(status, coordinator=False)
	assert _link_count(member_client) == 0


@pytest.mark.parametrize('status,links', [('Active', 1), ('Closed', 1), ('Removed', 0)])
def test_admin_who_is_not_a_coordinator_sees_the_link_once(admin_client, status, links):
	_set_up(status, coordinator=False)
	assert _link_count(admin_client) == links


def _submit(client, monkeypatch):
	monkeypatch.setattr('SIMS_Portal.reviews.routes.send_slack_dm', lambda message, user: None)
	return client.post(URL, data={
		'category': 'Area for Improvement', 'type': 'Communication and Collaboration',
		'title': 'Share data earlier', 'description': 'It arrived late.',
	})


def _saved():
	return db.session.query(Review).filter_by(emergency_id=1, title='Share data earlier').count()


def test_coordinator_can_submit_a_review_after_closeout(member_client, monkeypatch):
	_set_up('Closed')
	assert member_client.get(URL).status_code == 200
	assert _submit(member_client, monkeypatch).status_code == 302
	assert _saved() == 1


@pytest.mark.parametrize('status', ['Active', 'Closed'])
def test_admin_can_submit_a_review(admin_client, monkeypatch, status):
	_set_up(status, coordinator=False)
	assert admin_client.get(URL).status_code == 200
	assert _submit(admin_client, monkeypatch).status_code == 302
	assert _saved() == 1


def test_other_members_cannot_use_the_form(member_client, monkeypatch):
	assert member_client.get(URL).status_code == 403
	assert _submit(member_client, monkeypatch).status_code == 403
	assert _saved() == 0


def test_unknown_emergency_is_a_404_for_admins(admin_client):
	assert admin_client.get('/operation_review/new/99999').status_code == 404
