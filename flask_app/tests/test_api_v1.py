"""/api/v1: who can see what (anonymous, member, coordinator, admin, tokens with and
without scopes, revoked and expired tokens), response shapes, pagination, errors,
CSRF, rate limits and the availability write."""
import re
from datetime import date, datetime, timedelta

import pytest

from SIMS_Portal import db
from SIMS_Portal.api import tokens as t
from SIMS_Portal.models import (
	Acronym, ApiToken, Assignment, Availability, Emergency, Portfolio, User,
)
from tests.conftest import _login
from tests.seed import ADMIN_ID, MEMBER_ID, NS_GO_ID

COORDINATOR_ID = 50
PENDING_ID = 51
REMOVED_EMERGENCY_ID = 2
CLOSED_EMERGENCY_ID = 3

# personal data planted in the fixture; none of it may reach an anonymous caller
SECRETS = {
	'member_email': 'member@example.org',
	'admin_email': 'admin@example.org',
	'coordinator_email': 'coord-leakcheck@example.org',
	'pending_email': 'pending-leakcheck@example.org',
	'acronym_submitter': 'acronym-leakcheck@example.org',
	'member_slack': 'UMEMBERLEAK',
	'coordinator_slack': 'UCOORDLEAK',
	'pending_slack': 'UPENDINGLEAK',
}


@pytest.fixture
def api_data(app):
	"""Extra rows on top of tests/seed.py: a coordinator, a pending account, a removed and a
	closed emergency, and products of every visibility."""
	password = db.session.get(User, MEMBER_ID).password
	member = db.session.get(User, MEMBER_ID)
	member.slack_id = SECRETS['member_slack']
	db.session.add_all([
		User(id=COORDINATOR_ID, firstname='Cora', lastname='Coordinator', email=SECRETS['coordinator_email'],
			password=password, status='Active', ns_id=NS_GO_ID, slack_id=SECRETS['coordinator_slack'], password_compliant=True),
		User(id=PENDING_ID, firstname='Penny', lastname='Pending', email=SECRETS['pending_email'],
			password=password, status='Pending', ns_id=NS_GO_ID, slack_id=SECRETS['pending_slack'], password_compliant=True),
		Emergency(id=REMOVED_EMERGENCY_ID, emergency_name='Hidden Quake', emergency_status='Removed',
			emergency_location_id=NS_GO_ID, emergency_type_id=1, slack_channel='CHIDDEN'),
		Emergency(id=CLOSED_EMERGENCY_ID, emergency_name='Old Storm', emergency_status='Closed',
			emergency_location_id=NS_GO_ID, emergency_type_id=1),
	])
	db.session.flush()
	db.session.add_all([
		Assignment(id=50, role='SIMS Remote Coordinator', assignment_status='Active', user_id=COORDINATOR_ID,
			emergency_id=1, start_date=date.today() - timedelta(days=3)),
		Assignment(id=51, role='Remote IM Support', assignment_status='Active', user_id=MEMBER_ID, emergency_id=REMOVED_EMERGENCY_ID),
		Assignment(id=52, role='Remote IM Support', assignment_status='Removed', user_id=MEMBER_ID, emergency_id=1),
		Portfolio(id=2, title='Hidden emergency map', type='Map', product_status='Approved', external=True,
			local_file='x.pdf', creator_id=MEMBER_ID, emergency_id=REMOVED_EMERGENCY_ID),
		Portfolio(id=3, title='Personal draft', type='Map', product_status='Personal', external=False,
			local_file='x.pdf', creator_id=MEMBER_ID, emergency_id=1),
		Portfolio(id=4, title='Awaiting review', type='Dashboard', product_status='Pending Approval', external=True,
			local_file='x.pdf', creator_id=MEMBER_ID, emergency_id=1),
		Portfolio(id=5, title='Deleted thing', type='Map', product_status='Removed', external=True,
			local_file='x.pdf', creator_id=MEMBER_ID, emergency_id=1),
		Portfolio(id=6, title='Public situation map', type='Map', product_status='Approved', external=True,
			local_file='x.pdf', creator_id=COORDINATOR_ID, emergency_id=1),
		Acronym(id=2, acronym_eng='UNAPP', def_eng='Not approved yet', added_by=MEMBER_ID,
			anonymous_submitter_email=SECRETS['acronym_submitter'], anonymous_submitter_name='Leak Check'),
	])
	db.session.commit()
	return True


def make_token(user_id, scopes=('read',), days=30):
	token, raw = t.create_token(db.session.get(User, user_id), 'test token', scopes, days)
	db.session.commit()
	return token, raw


def bearer(raw):
	return {'Authorization': f'Bearer {raw}'}


class Caller:
	"""A test client plus the headers one persona sends."""

	def __init__(self, client, headers=None):
		self.client = client
		self.headers = headers or {}

	def get(self, url, **kwargs):
		return self.client.get(url, headers={**self.headers, **kwargs.pop('headers', {})}, **kwargs)

	def put(self, url, **kwargs):
		return self.client.put(url, headers={**self.headers, **kwargs.pop('headers', {})}, **kwargs)


PERSONAS = ('anonymous', 'member', 'coordinator', 'admin', 'token_read', 'token_contacts', 'token_write_only',
	'token_read_write', 'token_admin_owner', 'token_revoked', 'token_expired', 'token_blocked_owner')


@pytest.fixture
def caller(app, api_data):
	def build(persona):
		client = app.test_client()
		if persona == 'anonymous':
			return Caller(client)
		if persona in ('member', 'coordinator', 'admin'):
			return Caller(_login(client, {'member': MEMBER_ID, 'coordinator': COORDINATOR_ID, 'admin': ADMIN_ID}[persona]))
		owner, scopes = MEMBER_ID, ('read',)
		if persona == 'token_contacts':
			scopes = ('read', 'contacts')
		elif persona == 'token_write_only':
			scopes = ('write',)
		elif persona == 'token_read_write':
			scopes = ('read', 'write')
		elif persona == 'token_admin_owner':
			owner, scopes = ADMIN_ID, ('read', 'contacts', 'write')
		elif persona == 'token_blocked_owner':
			owner = PENDING_ID
		token, raw = make_token(owner, scopes)
		if persona == 'token_revoked':
			t.revoke_token(token)
		elif persona == 'token_expired':
			token.expires_at = datetime.utcnow() - timedelta(seconds=1)
		db.session.commit()
		return Caller(client, bearer(raw))
	return build


# ---------- authz matrix ----------

OK, UNAUTH, FORBIDDEN, NOT_FOUND = 200, 401, 403, 404
BAD_TOKEN = {'token_revoked': UNAUTH, 'token_expired': UNAUTH, 'token_blocked_owner': UNAUTH}

# url -> expected status per persona (personas not listed: OK)
MATRIX = {
	'/api/v1/': {'token_write_only': FORBIDDEN, **BAD_TOKEN},
	'/api/v1/emergencies': {'token_write_only': FORBIDDEN, **BAD_TOKEN},
	'/api/v1/emergencies/1': {'token_write_only': FORBIDDEN, **BAD_TOKEN},
	f'/api/v1/emergencies/{REMOVED_EMERGENCY_ID}': {
		'anonymous': NOT_FOUND, 'member': NOT_FOUND, 'coordinator': NOT_FOUND, 'token_read': NOT_FOUND,
		'token_contacts': NOT_FOUND, 'token_read_write': NOT_FOUND, 'token_admin_owner': NOT_FOUND,
		'token_write_only': FORBIDDEN, **BAD_TOKEN,
	},
	'/api/v1/products': {'token_write_only': FORBIDDEN, **BAD_TOKEN},
	'/api/v1/products/6': {'token_write_only': FORBIDDEN, **BAD_TOKEN},
	'/api/v1/products/3': {'anonymous': NOT_FOUND, 'token_write_only': FORBIDDEN, **BAD_TOKEN},
	'/api/v1/members': {'anonymous': UNAUTH, 'token_write_only': FORBIDDEN, **BAD_TOKEN},
	f'/api/v1/members/{COORDINATOR_ID}': {'anonymous': UNAUTH, 'token_write_only': FORBIDDEN, **BAD_TOKEN},
	f'/api/v1/members/{PENDING_ID}': {
		**{p: NOT_FOUND for p in PERSONAS}, 'anonymous': UNAUTH, 'token_write_only': FORBIDDEN, **BAD_TOKEN,
	},
	'/api/v1/assignments': {'anonymous': UNAUTH, 'token_write_only': FORBIDDEN, **BAD_TOKEN},
	'/api/v1/assignments/1': {'anonymous': UNAUTH, 'token_write_only': FORBIDDEN, **BAD_TOKEN},
	'/api/v1/availability': {'anonymous': UNAUTH, 'token_write_only': FORBIDDEN, **BAD_TOKEN},
	'/api/v1/acronyms': {'token_write_only': FORBIDDEN, **BAD_TOKEN},
	'/api/v1/acronyms/2': {**{p: NOT_FOUND for p in PERSONAS}, 'token_write_only': FORBIDDEN, **BAD_TOKEN},
	'/api/v1/national-societies': {'token_write_only': FORBIDDEN, **BAD_TOKEN},
	'/api/v1/me': {'anonymous': UNAUTH, 'token_write_only': FORBIDDEN, **BAD_TOKEN},
	'/api/v1/openapi.json': {**BAD_TOKEN},
	'/api/v1/docs': {**BAD_TOKEN},
}


@pytest.mark.parametrize('persona', PERSONAS)
@pytest.mark.parametrize('url', list(MATRIX))
def test_read_access_matrix(caller, persona, url):
	response = caller(persona).get(url)
	expected = MATRIX[url].get(persona, OK)
	assert response.status_code == expected, f'{persona} GET {url}: {response.get_data(as_text=True)[:300]}'
	if expected != OK:
		assert response.mimetype == 'application/problem+json'
		body = response.get_json()
		assert body['status'] == expected and body['code'] and body['title']


AVAILABILITY_WRITE = {
	'anonymous': UNAUTH, 'member': OK, 'coordinator': OK, 'admin': OK, 'token_read': FORBIDDEN,
	'token_contacts': FORBIDDEN, 'token_write_only': OK, 'token_read_write': OK, 'token_admin_owner': OK,
	**BAD_TOKEN,
}


@pytest.mark.parametrize('persona', PERSONAS)
def test_availability_write_matrix(caller, persona):
	response = caller(persona).put('/api/v1/availability', json={'emergency_id': 1, 'week': 'this', 'days': ['Monday']})
	assert response.status_code == AVAILABILITY_WRITE[persona], response.get_data(as_text=True)[:300]


def test_insufficient_scope_names_the_scope(caller):
	response = caller('token_read').put('/api/v1/availability', json={'emergency_id': 1, 'days': []})
	assert response.status_code == 403
	assert response.get_json()['code'] == 'insufficient_scope'
	assert 'scope="write"' in response.headers['WWW-Authenticate']


@pytest.mark.parametrize('persona,code', [('token_revoked', 'invalid_token'), ('token_expired', 'invalid_token'), ('token_blocked_owner', 'invalid_token')])
def test_bad_tokens_are_refused_the_same_way(caller, persona, code):
	response = caller(persona).get('/api/v1/emergencies')
	assert response.status_code == 401
	assert response.get_json()['code'] == code
	assert 'error="invalid_token"' in response.headers['WWW-Authenticate']


@pytest.mark.parametrize('header', ['Bearer', 'Bearer ', 'Basic dXNlcjpwYXNz', 'Token abc', 'Bearer not-a-sims-token'])
def test_malformed_or_unknown_authorization_is_401(client, api_data, header):
	response = client.get('/api/v1/emergencies', headers={'Authorization': header})
	assert response.status_code == 401
	assert response.get_json()['code'] in ('invalid_request', 'invalid_token')


def test_a_bad_token_does_not_fall_back_to_the_session(app, api_data):
	client = _login(app.test_client(), MEMBER_ID)
	assert client.get('/api/v1/members').status_code == 200
	assert client.get('/api/v1/members', headers=bearer('sims_pat_wrong')).status_code == 401


def test_removed_owner_tokens_stop_working(app, api_data):
	_, raw = make_token(MEMBER_ID)
	client = app.test_client()
	assert client.get('/api/v1/me', headers=bearer(raw)).status_code == 200
	db.session.get(User, MEMBER_ID).status = 'Removed'
	db.session.commit()
	assert client.get('/api/v1/me', headers=bearer(raw)).status_code == 401


def test_token_use_is_recorded(app, api_data):
	token, raw = make_token(MEMBER_ID)
	assert token.last_used_at is None
	app.test_client().get('/api/v1/me', headers=bearer(raw))
	db.session.expire_all()
	assert db.session.get(ApiToken, token.id).last_used_at is not None


def test_admin_rights_never_come_through_a_token(caller):
	me = caller('token_admin_owner').get('/api/v1/me').get_json()['data']
	assert me['is_admin'] is True and me['auth'] == 'token'
	ids = {e['id'] for e in caller('token_admin_owner').get('/api/v1/emergencies?status=Removed').get_json()['data']}
	assert ids == set()
	ids = {e['id'] for e in caller('admin').get('/api/v1/emergencies?status=Removed').get_json()['data']}
	assert ids == {REMOVED_EMERGENCY_ID}


# ---------- no personal data for anonymous callers ----------

def _api_get_rules(app):
	return [r for r in app.url_map.iter_rules() if r.rule.startswith('/api/v1') and 'GET' in r.methods]


def _urls_for(rule, ids):
	if not rule.arguments:
		return [rule.rule]
	return [rule.build({arg: i for arg in rule.arguments}, append_unknown=False)[1] for i in ids]


def _assert_no_secrets(text, where, allowed=()):
	for name, value in SECRETS.items():
		if name not in allowed:
			assert value not in text, f'{where} leaked {name}'
	if not allowed:
		assert not re.search(r'[\w.+-]+@[\w-]+\.[\w.]+', text), f'{where} contains an email address'


QUERY_VARIANTS = ['', '?status=all', '?status=Removed', '?q=leakcheck', '?fields=email,slack_id,slack_channel', '?limit=200']


@pytest.fixture
def no_anonymous_limit(app):
	old = app.config.get('API_RATELIMIT_ANONYMOUS')
	app.config['API_RATELIMIT_ANONYMOUS'] = '100000 per minute'
	yield
	app.config['API_RATELIMIT_ANONYMOUS'] = old


def test_no_endpoint_leaks_personal_data_to_anonymous_callers(app, client, api_data, no_anonymous_limit):
	ids = (1, 2, 3, 4, 5, 6, MEMBER_ID, ADMIN_ID, COORDINATOR_ID, PENDING_ID)
	checked, statuses = 0, set()
	for rule in _api_get_rules(app):
		for url in _urls_for(rule, ids):
			for query in QUERY_VARIANTS:
				response = client.get(url + query)
				statuses.add(response.status_code)
				assert response.status_code in (200, 400, 401, 404), f'{url}{query}: {response.status_code}'
				text = response.get_data(as_text=True)
				if rule.endpoint in ('api_v1.docs', 'api_v1.openapi_spec'):
					assert not any(v in text for v in SECRETS.values()), url
					continue
				_assert_no_secrets(text, f'GET {url}{query}')
				assert 'slack_channel' not in text and 'activation_details' not in text, url
				checked += 1
	assert checked > 50 and {200, 401, 404} <= statuses


def test_tokens_without_contacts_scope_get_no_emails_or_slack_ids(caller):
	read_only = caller('token_read')
	for url in ['/api/v1/members?status=all&limit=200', f'/api/v1/members/{COORDINATOR_ID}', f'/api/v1/members/{ADMIN_ID}']:
		text = read_only.get(url).get_data(as_text=True)
		_assert_no_secrets(text, url, allowed=('member_email', 'member_slack'))
	# the member's own record still has their own contact details
	own = read_only.get(f'/api/v1/members/{MEMBER_ID}').get_json()['data']
	assert own['email'] == SECRETS['member_email'] and own['slack_id'] == SECRETS['member_slack']


def test_contacts_scope_and_sessions_see_what_the_profile_page_shows(caller):
	for persona in ('token_contacts', 'member'):
		who = caller(persona)
		detail = who.get(f'/api/v1/members/{COORDINATOR_ID}').get_json()['data']
		assert detail['email'] == SECRETS['coordinator_email']
		assert detail['slack_id'] == SECRETS['coordinator_slack']
		listing = who.get('/api/v1/members?limit=200').get_json()['data']
		coordinator = next(m for m in listing if m['id'] == COORDINATOR_ID)
		assert coordinator['slack_id'] == SECRETS['coordinator_slack']
		# never emails in a list
		assert all('email' not in m for m in listing)


def test_pending_accounts_are_never_listed(caller):
	for persona in ('member', 'admin', 'token_contacts'):
		ids = {m['id'] for m in caller(persona).get('/api/v1/members?status=all&limit=200').get_json()['data']}
		assert PENDING_ID not in ids and MEMBER_ID in ids
		assert SECRETS['pending_email'] not in caller(persona).get('/api/v1/members?status=all&q=Penny').get_data(as_text=True)


# ---------- what each viewer sees ----------

def _ids(response):
	assert response.status_code == 200, response.get_data(as_text=True)[:300]
	return {row['id'] for row in response.get_json()['data']}


def test_product_visibility_by_viewer(caller):
	assert _ids(caller('anonymous').get('/api/v1/products')) == {6}
	assert _ids(caller('member').get('/api/v1/products')) == {1, 3, 4, 6}
	assert _ids(caller('coordinator').get('/api/v1/products')) == {1, 3, 4, 6}
	assert _ids(caller('token_admin_owner').get('/api/v1/products')) == {1, 3, 4, 6}
	assert _ids(caller('admin').get('/api/v1/products')) == {1, 2, 3, 4, 6}
	assert _ids(caller('admin').get('/api/v1/products?status=Removed')) == {5}
	assert _ids(caller('member').get('/api/v1/products?status=Removed')) == set()


def test_anonymous_products_have_no_author_or_status(caller):
	product = caller('anonymous').get('/api/v1/products/6').get_json()['data']
	assert product['visibility'] == 'public'
	assert 'creator' not in product and 'status' not in product
	member_view = caller('member').get('/api/v1/products/6').get_json()['data']
	assert member_view['creator'] == {'id': COORDINATOR_ID, 'name': 'Cora Coordinator'}


def test_anonymous_cannot_filter_products_by_author_or_status(caller):
	assert caller('anonymous').get(f'/api/v1/products?creator_id={MEMBER_ID}').status_code == 401
	assert caller('anonymous').get('/api/v1/products?status=Personal').status_code == 401


def test_product_filters(caller):
	member = caller('member')
	assert _ids(member.get('/api/v1/products?visibility=public')) == {6}
	assert _ids(member.get('/api/v1/products?visibility=pending')) == {4}
	assert _ids(member.get('/api/v1/products?visibility=members')) == {1, 3}
	assert _ids(member.get('/api/v1/products?type=Dashboard')) == {4}
	assert _ids(member.get(f'/api/v1/products?creator_id={COORDINATOR_ID}')) == {6}
	assert _ids(member.get('/api/v1/products?q=situation')) == {6}
	assert _ids(member.get('/api/v1/emergencies/1/products')) == {1, 3, 4, 6}
	assert _ids(caller('anonymous').get('/api/v1/emergencies/1/products')) == {6}
	assert member.get(f'/api/v1/emergencies/{REMOVED_EMERGENCY_ID}/products').status_code == 404
	assert member.get('/api/v1/products?visibility=everyone').status_code == 400


def test_emergency_fields_by_viewer(caller):
	public = caller('anonymous').get('/api/v1/emergencies/1').get_json()['data']
	assert public['name'] == 'Test Flood' and public['country'] == {'name': 'Testland', 'iso3': 'TST'}
	assert public['glide'] == 'FL-2026-000001-TST' and public['type'] == 'Flood'
	assert not {'slack_channel', 'activation_details', 'github_repo', 'url'} & set(public)
	member = caller('member').get('/api/v1/emergencies/1').get_json()['data']
	assert member['slack_channel'] == 'C000000' and member['activation_details'] == 'details'


def test_emergency_filters(caller):
	anon = caller('anonymous')
	assert _ids(anon.get('/api/v1/emergencies')) == {1, CLOSED_EMERGENCY_ID}
	assert _ids(anon.get('/api/v1/emergencies?status=Active')) == {1}
	assert _ids(anon.get('/api/v1/emergencies?status=Removed')) == set()
	assert _ids(anon.get('/api/v1/emergencies?iso3=tst')) == {1, CLOSED_EMERGENCY_ID}
	assert _ids(anon.get('/api/v1/emergencies?go_id=1')) == {1}
	assert _ids(anon.get('/api/v1/emergencies?q=storm')) == {CLOSED_EMERGENCY_ID}
	assert anon.get('/api/v1/emergencies?status=Bogus').status_code == 400


def test_assignments_hide_removed_ones(caller):
	assert _ids(caller('member').get('/api/v1/assignments')) == {1, 50}
	assert _ids(caller('admin').get('/api/v1/assignments')) == {1, 50, 51}
	assert _ids(caller('admin').get('/api/v1/assignments?status=Removed')) == {52}
	assert caller('member').get('/api/v1/assignments/51').status_code == 404
	assert caller('member').get('/api/v1/assignments/52').status_code == 404
	assert _ids(caller('member').get(f'/api/v1/assignments?member_id={COORDINATOR_ID}')) == {50}
	assert _ids(caller('member').get('/api/v1/assignments?current=true')) == {1, 50}


def test_member_filters(caller):
	member = caller('member')
	assert _ids(member.get('/api/v1/members?skill=QGIS')) == {MEMBER_ID}
	assert _ids(member.get('/api/v1/members?language=English')) == {MEMBER_ID}
	assert _ids(member.get('/api/v1/members?q=cora')) == {COORDINATOR_ID}
	assert _ids(member.get(f'/api/v1/members?ns={NS_GO_ID}')) == {ADMIN_ID, MEMBER_ID, COORDINATOR_ID}
	assert _ids(member.get('/api/v1/members?deployed=true')) == {MEMBER_ID, COORDINATOR_ID}


def test_acronyms_are_public_but_only_approved_and_without_submitter(caller):
	data = caller('anonymous').get('/api/v1/acronyms').get_json()['data']
	assert {a['id'] for a in data} == {1}
	assert data[0]['acronym']['en'] == 'TST'
	assert 'anonymous_submitter_email' not in str(data)


# ---------- collections: pagination, fields, updated_since, ETag ----------

@pytest.fixture
def many_acronyms(app, api_data):
	db.session.add_all([Acronym(id=100 + i, acronym_eng=f'PG{i}', def_eng='Paging', added_by=MEMBER_ID, approved_by=ADMIN_ID) for i in range(7)])
	db.session.commit()


def test_cursor_pagination_walks_every_record_once(client, many_acronyms):
	seen, cursor, pages = [], None, 0
	while True:
		response = client.get('/api/v1/acronyms', query_string={'limit': 3, **({'cursor': cursor} if cursor else {})})
		body = response.get_json()
		assert body['count'] == 8
		seen += [a['id'] for a in body['data']]
		pages += 1
		cursor = body['next_cursor']
		if not cursor:
			break
	assert seen == sorted(seen) and len(seen) == len(set(seen)) == 8 and pages == 3


def test_descending_order_and_cursor_keep_their_direction(client, many_acronyms):
	first = client.get('/api/v1/acronyms?limit=2&order=desc').get_json()
	assert [a['id'] for a in first['data']] == [106, 105]
	second = client.get('/api/v1/acronyms', query_string={'limit': 2, 'cursor': first['next_cursor']}).get_json()
	assert [a['id'] for a in second['data']] == [104, 103]


@pytest.mark.parametrize('query,parameter', [
	('limit=0', 'limit'), ('limit=201', 'limit'), ('limit=ten', 'limit'), ('order=sideways', 'order'),
	('updated_since=yesterday', 'updated_since'),
])
def test_bad_query_parameters_are_400_problems(client, api_data, query, parameter):
	response = client.get(f'/api/v1/acronyms?{query}')
	assert response.status_code == 400
	assert response.mimetype == 'application/problem+json'
	assert response.get_json()['parameter'] == parameter


@pytest.mark.parametrize('cursor', ['garbage', 'eyJhZnRlciI6IngifQ', 'e30'])
def test_bad_cursors_are_400(client, api_data, cursor):
	response = client.get(f'/api/v1/acronyms?cursor={cursor}')
	assert response.status_code == 400 and response.get_json()['code'] == 'invalid_cursor'


def test_fields_selects_fields_and_keeps_id(client, api_data):
	data = client.get('/api/v1/emergencies?fields=name').get_json()['data']
	assert data and all(set(row) == {'id', 'name'} for row in data)


def test_updated_since(client, api_data):
	db.session.get(Emergency, CLOSED_EMERGENCY_ID).updated_at = datetime(2030, 1, 2)
	db.session.commit()
	assert _ids(client.get('/api/v1/emergencies?updated_since=2030-01-01')) == {CLOSED_EMERGENCY_ID}
	assert _ids(client.get('/api/v1/emergencies?updated_since=2030-01-01T00:00:00%2B05:00')) == {CLOSED_EMERGENCY_ID}
	assert _ids(client.get('/api/v1/emergencies?updated_since=2031-01-01T00:00:00Z')) == set()


def test_etag_and_conditional_get(client, api_data):
	first = client.get('/api/v1/emergencies')
	assert first.headers.get('ETag')
	assert 'Authorization' in first.headers['Vary'] and 'Cookie' in first.headers['Vary']
	again = client.get('/api/v1/emergencies', headers={'If-None-Match': first.headers['ETag']})
	assert again.status_code == 304


# ---------- errors ----------

def test_unknown_api_urls_and_methods_are_json_problems(client):
	missing = client.get('/api/v1/does-not-exist')
	assert missing.status_code == 404 and missing.mimetype == 'application/problem+json'
	wrong_method = client.delete('/api/v1/emergencies')
	assert wrong_method.status_code == 405 and wrong_method.mimetype == 'application/problem+json'
	assert 'GET' in wrong_method.headers['Allow']
	# the rest of the site keeps its HTML error pages
	assert client.get('/does-not-exist').mimetype == 'text/html'


def test_record_not_found_is_404_problem(caller):
	response = caller('member').get('/api/v1/emergencies/999999')
	assert response.status_code == 404 and response.get_json()['code'] == 'not_found'


# ---------- availability ----------

def test_reporting_availability_saves_it_where_the_pages_read_it(caller):
	response = caller('member').put('/api/v1/availability', json={'emergency_id': 1, 'week': 'next', 'days': ['Wednesday', 'Monday']})
	assert response.status_code == 200, response.get_data(as_text=True)
	data = response.get_json()['data']
	assert data['days'] == ['Monday', 'Wednesday'] and data['week'] == 'next' and re.match(r'^\d{4}-W\d{2}$', data['week_key'])
	today = datetime.today()
	rows = db.session.query(Availability).filter(Availability.user_id == MEMBER_ID, Availability.emergency_id == 1,
		Availability.timeframe == f'{today.year}-{today.isocalendar()[1] + 1}').all()
	assert len(rows) == 1 and 'Monday, ' in rows[0].dates and 'Wednesday, ' in rows[0].dates

	listed = caller('coordinator').get('/api/v1/availability?week=next&emergency_id=1').get_json()['data']
	assert [(a['member']['id'], a['days']) for a in listed] == [(MEMBER_ID, ['Monday', 'Wednesday'])]
	assert caller('coordinator').get('/api/v1/availability?week=this&emergency_id=1').get_json()['data'] == []

	# reporting again replaces it
	caller('member').put('/api/v1/availability', json={'emergency_id': 1, 'week': 'next', 'days': []})
	assert db.session.query(Availability).filter(Availability.user_id == MEMBER_ID, Availability.emergency_id == 1,
		Availability.timeframe == f'{today.year}-{today.isocalendar()[1] + 1}').count() == 1


def test_availability_only_for_open_visible_emergencies(caller):
	member = caller('member')
	closed = member.put('/api/v1/availability', json={'emergency_id': CLOSED_EMERGENCY_ID, 'days': ['Monday']})
	assert closed.status_code == 403 and closed.get_json()['code'] == 'emergency_closed'
	assert member.put('/api/v1/availability', json={'emergency_id': REMOVED_EMERGENCY_ID, 'days': ['Monday']}).status_code == 404
	assert member.put('/api/v1/availability', json={'emergency_id': 999999, 'days': ['Monday']}).status_code == 404


@pytest.mark.parametrize('body,field', [
	({'days': ['Monday']}, 'emergency_id'),
	({'emergency_id': '1', 'days': ['Monday']}, 'emergency_id'),
	({'emergency_id': 1, 'days': 'Monday'}, 'days'),
	({'emergency_id': 1, 'days': ['Funday']}, 'days'),
	({'emergency_id': 1, 'week': 'last', 'days': []}, 'week'),
])
def test_availability_validation(caller, body, field):
	response = caller('member').put('/api/v1/availability', json=body)
	assert response.status_code == 422
	assert field in response.get_json()['errors']


def test_availability_needs_json(caller):
	response = caller('member').put('/api/v1/availability', data='emergency_id=1&days=Monday',
		headers={'Content-Type': 'application/x-www-form-urlencoded'})
	assert response.status_code == 415


# ---------- CSRF ----------

@pytest.fixture
def csrf_on(app):
	app.config['WTF_CSRF_ENABLED'] = True
	yield
	app.config['WTF_CSRF_ENABLED'] = False


def _csrf_token(client):
	html = client.get('/api/v1/docs').get_data(as_text=True)
	return re.search(r'<meta name="csrf-token" content="([^"]+)"', html).group(1)


def test_session_writes_need_the_csrf_header(app, api_data, csrf_on):
	client = _login(app.test_client(), MEMBER_ID)
	body = {'emergency_id': 1, 'days': ['Monday']}
	refused = client.put('/api/v1/availability', json=body)
	assert refused.status_code == 403 and refused.get_json()['code'] == 'csrf_failed'
	assert client.put('/api/v1/availability', json=body, headers={'X-CSRFToken': 'forged'}).status_code == 403
	ok = client.put('/api/v1/availability', json=body, headers={'X-CSRFToken': _csrf_token(client)})
	assert ok.status_code == 200, ok.get_data(as_text=True)


def test_token_writes_need_no_csrf(app, api_data, csrf_on):
	_, raw = make_token(MEMBER_ID, ('read', 'write'))
	response = app.test_client().put('/api/v1/availability', json={'emergency_id': 1, 'days': ['Monday']}, headers=bearer(raw))
	assert response.status_code == 200


def test_session_reads_need_no_csrf(app, api_data, csrf_on):
	assert _login(app.test_client(), MEMBER_ID).get('/api/v1/members').status_code == 200


# ---------- rate limits ----------

@pytest.fixture
def tight_limits(app):
	old = {k: app.config.get(k) for k in ('API_RATELIMIT_ANONYMOUS', 'API_RATELIMIT_AUTHENTICATED', 'API_RATELIMIT_FAILED_AUTH')}
	app.config.update(API_RATELIMIT_ANONYMOUS='3 per minute', API_RATELIMIT_AUTHENTICATED='5 per minute', API_RATELIMIT_FAILED_AUTH='2 per minute')
	yield
	app.config.update(old)


def test_anonymous_rate_limit(client, api_data, tight_limits):
	statuses = [client.get('/api/v1/emergencies').status_code for _ in range(4)]
	assert statuses == [200, 200, 200, 429]
	limited = client.get('/api/v1/emergencies')
	assert limited.mimetype == 'application/problem+json' and limited.get_json()['code'] == 'rate_limited'


def test_tokens_have_their_own_higher_limit(app, api_data, tight_limits):
	_, raw = make_token(MEMBER_ID)
	client = app.test_client()
	statuses = [client.get('/api/v1/emergencies', headers=bearer(raw)).status_code for _ in range(6)]
	assert statuses == [200] * 5 + [429]
	# another caller (anonymous, same IP) is counted separately
	assert client.get('/api/v1/emergencies').status_code == 200


def test_failed_authentication_is_limited_per_ip(app, api_data, tight_limits):
	client = app.test_client()
	statuses = [client.get('/api/v1/emergencies', headers=bearer(f'sims_pat_guess{i}')).status_code for i in range(3)]
	assert statuses == [401, 401, 429]


def test_anonymous_401s_do_not_count_as_failed_authentication(client, api_data, tight_limits):
	assert [client.get('/api/v1/members').status_code for _ in range(3)] == [401, 401, 401]


# ---------- old endpoints ----------

@pytest.mark.parametrize('url,successor,persona', [
	('/api/emergencies', '/api/v1/emergencies', 'client'),
	('/api/portfolio?emergency_id=1', '/api/v1/products', 'client'),
	('/acronyms/api/search?search_term=TST', '/api/v1/acronyms', 'client'),
	('/api/users', '/api/v1/members', 'admin_client'),
])
def test_old_endpoints_still_work_and_say_they_are_deprecated(request, url, successor, persona):
	response = request.getfixturevalue(persona).get(url)
	assert response.status_code == 200
	assert response.headers['Deprecation'].startswith('@')
	assert response.headers['Sunset'].endswith('GMT')
	assert f'{successor}>; rel="successor-version"' in response.headers['Link']
	assert response.mimetype == 'application/json'


def test_other_pages_are_not_marked_deprecated(client):
	assert 'Deprecation' not in client.get('/api/v1/emergencies').headers
	assert 'Deprecation' not in client.get('/about').headers
