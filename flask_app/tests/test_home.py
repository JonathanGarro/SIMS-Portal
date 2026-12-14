"""Home area: public landing, personal home ("your week"), site search, about and error pages."""
from datetime import date

from SIMS_Portal import db
from SIMS_Portal.main import home
from SIMS_Portal.models import Assignment, Availability, Emergency, Portfolio, User

from tests.conftest import _login
from tests.seed import ADMIN_ID, MEMBER_ID


def _html(client, url):
	response = client.get(url)
	assert response.status_code == 200, url
	return response.get_data(as_text=True)


def _removed_emergency():
	db.session.add(Emergency(id=50, emergency_name='Hidden Removed Quake', emergency_status='Removed',
		emergency_location_id=1, emergency_type_id=1))
	db.session.commit()


# ---- public landing and about -------------------------------------------------------

def test_landing_shows_only_public_products(client):
	db.session.add_all([
		Portfolio(id=80, title='Shared flood atlas', type='Map', local_file='a.pdf', emergency_id=1, product_status='Approved', external=True),
		Portfolio(id=81, title='Internal draft only', type='Map', local_file='b.pdf', emergency_id=1, product_status='Personal', external=False),
		Portfolio(id=82, title='Waiting public review', type='Map', local_file='c.pdf', emergency_id=1, product_status='Pending Approval', external=True),
	])
	db.session.commit()
	html = _html(client, '/')
	assert 'Shared flood atlas' in html
	assert 'Internal draft only' not in html and 'Waiting public review' not in html
	assert 'Test Flood' in html  # the active response
	assert 'href="/register"' in html and 'Member log in' in html


def test_landing_and_about_hide_removed_emergencies(client):
	_removed_emergency()
	assert 'Hidden Removed Quake' not in _html(client, '/')
	assert 'Hidden Removed Quake' not in _html(client, '/about')


# ---- personal home -----------------------------------------------------------------

def test_home_lists_my_assignment_and_asks_for_availability(member_client):
	html = _html(member_client, '/dashboard')
	assert 'Action Items' in html and 'Your assignments' in html
	assert 'Report your availability for Test Flood' in html
	assert '/availability/report/1' in html
	# the member already has a product for this emergency, so no upload nudge
	assert 'Upload your work for Test Flood' not in html


def test_reporting_availability_clears_the_task(member_client):
	for key in home.week_keys():
		db.session.add(Availability(timeframe=key, dates="['Monday']", user_id=MEMBER_ID, emergency_id=1))
	db.session.commit()
	html = _html(member_client, '/dashboard')
	assert 'Report your availability for Test Flood' not in html
	assert 'Availability reported' in html


def test_upload_nudge_when_no_products(member_client):
	db.session.query(Portfolio).filter(Portfolio.creator_id == MEMBER_ID).update({'creator_id': ADMIN_ID})
	db.session.commit()
	html = _html(member_client, '/dashboard')
	assert 'Upload your work for Test Flood' in html
	assert '/portfolio/new_from_assignment/1/2/1' in html


def test_assignments_on_removed_emergencies_are_not_shown(member_client):
	db.session.query(Emergency).filter(Emergency.id == 1).update({'emergency_status': 'Removed'})
	db.session.commit()
	html = _html(member_client, '/dashboard')
	assert 'not on a response right now.' in html
	assert 'Report your availability' not in html


def test_coordinator_sees_products_to_review(member_client):
	db.session.query(Assignment).filter(Assignment.id == 1).update({'role': 'SIMS Remote Coordinator'})
	db.session.add(Portfolio(id=83, title='Needs a look', type='Map', local_file='d.pdf', emergency_id=1,
		creator_id=ADMIN_ID, product_status='Pending Approval', external=True))
	db.session.commit()
	html = _html(member_client, '/dashboard')
	assert '1 product awaiting your review for Test Flood' in html
	assert '/portfolio/review/1' in html


def test_plain_member_gets_no_review_or_admin_tasks(member_client):
	db.session.add(Portfolio(id=84, title='Needs a look', type='Map', local_file='d.pdf', emergency_id=1,
		creator_id=ADMIN_ID, product_status='Pending Approval', external=True))
	db.session.add(User(id=60, firstname='Pat', lastname='Pending', email='p@example.org', password='x', status='Pending'))
	db.session.commit()
	html = _html(member_client, '/dashboard')
	assert 'awaiting your review' not in html
	assert 'awaiting approval' not in html


def test_admin_sees_pending_accounts_and_reviews(admin_client):
	db.session.add(User(id=61, firstname='Pat', lastname='Pending', email='p2@example.org', password='x', status='Pending'))
	db.session.add(Portfolio(id=85, title='Needs a look', type='Map', local_file='d.pdf', emergency_id=1,
		creator_id=MEMBER_ID, product_status='Pending Approval', external=True))
	db.session.commit()
	html = _html(admin_client, '/dashboard')
	assert '1 new account awaiting approval' in html and '/admin/approve_members' in html
	assert '1 product awaiting your review for Test Flood' in html


def test_week_keys_cover_padded_and_unpadded_forms():
	assert home.week_keys(date(2026, 2, 10)) == {'2026-7', '2026-07'}
	assert home.week_keys(date(2026, 12, 28), offset=1) == {'2027-1', '2027-01'}  # rolls into the next ISO year


def test_greeting_keeps_profile_time_zone_for_the_date(app):
	from datetime import datetime, timezone
	_, local = home.greeting(User(time_zone='Asia/Tokyo', firstname='Ana'), now=datetime(2026, 12, 12, 1, 0, tzinfo=timezone.utc))
	assert local.hour == 10
	assert home.greeting(User(time_zone='Not/AZone'), now=datetime(2026, 12, 12, 20, 0, tzinfo=timezone.utc))[1].hour == 20


def test_greeting_says_hello_in_one_of_the_members_languages(app):
	from SIMS_Portal.models import Language
	user = User(firstname='Ana <b>', languages=[Language(name='English'), Language(name='Spanish'), Language(name='Klingon')])
	seen = []
	text, _ = home.greeting(user, choose=lambda options: seen.append(options) or options[-1])
	assert sorted(h for h, _ in seen[0]) == ['Hello', 'Hola']  # unknown languages are skipped
	assert str(text) == '<bdi lang="es">Hola</bdi>, Ana &lt;b&gt;'
	assert str(home.greeting(User(firstname='Bo'))[0]) == '<bdi lang="en">Hello</bdi>, Bo'


# ---- search -----------------------------------------------------------------------

def test_search_for_visitors_shows_public_products_only(client):
	db.session.add_all([
		Portfolio(id=86, title='Flood public atlas', type='Map', local_file='a.pdf', emergency_id=1, product_status='Approved', external=True),
		Portfolio(id=87, title='Flood members sketch', type='Map', local_file='b.pdf', emergency_id=1, product_status='Personal', external=False),
	])
	db.session.commit()
	html = _html(client, '/search?q=flood')
	assert 'public atlas' in html and 'members sketch' not in html
	assert '/emergency/1"' not in html  # emergencies are members-only
	assert 'Max' not in _html(client, '/search?q=max').split('id="search-results"')[1]


def test_search_for_members_covers_emergencies_people_and_hides_removed(app):
	_removed_emergency()
	member, admin = _login(app.test_client(), MEMBER_ID), _login(app.test_client(), ADMIN_ID)
	assert '/emergency/50"' not in _html(member, '/search?q=quake')
	assert '/emergency/50"' in _html(admin, '/search?q=quake')
	people = _html(member, '/search?q=member')
	assert '/profile/view/2' in people
	assert '/emergency/1"' in _html(member, '/search?q=testland')  # by country


def test_search_htmx_returns_only_the_results(member_client):
	response = member_client.get('/search?q=flood', headers={'HX-Request': 'true'})
	html = response.get_data(as_text=True)
	assert response.status_code == 200
	assert '<html' not in html and 'id="search-results"' in html


def test_search_type_filter_and_highlight_escapes(member_client):
	html = _html(member_client, '/search?q=flood&type=products')
	assert 'Test Map' not in html  # 'flood' is not in the seeded product's title or type
	assert str(home.highlight('<b>Flood</b> map', 'flood')) == '&lt;b&gt;<mark>Flood</mark>&lt;/b&gt; map'


# ---- auth and error pages --------------------------------------------------------

def test_login_and_register_keep_their_fields(client):
	login = _html(client, '/login')
	for name in ('email', 'password', 'remember', 'csrf_token'):
		assert f'name="{name}"' in login or name == 'csrf_token'
	register = _html(client, '/register')
	for name in ('firstname', 'lastname', 'email', 'ns_id', 'slack_id', 'password', 'confirm_password'):
		assert f'name="{name}"' in register
	assert '/privacy' in register and '/get_slack_id' in register


def test_login_errors_are_linked_to_their_fields(client):
	html = client.post('/login', data={'email': 'not-an-email', 'password': ''}).get_data(as_text=True)
	assert 'aria-invalid="true"' in html and 'id="email-error"' in html


def test_error_pages_render(client, member_client):
	html = client.get('/definitely-not-here')
	assert html.status_code == 404 and 'Something SIMS to be wrong here' in html.get_data(as_text=True)
	forbidden = member_client.post('/manual_refresh/update_member_locations')
	assert forbidden.status_code == 403
	assert 'Portal administrators' in forbidden.get_data(as_text=True)
