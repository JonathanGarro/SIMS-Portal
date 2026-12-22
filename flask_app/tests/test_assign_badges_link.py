"""Who sees the Assign Badges link on an emergency page, and who can use the page behind it."""
import pytest
from sqlalchemy import select

from SIMS_Portal import db
from SIMS_Portal.models import Assignment, Badge, user_badge
from SIMS_Portal.ui_version import UI_COOKIE
from tests.seed import ADMIN_ID, MEMBER_ID

URL = '/badge_assignment_simsco/1'


@pytest.fixture
def badge():
	db.session.add(Badge(id=2, name='Second Badge', badge_url='b.png', description='d', limited_edition=False))
	db.session.commit()


def _make_coordinator():
	db.session.add(Assignment(id=60, role='SIMS Remote Coordinator', user_id=MEMBER_ID, emergency_id=1, assignment_status='Active'))
	db.session.commit()


def _award(client, monkeypatch):
	monkeypatch.setattr('SIMS_Portal.users.utils.send_slack_dm', lambda *a: None)
	return client.post(URL, data={
		'user_name': str(MEMBER_ID), 'badge_name': '2', 'assigner_justify': 'Great work', 'submit_badge': 'Assign',
	})


def _awarded_by():
	return list(db.session.execute(select(user_badge.c.assigner_id).where(user_badge.c.badge_id == 2)).scalars())


@pytest.fixture(params=['v1', 'v2'])
def shows_link(request):
	def check(client):
		client.set_cookie(UI_COOKIE, request.param, domain='localhost')
		response = client.get('/emergency/1')
		assert response.status_code == 200
		return f'href="{URL}"' in response.get_data(as_text=True)
	return check


def test_admin_sees_the_link(admin_client, shows_link):
	assert shows_link(admin_client)


def test_coordinator_sees_the_link(member_client, shows_link):
	_make_coordinator()
	assert shows_link(member_client)


def test_other_members_do_not_see_the_link(member_client, shows_link):
	assert not shows_link(member_client)


def test_admin_can_award_a_badge_as_themselves(admin_client, badge, monkeypatch):
	assert admin_client.get(URL).status_code == 200
	assert _award(admin_client, monkeypatch).status_code == 302
	assert _awarded_by() == [ADMIN_ID]


def test_other_members_cannot_use_the_page(member_client, badge, monkeypatch):
	assert member_client.get(URL).status_code == 403
	assert _award(member_client, monkeypatch).status_code == 403
	assert _awarded_by() == []


def test_unknown_emergency_is_a_404_for_admins(admin_client):
	assert admin_client.get('/badge_assignment_simsco/99999').status_code == 404
