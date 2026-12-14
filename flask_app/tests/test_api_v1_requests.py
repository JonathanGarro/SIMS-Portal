"""/api/v1/requests: the access matrix for every persona the API suite uses, the status
write, and what each caller sees of the requester. Personas and fixtures come from
tests/test_api_v1.py (coordinator 50 coordinates emergency 1; emergency 2 is Removed)."""
import pytest

from SIMS_Portal import db
from SIMS_Portal.work_requests.models import WorkRequest
from tests.test_api_v1 import (  # noqa: F401  (fixtures)
	BAD_TOKEN, FORBIDDEN, NOT_FOUND, OK, PERSONAS, REMOVED_EMERGENCY_ID, UNAUTH, api_data, caller,
)

HIDDEN_ID = 40
NEW_ID = 41


@pytest.fixture
def requests_data(api_data):  # noqa: F811
	db.session.add_all([
		WorkRequest(id=HIDDEN_ID, emergency_id=REMOVED_EMERGENCY_ID, title='On a removed emergency', status='new'),
		WorkRequest(id=NEW_ID, emergency_id=1, title='Population map', status='new', requester_name='L. Demo',
			requester_email='l.demo-leakcheck@example.org'),
	])
	db.session.commit()
	return True


def _post(who, url, **kwargs):
	return who.client.post(url, headers={**who.headers, **kwargs.pop('headers', {})}, **kwargs)


READ = {
	'/api/v1/requests': {'anonymous': UNAUTH, 'token_write_only': FORBIDDEN, **BAD_TOKEN},
	'/api/v1/requests/1': {'anonymous': UNAUTH, 'token_write_only': FORBIDDEN, **BAD_TOKEN},
	f'/api/v1/requests/{HIDDEN_ID}': {
		**{p: NOT_FOUND for p in PERSONAS}, 'admin': OK, 'anonymous': UNAUTH, 'token_write_only': FORBIDDEN, **BAD_TOKEN,
	},
}


@pytest.mark.parametrize('persona', PERSONAS)
@pytest.mark.parametrize('url', list(READ))
def test_read_access_matrix(caller, requests_data, persona, url):  # noqa: F811
	response = caller(persona).get(url)
	expected = READ[url].get(persona, OK)
	assert response.status_code == expected, f'{persona} GET {url}: {response.get_data(as_text=True)[:300]}'
	if expected != OK:
		assert response.mimetype == 'application/problem+json'


# triaging a new request: the coordinator and an admin's session; never through a token
# that belongs to a plain member, and not through an admin's token (tokens carry no admin rights)
STATUS_WRITE = {
	'anonymous': UNAUTH, 'member': FORBIDDEN, 'coordinator': OK, 'admin': OK, 'token_read': FORBIDDEN,
	'token_contacts': FORBIDDEN, 'token_write_only': FORBIDDEN, 'token_read_write': FORBIDDEN,
	'token_admin_owner': FORBIDDEN, **BAD_TOKEN,
}


@pytest.mark.parametrize('persona', PERSONAS)
def test_status_write_matrix(caller, requests_data, persona):  # noqa: F811
	response = _post(caller(persona), f'/api/v1/requests/{NEW_ID}/status', json={'status': 'triaged'})
	assert response.status_code == STATUS_WRITE[persona], response.get_data(as_text=True)[:300]
	expected = 'triaged' if STATUS_WRITE[persona] == OK else 'new'
	db.session.expire_all()
	assert db.session.get(WorkRequest, NEW_ID).status == expected


def test_list_hides_removed_emergencies_and_filters(caller, requests_data):  # noqa: F811
	ids = {r['id'] for r in caller('member').get('/api/v1/requests').get_json()['data']}
	assert NEW_ID in ids and 1 in ids and HIDDEN_ID not in ids
	assert HIDDEN_ID in {r['id'] for r in caller('admin').get('/api/v1/requests').get_json()['data']}
	data = caller('member').get('/api/v1/requests?status=new').get_json()['data']
	assert {r['id'] for r in data} == {NEW_ID}
	data = caller('member').get('/api/v1/requests?assignee_id=2').get_json()['data']
	assert {r['id'] for r in data} == {1}
	assert caller('member').get('/api/v1/requests?status=bogus').status_code == 400
	body = caller('member').get('/api/v1/requests/1').get_json()['data']
	assert body['status'] == 'assigned' and body['assignees'][0]['id'] == 2 and body['emergency']['id'] == 1


def test_requester_email_only_for_coordinators_with_contacts(caller, requests_data):  # noqa: F811
	path = f'/api/v1/requests/{NEW_ID}'
	assert 'email' not in caller('member').get(path).get_json()['data']['requester']
	assert caller('coordinator').get(path).get_json()['data']['requester']['email'] == 'l.demo-leakcheck@example.org'
	assert 'email' not in caller('token_contacts').get(path).get_json()['data']['requester']  # a member, not a coordinator


def test_status_errors_are_problems(caller, requests_data):  # noqa: F811
	coord = caller('coordinator')
	response = _post(coord, f'/api/v1/requests/{NEW_ID}/status', json={'status': 'declined'})
	assert response.status_code == 422 and 'reason' in response.get_json()['errors']
	response = _post(coord, f'/api/v1/requests/{NEW_ID}/status', json={'status': 'delivered'})
	assert response.status_code == 422
	response = _post(coord, f'/api/v1/requests/{NEW_ID}/status', json={'status': 'in_progress'})
	assert response.status_code == 409 and response.get_json()['code'] == 'invalid_transition'
	assert _post(coord, f'/api/v1/requests/{NEW_ID}/status', data='x').status_code == 415
	ok = _post(coord, f'/api/v1/requests/{NEW_ID}/status', json={'status': 'declined', 'reason': 'Duplicate of #1'})
	assert ok.status_code == 200 and ok.get_json()['data']['status_reason'] == 'Duplicate of #1'
