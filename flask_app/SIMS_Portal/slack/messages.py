"""
Notification kinds added with the Slack front door. Like the others (notifications/__init__.py)
each returns a subject and Slack-formatted text, which is what email gets; Slack gets the
Block Kit version from ``blocks.for_notification`` when the app's interactivity is set up.
"""
from datetime import date

from SIMS_Portal import db
from SIMS_Portal.notifications import Message, message
from SIMS_Portal.slack import portal_url
from SIMS_Portal.slack.blocks import days_label, esc, week_label


@message('member_registered')
def _member_registered(user, member_id, member_name, ns_name=None):
	where = f' ({esc(ns_name)})' if ns_name else ''
	url = portal_url('portal_admin.admin_approve_members')
	return Message(
		f'New SIMS Portal registration: {member_name}',
		f'{esc(member_name)}{where} has registered for the SIMS Portal and is waiting for an administrator to approve the account. '
		f'<{url}|Review pending members.>',
	)


@message('availability_request')
def _availability_request(user, week_start, emergency_ids, this_week_days=None):
	from SIMS_Portal.models import Emergency
	monday = date.fromisoformat(week_start)
	emergencies = db.session.query(Emergency).filter(Emergency.id.in_(emergency_ids)).order_by(Emergency.emergency_name).all()
	lines = [f'Hi {esc(user.firstname)}, when can you support next week ({week_label(monday)})?']
	for e in emergencies:
		url = portal_url('availability.report_availability_next_week', disaster_id=e.id)
		lines.append(f'• <{url}|Report availability for {esc(e.emergency_name)}>')
	if this_week_days:
		lines.append(f'This week you said: {days_label(this_week_days)}.')
	return Message(f'Your availability for {week_label(monday)}', '\n'.join(lines))


@message('product_review_decided')
def _product_review_decided(user, product_id, title, approved, reviewer_name, reason=None):
	url = portal_url('portfolios.view_portfolio', id=product_id)
	if approved:
		text = f'Good news: {esc(reviewer_name)} approved <{url}|{esc(title)}> for public sharing. It now shows on the public portfolio.'
		return Message(f'{title} is now public', text)
	text = (f'{esc(reviewer_name)} did not approve <{url}|{esc(title)}> for public sharing. Reason: {esc(reason or "none given")}\n'
	        'It is still visible to members. You can delete it and upload a corrected version, or ask the coordinator about it.')
	return Message(f'{title} was not approved for public sharing', text)


def notify_admins_of_registration(member):
	"""DM every active admin about a new registration (with an Approve button when Slack allows)."""
	from flask import current_app

	from SIMS_Portal.notifications import notify
	from SIMS_Portal.permissions import admin_contacts
	try:
		ns = member.national_society.ns_name if member.national_society else None
		for admin in admin_contacts():
			notify(admin, 'member_registered', idempotency_key=f'member_registered:{member.id}:{admin.id}',
			       member_id=member.id, member_name=f'{member.firstname} {member.lastname}', ns_name=ns)
	except Exception:
		db.session.rollback()
		current_app.logger.exception(f'Could not tell the admins about registration {member.id}')
