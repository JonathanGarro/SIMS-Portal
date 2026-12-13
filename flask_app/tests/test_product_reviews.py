"""Fair product reviews: reasons, history, notifications behind a flag, resubmission and waiting times."""
from datetime import date, datetime, timedelta

import pytest

from SIMS_Portal import db
from SIMS_Portal.models import Assignment, Log, NotificationLog, Portfolio, ProductReviewEvent, User
from SIMS_Portal.portal_admin.inbox import admin_inbox
from SIMS_Portal.portfolios.reviews import (
	ReviewConflict, ReviewError, ReviewNotAllowed, decide_product_review, resubmit_product_review, review_waiting_since,
)
from tests.conftest import _login
from tests.seed import ADMIN_ID, MEMBER_ID

COORD_ID = 60
OTHER_ID = 61
PENDING_ID = 90


@pytest.fixture
def review_data():
	db.session.add_all([
		User(id=COORD_ID, firstname='K.', lastname='Example', email='k@example.org', status='Active', is_admin=False, password='x', password_compliant=True),
		User(id=OTHER_ID, firstname='L.', lastname='Demo', email='l@example.org', status='Active', is_admin=False, password='x', password_compliant=True),
	])
	db.session.flush()
	db.session.add(Assignment(id=60, role='SIMS Remote Coordinator', start_date=date.today() - timedelta(days=3),
	                          end_date=date.today() + timedelta(days=30), remote=True, assignment_status='Active',
	                          user_id=COORD_ID, emergency_id=1))
	db.session.add(Portfolio(id=PENDING_ID, title='Cyclone Ilse shelter map', type='Map', format='PDF', local_file='x.pdf',
	                         image_file='PDF.png', description='Shelters', creator_id=MEMBER_ID, emergency_id=1,
	                         product_status='Pending Approval', external=True, collaborator_ids=str(OTHER_ID),
	                         created_at=datetime.utcnow() - timedelta(days=3)))
	db.session.commit()


@pytest.fixture
def notify_on(app, monkeypatch):
	monkeypatch.setitem(app.config, 'NOTIFY_PRODUCT_DECISIONS', True)


def _product():
	db.session.expire_all()
	return db.session.get(Portfolio, PENDING_ID)


def _kinds(user_id):
	db.session.expire_all()
	return [n.kind for n in db.session.query(NotificationLog).filter_by(user_id=user_id).order_by(NotificationLog.id)]


# ---------- the service ----------

def test_approve_records_reviewer_time_outcome_and_wait(review_data):
	coordinator = db.session.get(User, COORD_ID)
	event = decide_product_review(_product(), coordinator, 'approved')
	product = _product()
	assert product.product_status == 'Approved' and product.approver_id == COORD_ID
	assert (event.action, event.actor_id, event.reason, event.via) == ('approved', COORD_ID, None, 'web')
	assert 3 * 86400 - 60 <= event.waited_seconds <= 3 * 86400 + 60
	assert db.session.query(Log).filter(Log.message.like(f'%approved product {PENDING_ID}%')).count() == 1


def test_reject_needs_a_reason_and_other_needs_a_note(review_data):
	coordinator = db.session.get(User, COORD_ID)
	with pytest.raises(ReviewError):
		decide_product_review(_product(), coordinator, 'rejected')
	with pytest.raises(ReviewError):
		decide_product_review(_product(), coordinator, 'rejected', reason='made-up')
	with pytest.raises(ReviewError):
		decide_product_review(_product(), coordinator, 'rejected', reason='other', note='  ')
	assert _product().product_status == 'Pending Approval'

	event = decide_product_review(_product(), coordinator, 'rejected', reason='personal_data', note='Page 2 shows names.')
	product = _product()
	assert product.product_status == 'Personal'
	assert product.approver_message == 'Shows personal or sensitive data: Page 2 shows names.'
	assert (event.reason, event.note) == ('personal_data', 'Page 2 shows names.')


def test_only_coordinators_and_admins_decide(review_data):
	with pytest.raises(ReviewNotAllowed):
		decide_product_review(_product(), db.session.get(User, MEMBER_ID), 'approved')
	assert _product().product_status == 'Pending Approval'
	decide_product_review(_product(), db.session.get(User, ADMIN_ID), 'approved', via='slack')
	assert db.session.query(ProductReviewEvent).filter_by(product_id=PENDING_ID).one().via == 'slack'


def test_a_second_decision_is_a_conflict(review_data):
	decide_product_review(_product(), db.session.get(User, COORD_ID), 'approved')
	with pytest.raises(ReviewConflict):
		decide_product_review(_product(), db.session.get(User, ADMIN_ID), 'rejected', reason='duplicate')
	assert _product().product_status == 'Approved'


def test_nobody_is_told_while_the_flag_is_off(app, review_data):
	assert app.config['NOTIFY_PRODUCT_DECISIONS'] is False
	decide_product_review(_product(), db.session.get(User, COORD_ID), 'approved')
	assert _kinds(MEMBER_ID) == [] and _kinds(OTHER_ID) == []


def test_with_the_flag_the_uploader_and_collaborators_hear_of_approval(review_data, notify_on):
	decide_product_review(_product(), db.session.get(User, COORD_ID), 'approved')
	assert _kinds(MEMBER_ID) == ['product_approved']
	assert _kinds(OTHER_ID) == ['product_approved']
	assert _kinds(COORD_ID) == []


def test_with_the_flag_only_the_uploader_hears_the_reason(review_data, notify_on):
	decide_product_review(_product(), db.session.get(User, COORD_ID), 'rejected', reason='not_final')
	assert _kinds(MEMBER_ID) == ['product_rejected'] and _kinds(OTHER_ID) == []


def test_rejection_message_carries_the_reason():
	from SIMS_Portal.notifications import MESSAGES
	user = User(firstname='Max')
	msg = MESSAGES['product_rejected'](user, title='Map', product_id=5, reviewer_name='K. Example', reason='Draft or not yet final', note='Add the date')
	assert 'Reason: Draft or not yet final' in msg.text and 'Add the date' in msg.text and '/portfolio/view/5' in msg.text


def test_resubmission_restarts_the_wait_and_asks_coordinators(review_data, notify_on):
	decide_product_review(_product(), db.session.get(User, COORD_ID), 'rejected', reason='corrections')
	with pytest.raises(ReviewNotAllowed):
		resubmit_product_review(_product(), db.session.get(User, OTHER_ID))
	event = resubmit_product_review(_product(), db.session.get(User, MEMBER_ID), note='Fixed the logos.')
	product = _product()
	assert (event.action, event.note) == ('resubmitted', 'Fixed the logos.')
	assert product.product_status == 'Pending Approval' and product.external
	assert product.approver_id is None and product.approver_message is None
	assert datetime.utcnow() - review_waiting_since(product) < timedelta(minutes=1)
	assert 'product_review_requested' in _kinds(COORD_ID)
	with pytest.raises(ReviewConflict):
		resubmit_product_review(_product(), db.session.get(User, MEMBER_ID))


# ---------- the pages ----------

def test_review_page_shows_waiting_time_and_reasons(app, review_data):
	coordinator = _login(app.test_client(), COORD_ID)
	page = coordinator.get('/portfolio/review/1').get_data(as_text=True)
	assert 'Cyclone Ilse shelter map' in page
	assert 'Waiting 3 days' in page
	assert 'name="reason" value="personal_data"' in page


def test_reject_without_a_reason_asks_for_one(admin_client, review_data):
	response = admin_client.post(f'/portfolio/reject/{PENDING_ID}/1')
	assert response.status_code == 200
	assert 'name="reason"' in response.get_data(as_text=True)
	assert _product().product_status == 'Pending Approval'

	response = admin_client.post(f'/portfolio/reject/{PENDING_ID}/1', data={'reason': 'other'})
	assert response.status_code == 400
	assert _product().product_status == 'Pending Approval'

	response = admin_client.post(f'/portfolio/reject/{PENDING_ID}/1', data={'reason': 'audience', 'note': 'Internal only'})
	assert response.status_code == 302
	assert _product().product_status == 'Personal'


def test_approve_route_uses_the_service(admin_client, review_data):
	assert admin_client.post(f'/portfolio/approve/{PENDING_ID}/1').status_code == 302
	assert db.session.query(ProductReviewEvent).filter_by(product_id=PENDING_ID, action='approved').count() == 1


def test_members_cannot_review(member_client, review_data):
	assert member_client.post(f'/portfolio/approve/{PENDING_ID}/1').status_code == 403
	assert member_client.post(f'/portfolio/reject/{PENDING_ID}/1', data={'reason': 'audience'}).status_code == 403
	assert _product().product_status == 'Pending Approval'


def test_uploader_sees_the_reason_and_resubmits(member_client, review_data):
	decide_product_review(_product(), db.session.get(User, COORD_ID), 'rejected', reason='not_final', note='Add a date')
	page = member_client.get(f'/portfolio/view/{PENDING_ID}').get_data(as_text=True)
	assert 'Kept members only.' in page and 'Draft or not yet final' in page and 'Add a date' in page
	assert f'/portfolio/resubmit/{PENDING_ID}' in page
	response = member_client.post(f'/portfolio/resubmit/{PENDING_ID}', data={'note': 'Added the date'})
	assert response.status_code == 302
	assert _product().product_status == 'Pending Approval'


def test_other_members_cannot_resubmit_or_see_history(app, review_data):
	decide_product_review(_product(), db.session.get(User, COORD_ID), 'rejected', reason='not_final')
	other = _login(app.test_client(), OTHER_ID)
	page = other.get(f'/portfolio/view/{PENDING_ID}').get_data(as_text=True)
	assert 'Draft or not yet final' not in page and '/portfolio/resubmit/' not in page
	assert other.post(f'/portfolio/resubmit/{PENDING_ID}').status_code == 403
	assert _product().product_status == 'Personal'


def test_admin_inbox_counts_overdue_reviews_from_the_latest_request(review_data):
	products = next(q for q in admin_inbox() if q['key'] == 'products')
	assert products['count'] == 1 and products['overdue'] == 1
	assert 'waiting over 48 h' in products['items'][0]['sub']
	_product().review_requested_at = datetime.utcnow() - timedelta(hours=1)
	db.session.commit()
	products = next(q for q in admin_inbox() if q['key'] == 'products')
	assert products['overdue'] == 0 and products['age'] == '1 h'


def test_emergency_page_shows_the_oldest_wait(app, review_data):
	coordinator = _login(app.test_client(), COORD_ID)
	page = coordinator.get('/emergency/1').get_data(as_text=True)
	assert 'oldest waiting 3 days' in page
