"""The notification settings page: per-kind on/off and channel, stored as preferences."""
from SIMS_Portal import db
from SIMS_Portal.models import NotificationPreference
from SIMS_Portal.notifications import KIND_LABELS, MESSAGES, preferred_channel
from tests.seed import ADMIN_ID, MEMBER_ID


def _prefs(user_id=MEMBER_ID):
	db.session.expire_all()
	return {p.kind: p.channel for p in db.session.query(NotificationPreference).filter_by(user_id=user_id)}


def test_every_kind_has_a_label():
	assert set(MESSAGES) == set(KIND_LABELS)


def test_page_lists_every_kind(member_client):
	page = member_client.get('/profile/notifications').get_data(as_text=True)
	for kind in MESSAGES:
		assert f'name="pref-{kind}"' in page
	assert 'name="pref-*"' in page


def test_visitors_are_sent_to_sign_in(client):
	assert client.get('/profile/notifications').status_code == 302


def test_account_menu_links_to_it(member_client):
	assert '/profile/notifications' in member_client.get('/dashboard').get_data(as_text=True)


def test_saving_stores_default_and_overrides(member_client):
	form = {'pref-*': 'slack', 'pref-product_approved': 'none', 'pref-product_rejected': 'email'}
	assert member_client.post('/profile/notifications', data=form).status_code == 302
	assert _prefs() == {'*': 'slack', 'product_approved': 'none', 'product_rejected': 'email'}
	assert preferred_channel(MEMBER_ID, 'product_approved') == 'none'
	assert preferred_channel(MEMBER_ID, 'product_uploaded') == 'slack'

	# back to "same as default" removes the override
	assert member_client.post('/profile/notifications', data={'pref-*': 'auto'}).status_code == 302
	assert _prefs() == {'*': 'auto'}
	assert _prefs(ADMIN_ID) == {}


def test_bad_values_are_refused(member_client):
	response = member_client.post('/profile/notifications', data={'pref-*': 'pigeon'})
	assert response.status_code == 400
	assert member_client.post('/profile/notifications', data={'pref-*': 'auto', 'pref-product_approved': 'fax'}).status_code == 400
	assert _prefs() == {}
