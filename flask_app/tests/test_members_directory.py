"""Member directory filters (/members/all), the htmx live-search fragment and the profile page."""
import pytest

from SIMS_Portal import db
from SIMS_Portal.models import User
from tests.seed import ADMIN_ID, MEMBER_ID, NS_GO_ID

URL = '/members/all'


def _html(client, url):
	response = client.get(url)
	assert response.status_code == 200
	return response.get_data(as_text=True)


def _results(client, url):
	"""Only the directory results (the sidebar also shows the signed-in member's name)."""
	html = _html(client, url)
	return html[html.index('id="mem-results"'):]


@pytest.mark.parametrize('query', ['skill=QGIS', 'language=English', 'profile=Information+Management+Coordinator', 'q=analyst', 'q=max+qgis', 'deployed=1'])
def test_filters_keep_matching_members(member_client, query):
	html = _results(member_client, f'{URL}?{query}')
	assert 'Max Member' in html
	assert 'Ada Admin' not in html  # no skills, languages or assignment; job title "Admin"


@pytest.mark.parametrize('query', ['skill=Python', 'language=French', 'q=nobody-matches-this', 'ns=999999'])
def test_filters_drop_non_matching_members(member_client, query):
	html = _results(member_client, f'{URL}?{query}')
	assert 'Max Member' not in html
	assert 'No members match these filters.' in html


def test_table_view_and_cards_view(member_client):
	assert 'mem-table' in _html(member_client, f'{URL}?view=table')
	cards = _html(member_client, URL)
	assert 'mem-grid' in cards and 'mem-table' not in cards


def _add_members(n):
	db.session.add_all([User(id=9000 + i, firstname='Paged', lastname=f'Person{i:03d}', email=f'paged{i}@example.org', password='x',
		status='Active', ns_id=NS_GO_ID) for i in range(n)])
	db.session.commit()


@pytest.mark.parametrize('view', ['', 'table'])
def test_directory_shows_a_page_at_a_time_with_show_more(member_client, view):
	from SIMS_Portal.users.directory import DIRECTORY_PAGE_SIZE
	_add_members(DIRECTORY_PAGE_SIZE + 5)
	total = User.query.filter_by(status='Active').count()
	base = f'{URL}?view={view}&' if view else f'{URL}?'
	first = _results(member_client, base.rstrip('&?'))
	assert first.count('/profile/view/') == DIRECTORY_PAGE_SIZE
	assert f'({total - DIRECTORY_PAGE_SIZE} more)' in first and 'more=1' in first
	# htmx: only the next page, no repeats of the first
	html = member_client.get(f'{base}page=2&more=1', headers={'HX-Request': 'true'}).get_data(as_text=True)
	assert html.count('/profile/view/') == total - DIRECTORY_PAGE_SIZE
	assert 'mem-results__bar' not in html and 'more)' not in html  # nothing left after this page
	# without JS, ?page=2 shows both pages
	assert _results(member_client, f'{base}page=2').count('/profile/view/') == total


def test_page_number_is_clamped(member_client):
	assert member_client.get(f'{URL}?page=nonsense').status_code == 200
	assert member_client.get(f'{URL}?page=-4').status_code == 200


def test_htmx_request_returns_only_the_results(member_client):
	response = member_client.get(f'{URL}?skill=QGIS', headers={'HX-Request': 'true'})
	html = response.get_data(as_text=True)
	assert response.status_code == 200
	assert 'Max Member' in html
	assert '<html' not in html and 'id="mem-filters"' not in html


def test_deployed_member_is_marked(member_client):
	assert 'On assignment' in _html(member_client, URL)


def test_closed_emergency_does_not_count_as_deployed(member_client):
	db.session.execute(db.text("UPDATE emergency SET emergency_status = 'Closed' WHERE id = 1"))
	db.session.flush()
	assert 'Max Member' not in _results(member_client, f'{URL}?deployed=1')


def test_national_society_filter(member_client):
	html = _results(member_client, f'{URL}?ns={NS_GO_ID}')
	assert 'Max Member' in html and 'Ada Admin' in html


# --- profile page -----------------------------------------------------------------

def test_contact_details_hidden_from_anonymous_visitors(client):
	db.session.query(User).filter(User.id == MEMBER_ID).update({'slack_id': 'U123TEST', 'private_profile': False})
	db.session.commit()
	html = _html(client, f'/profile/view/{MEMBER_ID}')
	assert 'Max Member' in html
	assert 'member@example.org' not in html and 'U123TEST' not in html


def test_contact_details_shown_to_members(admin_client):
	db.session.query(User).filter(User.id == MEMBER_ID).update({'slack_id': 'U123TEST'})
	db.session.flush()
	html = _html(admin_client, f'/profile/view/{MEMBER_ID}')
	assert 'mailto:member@example.org' in html and 'U123TEST' in html


def test_profile_shows_history_skills_and_current_assignment(member_client):
	html = _html(member_client, f'/profile/view/{ADMIN_ID}')
	assert 'Ada Admin' in html
	html = _html(member_client, '/profile')
	assert 'Test Flood' in html and 'QGIS' in html and 'Active now' in html
	assert 'data-portfolio-count=' in html


def test_own_profile_has_settings_and_checklist(member_client):
	html = _html(member_client, '/profile')
	assert 'Edit profile' in html and 'Delete account' in html
	assert 'Complete your profile' in html  # the seeded member has no photo or Slack ID


def test_other_profile_has_no_owner_actions(member_client):
	html = _html(member_client, f'/profile/view/{ADMIN_ID}')
	assert 'Delete account' not in html and '/profile_edit/' not in html


def test_admin_sees_edit_link_on_other_profiles(admin_client):
	assert f'/profile_edit/{MEMBER_ID}' in _html(admin_client, f'/profile/view/{MEMBER_ID}')


def test_edit_form_photo_field_is_submittable(member_client):
	html = _html(member_client, '/profile_edit')
	assert 'name="picture"' in html and 'type="file"' in html
	assert 'name="skills" value="QGIS" checked' in html


def test_admin_edit_keeps_the_admin_in_the_shell(admin_client):
	html = _html(admin_client, f'/profile_edit/{MEMBER_ID}')
	assert "Edit Max&#39;s profile" in html or "Edit Max's profile" in html
	assert 'Ada Admin' in html  # sidebar still shows the signed-in admin
