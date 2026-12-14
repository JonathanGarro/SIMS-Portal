"""The portfolio galleries (public and members), their filters, and the preview drawer."""
import pytest

from SIMS_Portal import db
from SIMS_Portal.models import Emergency, Portfolio
from tests.conftest import _login
from tests.seed import ADMIN_ID, MEMBER_ID

PRODUCTS = [
	# id, title, type, status, external
	(80, 'Public shelter map', 'Map', 'Approved', True),
	(81, 'Public needs infographic', 'Infographic', 'Approved', True),
	(82, 'Members only dashboard', 'Dashboard', 'Personal', False),
	(83, 'Awaiting review map', 'Map', 'Pending Approval', True),
	(84, 'Deleted map', 'Map', 'Removed', False),
]


@pytest.fixture
def visitor(app):
	"""A logged-out client of its own (client, member_client and admin_client share one)."""
	return app.test_client()


@pytest.fixture
def member(app):
	return _login(app.test_client(), MEMBER_ID)


@pytest.fixture
def admin(app):
	return _login(app.test_client(), ADMIN_ID)


@pytest.fixture
def products():
	for pid, title, ptype, status, external in PRODUCTS:
		db.session.add(Portfolio(id=pid, title=title, type=ptype, format='PDF', local_file='x.pdf', image_file='PDF.png',
		                         description=f'About {title}', creator_id=MEMBER_ID, emergency_id=1, product_status=status, external=external))
	db.session.commit()


def _page(client, url, **headers):
	response = client.get(url, headers=headers)
	assert response.status_code == 200, url
	return response.get_data(as_text=True)


def test_public_gallery_shows_only_public_products(client, products):
	page = _page(client, '/portfolio')
	assert 'Public shelter map' in page and 'Public needs infographic' in page
	for title in ('Members only dashboard', 'Awaiting review map', 'Deleted map'):
		assert title not in page
	assert 'Members only' not in page  # no visibility labels for visitors


def test_members_gallery_shows_everything_but_removed(member_client, products):
	page = _page(member_client, '/all_products')
	for title in ('Public shelter map', 'Members only dashboard', 'Awaiting review map'):
		assert title in page
	assert 'Deleted map' not in page
	assert 'Awaiting review' in page and 'Members only' in page


def test_members_gallery_needs_a_login(client):
	response = client.get('/all_products')
	assert response.status_code == 302 and '/login' in response.headers['Location']


@pytest.mark.parametrize('query,shown,hidden', [
	('type=Map', ['Public shelter map', 'Awaiting review map'], ['Members only dashboard', 'Public needs infographic']),
	('q=dashboard', ['Members only dashboard'], ['Public shelter map']),
	('q=About+public+needs', ['Public needs infographic'], ['Public shelter map']),
	('visibility=pending', ['Awaiting review map'], ['Public shelter map', 'Members only dashboard']),
	('visibility=members', ['Members only dashboard'], ['Public shelter map', 'Awaiting review map']),
	('visibility=public', ['Public shelter map'], ['Members only dashboard', 'Awaiting review map']),
	('emergency=999', [], ['Public shelter map']),
	('type=Nonsense', ['Public shelter map', 'Members only dashboard'], []),  # unknown values are ignored
])
def test_members_gallery_filters(member_client, products, query, shown, hidden):
	page = _page(member_client, f'/all_products?{query}')
	for title in shown:
		assert title in page, title
	for title in hidden:
		assert title not in page, title


def test_visitors_cannot_filter_their_way_to_members_products(client, products):
	page = _page(client, '/portfolio?visibility=members&q=dashboard')
	assert 'Members only dashboard' not in page


def test_removed_emergencies_are_hidden_from_members_but_not_admins(member, admin, products):
	db.session.get(Emergency, 1).emergency_status = 'Removed'
	db.session.commit()
	assert 'Public shelter map' not in _page(member, '/all_products')
	assert 'Public shelter map' in _page(admin, '/all_products')


def test_list_view(member_client, products):
	page = _page(member_client, '/all_products?view=list')
	assert '<table' in page and 'Members only dashboard' in page


def test_filtering_with_htmx_returns_the_results_and_a_clean_url(member_client, products):
	response = member_client.get('/all_products?q=&type=Map&emergency=&year=&visibility=&sort=new&view=grid', headers={'HX-Request': 'true'})
	page = response.get_data(as_text=True)
	assert '<html' not in page and 'id="pf-results"' in page and 'Public shelter map' in page
	assert 'hx-swap-oob="true"' in page  # the type chips, with fresh counts
	assert response.headers['HX-Push-Url'] == '/all_products?type=Map'


def test_load_more_returns_the_next_page_of_cards(member_client, products):
	for i in range(30):
		db.session.add(Portfolio(title=f'Bulk map {i}', type='Map', local_file='x.pdf', creator_id=MEMBER_ID, emergency_id=1, product_status='Personal'))
	db.session.commit()
	first = _page(member_client, '/all_products')
	assert 'id="pf-more"' in first and 'Load' in first
	more = _page(member_client, '/all_products?page=2&more=1', **{'HX-Request': 'true'})
	assert '<html' not in more and 'pf-card' in more


def test_old_type_filter_links_redirect(visitor, member):
	assert visitor.get('/portfolio/filter/Map').headers['Location'].endswith('/portfolio?type=Map')
	assert member.get('/portfolio_private/filter/Map').headers['Location'].endswith('/all_products?type=Map')


# --- preview drawer ------------------------------------------------------------

@pytest.mark.parametrize('pid,anonymous,as_member', [
	(80, 200, 200),  # public
	(82, 404, 200),  # members only
	(83, 404, 200),  # awaiting review
	(84, 404, 404),  # removed
])
def test_preview_follows_product_visibility(visitor, member, products, pid, anonymous, as_member):
	assert visitor.get(f'/portfolio/preview/{pid}').status_code == anonymous
	response = member.get(f'/portfolio/preview/{pid}')
	assert response.status_code == as_member
	if as_member == 200:
		assert '<html' not in response.get_data(as_text=True)


def test_preview_hides_authors_from_visitors(visitor, member, products):
	assert 'Made by' not in visitor.get('/portfolio/preview/80').get_data(as_text=True)
	assert 'Made by' in member.get('/portfolio/preview/80').get_data(as_text=True)


# --- product page --------------------------------------------------------------

def test_product_page_offers_review_to_admins_for_pending_products(admin, member, products):
	assert '/portfolio/review/1' in _page(admin, '/portfolio/view/83')
	assert '/portfolio/review/1' not in _page(member, '/portfolio/view/83')


def test_product_page_delete_only_for_owner_and_admins(member, admin, products):
	db.session.get(Portfolio, 80).creator_id = None
	db.session.commit()
	assert '/portfolio/delete/80' not in _page(member, '/portfolio/view/80')
	assert '/portfolio/delete/80' in _page(admin, '/portfolio/view/80')
	assert '/portfolio/delete/82' in _page(member, '/portfolio/view/82')  # the member's own


@pytest.mark.parametrize('collaborators', [None, '', '0', f'{MEMBER_ID}', '1,2'])
def test_product_page_copes_with_odd_collaborator_values(member_client, products, collaborators):
	db.session.get(Portfolio, 80).collaborator_ids = collaborators
	db.session.commit()
	_page(member_client, '/portfolio/view/80')


def test_review_queue_lists_pending_products(admin_client, products):
	page = _page(admin_client, '/portfolio/review/1')
	assert 'Awaiting review map' in page and '/portfolio/approve/83/1' in page and '/portfolio/reject/83/1' in page
	assert 'Members only dashboard' not in page
