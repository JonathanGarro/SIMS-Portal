"""/add_documentation and /portfolio/connect_documentation: who may credit whom, and no crash."""
from SIMS_Portal import db
from SIMS_Portal.models import Documentation, Portfolio
from tests.seed import ADMIN_ID, MEMBER_ID

FORM = {'article_name': 'How we built the shelter map', 'url': 'https://learn-sims.org/example', 'category': 'Geospatial',
        'summary': 'A walkthrough.'}


def _docs(name=FORM['article_name']):
	db.session.expire_all()
	return db.session.query(Documentation).filter_by(article_name=name).all()


def test_member_can_add_documentation_as_themselves(member_client, monkeypatch):
	monkeypatch.setattr('SIMS_Portal.portfolios.routes.send_error_message', lambda *a, **k: None)
	page = member_client.get('/add_documentation').get_data(as_text=True)
	assert 'Ada Admin' not in page  # only themselves in the author list
	assert member_client.post('/add_documentation', data={**FORM, 'author_id': str(MEMBER_ID)}).status_code == 302
	assert [d.author_id for d in _docs()] == [MEMBER_ID]


def test_member_cannot_credit_someone_else(member_client, monkeypatch):
	monkeypatch.setattr('SIMS_Portal.portfolios.routes.send_error_message', lambda *a, **k: None)
	response = member_client.post('/add_documentation', data={**FORM, 'author_id': str(ADMIN_ID)})
	assert response.status_code == 200  # the form comes back with an error
	assert _docs() == []


def test_admin_can_credit_anyone(admin_client, monkeypatch):
	monkeypatch.setattr('SIMS_Portal.portfolios.routes.send_error_message', lambda *a, **k: None)
	assert admin_client.post('/add_documentation', data={**FORM, 'author_id': str(MEMBER_ID)}).status_code == 302
	assert [d.author_id for d in _docs()] == [MEMBER_ID]


def test_connect_documentation_renders_and_saves_for_the_product_owner(member_client):
	# product 1 is the member's own
	assert member_client.get('/portfolio/connect_documentation/1').status_code == 200
	response = member_client.post('/portfolio/connect_documentation/1', data={**FORM, 'author_id': str(MEMBER_ID)})
	assert response.status_code == 302 and response.headers['Location'].endswith('/portfolio/view/1')
	doc, = _docs()
	assert (doc.portfolio_id, doc.author_id) == (1, MEMBER_ID)
	assert db.session.get(Portfolio, 1).learning_site_url == FORM['url']


def test_connect_documentation_is_for_owner_and_admins(member_client):
	db.session.get(Portfolio, 1).creator_id = ADMIN_ID
	db.session.commit()
	assert member_client.get('/portfolio/connect_documentation/1').status_code == 403
	assert member_client.post('/portfolio/connect_documentation/1', data={**FORM, 'author_id': str(MEMBER_ID)}).status_code == 403
	assert _docs() == []


def test_connect_documentation_admin_and_missing_product(admin_client):
	assert admin_client.get('/portfolio/connect_documentation/999').status_code == 404
	assert admin_client.post('/portfolio/connect_documentation/1', data={**FORM, 'author_id': str(MEMBER_ID)}).status_code == 302
	assert [d.author_id for d in _docs()] == [MEMBER_ID]


def test_documentation_permission_rules():
	from SIMS_Portal import permissions
	from SIMS_Portal.models import User
	admin, member = db.session.get(User, ADMIN_ID), db.session.get(User, MEMBER_ID)
	assert permissions.can_set_documentation_author(member, member)
	assert not permissions.can_set_documentation_author(member, admin)
	assert not permissions.can_set_documentation_author(member, None)
	assert permissions.can_set_documentation_author(admin, member)
	assert not permissions.can_add_documentation(None)
