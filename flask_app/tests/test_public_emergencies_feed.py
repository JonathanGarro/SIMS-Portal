"""The public /api/emergencies feed carries only what the public site shows."""


def test_feed_still_lists_emergencies(client):
	rows = client.get('/api/emergencies').get_json()
	assert [r['emergency_name'] for r in rows] == ['Test Flood']
	assert rows[0]['glide'] == 'FL-2026-000001-TST'
	assert rows[0]['iso3']


def test_feed_leaves_out_slack_channel_and_activation_details(client):
	row = client.get('/api/emergencies').get_json()[0]
	assert 'slack_channel' not in row
	assert 'activation_details' not in row
	body = client.get('/api/emergencies').get_data(as_text=True)
	assert 'C000000' not in body
