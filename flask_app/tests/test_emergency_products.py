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
	assert f"Response Products: <span class='text-danger'>{expected}</span>" in page
	assert 'View All Products Posted for this Operation' in page
	assert 'Deleted map' not in page


def test_emergency_product_pages_need_a_login(client, products):
	for url in ('/emergency/1', '/portfolio/emergency_more/1'):
		response = client.get(url)
		assert response.status_code == 302 and '/login' in response.headers['Location']


def test_unknown_emergency_all_products_is_404(member_client):
	assert member_client.get('/portfolio/emergency_more/999').status_code == 404
