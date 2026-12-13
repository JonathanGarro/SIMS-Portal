"""
Deterministic, invented data for the browser tests. Nobody here is a real person: names
follow the fictional set in docs/v2/07-build-contract.md (K. Example, L. Demo, ...), the
countries are made up, and every email is on example.org. IDs are fixed so tests can link
straight to a record.
"""
from datetime import date, datetime, timedelta

from sqlalchemy import text

from SIMS_Portal import bcrypt, db
from SIMS_Portal.models import (
	Acronym, Assignment, Availability, Emergency, EmergencyType, Language, Log,
	NationalSociety, Portfolio, Profile, Review, Skill, User,
)

PASSWORD = 'e2e-password-123'

ADMIN = {'id': 1, 'email': 'admin@example.org', 'name': 'Kim Example'}
MEMBER = {'id': 2, 'email': 'member@example.org', 'name': 'Lee Demo'}
COORDINATOR = {'id': 3, 'email': 'coordinator@example.org', 'name': 'Mo Placeholder'}

EM_CYCLONE = 1   # active, coordinator + member deployed, products in every state
EM_FLOOD = 2     # active, nobody from the seed users on it
EM_QUAKE = 3     # closed
EM_DROUGHT = 4   # closed, older
EM_REMOVED = 5   # removed: must never show to non-admins

PRODUCT_PUBLIC = 1
PRODUCT_PENDING = 2
PRODUCT_MEMBERS = 3


def seed_database():
	today = date.today()
	now = datetime.utcnow()
	password = bcrypt.generate_password_hash(PASSWORD).decode('utf-8')

	db.session.add_all([
		NationalSociety(id=1, ns_name='Fictionland Red Cross', country_name='Fictionland', ns_go_id=101, iso2='FL', iso3='FCL'),
		NationalSociety(id=2, ns_name='Examplestan Red Crescent', country_name='Examplestan', ns_go_id=102, iso2='EX', iso3='EXS'),
		NationalSociety(id=3, ns_name='Placeholdia Red Cross', country_name='Placeholdia', ns_go_id=103, iso2='PH', iso3='PHD'),
		Profile(id=1, name='Information Management Coordinator', image='simsco.png'),
		Profile(id=2, name='Geospatial', image='geo.png'),
		Skill(id=1, name='QGIS', category='Geospatial'),
		Skill(id=2, name='Kobo', category='Data collection'),
		Skill(id=3, name='Power BI', category='Visualisation'),
		Language(id=1, name='English'),
		Language(id=2, name='French'),
		Language(id=3, name='Arabic'),
		EmergencyType(id=1, emergency_type_go_id=1, emergency_type_name='Cyclone'),
		EmergencyType(id=2, emergency_type_go_id=2, emergency_type_name='Flood'),
		EmergencyType(id=3, emergency_type_go_id=3, emergency_type_name='Earthquake'),
		EmergencyType(id=4, emergency_type_go_id=4, emergency_type_name='Drought'),
	])
	db.session.flush()

	def person(uid, first, last, email, **kw):
		defaults = dict(
			status='Active', is_admin=False, ns_id=101, password=password, password_compliant=True,
			coordinates='[0, 0]', time_zone='Europe/London', place_label='Exampleton',
		)
		defaults.update(kw)
		return User(id=uid, firstname=first, lastname=last, email=email, **defaults)

	admin = person(ADMIN['id'], 'Kim', 'Example', ADMIN['email'], is_admin=True, job_title='Portal administrator', bio='Looks after the portal.')
	member = person(MEMBER['id'], 'Lee', 'Demo', MEMBER['email'], job_title='Information analyst', bio='Maps and dashboards.', ns_id=102)
	coordinator = person(COORDINATOR['id'], 'Mo', 'Placeholder', COORDINATOR['email'], job_title='IM coordinator', bio='Coordinates remote teams.', ns_id=103)
	extras = [
		person(4, 'Tal', 'Sample', 'tal.sample@example.org', job_title='GIS officer'),
		person(5, 'Noor', 'Fixture', 'noor.fixture@example.org', job_title='Data officer', ns_id=102),
		person(6, 'Ari', 'Mock', 'ari.mock@example.org', job_title='Designer', ns_id=103),
		person(7, 'Sam', 'Stub', 'sam.stub@example.org', job_title='Analyst', status='Inactive'),
		person(8, 'Pat', 'Pending', 'pat.pending@example.org', job_title='Volunteer', status='Pending', password_compliant=False),
	]
	db.session.add_all([admin, member, coordinator, *extras])
	for u, skills, langs in (
		(member, [1, 3], [1, 2]), (coordinator, [1, 2], [1, 3]), (extras[0], [1], [1]),
		(extras[1], [2], [2]), (extras[2], [3], [1, 3]),
	):
		u.skills.extend(db.session.get(Skill, s) for s in skills)
		u.languages.extend(db.session.get(Language, lang) for lang in langs)
	coordinator.profiles.append(db.session.get(Profile, 1))
	member.profiles.append(db.session.get(Profile, 2))
	db.session.flush()

	def emergency(eid, name, status, type_id, ns, days_ago, glide):
		return Emergency(
			id=eid, emergency_name=name, emergency_status=status, emergency_type_id=type_id,
			emergency_location_id=ns, emergency_go_id=9000 + eid, emergency_glide=glide,
			activation_details=f'Remote IM support for {name}.', slack_channel=f'C00000000{eid}',
			created_at=now - timedelta(days=days_ago),
		)

	db.session.add_all([
		emergency(EM_CYCLONE, 'Cyclone Ilse 2026', 'Active', 1, 101, 12, 'TC-2026-000001-FCL'),
		emergency(EM_FLOOD, 'Examplestan Floods 2026', 'Active', 2, 102, 30, 'FL-2026-000002-EXS'),
		emergency(EM_QUAKE, 'Placeholdia Earthquake 2025', 'Closed', 3, 103, 400, 'EQ-2025-000003-PHD'),
		emergency(EM_DROUGHT, 'Fictionland Drought 2024', 'Closed', 4, 101, 800, 'DR-2024-000004-FCL'),
		emergency(EM_REMOVED, 'Removed Test Emergency', 'Removed', 2, 101, 5, None),
	])
	db.session.flush()

	def assignment(aid, user, em, role, start, end, status='Active'):
		return Assignment(
			id=aid, user_id=user, emergency_id=em, role=role, remote=True, assignment_status=status,
			start_date=today + timedelta(days=start), end_date=today + timedelta(days=end),
			assignment_details='Remote support.',
		)

	db.session.add_all([
		assignment(1, COORDINATOR['id'], EM_CYCLONE, 'SIMS Remote Coordinator', -10, 20),
		assignment(2, MEMBER['id'], EM_CYCLONE, 'Information Analyst', -7, 14),
		assignment(3, 4, EM_CYCLONE, 'Mapping and Visualization Officer', -5, 10),
		assignment(4, 5, EM_FLOOD, 'Information Management Coordinator', -20, 5),
		assignment(5, MEMBER['id'], EM_QUAKE, 'Remote IM Support', -400, -380),
		assignment(6, 6, EM_DROUGHT, 'Remote IM Support', -800, -790),
	])
	db.session.flush()

	def product(pid, title, ptype, status, creator, em, aid, days_ago, external=False):
		return Portfolio(
			id=pid, title=title, type=ptype, format='PDF', description=f'{title}: an invented product for tests.',
			product_status=status, external=external, local_file='e2e.pdf', image_file='default.png',
			creator_id=creator, emergency_id=em, assignment_id=aid, created_at=now - timedelta(days=days_ago),
		)

	db.session.add_all([
		product(PRODUCT_PUBLIC, 'Cyclone Ilse situation map', 'Map', 'Approved', MEMBER['id'], EM_CYCLONE, 2, 3, external=True),
		product(PRODUCT_PENDING, 'Cyclone Ilse shelter dashboard', 'Dashboard', 'Pending Approval', MEMBER['id'], EM_CYCLONE, 2, 2, external=True),
		product(PRODUCT_MEMBERS, 'Cyclone Ilse 3W working draft', 'Infographic', 'Personal', 4, EM_CYCLONE, 3, 1),
		product(4, 'Earthquake damage overview', 'Map', 'Approved', MEMBER['id'], EM_QUAKE, 5, 390, external=True),
		product(5, 'Drought food security brief', 'Assessment', 'Approved', 6, EM_DROUGHT, 6, 795, external=True),
	])
	db.session.add_all([
		Availability(id=1, user_id=MEMBER['id'], emergency_id=EM_CYCLONE, timeframe=str(today - timedelta(days=today.weekday())), dates='[]'),
		Review(id=1, category='Coordination', type='Challenge', title='Handover notes arrived late', description='Invented review item.', status='Open', emergency_id=EM_CYCLONE),
		Acronym(id=1, acronym_eng='FACT', def_eng='Field Assessment and Coordination Team', expl_eng='Invented acronym entry.', added_by=MEMBER['id'], associated_ns=101),
		Log(id=1, message='[INFO] Seeded the e2e database.', user_id=ADMIN['id']),
	])
	db.session.commit()

	for table in db.metadata.sorted_tables:
		if 'id' in table.c and table.c.id.primary_key:
			db.session.execute(text(
				f"SELECT setval(pg_get_serial_sequence('\"{table.name}\"', 'id'), "
				f"COALESCE((SELECT MAX(id) FROM \"{table.name}\"), 0) + 1, false)"
			))
	db.session.commit()
