"""The member's notification settings page: how (and whether) to hear about each kind.

Choices are stored with set_preference / clear_preference (NotificationPreference):
one row for '*' (every kind) and one per kind the member set differently. A kind with no
row of its own follows the '*' choice, and with no '*' row, 'auto' (Slack, then email).
"""
from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from SIMS_Portal import db
from SIMS_Portal.models import Log, NotificationLog
from SIMS_Portal.notifications import (
	KIND_LABELS, MESSAGES, PREFERENCES, clear_preference, preferences_for, set_preference,
)

notification_settings = Blueprint('notification_settings', __name__)

CHOICE_LABELS = {
	'auto': 'Slack, or email if Slack fails',
	'slack': 'Slack only',
	'email': 'Email only',
	'none': 'Off',
}
FOLLOW_DEFAULT = ''  # a kind's "same as my default" choice
RECENT = 10


def _kinds():
	"""(kind, label, description) for every kind there is, in KIND_LABELS order."""
	kinds = [k for k in KIND_LABELS if k in MESSAGES] + sorted(k for k in MESSAGES if k not in KIND_LABELS)
	return [(k, *KIND_LABELS.get(k, (k.replace('_', ' ').capitalize(), ''))) for k in kinds]


def _page(status=200, errors=None):
	recent = (db.session.query(NotificationLog).filter(NotificationLog.user_id == current_user.id)
	          .order_by(NotificationLog.created_at.desc(), NotificationLog.id.desc()).limit(RECENT).all())
	return render_template(
		'notifications/settings.html', title='Notifications', kinds=_kinds(), prefs=preferences_for(current_user.id),
		choices=CHOICE_LABELS, follow_default=FOLLOW_DEFAULT, errors=errors or {}, recent=recent,
		kind_labels={k: label for k, label, _ in _kinds()},
		has_slack=bool(current_user.slack_id), email_ready=bool(current_app.config.get('MAIL_SERVER')),
	), status


@notification_settings.route('/profile/notifications')
@login_required
def manage():
	return _page()


@notification_settings.route('/profile/notifications', methods=['POST'])
@login_required
def save():
	default = request.form.get('pref-*', 'auto')
	errors = {}
	if default not in PREFERENCES:
		errors['*'] = 'Choose one of the options.'
	per_kind = {}
	for kind, _, _ in _kinds():
		value = request.form.get(f'pref-{kind}', FOLLOW_DEFAULT)
		if value != FOLLOW_DEFAULT and value not in PREFERENCES:
			errors[kind] = 'Choose one of the options.'
		per_kind[kind] = value
	if errors:
		return _page(400, errors=errors)

	set_preference(current_user.id, default, kind='*')
	for kind, value in per_kind.items():
		if value == FOLLOW_DEFAULT:
			clear_preference(current_user.id, kind)
		else:
			set_preference(current_user.id, value, kind=kind)
	db.session.add(Log(message=f'[INFO] User {current_user.id} updated their notification settings.', user_id=current_user.id))
	db.session.commit()
	flash('Notification settings saved.', 'success')
	return redirect(url_for('notification_settings.manage'))
