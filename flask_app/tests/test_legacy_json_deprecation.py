"""The remaining ad hoc JSON feeds that /api/v1 replaces say so in their headers."""
from tests.seed import MEMBER_ID


def test_user_json_points_at_the_member_endpoint(member_client):
	response = member_client.get(f'/users/{MEMBER_ID}')
	assert response.status_code == 200 and response.get_json()['id'] == MEMBER_ID
	assert response.headers['Deprecation'].startswith('@')
	assert f'/api/v1/members/{MEMBER_ID}>; rel="successor-version"' in response.headers['Link']


def test_active_emergencies_points_at_the_filtered_list(client):
	response = client.get('/get_active_emergencies')
	assert response.status_code == 200
	assert '/api/v1/emergencies?status=Active>; rel="successor-version"' in response.headers['Link']


def test_internal_feeds_are_not_marked(member_client):
	for url in ('/search/palette.json', '/data/response_history.json', '/data/member_locations.json'):
		assert 'Deprecation' not in member_client.get(url).headers, url
