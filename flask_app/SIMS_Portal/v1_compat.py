"""Context the classic (v1) templates need that the 2.0 routes no longer pass.

The routes stay single-source (permissions, form handling, redirects are the 2.0 code);
just before a template under templates/v1/ renders, the adapter registered for it here
adds the variables the classic page expects, computed the way the classic route did.
Adapters only run for v1 templates, so 2.0 pages pay nothing for them.

Keep each adapter small and close to the classic route it replaces (see `git show
main:flask_app/SIMS_Portal/<blueprint>/routes.py`). Delete this module together with
templates/v1/ once the classic Portal is retired.
"""
from flask import before_render_template, request
from flask_login import current_user

from SIMS_Portal.ui_version import V1_PREFIX, is_v1

_ADAPTERS = {}


def adapter(*template_names):
	"""Register fn(context) to fill in context for these v1 templates (names without 'v1/')."""
	def register(fn):
		for name in template_names:
			_ADAPTERS[V1_PREFIX + name] = fn
		return fn
	return register


def _before_render(sender, template, context, **extra):
	fn = _ADAPTERS.get(template.name)
	if fn is not None:
		fn(context)


def init_v1_compat(app):
	before_render_template.connect(_before_render, app)

	@app.context_processor
	def v1_nav_context():
		# the classic nav's National Societies dropdown
		if current_user.is_authenticated and is_v1():
			from SIMS_Portal.main.utils import get_ns_list
			return {'ns_list': get_ns_list()}
		return {}


def _page():
	return request.args.get('page', 1, type=int)


# --- main -------------------------------------------------------------------------

@adapter('index.html')
def index(ctx):
	from SIMS_Portal import db
	from SIMS_Portal.models import Emergency, Story
	ctx['latest_stories'] = db.session.query(Story, Emergency).join(Emergency, Emergency.id == Story.emergency_id).order_by(Story.id.desc()).limit(3).all()


@adapter('dashboard.html')
def dashboard(ctx):
	from datetime import datetime, timedelta

	from sqlalchemy import func

	from SIMS_Portal import db
	from SIMS_Portal.models import (
		Alert, Assignment, Emergency, EmergencyType, NationalSociety, Portfolio, Region, RegionalFocalPoint, User
	)
	active = db.session.query(Emergency, NationalSociety, EmergencyType).join(NationalSociety, NationalSociety.ns_go_id == Emergency.emergency_location_id).join(EmergencyType, EmergencyType.emergency_type_go_id == Emergency.emergency_type_id).filter(Emergency.emergency_status == 'Active')
	today = datetime.today()

	assignments_by_emergency = db.session.query(Emergency.emergency_name, func.count()).\
		join(Assignment, Assignment.emergency_id == Emergency.id).\
		filter(Assignment.assignment_status != 'Removed').\
		group_by(Emergency.emergency_name).all()
	products_by_emergency = db.session.query(Emergency.emergency_name, func.count()).\
		join(Portfolio, Portfolio.emergency_id == Emergency.id).\
		filter(Portfolio.product_status != 'Removed').\
		group_by(Emergency.emergency_name).all()

	# every open surge alert from the last 90 days; Information Management ones by default
	open_alerts = db.session.query(Alert).filter(
		Alert.alert_status == 'Open',
		Alert.alert_record_created_at >= datetime.now() - timedelta(days=90),
		Alert.end_time.isnot(None)
	).order_by(Alert.start.desc()).all()

	ctx.update(
		title='Dashboard',
		active_emergencies=active.all(),
		count_active_emergencies=active.count(),
		regional_im_leads=db.session.query(RegionalFocalPoint, Region, User).join(Region, Region.id == RegionalFocalPoint.regional_id).join(User, User.id == RegionalFocalPoint.focal_point_id).all(),
		labels_for_assignment=[name for name, _ in assignments_by_emergency],
		values_for_assignment=[n for _, n in assignments_by_emergency],
		labels_for_product=[name for name, _ in products_by_emergency],
		values_for_product=[n for _, n in products_by_emergency],
		pending_user_check=db.session.query(User).filter(User.status == 'Pending').all(),
		count_active_assignments=db.session.query(Assignment, User, Emergency).join(User, User.id == Assignment.user_id).join(Emergency, Emergency.id == Assignment.emergency_id).filter(Assignment.assignment_status == 'Active', Assignment.end_date > today).count(),
		active_assignments=db.session.query(Assignment, User, Emergency, NationalSociety).join(User, User.id == Assignment.user_id).join(Emergency, Emergency.id == Assignment.emergency_id).join(NationalSociety, NationalSociety.ns_go_id == User.ns_id).filter(Assignment.assignment_status == 'Active', Assignment.role != 'Remote IM Support', Assignment.end_date > today).order_by(Emergency.emergency_name, Assignment.end_date).all(),
		count_active_remote_supporters=db.session.query(func.count()).select_from(Emergency).join(Assignment).filter(Emergency.emergency_status == 'Active', Assignment.assignment_status != 'Removed').scalar(),
		open_alerts=open_alerts,
		count_open_alerts=len(open_alerts),
		count_open_IM_alerts=sum(1 for alert in open_alerts if alert.im_filter),
	)


# --- emergencies ------------------------------------------------------------------

@adapter('emergencies_all.html')
def emergencies_all(ctx):
	from SIMS_Portal import db
	from SIMS_Portal.models import Assignment, Emergency, EmergencyType, NationalSociety
	ctx['emergencies'] = db.session.query(Emergency, Assignment, NationalSociety, EmergencyType).join(Assignment, Assignment.id == Emergency.id, isouter=True).join(NationalSociety, NationalSociety.ns_go_id == Emergency.emergency_location_id, isouter=True).join(EmergencyType, EmergencyType.emergency_type_go_id == Emergency.emergency_type_id, isouter=True).filter(Emergency.emergency_status != 'Removed').all()


def _learning_averages(sql, params=None):
	from sqlalchemy import text

	from SIMS_Portal import db
	row = db.session.execute(text(sql), params or {}).first()._asdict()
	keys = list(row)
	try:
		values = [round(float(v), 2) for v in row.values()]
	except (TypeError, ValueError):
		values = [0]
	return keys, values


@adapter('emergency.html')
def emergency(ctx):
	from datetime import datetime

	from sqlalchemy import func, or_

	from SIMS_Portal import db
	from SIMS_Portal.emergencies.routes import emergency_checklist
	from SIMS_Portal.emergencies.utils import emergency_availability_chart_data
	from SIMS_Portal.models import Assignment, Availability, Checklist, Emergency, NationalSociety, Portfolio, Story, User
	from SIMS_Portal.portfolios.utils import emergency_products_query

	emergency_id = ctx['emergency'].id
	today = datetime.today()

	def team(*roles):
		return db.session.query(Assignment, Emergency, User, NationalSociety).\
			join(Emergency, Emergency.id == Assignment.emergency_id).\
			join(User, User.id == Assignment.user_id).join(NationalSociety, NationalSociety.ns_go_id == User.ns_id).\
			filter(Assignment.emergency_id == emergency_id, Assignment.assignment_status == 'Active', or_(*[Assignment.role == r for r in roles])).\
			order_by(User.firstname).all()

	deployments = team('Remote IM Support')
	quick_action = any(row.User.id == current_user.id for row in deployments)
	quick_action_id = 0
	if quick_action:
		quick_action_id = db.session.query(Assignment).filter(Assignment.emergency_id == emergency_id, Assignment.assignment_status == 'Active', Assignment.user_id == current_user.id, Assignment.role == 'Remote IM Support').first()

	year, week_number, _ = today.isocalendar()
	days_of_week = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']

	def supporters(timeframe):
		return db.session.query(User, Availability).join(Availability, User.id == Availability.user_id).filter(Availability.emergency_id == emergency_id, Availability.timeframe == timeframe).all()

	this_week = supporters(f'{year}-{week_number:02d}')
	for member in this_week:
		# Availability.dates is a stringified list of 'Monday, March 03' dates; the classic
		# page lists weekday names. Not written back: expunged so nothing is saved.
		db.session.expunge(member.Availability)
		days = []
		for date in member.Availability.dates[1:-1].split(', '):
			try:
				days.append(datetime.strptime(date.strip("'"), '%A, %B %d').strftime('%A'))
			except ValueError:
				days.append(date.strip("'"))
		member.Availability.dates = [d for d in ', '.join(days).replace(',', '').split() if d in days_of_week]

	products = emergency_products_query(emergency_id)
	learning_sql = 'SELECT AVG(overall_score) as "Overall", AVG(got_support) as "Support", AVG(internal_resource) as "Internal Resources", AVG(external_resource) as "External Resources", AVG(clear_tasks) as "Task Clarity", AVG(field_communication) as "Field Communication", AVG(clear_deadlines) as "Deadlines", AVG(coordination_tools) as "Coordination Tools" FROM learning'
	learning_keys, learning_values = _learning_averages(learning_sql + ' JOIN assignment ON assignment.id = learning.assignment_id JOIN emergency ON emergency.id = assignment.emergency_id WHERE emergency.id = :emergency_id', {'emergency_id': emergency_id})
	avg_learning_keys, avg_learning_values = _learning_averages(learning_sql)

	week_dates, frequency_count = emergency_availability_chart_data(emergency_id)
	checklist = emergency_checklist(emergency_id)

	ctx.update(
		user_info=db.session.get(User, current_user.id),
		week_dates=week_dates, frequency_count=frequency_count, kill_chart=frequency_count == [0] * 7,
		pending_products=products.filter(Portfolio.product_status == 'Pending Approval').all(),
		sims_cos=team('SIMS Remote Coordinator'),
		deployed_im=team('Information Management Coordinator', 'Information Analyst', 'Primary Data Collection Officer', 'Mapping and Visualization Officer'),
		deployments=deployments, quick_action=quick_action, quick_action_id=quick_action_id,
		emergency_portfolio_size=products.count(),
		emergency_portfolio=products.order_by(Portfolio.created_at.desc()).limit(3).all(),
		check_for_story=db.session.query(Story, Emergency).join(Emergency, Emergency.id == Story.emergency_id).filter(Story.emergency_id == emergency_id).first(),
		learning_keys=learning_keys, learning_values=learning_values,
		avg_learning_keys=avg_learning_keys, avg_learning_values=avg_learning_values,
		deployment_history_count=db.session.query(func.count(func.distinct(Assignment.user_id))).filter(Assignment.emergency_id == emergency_id, Assignment.assignment_status == 'Active', Assignment.role == 'Remote IM Support').scalar(),
		available_supporter_current_week_list=this_week,
		available_supporter_next_week_list=supporters(f'{year}-{week_number + 1:02d}'),
		assignmet_checklist=checklist['items'],
		tasks=db.session.query(Checklist).order_by(Checklist.id.asc()).all(),
		current_date=today.strftime('%Y-%m-%d'),
		datetime=datetime,
	)


@adapter('emergency_gantt.html')
def emergency_gantt(ctx):
	from SIMS_Portal import db
	from SIMS_Portal.models import Assignment, User
	rows = db.session.query(Assignment.start_date, Assignment.end_date, User.fullname).join(User, User.id == Assignment.user_id).\
		filter(Assignment.emergency_id == ctx['emergency_info'].id, Assignment.assignment_status == 'Active', Assignment.role == 'SIMS Remote Coordinator').\
		order_by(Assignment.start_date.asc()).all()
	start_end_dates = [[r.start_date.strftime('%Y-%m-%d'), r.end_date.strftime('%Y-%m-%d')] for r in rows if r.start_date and r.end_date]
	ctx.update(
		start_end_dates=start_end_dates,
		member_labels=[r.fullname for r in rows if r.start_date and r.end_date],
		min_date=min(start_end_dates)[0] if start_end_dates else '2000-01-01',
	)


# --- members ----------------------------------------------------------------------

@adapter('members_all.html')
def members_all(ctx):
	from sqlalchemy import func

	from SIMS_Portal import db
	from SIMS_Portal.models import Language, NationalSociety, Profile, Skill, User, user_language, user_profile, user_skill
	statuses = ['Active', 'Inactive'] if ctx.get('show_all') else ['Active']
	ctx['members'] = db.session.query(
		User.id, User.firstname, User.lastname, User.status, User.email, User.job_title, User.slack_id,
		User.ns_id, User.image_file, NationalSociety.ns_name,
		func.string_agg(func.distinct(Language.name), ', ').label('languages'),
		func.string_agg(func.distinct(Skill.name), ', ').label('skills'),
		func.string_agg(func.distinct(Profile.name), ', ').label('profiles'),
	).join(NationalSociety, NationalSociety.ns_go_id == User.ns_id
	).outerjoin(user_language, user_language.c.user_id == User.id
	).outerjoin(Language, Language.id == user_language.c.language_id
	).outerjoin(user_profile, user_profile.c.user_id == User.id
	).outerjoin(Profile, Profile.id == user_profile.c.profile_id
	).outerjoin(user_skill, user_skill.c.user_id == User.id
	).outerjoin(Skill, Skill.id == user_skill.c.skill_id
	).filter(User.status.in_(statuses)
	).group_by(User.id, NationalSociety.ns_name
	).order_by(User.firstname
	).all()


@adapter('profile.html', 'profile_member.html')
def profile(ctx):
	from sqlalchemy import text

	from SIMS_Portal import db
	user = ctx['user_info']
	params = {'user_id': user.id}
	# the classic page shows four badges, its own image path, and the 2.0 route's sorted lists otherwise
	ctx.update(
		profile_picture='/uploads/' + user.image_file,
		badges=db.session.execute(text('SELECT b.id, b.name, b.badge_url FROM user_badge ub JOIN badge b ON b.id = ub.badge_id WHERE ub.user_id = :user_id ORDER BY b.name LIMIT 4'), params).fetchall(),
	)


@adapter('profile_edit.html')
def profile_edit(ctx):
	if ctx.get('admin_edit') and ctx.get('edit_user') is not None:
		# the classic admin edit page reads the member being edited from current_user
		ctx['current_user'] = ctx['edit_user']


# --- portfolio --------------------------------------------------------------------

@adapter('portfolio_public.html')
def portfolio_public(ctx):
	from SIMS_Portal import db
	from SIMS_Portal.models import Portfolio
	type_search = ctx['filters']['type']
	query = db.session.query(Portfolio).filter(Portfolio.external == True, Portfolio.product_status == 'Approved')  # noqa: E712
	if type_search:
		query = query.filter(Portfolio.type == type_search)
	ctx.update(type_search=type_search, public_portfolio=query.paginate(page=_page(), per_page=18))


@adapter('portfolio_all.html')
def portfolio_all(ctx):
	from SIMS_Portal import db
	from SIMS_Portal.models import Emergency, Portfolio, User
	type_search = ctx['filters']['type']
	query = db.session.query(Portfolio, User, Emergency).outerjoin(User, User.id == Portfolio.creator_id).join(Emergency, Emergency.id == Portfolio.emergency_id).filter(Portfolio.product_status != 'Removed')
	if type_search:
		query = query.filter(Portfolio.type == type_search)
	ctx.update(type_search=type_search, full_portfolio=query.all())


# --- admin ------------------------------------------------------------------------

@adapter('admin_logs.html')
def admin_logs(ctx):
	import re

	from sqlalchemy import desc

	from SIMS_Portal import db
	from SIMS_Portal.models import Log, User
	# the classic page loads the latest 1000 into one DataTable and filters in the browser
	rows = []
	for log, user in db.session.query(Log, User).outerjoin(User, User.id == Log.user_id).order_by(desc(Log.timestamp)).limit(1000):
		message = log.message or ''
		match = re.search(r'\[(\w+)\]', message)
		if match:
			message = message.replace(match.group(0), '')
		rows.append({'log': log, 'user': user, 'message': message, 'severity': match.group(1) if match else ''})
	ctx['logs'] = rows
