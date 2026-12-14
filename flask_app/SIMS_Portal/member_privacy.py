"""What signed-out visitors (and search engines) may see of a member, and erasing a member.

* A removed member is gone: their profile page and photo are 404 for everyone but admins.
* A private or pending member is hidden from signed-out visitors: no profile page (login
  first), no photo, no listing on the role profile pages.
* `flask erase-member <id>` wipes a member's personal details for good (see erase_member).
"""
import secrets

from flask_login import current_user

HIDDEN_STATUSES = ('Removed', 'Pending')


def viewer_is_admin(viewer=None):
	viewer = viewer if viewer is not None else current_user
	return bool(getattr(viewer, 'is_authenticated', False) and getattr(viewer, 'is_admin', False))


def viewer_is_signed_in(viewer=None):
	viewer = viewer if viewer is not None else current_user
	return bool(getattr(viewer, 'is_authenticated', False))


def photo_is_hidden(key, viewer=None):
	"""True when the upload `key` is a member photo this viewer may not see."""
	from SIMS_Portal import db
	from SIMS_Portal.models import User
	if not key or not key.startswith('pictures/'):
		return False
	owners = db.session.query(User.status, User.private_profile).filter(User.image_file == key).all()
	if not owners:
		return False
	if viewer_is_admin(viewer):
		return False
	if all(status == 'Removed' for status, _ in owners):
		return True
	if viewer_is_signed_in(viewer):
		return False
	return all(private or status in HIDDEN_STATUSES for status, private in owners)


# personal fields cleared by erase_member (assignments and products stay, under "Former member")
ERASED_FIELDS = ('birthday', 'molnix_id', 'job_title', 'unit', 'bio', 'roles', 'slack_id', 'github', 'linked_in',
	'messaging_number_country_code', 'messaging_number', 'coordinates', 'time_zone', 'place_label')


def erase_member(user, delete_upload):
	"""Wipe a member's personal details for good. Their assignments and products stay as
	records of the work, credited to "Former member". `delete_upload(key)` deletes a file
	from the upload bucket (the photo). Returns a list of what was done. The caller commits."""
	from SIMS_Portal import bcrypt
	done = []
	photo = user.image_file
	if photo and photo != 'default.png':
		delete_upload(photo)
		done.append('deleted photo file')
	user.image_file = 'default.png'
	for field in ERASED_FIELDS:
		setattr(user, field, None)
	done.append('cleared ' + ', '.join(ERASED_FIELDS))
	for relation in ('skills', 'profiles', 'languages', 'badges', 'working_groups'):
		if getattr(user, relation):
			setattr(user, relation, [])
			done.append(f'removed {relation}')
	user.firstname, user.lastname = 'Former', 'member'
	user.email = f'erased-member-{user.id}@invalid.invalid'
	user.password = bcrypt.generate_password_hash(secrets.token_urlsafe(32)).decode('utf-8')
	user.is_admin = False
	user.private_profile = True
	user.status = 'Removed'
	done.append('name set to "Former member", email and password replaced, status Removed, profile private')
	return done
