"""What signed-out visitors and search engines can see of private and removed members,
and `flask erase-member`."""
import pytest

from SIMS_Portal import db
from SIMS_Portal.models import Assignment, Badge, Profile, Skill, User, user_profile
from tests.conftest import _login
from tests.seed import ADMIN_ID, MEMBER_ID

PHOTO = 'pictures/someone-abc.jpg'


def _member(status='Active', private=False):
	user = db.session.get(User, MEMBER_ID)
	user.status, user.private_profile, user.image_file = status, private, PHOTO
	db.session.commit()
	return user


def _photo(client, monkeypatch):
	"""Status of /uploads/<photo> with S3 stubbed: 200 means it would be served."""
	class Obj:
		content_type = 'image/jpeg'

		def download_fileobj(self, stream):
			stream.write(b'jpeg')

	class S3:
		def Object(self, bucket, key):
			return Obj()
	monkeypatch.setattr('SIMS_Portal.main.routes.boto3.resource', lambda *_: S3())
	return client.get(f'/uploads/{PHOTO}').status_code


# --- profile page ----------------------------------------------------------------

def test_removed_member_profile_is_gone_for_visitors_and_members(client):
	_member(status='Removed')
	assert client.get(f'/profile/view/{MEMBER_ID}').status_code == 404
	_login(client, MEMBER_ID)  # even the member themselves
	assert client.get(f'/profile/view/{MEMBER_ID}').status_code == 404


def test_admins_still_see_removed_profiles(admin_client):
	_member(status='Removed')
	assert admin_client.get(f'/profile/view/{MEMBER_ID}').status_code == 200


def test_private_profile_still_needs_a_login(client):
	_member(private=True)
	response = client.get(f'/profile/view/{MEMBER_ID}')
	assert response.status_code == 302 and '/login' in response.headers['Location']


# --- photo -------------------------------------------------------------------------

@pytest.mark.parametrize('status,private,signed_in,ok', [
	('Active', False, False, True),     # public member: anyone
	('Active', True, False, False),     # private: not for visitors
	('Active', True, True, True),       # private: members yes
	('Pending', False, False, False),   # not approved yet: not for visitors
	('Removed', False, True, False),    # removed: nobody but admins
])
def test_member_photo_visibility(client, monkeypatch, status, private, signed_in, ok):
	_member(status=status, private=private)
	if signed_in:
		_login(client, ADMIN_ID)
		db.session.get(User, ADMIN_ID).is_admin = False
		db.session.commit()
	assert (_photo(client, monkeypatch) == 200) is ok


def test_admins_see_removed_members_photos(admin_client, monkeypatch):
	_member(status='Removed')
	assert _photo(admin_client, monkeypatch) == 200


def test_other_uploads_are_unaffected(client, monkeypatch):
	_member(private=True)
	monkeypatch.setattr('SIMS_Portal.main.routes.boto3.resource', lambda *_: (_ for _ in ()).throw(RuntimeError('fetched')))
	with pytest.raises(RuntimeError, match='fetched'):  # not blocked: it goes on to S3
		client.get('/uploads/badges/Example.png')


# --- role profile pages -------------------------------------------------------------

def _on_role_page(status='Active', private=False):
	user = _member(status=status, private=private)
	user.firstname, user.lastname = 'Rolepage', 'Person'
	db.session.add(Profile(id=50, name='SIMS Remote Coordinator', image='Simsco'))
	db.session.flush()
	db.session.execute(user_profile.insert().values(user_id=MEMBER_ID, profile_id=50, tier=3))
	db.session.commit()


@pytest.mark.parametrize('status,private,visitor_sees,member_sees', [
	('Active', False, True, True),
	('Active', True, False, True),
	('Removed', False, False, False),
	('Pending', False, False, False),
])
def test_role_profile_page_lists_only_visible_members(client, status, private, visitor_sees, member_sees):
	_on_role_page(status=status, private=private)
	assert ('Rolepage Person' in client.get('/role_profile/simsco').get_data(as_text=True)) is visitor_sees
	_login(client, ADMIN_ID)
	assert ('Rolepage Person' in client.get('/role_profile/simsco').get_data(as_text=True)) is member_sees


# --- erase-member ---------------------------------------------------------------------

def _rich_member():
	user = _member()
	user.bio, user.job_title, user.linked_in, user.slack_id = 'Bio text', 'Analyst', 'https://linkedin.example/x', 'U123'
	user.skills = [db.session.get(Skill, 1)]
	user.profiles = [db.session.get(Profile, 1)]
	db.session.add(Badge(id=77, name='Test Badge'))
	db.session.flush()
	user.badges = [db.session.get(Badge, 77)]
	db.session.commit()
	return user


def test_erase_member_dry_run_changes_nothing(app, monkeypatch):
	_rich_member()
	calls = []
	monkeypatch.setattr('boto3.client', lambda *_a, **_k: type('C', (), {'delete_object': lambda self, **kw: calls.append(kw)})())
	result = app.test_cli_runner().invoke(args=['erase-member', str(MEMBER_ID)])
	assert result.exit_code == 0 and 'Dry run' in result.output
	db.session.expire_all()
	user = db.session.get(User, MEMBER_ID)
	assert user.bio == 'Bio text' and user.image_file == PHOTO and calls == []


def test_erase_member_wipes_personal_details_and_keeps_the_records(app, monkeypatch):
	_rich_member()
	calls = []
	monkeypatch.setattr('boto3.client', lambda *_a, **_k: type('C', (), {'delete_object': lambda self, **kw: calls.append(kw)})())
	assignments_before = Assignment.query.filter_by(user_id=MEMBER_ID).count()
	result = app.test_cli_runner().invoke(args=['erase-member', str(MEMBER_ID), '--yes'])
	assert result.exit_code == 0, result.output
	assert calls == [{'Bucket': app.config['UPLOAD_BUCKET'], 'Key': PHOTO}]
	db.session.expire_all()
	user = db.session.get(User, MEMBER_ID)
	assert (user.firstname, user.lastname) == ('Former', 'member')
	assert user.email == f'erased-member-{MEMBER_ID}@invalid.invalid'
	assert user.bio is None and user.job_title is None and user.linked_in is None and user.slack_id is None
	assert user.image_file == 'default.png' and user.status == 'Removed' and user.private_profile
	assert user.skills == [] and user.profiles == [] and user.badges == []
	assert Assignment.query.filter_by(user_id=MEMBER_ID).count() == assignments_before  # records stay
	assert f'Erased user {MEMBER_ID}' in result.output


def test_erase_member_unknown_id(app):
	result = app.test_cli_runner().invoke(args=['erase-member', '999999', '--yes'])
	assert result.exit_code != 0 and 'No user' in result.output


# --- erasing from the profile (2.0) ------------------------------------------------------

def _erase(client, user_id, confirm='erase'):
	from flask import g
	g.pop('csrf_token', None)
	return client.post(f'/user/erase/{user_id}', data={'confirm': confirm})


def test_members_can_erase_themselves(client, app, monkeypatch):
	monkeypatch.setitem(app.config, 'WTF_CSRF_ENABLED', False)
	_rich_member()
	_login(client, MEMBER_ID)
	response = _erase(client, MEMBER_ID)
	assert response.status_code == 302 and '/logout' in response.headers['Location']
	db.session.expire_all()
	user = db.session.get(User, MEMBER_ID)
	assert (user.firstname, user.lastname, user.status, user.bio) == ('Former', 'member', 'Removed', None)


def test_erase_needs_the_typed_confirmation(client, app, monkeypatch):
	monkeypatch.setitem(app.config, 'WTF_CSRF_ENABLED', False)
	_rich_member()
	_login(client, MEMBER_ID)
	_erase(client, MEMBER_ID, confirm='yes')
	db.session.expire_all()
	assert db.session.get(User, MEMBER_ID).bio == 'Bio text'


def test_admins_can_erase_others_but_members_cannot(client, app, monkeypatch):
	monkeypatch.setitem(app.config, 'WTF_CSRF_ENABLED', False)
	_rich_member()
	_login(client, ADMIN_ID)
	db.session.get(User, ADMIN_ID).is_admin = False  # a plain member first
	db.session.commit()
	assert _erase(client, MEMBER_ID).status_code == 403
	db.session.expire_all()
	assert db.session.get(User, MEMBER_ID).bio == 'Bio text'
	db.session.get(User, ADMIN_ID).is_admin = True
	db.session.commit()
	assert _erase(client, MEMBER_ID).status_code == 302
	db.session.expire_all()
	assert db.session.get(User, MEMBER_ID).lastname == 'member'


def test_erase_actions_appear_on_the_right_profiles(client):
	_member()
	_login(client, MEMBER_ID)
	own = client.get(f'/profile/view/{MEMBER_ID}').get_data(as_text=True)
	assert 'Delete and erase my details' in own and f'/user/erase/{MEMBER_ID}' in own
	_login(client, ADMIN_ID)
	other = client.get(f'/profile/view/{MEMBER_ID}').get_data(as_text=True)
	assert 'Erase member permanently' in other and f'/user/erase/{MEMBER_ID}' in other


def test_profile_leaves_out_special_edition_badges(member_client):
	user = db.session.get(User, MEMBER_ID)
	db.session.add_all([Badge(id=81, name='Everyday Badge'), Badge(id=82, name='Special Badge', limited_edition=True)])
	db.session.flush()
	user.badges = [db.session.get(Badge, 81), db.session.get(Badge, 82)]
	db.session.commit()
	html = member_client.get(f'/profile/view/{MEMBER_ID}').get_data(as_text=True)
	assert 'Everyday Badge' in html and 'Special Badge' not in html
