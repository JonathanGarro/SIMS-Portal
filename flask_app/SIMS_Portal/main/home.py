"""Data for the public landing page, the personal home ("your week") and site search.

Kept out of routes.py so each piece can be tested on its own. Every query here respects
the same visibility rules as the rest of the portal: Removed emergencies and products are
hidden from everyone but admins, and visitors only ever see approved, external products.
"""
from datetime import date, datetime, timedelta

from flask import url_for
from sqlalchemy import func, or_

from SIMS_Portal import db
from SIMS_Portal.models import (
	Acronym, Alert, Assignment, Availability, Emergency, EmergencyType, NationalSociety,
	Portfolio, Review, Story, User,
)

from SIMS_Portal.permissions import coordinated_emergency_ids, is_admin


# ---- shared helpers -------------------------------------------------------------

def product_thumb(product):
	"""Thumbnail URL for a product card, or None for the type tile.

	Uploaded previews live in the upload bucket ("user..." names); the rest are the
	generic placeholder icons, which the card's type tile already replaces."""
	name = product.image_file or ''
	if 'user' in name:
		return f'/uploads/{name}'
	return None


def week_keys(day=None, offset=0):
	"""Availability timeframe keys for the ISO week of `day` (+ `offset` weeks).

	Saves use the unpadded "2026-7" form and the emergency page reads the padded
	"2026-07", so both are checked until the keys are made consistent."""
	day = (day or date.today()) + timedelta(weeks=offset)
	year, week, _ = day.isocalendar()
	return {f'{year}-{week}', f'{year}-{week:02d}'}


def days_since(when):
	if not when:
		return None
	if isinstance(when, datetime):
		when = when.date()
	return max((date.today() - when).days, 0) + 1


def relative_day(when):
	"""'Today', 'Yesterday', '3 days ago', then a date."""
	if not when:
		return ''
	if isinstance(when, datetime):
		when = when.date()
	days = (date.today() - when).days
	if days <= 0:
		return 'Today'
	if days == 1:
		return 'Yesterday'
	if days < 7:
		return f'{days} days ago'
	return f"{when.day} {when.strftime('%b %Y')}"


def _active_emergencies():
	return db.session.query(Emergency, NationalSociety, EmergencyType) \
		.outerjoin(NationalSociety, NationalSociety.ns_go_id == Emergency.emergency_location_id) \
		.outerjoin(EmergencyType, EmergencyType.emergency_type_go_id == Emergency.emergency_type_id) \
		.filter(Emergency.emergency_status == 'Active') \
		.order_by(Emergency.created_at.desc()).all()


# ---- public landing -----------------------------------------------------------------

def landing_context():
	visible = Emergency.emergency_status != 'Removed'
	active = _active_emergencies()
	public_products = db.session.query(Portfolio, Emergency) \
		.outerjoin(Emergency, Emergency.id == Portfolio.emergency_id) \
		.filter(Portfolio.external.is_(True), Portfolio.product_status == 'Approved') \
		.order_by(Portfolio.created_at.desc().nullslast(), Portfolio.id.desc()).limit(8).all()
	recent_closed = db.session.query(Emergency, NationalSociety, EmergencyType) \
		.outerjoin(NationalSociety, NationalSociety.ns_go_id == Emergency.emergency_location_id) \
		.outerjoin(EmergencyType, EmergencyType.emergency_type_go_id == Emergency.emergency_type_id) \
		.filter(Emergency.emergency_status == 'Closed') \
		.order_by(Emergency.created_at.desc()).limit(max(0, 4 - len(active))).all()
	stories = db.session.query(Story, Emergency).join(Emergency, Emergency.id == Story.emergency_id) \
		.filter(visible).order_by(Story.id.desc()).limit(3).all()
	stats = {
		'activations': db.session.query(func.count(Emergency.id)).filter(visible).scalar(),
		'members': db.session.query(func.count(User.id)).filter(User.status == 'Active').scalar(),
		'countries': db.session.query(func.count(func.distinct(Emergency.emergency_location_id))).filter(visible).scalar(),
		'products': db.session.query(func.count(Portfolio.id)).filter(Portfolio.external.is_(True), Portfolio.product_status == 'Approved').scalar(),
	}
	first = db.session.query(func.min(Emergency.created_at)).filter(visible).scalar()
	return dict(
		active_emergencies=active, recent_closed=recent_closed, public_products=public_products,
		latest_stories=stories, stats=stats, first_year=first.year if first else None,
	)


# ---- personal home ("your week") ------------------------------------------------------

def my_current_assignments(user):
	"""The member's live assignments: status Active, on an emergency that isn't Removed,
	and either still inside its dates or on an emergency that is still Active (many
	assignments have no end date, or keep going after it)."""
	today = date.today()
	return db.session.query(Assignment, Emergency) \
		.join(Emergency, Emergency.id == Assignment.emergency_id) \
		.filter(
			Assignment.user_id == user.id,
			Assignment.assignment_status == 'Active',
			Emergency.emergency_status != 'Removed',
			or_(Emergency.emergency_status == 'Active', Assignment.end_date >= today),
		).order_by(Assignment.end_date.is_(None).desc(), Assignment.end_date.desc(), Assignment.id.desc()).all()


def _task(kind, tone, icon, title, href=None, action=None, detail=None):
	return {'kind': kind, 'tone': tone, 'icon': icon, 'title': title, 'href': href, 'action': action, 'detail': detail}


def your_week(user):
	"""Everything the home page shows about the signed-in member, plus their to-do list."""
	today = date.today()
	assignments = my_current_assignments(user)
	emergency_ids = sorted({e.id for _, e in assignments})

	my_products = {}
	if emergency_ids:
		my_products = dict(db.session.query(Portfolio.emergency_id, func.count(Portfolio.id)).filter(
			Portfolio.creator_id == user.id, Portfolio.emergency_id.in_(emergency_ids),
			Portfolio.product_status != 'Removed',
		).group_by(Portfolio.emergency_id).all())

	this_week, next_week = week_keys(), week_keys(offset=1)
	reported = set()
	if emergency_ids:
		reported = {(r.emergency_id, r.timeframe) for r in db.session.query(Availability.emergency_id, Availability.timeframe).filter(
			Availability.user_id == user.id, Availability.emergency_id.in_(emergency_ids),
			Availability.timeframe.in_(this_week | next_week),
		)}

	def has_reported(emergency_id, keys):
		return any((emergency_id, k) in reported for k in keys)

	cards, tasks, seen = [], [], set()
	for assignment, emergency in assignments:
		ends_in = (assignment.end_date - today).days if assignment.end_date else None
		cards.append({
			'assignment': assignment, 'emergency': emergency,
			'products': my_products.get(emergency.id, 0),
			'ends_in': ends_in,
			'reported_this_week': has_reported(emergency.id, this_week),
		})
		if emergency.id in seen or emergency.emergency_status != 'Active':
			continue
		seen.add(emergency.id)
		if not has_reported(emergency.id, this_week):
			tasks.append(_task(
				'availability', 'warning', 'cal', f'Report your availability for {emergency.emergency_name}',
				url_for('availability.report_availability', disaster_id=emergency.id), 'Report now',
				'Coordinators plan this week\'s work from it.'))
		elif today.weekday() >= 3 and not has_reported(emergency.id, next_week):
			tasks.append(_task(
				'availability', 'info', 'cal', f'Next week is coming up: report availability for {emergency.emergency_name}',
				url_for('availability.report_availability_next_week', disaster_id=emergency.id), 'Report next week'))
		if not my_products.get(emergency.id):
			tasks.append(_task(
				'upload', 'info', 'upload', f'Upload your work for {emergency.emergency_name}',
				url_for('portfolios.new_portfolio_from_assignment', assignment_id=assignment.id, user_id=user.id, emergency_id=emergency.id),
				'Upload product', 'Products you make for a response belong in its portfolio.'))

	pending_mine = db.session.query(func.count(Portfolio.id)).filter(
		Portfolio.creator_id == user.id, Portfolio.product_status == 'Pending Approval').scalar()
	if pending_mine:
		tasks.append(_task(
			'waiting', 'pending', 'clock',
			f'{pending_mine} of your product{"s are" if pending_mine != 1 else " is"} awaiting public review',
			url_for('users.profile'), 'View', 'Nothing to do: a coordinator will review it. Members can already see it.'))

	# coordinators (and admins) review products asked to be public
	review_q = db.session.query(Emergency, func.count(Portfolio.id)) \
		.join(Portfolio, Portfolio.emergency_id == Emergency.id) \
		.filter(Portfolio.product_status == 'Pending Approval', Emergency.emergency_status != 'Removed')
	if not is_admin(user):
		# emergencies they coordinate now (coordinator rights end; see permissions.py)
		coordinated = list(coordinated_emergency_ids(user))
		review_q = review_q.filter(Emergency.id.in_(coordinated or [-1]))
	for emergency, n in review_q.group_by(Emergency.id).order_by(func.count(Portfolio.id).desc()).all():
		tasks.append(_task(
			'review', 'warning', 'checkc', f'{n} product{"s" if n != 1 else ""} awaiting your review for {emergency.emergency_name}',
			url_for('portfolios.review_portfolio', dis_id=emergency.id), 'Review'))

	if is_admin(user):
		pending_users = db.session.query(func.count(User.id)).filter(User.status == 'Pending').scalar()
		if pending_users:
			tasks.append(_task(
				'admin', 'warning', 'users', f'{pending_users} new account{"s" if pending_users != 1 else ""} awaiting approval',
				url_for('portal_admin.admin_approve_members'), 'Review accounts'))
		pending_acronyms = db.session.query(func.count(Acronym.id)).filter(Acronym.approved_by.is_(None)).scalar()
		if pending_acronyms:
			tasks.append(_task(
				'admin', 'info', 'book', f'{pending_acronyms} acronym{"s" if pending_acronyms != 1 else ""} awaiting approval',
				url_for('portal_admin.admin_process_acronyms'), 'Review'))
		open_reviews = db.session.query(func.count(Review.id)).filter(Review.status == 'Open').scalar()
		if open_reviews:
			tasks.append(_task(
				'admin', 'info', 'activity', f'{open_reviews} response review item{"s" if open_reviews != 1 else ""} to process',
				url_for('portal_admin.admin_process_reviews'), 'Process'))

	# requests (docs/v2/11-requests.md): mine that are due soon, and new ones to triage
	from SIMS_Portal.work_requests import service as requests_service
	my_requests = requests_service.my_open_requests(user)
	for req, emergency in my_requests:
		if req.due_date and (req.due_date - today).days <= 3:
			overdue = req.due_date < today
			days = (req.due_date - today).days
			if overdue:
				when = f'was due {req.due_date.day} {req.due_date.strftime("%b")}'
			else:
				when = 'is due ' + ('today' if days == 0 else 'tomorrow' if days == 1 else req.due_date.strftime('%A'))
			tasks.append(_task('request', 'danger' if overdue else 'warning', 'clock', f'"{req.title}" for {emergency.emergency_name} {when}',
				url_for('work_requests.view_request', request_id=req.id), 'Open', 'Link the product to the request when it is ready.'))
	for emergency, n in requests_service.triage_queue(user):
		tasks.append(_task('review', 'warning', 'inbox', f'{n} new request{"s" if n != 1 else ""} to triage for {emergency.emergency_name}',
			url_for('emergencies.view_emergency', id=emergency.id, _anchor='requests'), 'Triage'))

	if not user.password_compliant:
		tasks.append(_task('account', 'warning', 'lock', 'Choose a longer password (16 characters or more)',
			url_for('users.change_password'), 'Change password'))

	profile_gaps = [label for label, missing in (
		('photo', not user.image_file or user.image_file == 'default.png'),
		('Slack ID', not user.slack_id),
		('location', not user.place_label),
		('bio', not user.bio),
	) if missing]
	if profile_gaps:
		tasks.append(_task('profile', 'neutral', 'user', 'Complete your profile: add your ' + _join(profile_gaps),
			url_for('users.update_profile'), 'Edit profile', 'Coordinators use it to find the right person.'))

	order = {'review': 0, 'request': 0, 'admin': 1, 'availability': 2, 'account': 3, 'upload': 4, 'waiting': 5, 'profile': 6}
	tasks.sort(key=lambda t: order.get(t['kind'], 9))
	return {'cards': cards, 'tasks': tasks, 'emergency_ids': emergency_ids, 'requests': my_requests,
		'requests_to_pick_up': requests_service.open_requests_for_volunteers(emergency_ids)}


def _join(words):
	return words[0] if len(words) == 1 else ', '.join(words[:-1]) + ' and ' + words[-1]


def network_now(user):
	"""Network-wide context for the home page: active responses, counts, open alerts,
	deployments, focal points and recent activity."""
	from SIMS_Portal.models import RegionalFocalPoint, Region
	today = date.today()
	week_ago = datetime.utcnow() - timedelta(days=7)
	active = _active_emergencies()
	active_ids = [e.id for e, _, _ in active]

	people = dict(db.session.query(Assignment.emergency_id, func.count(func.distinct(Assignment.user_id))).filter(
		Assignment.emergency_id.in_(active_ids or [-1]), Assignment.assignment_status == 'Active',
	).group_by(Assignment.emergency_id).all())
	products = dict(db.session.query(Portfolio.emergency_id, func.count(Portfolio.id)).filter(
		Portfolio.emergency_id.in_(active_ids or [-1]), Portfolio.product_status != 'Removed',
	).group_by(Portfolio.emergency_id).all())

	ninety_days_ago = datetime.now() - timedelta(days=90)
	open_alerts = db.session.query(Alert).filter(
		Alert.alert_status == 'Open',
		Alert.alert_record_created_at >= ninety_days_ago,
		Alert.end_time.isnot(None),
	).order_by(Alert.start.desc()).all()

	deployments = db.session.query(Assignment, User, Emergency, NationalSociety) \
		.join(User, User.id == Assignment.user_id) \
		.join(Emergency, Emergency.id == Assignment.emergency_id) \
		.outerjoin(NationalSociety, NationalSociety.ns_go_id == User.ns_id) \
		.filter(Assignment.assignment_status == 'Active', Assignment.role != 'Remote IM Support',
			Assignment.end_date > today, Emergency.emergency_status != 'Removed') \
		.order_by(Emergency.emergency_name, Assignment.end_date).all()

	focal_points = db.session.query(RegionalFocalPoint, Region, User) \
		.join(Region, Region.id == RegionalFocalPoint.regional_id) \
		.join(User, User.id == RegionalFocalPoint.focal_point_id).order_by(Region.name).all()

	kpis = {
		'active': len(active),
		'supporters': db.session.query(func.count(Assignment.id)).join(Emergency, Emergency.id == Assignment.emergency_id).filter(
			Emergency.emergency_status == 'Active', Assignment.assignment_status != 'Removed').scalar(),
		'im_alerts': sum(1 for a in open_alerts if a.im_filter),
		'alerts': len(open_alerts),
		'products_week': db.session.query(func.count(Portfolio.id)).join(Emergency, Emergency.id == Portfolio.emergency_id).filter(
			Portfolio.created_at >= week_ago, Portfolio.product_status != 'Removed', Emergency.emergency_status != 'Removed').scalar(),
	}

	return dict(
		active=[{'emergency': e, 'ns': ns, 'type': t, 'people': people.get(e.id, 0), 'products': products.get(e.id, 0),
			'day': days_since(e.created_at)} for e, ns, t in active],
		open_alerts=open_alerts, deployments=deployments, focal_points=focal_points, kpis=kpis,
		activity=recent_activity(user),
	)


def recent_activity(user, limit=8):
	"""Latest products, assignments and activations across the network, newest first."""
	since = datetime.utcnow() - timedelta(days=45)
	hide_removed = [] if is_admin(user) else [Emergency.emergency_status != 'Removed']
	items = []
	for p, e, u in db.session.query(Portfolio, Emergency, User) \
			.join(Emergency, Emergency.id == Portfolio.emergency_id) \
			.outerjoin(User, User.id == Portfolio.creator_id) \
			.filter(Portfolio.created_at >= since, Portfolio.product_status != 'Removed', *hide_removed) \
			.order_by(Portfolio.created_at.desc()).limit(limit).all():
		items.append({'kind': 'product', 'when': p.created_at, 'who': u, 'emergency': e, 'product': p})
	for a, e, u in db.session.query(Assignment, Emergency, User) \
			.join(Emergency, Emergency.id == Assignment.emergency_id) \
			.join(User, User.id == Assignment.user_id) \
			.filter(Assignment.created_at >= since, Assignment.assignment_status == 'Active', *hide_removed) \
			.order_by(Assignment.created_at.desc()).limit(limit).all():
		items.append({'kind': 'deployment', 'when': a.created_at, 'who': u, 'emergency': e, 'assignment': a})
	for e in db.session.query(Emergency).filter(Emergency.created_at >= since, *hide_removed) \
			.order_by(Emergency.created_at.desc()).limit(limit).all():
		items.append({'kind': 'status', 'when': e.created_at, 'who': None, 'emergency': e})
	items.sort(key=lambda i: i['when'] or datetime.min, reverse=True)
	return items[:limit]


# ---- search -------------------------------------------------------------------------

SEARCH_TYPES = ('emergencies', 'products', 'members', 'acronyms')


def site_search(q, user, limit=30):
	"""Search emergencies, products, members and acronyms by name.

	Visitors get public products and approved acronyms only. Members also get emergencies
	(Removed ones for admins only), every product that isn't Removed, and active members."""
	q = (q or '').strip()
	results = {k: [] for k in SEARCH_TYPES}
	if len(q) < 2:
		return results
	like = f'%{q}%'
	signed_in = bool(user.is_authenticated)
	admin = is_admin(user)

	products = db.session.query(Portfolio, Emergency).outerjoin(Emergency, Emergency.id == Portfolio.emergency_id) \
		.filter(or_(Portfolio.title.ilike(like), Portfolio.description.ilike(like), Portfolio.type.ilike(like)))
	if signed_in:
		products = products.filter(Portfolio.product_status != 'Removed')
		if not admin:
			products = products.filter(or_(Emergency.id.is_(None), Emergency.emergency_status != 'Removed'))
	else:
		products = products.filter(Portfolio.external.is_(True), Portfolio.product_status == 'Approved')
	results['products'] = products.order_by(Portfolio.created_at.desc().nullslast()).limit(limit).all()

	results['acronyms'] = db.session.query(Acronym).filter(
		Acronym.approved_by > 0,
		or_(Acronym.acronym_eng.ilike(like), Acronym.def_eng.ilike(like), Acronym.acronym_fra.ilike(like),
			Acronym.def_fra.ilike(like), Acronym.acronym_esp.ilike(like), Acronym.def_esp.ilike(like)),
	).order_by(Acronym.acronym_eng).limit(limit).all()

	if signed_in:
		emergencies = db.session.query(Emergency, NationalSociety) \
			.outerjoin(NationalSociety, NationalSociety.ns_go_id == Emergency.emergency_location_id) \
			.filter(or_(Emergency.emergency_name.ilike(like), Emergency.emergency_glide.ilike(like), NationalSociety.country_name.ilike(like)))
		if not admin:
			emergencies = emergencies.filter(Emergency.emergency_status != 'Removed')
		results['emergencies'] = emergencies.order_by(
			(Emergency.emergency_status == 'Active').desc(), Emergency.created_at.desc()).limit(limit).all()

		full_name = User.firstname + ' ' + User.lastname
		results['members'] = db.session.query(User, NationalSociety) \
			.outerjoin(NationalSociety, NationalSociety.ns_go_id == User.ns_id) \
			.filter(User.status == 'Active', or_(full_name.ilike(like), User.job_title.ilike(like), NationalSociety.ns_name.ilike(like))) \
			.order_by(User.firstname, User.lastname).limit(limit).all()
	return results


# "Hello" in each language a member can list on their profile (Language.name -> (hello, BCP 47 tag)).
HELLO = {
	'Arabic': ('مرحبا', 'ar'), 'Bahasa Indonesia': ('Halo', 'id'), 'Bambara': ('I ni ce', 'bm'),
	'Bengali': ('নমস্কার', 'bn'), 'Cantonese': ('你好', 'yue'), 'Chinese': ('你好', 'zh'), 'Creole': ('Bonjou', 'ht'),
	'Dutch': ('Hallo', 'nl'), 'English': ('Hello', 'en'), 'Farsi': ('سلام', 'fa'), 'Filipino': ('Kumusta', 'fil'),
	'Philipino': ('Kumusta', 'fil'), 'French': ('Bonjour', 'fr'), 'German': ('Hallo', 'de'), 'Greek': ('Γεια σας', 'el'),
	'Hebrew': ('שלום', 'he'), 'Hindi': ('नमस्ते', 'hi'), 'Ilocano': ('Kumusta', 'ilo'), 'Italian': ('Ciao', 'it'),
	'Japanese': ('こんにちは', 'ja'), 'Kanada': ('ನಮಸ್ಕಾರ', 'kn'), 'Kiswahili': ('Jambo', 'sw'), 'Korean': ('안녕하세요', 'ko'),
	'Macedonian': ('Здраво', 'mk'), 'Malay': ('Helo', 'ms'), 'Mandarin': ('你好', 'zh'), 'Polish': ('Cześć', 'pl'),
	'Portugese': ('Olá', 'pt'), 'Portuguese': ('Olá', 'pt'), 'Russian': ('Привет', 'ru'), 'Shona': ('Mhoro', 'sn'),
	'Spanish': ('Hola', 'es'), 'Swedish': ('Hej', 'sv'), 'Tagalog': ('Kumusta', 'tl'), 'Tamili': ('வணக்கம்', 'ta'),
	'Turkish': ('Merhaba', 'tr'), 'Turkmen': ('Salam', 'tk'), 'Uzbek': ('Salom', 'uz'),
}


def greeting(user, now=None, choose=None):
	"""'Hello, <first name>' in one of the member's profile languages, picked at random on each load
	(English when they list none we know), plus the local time in their profile time zone (UTC when unknown)."""
	import random
	from zoneinfo import ZoneInfo
	from markupsafe import Markup
	try:
		tz = ZoneInfo(user.time_zone) if user.time_zone else ZoneInfo('UTC')
	except (KeyError, ValueError):
		tz = ZoneInfo('UTC')
	local = (now or datetime.now(tz)).astimezone(tz)
	options = sorted({HELLO[lang.name] for lang in (user.languages or []) if lang.name in HELLO}) or [HELLO['English']]
	hello, tag = (choose or random.choice)(options)
	text = Markup('<bdi lang="{}">{}</bdi>, {}').format(tag, hello, user.firstname or '')
	return text, local


def highlight(text, q):
	"""Escape `text` and wrap case-insensitive matches of `q` in <mark>."""
	import re
	from markupsafe import Markup, escape
	text = text or ''
	if not q:
		return escape(text)
	parts = re.split(f'({re.escape(q)})', text, flags=re.IGNORECASE)
	return Markup('').join(Markup('<mark>{}</mark>').format(p) if i % 2 else escape(p) for i, p in enumerate(parts))
