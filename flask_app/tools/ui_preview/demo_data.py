"""
Demo data for the UI preview server: the test suite's seed (one linked row of every
model) plus enough extra emergencies, members, alerts and products that pages look
like a real, busy Portal. Everything is fictional.
"""
from datetime import date, datetime, timedelta

from SIMS_Portal import bcrypt, db
from SIMS_Portal.models import (
	Alert, Assignment, Badge, Emergency, Language, NationalSociety, Portfolio, Skill, User,
)
from tests.seed import TEST_PASSWORD, seed_database

COUNTRIES = [
	('Kenya Red Cross', 'Kenya', 'KE', 'KEN'),
	('Philippine Red Cross', 'Philippines', 'PH', 'PHL'),
	('Peruvian Red Cross', 'Peru', 'PE', 'PER'),
	('Nepal Red Cross Society', 'Nepal', 'NP', 'NPL'),
	('Turkish Red Crescent', 'Turkey', 'TR', 'TUR'),
	('Bangladesh Red Crescent', 'Bangladesh', 'BD', 'BGD'),
]

MEMBERS = [
	('Amara', 'Okafor', 'GIS Officer'), ('Bilal', 'Haddad', 'Data Analyst'),
	('Chen', 'Wei', 'IM Coordinator'), ('Dana', 'Kovacs', 'Web Developer'),
	('Esperanza', 'Ruiz', 'Graphic Designer'), ('Farid', 'Rahman', 'Database Manager'),
	('Grace', 'Mwangi', 'Assessment Officer'), ('Hiro', 'Tanaka', 'Cartographer'),
]

ROLES = ['Information Management Coordinator', 'Remote IM Supporter', 'SIMS Remote Coordinator', 'GIS Officer']
ALERT_ROLES = [
	('Information Management Coordinator', True), ('Humanitarian Information Analysis Officer', True),
	('Assessment Coordinator', False), ('Logistics Officer', False), ('Health Coordinator', False),
	('GIS Officer', True),
]


def seed_demo_data():
	seed_database()
	today = date.today()
	now = datetime.utcnow()
	password = bcrypt.generate_password_hash(TEST_PASSWORD).decode('utf-8')

	societies = []
	for i, (ns_name, country, iso2, iso3) in enumerate(COUNTRIES, start=100):
		ns = NationalSociety(id=i, ns_name=ns_name, country_name=country, ns_go_id=i, iso2=iso2, iso3=iso3)
		societies.append(ns)
	db.session.add_all(societies)
	db.session.flush()

	emergencies = []
	for i, ns in enumerate(societies[:4], start=100):
		kind = ['Floods', 'Typhoon', 'Earthquake', 'Cholera Outbreak'][i - 100]
		emergencies.append(Emergency(
			id=i, emergency_name=f'{ns.country_name} {kind} 2026', emergency_status='Active',
			emergency_glide=f'XX-2026-{i:06d}-{ns.iso3}', emergency_go_id=7000 + i,
			emergency_location_id=ns.ns_go_id, activation_details='Demo response for the UI preview.',
			emergency_type_id=1,
		))
	db.session.add_all(emergencies)
	db.session.flush()

	members = []
	for i, (first, last, job) in enumerate(MEMBERS, start=100):
		members.append(User(
			id=i, firstname=first, lastname=last, email=f'{first.lower()}@example.org', password=password,
			status='Active', is_admin=False, ns_id=societies[i % len(societies)].ns_go_id, job_title=job,
			bio=f'{first} is a demo member of the SIMS network.', password_compliant=True,
			coordinates=f'[{-30 + (i % 7) * 12}, {-60 + (i % 5) * 30}]', time_zone='UTC', place_label='Demo City',
		))
	db.session.add_all(members)
	db.session.flush()

	assignment_id = 100
	for n, member in enumerate(members):
		emergency = emergencies[n % len(emergencies)]
		db.session.add(Assignment(
			id=assignment_id, role=ROLES[n % len(ROLES)], start_date=today - timedelta(days=3 + n),
			end_date=today + timedelta(days=10 + n), remote=True, assignment_details='Demo assignment.',
			assignment_status='Active', user_id=member.id, emergency_id=emergency.id,
		))
		assignment_id += 1
	db.session.flush()

	for n, (role, im) in enumerate(ALERT_ROLES, start=100):
		ns = societies[n % len(societies)]
		db.session.add(Alert(
			id=n, molnix_id=n, alert_record_created_at=now - timedelta(days=n - 100), event=emergencies[n % 4].emergency_name,
			role_profile=role, molnix_status='0', alert_status='Open', opens=now - timedelta(days=n - 100),
			start=now + timedelta(days=7), end_time=now + timedelta(days=60), im_filter=im,
			sectors='Information Management' if im else 'Health', iso3=ns.iso3, country_name=ns.country_name,
			disaster_type_name='Flood', disaster_go_id=7000 + n, ifrc_severity_level_display=['Yellow', 'Orange', 'Red'][n % 3],
			scope='Regional' if n % 2 else 'Global', alert_id=24000 + n, region_id=1,
		))

	for n, member in enumerate(members[:6], start=100):
		db.session.add(Portfolio(
			id=n, title=f'{emergencies[n % 4].emergency_name} {["Situation Map", "Dashboard", "Infographic"][n % 3]}',
			type=['Map', 'Dashboard', 'Infographic'][n % 3], format='PDF', description='A demo product for the UI preview.',
			product_status='Approved', external=True, local_file='test.pdf', image_file='PDF.png',
			creator_id=member.id, assignment_id=100 + (n - 100), emergency_id=emergencies[n % 4].id,
		))

	skills = [('ArcGIS Pro', 'Geospatial'), ('Kobo Toolbox', 'Data Collection'), ('Power BI', 'Visualization'),
	          ('Python', 'Data Analysis'), ('Adobe Illustrator', 'Design'), ('Tableau', 'Visualization'),
	          ('R', 'Data Analysis'), ('ODK', 'Data Collection'), ('Figma', 'Design'), ('SQL', 'Data Analysis')]
	for n, (name, category) in enumerate(skills, start=100):
		db.session.add(Skill(id=n, name=name, category=category))
	for n, name in enumerate(['French', 'Spanish', 'Arabic', 'Portuguese', 'Russian', 'Swahili', 'Bengali', 'Nepali'], start=100):
		db.session.add(Language(id=n, name=name))

	for n, name in enumerate(['Maiden Voyage', 'Big Wig', 'Polyglot'], start=100):
		db.session.add(Badge(id=n, name=name, badge_url='test.png', description=f'The {name} badge.'))
	db.session.commit()

	from sqlalchemy import text
	for table in db.metadata.sorted_tables:
		if 'id' in table.c and table.c.id.primary_key:
			db.session.execute(text(
				f"SELECT setval(pg_get_serial_sequence('\"{table.name}\"', 'id'), "
				f"COALESCE((SELECT MAX(id) FROM \"{table.name}\"), 0) + 1, false)"
			))
	db.session.commit()
