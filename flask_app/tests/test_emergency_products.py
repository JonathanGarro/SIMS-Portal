"""An emergency's pages list members-only products as well as approved ones."""
import pytest

from SIMS_Portal import db
from SIMS_Portal.models import Portfolio
from tests.seed import MEMBER_ID

PRODUCTS = [
	('Public map', 'Approved', True),
	('Internal archive map', 'Approved', False),
	('Members only map', 'Personal', False),
	('Awaiting review map', 'Pending Approval', True),
]


@pytest.fixture
def products():
	for i, (title, status, external) in enumerate(PRODUCTS):
		db.session.add(Portfolio(id=70 + i, title=title, type='Map', local_file='x.pdf', image_file='PDF.png',
		                         creator_id=MEMBER_ID, emergency_id=1, product_status=status, external=external))
	db.session.add(Portfolio(id=79, title='Deleted map', type='Map', local_file='x.pdf', image_file='PDF.png',
	                         creator_id=MEMBER_ID, emergency_id=1, product_status='Removed', external=False))
	db.session.commit()


def test_all_products_page_lists_members_only_products_but_not_removed(member_client, products):
	page = member_client.get('/portfolio/emergency_more/1').get_data(as_text=True)
	for title, _, _ in PRODUCTS:
		assert title in page
	assert 'Deleted map' not in page


def test_emergency_page_counts_members_only_products(member_client, products):
	response = member_client.get('/emergency/1')
	assert response.status_code == 200
	page = response.get_data(as_text=True)
	# the seed data may hold products of its own for this emergency
	expected = db.session.query(Portfolio).filter(Portfolio.emergency_id == 1, Portfolio.product_status != 'Removed').count()
	assert expected >= len(PRODUCTS)
	assert f'data-product-count="{expected}"' in page
	for title, _, _ in PRODUCTS:
		assert title in page
	assert 'href="/portfolio/emergency_more/1"' in page
	assert 'Deleted map' not in page


def test_emergency_product_pages_need_a_login(client, products):
	for url in ('/emergency/1', '/portfolio/emergency_more/1'):
		response = client.get(url)
		assert response.status_code == 302 and '/login' in response.headers['Location']


def test_unknown_emergency_all_products_is_404(member_client):
	assert member_client.get('/portfolio/emergency_more/999').status_code == 404


# --- visibility labels -----------------------------------------------------------

@pytest.mark.parametrize('status,external,label', [
	('Approved', True, 'Public'),
	('Approved', False, 'Members only'),        # archive product not shared publicly
	('Pending Approval', True, 'Awaiting review'),
	('Personal', False, 'Members only'),
	('Personal', True, 'Members only'),          # never approved: not public
])
def test_visibility_label_matches_who_can_see_the_product(status, external, label):
	from SIMS_Portal.portfolios.utils import product_visibility_label
	assert product_visibility_label(Portfolio(product_status=status, external=external))[0] == label


def _labels(page):
	import re
	return re.findall(r'ui-badge__label">(Public|Awaiting review|Members only)<', page)


def _products_panel(page):
	"""The Products tab of the emergency page."""
	start = page.index('id="panel-products"')
	return page[start:page.index('role="tabpanel"', start + 30)]


def test_all_products_page_labels_each_product(member_client, products):
	page = member_client.get('/portfolio/emergency_more/1').get_data(as_text=True)
	labels = _labels(page)
	assert labels.count('Public') >= 1 and labels.count('Awaiting review') == 1 and labels.count('Members only') >= 2
	expected = db.session.query(Portfolio).filter(Portfolio.emergency_id == 1, Portfolio.product_status != 'Removed').count()
	assert len(labels) == expected


def test_emergency_page_labels_each_product(member_client, products):
	page = member_client.get('/emergency/1').get_data(as_text=True)
	labels = _labels(_products_panel(page))
	expected = db.session.query(Portfolio).filter(Portfolio.emergency_id == 1, Portfolio.product_status != 'Removed').count()
	assert len(labels) == expected
	assert labels.count('Public') >= 1 and labels.count('Awaiting review') == 1 and labels.count('Members only') >= 2
