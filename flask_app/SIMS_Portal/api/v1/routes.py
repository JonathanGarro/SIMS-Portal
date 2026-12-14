"""/api/v1 endpoints. Access rules are in access.py, shapes in serializers.py, and the
OpenAPI description in openapi.py (a test checks it matches these routes)."""
from datetime import date, datetime, timedelta

from flask import current_app, jsonify, render_template, request
from sqlalchemy import func, or_

from SIMS_Portal import db
from SIMS_Portal.api.v1 import access
from SIMS_Portal.api.v1 import serializers as s
from SIMS_Portal.api.v1.auth import current_principal, require
from SIMS_Portal.api.v1.blueprint import api_v1
from SIMS_Portal.api.v1.pagination import (
	bool_arg, changed_since, choice_arg, collection, int_arg, item, paginate_list,
	paginate_query, text_arg, updated_since_arg,
)
from SIMS_Portal.api.v1.problems import ApiError
from SIMS_Portal.emergencies.utils import WEEKDAYS, availability_timeframes, available_weekdays
from SIMS_Portal.models import (
	Acronym, Assignment, Availability, Emergency, EmergencyType, NationalSociety, Portfolio, User,
)
from SIMS_Portal.users.directory import (
	CLOSED_EMERGENCY_STATUSES, DirectoryFilters, directory_members, filter_members,
)

EMERGENCY_STATUSES = ('Active', 'Alert', 'Monitoring', 'Closed', 'Removed')
PRODUCT_STATUSES = ('Personal', 'Pending Approval', 'Approved', 'Rejected', 'Removed')
ASSIGNMENT_STATUSES = ('Active', 'Inactive', 'Closed', 'Removed')
VISIBILITIES = ('public', 'pending', 'members')
WEEKS = ('this', 'next')


def _not_found(what):
	return ApiError(404, f'No {what} with that id.')


# ---------- index, spec, docs ----------

@api_v1.route('/')
@require()
def index():
	return jsonify({
		'name': 'SIMS Portal API',
		'version': 'v1',
		'docs': request.host_url.rstrip('/') + '/api/v1/docs',
		'openapi': request.host_url.rstrip('/') + '/api/v1/openapi.json',
		'authenticated': current_principal().is_authenticated,
	})


@api_v1.route('/openapi.json')
def openapi_spec():
	from SIMS_Portal.api.v1.openapi import build_spec
	return jsonify(build_spec(request.host_url.rstrip('/')))


@api_v1.route('/docs')
def docs():
	from SIMS_Portal.api.tokens import SCOPES
	from SIMS_Portal.api.v1.openapi import build_spec, operations
	spec = build_spec(request.host_url.rstrip('/'))
	return render_template('api/docs.html', title='API documentation', spec=spec, operations=operations(spec), scopes=SCOPES)


@api_v1.route('/me')
@require(member=True)
def me():
	viewer = current_principal()
	user = viewer.user
	data = {
		'id': user.id,
		'name': f'{user.firstname} {user.lastname}',
		'email': user.email,
		'slack_id': user.slack_id,
		'is_admin': bool(user.is_admin),
		'auth': viewer.via,
		'scopes': sorted(viewer.scopes),
		'token': None,
	}
	if viewer.token is not None:
		data['token'] = {
			'id': viewer.token.id, 'name': viewer.token.name, 'prefix': viewer.token.token_prefix,
			'expires_at': s.iso_time(viewer.token.expires_at),
		}
	return item(data)


# ---------- emergencies ----------

def _emergency_query():
	return db.session.query(Emergency, EmergencyType.emergency_type_name, NationalSociety) \
		.outerjoin(EmergencyType, EmergencyType.emergency_type_go_id == Emergency.emergency_type_id) \
		.outerjoin(NationalSociety, NationalSociety.ns_go_id == Emergency.emergency_location_id)


def _serialize_emergency(row):
	return s.emergency(current_principal(), row[0], row[1], row[2])


@api_v1.route('/emergencies')
@require()
def list_emergencies():
	viewer = current_principal()
	query = _emergency_query().filter(access.emergency_filter(viewer))
	status = choice_arg('status', EMERGENCY_STATUSES)
	if status:
		query = query.filter(Emergency.emergency_status == status)
	else:
		query = query.filter(Emergency.emergency_status != 'Removed')
	iso3 = text_arg('iso3', 3)
	if iso3:
		query = query.filter(NationalSociety.iso3 == iso3.upper())
	go_id = int_arg('go_id')
	if go_id is not None:
		query = query.filter(Emergency.emergency_go_id == go_id)
	q = text_arg('q')
	if q:
		query = query.filter(or_(Emergency.emergency_name.ilike(f'%{q}%'), Emergency.emergency_glide.ilike(f'%{q}%')))
	since = updated_since_arg()
	if since:
		query = query.filter(changed_since(Emergency, since))
	rows, count, next_cursor = paginate_query(query, Emergency.id)
	return collection(rows, _serialize_emergency, count, next_cursor)


def _visible_emergency(emergency_id):
	row = _emergency_query().filter(Emergency.id == emergency_id).first()
	if row is None or not access.can_view_emergency(current_principal(), row[0]):
		raise _not_found('emergency')
	return row


@api_v1.route('/emergencies/<int:emergency_id>')
@require()
def get_emergency(emergency_id):
	return item(_serialize_emergency(_visible_emergency(emergency_id)))


# ---------- products ----------

def _product_query():
	return db.session.query(Portfolio, Emergency, User) \
		.outerjoin(Emergency, Emergency.id == Portfolio.emergency_id) \
		.outerjoin(User, User.id == Portfolio.creator_id)


def _serialize_product(row):
	return s.product(current_principal(), row[0], row[1], row[2])


def _filtered_products(query):
	viewer = current_principal()
	query = query.filter(access.product_filter(viewer))
	status = choice_arg('status', PRODUCT_STATUSES)
	if status:
		if not viewer.is_authenticated:
			raise ApiError(401, 'Filtering by status is for signed-in members.')
		query = query.filter(Portfolio.product_status == status)
	else:
		query = query.filter(Portfolio.product_status != 'Removed')
	visibility = choice_arg('visibility', VISIBILITIES)
	is_public = (Portfolio.product_status == 'Approved') & Portfolio.external.is_(True)
	if visibility == 'public':
		query = query.filter(is_public)
	elif visibility == 'pending':
		query = query.filter(Portfolio.product_status == 'Pending Approval')
	elif visibility == 'members':
		query = query.filter(~is_public, Portfolio.product_status != 'Pending Approval')
	creator_id = int_arg('creator_id')
	if creator_id is not None:
		if not viewer.is_authenticated:
			raise ApiError(401, 'Filtering by creator is for signed-in members.')
		query = query.filter(Portfolio.creator_id == creator_id)
	product_type = text_arg('type')
	if product_type:
		query = query.filter(Portfolio.type == product_type)
	q = text_arg('q')
	if q:
		query = query.filter(or_(Portfolio.title.ilike(f'%{q}%'), Portfolio.description.ilike(f'%{q}%')))
	since = updated_since_arg()
	if since:
		query = query.filter(changed_since(Portfolio, since))
	return query


@api_v1.route('/products')
@require()
def list_products():
	query = _filtered_products(_product_query())
	emergency_id = int_arg('emergency_id')
	if emergency_id is not None:
		query = query.filter(Portfolio.emergency_id == emergency_id)
	rows, count, next_cursor = paginate_query(query, Portfolio.id)
	return collection(rows, _serialize_product, count, next_cursor)


@api_v1.route('/products/<int:product_id>')
@require()
def get_product(product_id):
	row = _product_query().filter(Portfolio.id == product_id).first()
	if row is None or not access.can_view_product(current_principal(), row[0], row[1]):
		raise _not_found('product')
	return item(_serialize_product(row))


@api_v1.route('/emergencies/<int:emergency_id>/products')
@require()
def list_emergency_products(emergency_id):
	_visible_emergency(emergency_id)
	query = _filtered_products(_product_query()).filter(Portfolio.emergency_id == emergency_id)
	rows, count, next_cursor = paginate_query(query, Portfolio.id)
	return collection(rows, _serialize_product, count, next_cursor)


# ---------- templates ----------

def _template_query():
	from SIMS_Portal.models import ProductTemplate
	return db.session.query(Portfolio, ProductTemplate, Emergency, User) \
		.join(ProductTemplate, ProductTemplate.product_id == Portfolio.id) \
		.outerjoin(Emergency, Emergency.id == Portfolio.emergency_id) \
		.outerjoin(User, User.id == Portfolio.creator_id)


def _serialize_template(row):
	from SIMS_Portal.library import lineage as lin
	from SIMS_Portal.library.versions import versions_of
	viewer = current_principal()
	product, template, emergency, creator = row
	user = access.as_user(viewer)
	return s.template(viewer, product, template, emergency, creator,
	                  used_in=lin.derived_query(product, user).count(), sources=lin.sources_of(product, user),
	                  versions=versions_of(product))


def _visible_template(template_id):
	row = _template_query().filter(Portfolio.id == template_id).first()
	if row is None or not access.can_view_template(current_principal(), row[1], row[0]):
		raise _not_found('template')
	return row


@api_v1.route('/templates')
@require()
def list_templates():
	from SIMS_Portal.library.vocab import HAZARDS, LANGUAGES, REGIONS, SOFTWARE
	from SIMS_Portal.models import ProductTemplate
	viewer = current_principal()
	query = _template_query().filter(access.template_filter(viewer))
	software = choice_arg('software', SOFTWARE)
	if software:
		query = query.filter(ProductTemplate.software.contains([software]))
	hazard = choice_arg('hazard', HAZARDS)
	if hazard:
		query = query.filter(or_(ProductTemplate.hazards.contains([hazard]), ProductTemplate.hazards.contains(['Any hazard'])))
	region = choice_arg('region', REGIONS)
	if region:
		query = query.filter(or_(ProductTemplate.regions.contains([region]), ProductTemplate.regions.contains(['Global'])))
	language = choice_arg('language', LANGUAGES)
	if language:
		query = query.filter(ProductTemplate.languages.contains([language]))
	product_type = text_arg('type')
	if product_type:
		query = query.filter(Portfolio.type == product_type)
	public = bool_arg('public')
	if public is not None:
		query = query.filter(ProductTemplate.public.is_(public))
	q = text_arg('q')
	if q:
		query = query.filter(or_(Portfolio.title.ilike(f'%{q}%'), Portfolio.description.ilike(f'%{q}%')))
	rows, count, next_cursor = paginate_query(query, Portfolio.id)
	return collection(rows, _serialize_template, count, next_cursor)


@api_v1.route('/templates/<int:template_id>')
@require()
def get_template(template_id):
	return item(_serialize_template(_visible_template(template_id)))


@api_v1.route('/templates/<int:template_id>/derived')
@require()
def list_template_derived(template_id):
	"""Products made from a template that the caller may see."""
	from SIMS_Portal.models import ProductLineage
	_visible_template(template_id)
	query = _filtered_products(_product_query()).join(ProductLineage, ProductLineage.product_id == Portfolio.id) \
		.filter(ProductLineage.source_id == template_id)
	rows, count, next_cursor = paginate_query(query, Portfolio.id)
	return collection(rows, _serialize_product, count, next_cursor)


# ---------- members ----------

def _directory(show_all):
	return directory_members(DirectoryFilters(show_all=show_all))


@api_v1.route('/members')
@require(member=True)
def list_members():
	viewer = current_principal()
	if not access.can_list_members(viewer):
		raise ApiError(403)
	status = choice_arg('status', ('active', 'all'), default='active')
	ns = int_arg('ns')
	filters = DirectoryFilters(
		q=text_arg('q') or '', skill=text_arg('skill') or '', language=text_arg('language') or '',
		ns=str(ns) if ns is not None else '', profile=text_arg('profile') or '',
		show_all=status == 'all', deployed=bool(bool_arg('deployed')),
	)
	members = filter_members(directory_members(filters), filters)
	rows, count, next_cursor = paginate_list(members, lambda m: m.id)
	return collection(rows, lambda m: s.member(viewer, m), count, next_cursor)


@api_v1.route('/members/<int:member_id>')
@require(member=True)
def get_member(member_id):
	viewer = current_principal()
	user = db.session.get(User, member_id)
	if not access.can_view_member(viewer, user):
		raise _not_found('member')
	row = next((m for m in _directory(show_all=True) if m.id == member_id), None)
	if row is None:
		raise _not_found('member')
	return item(s.member(viewer, row, detail=user))


# ---------- assignments ----------

def _assignment_query():
	return db.session.query(Assignment, Emergency, User) \
		.join(Emergency, Emergency.id == Assignment.emergency_id) \
		.join(User, User.id == Assignment.user_id)


def _serialize_assignment(row):
	return s.assignment(current_principal(), row[0], row[1], row[2])


@api_v1.route('/assignments')
@require(member=True)
def list_assignments():
	viewer = current_principal()
	query = _assignment_query().filter(access.assignment_filter(viewer))
	status = choice_arg('status', ASSIGNMENT_STATUSES)
	if status:
		query = query.filter(Assignment.assignment_status == status)
	else:
		query = query.filter(Assignment.assignment_status != 'Removed')
	emergency_id = int_arg('emergency_id')
	if emergency_id is not None:
		query = query.filter(Assignment.emergency_id == emergency_id)
	member_id = int_arg('member_id')
	if member_id is not None:
		query = query.filter(Assignment.user_id == member_id)
	if bool_arg('current'):
		today = date.today()
		query = query.filter(
			Assignment.assignment_status == 'Active',
			Emergency.emergency_status.notin_(CLOSED_EMERGENCY_STATUSES),
			or_(Assignment.start_date.is_(None), Assignment.start_date <= today),
			or_(Assignment.end_date.is_(None), Assignment.end_date >= today),
		)
	since = updated_since_arg()
	if since:
		query = query.filter(changed_since(Assignment, since))
	rows, count, next_cursor = paginate_query(query, Assignment.id)
	return collection(rows, _serialize_assignment, count, next_cursor)


@api_v1.route('/assignments/<int:assignment_id>')
@require(member=True)
def get_assignment(assignment_id):
	row = _assignment_query().filter(Assignment.id == assignment_id).first()
	if row is None or not access.can_view_assignment(current_principal(), row[0], row[1]):
		raise _not_found('assignment')
	return item(_serialize_assignment(row))


# ---------- availability ----------

def _week_keys(week, today=None):
	this_week, next_week = availability_timeframes(today)
	return this_week if week == 'this' else next_week


def _iso_week_key(week, today=None):
	today = today or date.today()
	monday = today - timedelta(days=today.weekday()) + timedelta(weeks=1 if week == 'next' else 0)
	year, number, _ = monday.isocalendar()
	return f'{year}-W{number:02d}'


def _serialize_availability(row, week):
	record, user, emergency = row
	return s.availability(current_principal(), record, user, emergency, week, _iso_week_key(week), available_weekdays(record.dates))


@api_v1.route('/availability')
@require(member=True)
def list_availability():
	viewer = current_principal()
	if not access.can_read_availability(viewer):
		raise ApiError(403)
	week = choice_arg('week', WEEKS, default='this')
	query = db.session.query(Availability, User, Emergency) \
		.join(User, User.id == Availability.user_id) \
		.join(Emergency, Emergency.id == Availability.emergency_id) \
		.filter(Availability.timeframe.in_(_week_keys(week)), access.member_filter(viewer), access.emergency_filter(viewer))
	emergency_id = int_arg('emergency_id')
	if emergency_id is not None:
		query = query.filter(Availability.emergency_id == emergency_id)
	member_id = int_arg('member_id')
	if member_id is not None:
		query = query.filter(Availability.user_id == member_id)
	rows, count, next_cursor = paginate_query(query, Availability.id)
	return collection(rows, lambda row: _serialize_availability(row, week), count, next_cursor)


def _json_body():
	if not request.is_json:
		raise ApiError(415, 'Send a JSON body with Content-Type: application/json.')
	body = request.get_json(silent=True)
	if not isinstance(body, dict):
		raise ApiError(400, 'The body must be a JSON object.', code='invalid_json')
	return body


@api_v1.route('/availability', methods=['PUT'])
@require(member=True, scope='write')
def report_availability():
	"""Set the caller's own availability for one emergency and week (replaces what was there)."""
	viewer = current_principal()
	body = _json_body()
	errors = {}
	emergency_id = body.get('emergency_id')
	if not isinstance(emergency_id, int) or isinstance(emergency_id, bool):
		errors['emergency_id'] = 'Required: the emergency id, a whole number.'
	week = body.get('week', 'this')
	if week not in WEEKS:
		errors['week'] = 'Either "this" or "next".'
	days = body.get('days')
	if not isinstance(days, list) or not all(isinstance(d, str) for d in days):
		errors['days'] = 'Required: a list of weekday names, such as ["Monday", "Tuesday"]. An empty list means not available.'
	elif any(d not in WEEKDAYS for d in days):
		errors['days'] = f'Weekday names must be one of: {", ".join(WEEKDAYS)}.'
	if errors:
		raise ApiError(422, 'Some fields are not valid.', errors=errors)

	emergency = db.session.get(Emergency, emergency_id)
	if emergency is None or not access.can_view_emergency(viewer, emergency):
		raise _not_found('emergency')
	if not access.can_report_availability(viewer, viewer.user.id, emergency):
		raise ApiError(403, 'Availability can only be reported for an emergency that is still open.', code='emergency_closed')

	today = datetime.today()
	offset = 1 if week == 'next' else 0
	monday = today.date() - timedelta(days=today.weekday()) + timedelta(weeks=offset)
	chosen = [d for d in WEEKDAYS if d in set(days)]
	readable = [_readable_day(monday + timedelta(days=WEEKDAYS.index(d))) for d in chosen]
	# the same key the availability form writes (availability/routes.py), so the pages find it
	timeframe = f'{today.year}-{today.isocalendar()[1] + offset}'

	db.session.query(Availability).filter(
		Availability.user_id == viewer.user.id, Availability.emergency_id == emergency.id,
		Availability.timeframe.in_(_week_keys(week, today)),
	).delete(synchronize_session=False)
	record = Availability(dates=str(readable), user_id=viewer.user.id, emergency_id=emergency.id, timeframe=timeframe)
	db.session.add(record)
	db.session.commit()
	current_app.logger.info('API: user %s reported availability for emergency %s (%s week)', viewer.user.id, emergency.id, week)
	return item(s.availability(viewer, record, viewer.user, emergency, week, _iso_week_key(week, today.date()), chosen))


def _readable_day(day):
	# matches availability.utils (e.g. "Monday, December 14"), which the pages parse
	return f"{day.strftime('%A')}, {day.strftime('%B')} {day.day}"


# ---------- acronyms ----------

@api_v1.route('/acronyms')
@require()
def list_acronyms():
	query = db.session.query(Acronym).filter(Acronym.approved_by > 0)
	q = text_arg('q')
	if q:
		like = f'%{q}%'
		query = query.filter(or_(
			Acronym.acronym_eng.ilike(like), Acronym.def_eng.ilike(like), Acronym.acronym_fra.ilike(like),
			Acronym.def_fra.ilike(like), Acronym.acronym_esp.ilike(like), Acronym.def_esp.ilike(like),
		))
	since = updated_since_arg()
	if since:
		query = query.filter(func.coalesce(Acronym.date_modified, Acronym.date_added) >= since)
	rows, count, next_cursor = paginate_query(query, Acronym.id)
	viewer = current_principal()
	return collection(rows, lambda a: s.acronym(viewer, a), count, next_cursor)


@api_v1.route('/acronyms/<int:acronym_id>')
@require()
def get_acronym(acronym_id):
	acronym = db.session.get(Acronym, acronym_id)
	if acronym is None or not (acronym.approved_by or 0) > 0:
		raise _not_found('acronym')
	return item(s.acronym(current_principal(), acronym))


# ---------- national societies ----------

@api_v1.route('/national-societies')
@require()
def list_national_societies():
	query = db.session.query(NationalSociety)
	q = text_arg('q')
	if q:
		query = query.filter(or_(NationalSociety.ns_name.ilike(f'%{q}%'), NationalSociety.country_name.ilike(f'%{q}%')))
	iso3 = text_arg('iso3', 3)
	if iso3:
		query = query.filter(NationalSociety.iso3 == iso3.upper())
	rows, count, next_cursor = paginate_query(query, NationalSociety.id)
	viewer = current_principal()
	return collection(rows, lambda ns: s.national_society(viewer, ns), count, next_cursor)
