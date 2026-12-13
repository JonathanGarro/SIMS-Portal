"""The member's API tokens page (/profile/api-tokens): create, show once, revoke."""
import re
from datetime import datetime, timedelta

import pytest

from SIMS_Portal import db
from SIMS_Portal.api import tokens as t
from SIMS_Portal.models import ApiToken, Log, User
from tests.conftest import _login
from tests.seed import ADMIN_ID, MEMBER_ID

TOKEN_RE = re.compile(r'sims_pat_[A-Za-z0-9_-]{40,}')


def _create(client, **form):
	data = {'name': 'Power BI', 'scopes': ['read'], 'expires_in_days': '90', **form}
	return client.post('/profile/api-tokens', data=data)


def test_page_needs_a_login(client):
	response = client.get('/profile/api-tokens')
	assert response.status_code == 302 and '/login' in response.headers['Location']
	assert client.post('/profile/api-tokens', data={'name': 'x'}).status_code == 302


def test_member_sees_the_page(member_client):
	response = member_client.get('/profile/api-tokens')
	assert response.status_code == 200
	html = response.get_data(as_text=True)
	assert 'Create a token' in html and 'No tokens yet.' in html


def test_creating_a_token_shows_it_once_and_stores_only_its_hash(app, member_client):
	response = _create(member_client, scopes=['read', 'contacts'])
	assert response.status_code == 201
	raw = TOKEN_RE.search(response.get_data(as_text=True)).group(0)

	token = db.session.query(ApiToken).filter(ApiToken.user_id == MEMBER_ID).one()
	assert token.token_hash == t.hash_token(raw) and raw not in (token.token_hash, token.token_prefix, token.scopes, token.name)
	assert raw.startswith(token.token_prefix)
	assert token.scope_list == ['read', 'contacts']
	assert timedelta(days=89) < token.expires_at - datetime.utcnow() <= timedelta(days=90)
	assert 'no-store' in response.headers['Cache-Control'].split(', ')

	# the token works against the API, and the page never shows it again
	assert app.test_client().get('/api/v1/me', headers={'Authorization': f'Bearer {raw}'}).get_json()['data']['id'] == MEMBER_ID
	assert raw not in member_client.get('/profile/api-tokens').get_data(as_text=True)
	assert db.session.query(Log).filter(Log.message.like(f'%created API token {token.id}%')).count() == 1


@pytest.mark.parametrize('form,field', [
	({'name': ''}, 'Give the token a name'),
	({'name': 'x' * 101}, 'at most 100'),
	({'scopes': []}, 'at least one permission'),
	({'scopes': ['admin']}, 'at least one permission'),
	({'expires_in_days': '3650'}, 'when the token expires'),
	({'expires_in_days': 'never'}, 'when the token expires'),
])
def test_invalid_forms_create_nothing(member_client, form, field):
	response = _create(member_client, **form)
	assert response.status_code == 400 and field in response.get_data(as_text=True)
	assert db.session.query(ApiToken).count() == 0


def test_contacts_without_read_is_dropped(member_client):
	_create(member_client, scopes=['contacts', 'write'])
	assert db.session.query(ApiToken).one().scope_list == ['write']


def test_at_most_ten_active_tokens(member_client):
	member = db.session.get(User, MEMBER_ID)
	for i in range(t.MAX_ACTIVE_TOKENS):
		t.create_token(member, f'token {i}', ['read'])
	db.session.commit()
	response = _create(member_client)
	assert response.status_code == 400 and 'Revoke one' in response.get_data(as_text=True)
	assert db.session.query(ApiToken).count() == t.MAX_ACTIVE_TOKENS


def test_revoking_your_token(app, member_client):
	token, raw = t.create_token(db.session.get(User, MEMBER_ID), 'script', ['read'])
	db.session.commit()
	response = member_client.post(f'/profile/api-tokens/{token.id}/revoke')
	assert response.status_code == 302
	db.session.expire_all()
	assert db.session.get(ApiToken, token.id).revoked_at is not None
	assert app.test_client().get('/api/v1/me', headers={'Authorization': f'Bearer {raw}'}).status_code == 401
	assert 'Revoked' in member_client.get('/profile/api-tokens').get_data(as_text=True)


def test_cannot_revoke_someone_elses_token(app):
	token, raw = t.create_token(db.session.get(User, ADMIN_ID), 'admin script', ['read'])
	db.session.commit()
	member = _login(app.test_client(), MEMBER_ID)
	assert member.post(f'/profile/api-tokens/{token.id}/revoke').status_code == 404
	db.session.expire_all()
	assert db.session.get(ApiToken, token.id).revoked_at is None


def test_revoke_is_post_only(member_client):
	token, _ = t.create_token(db.session.get(User, MEMBER_ID), 'script', ['read'])
	db.session.commit()
	assert member_client.get(f'/profile/api-tokens/{token.id}/revoke').status_code == 405


def test_forms_need_csrf(app, member_client):
	app.config['WTF_CSRF_ENABLED'] = True
	try:
		assert _create(member_client).status_code == 400
		html = member_client.get('/profile/api-tokens').get_data(as_text=True)
		assert 'name="csrf_token"' in html
	finally:
		app.config['WTF_CSRF_ENABLED'] = False
	assert db.session.query(ApiToken).count() == 0


def test_profile_edit_links_to_the_tokens_page(member_client):
	assert '/profile/api-tokens' in member_client.get('/profile_edit').get_data(as_text=True)


def test_footer_links_to_the_api_docs(client):
	assert '/api/v1/docs' in client.get('/about').get_data(as_text=True)
