import json
from datetime import datetime, timedelta

from flask import (
	request, render_template, url_for, flash, redirect,
	jsonify, Blueprint, current_app, abort, make_response
)
from sqlalchemy import func, text, or_
from sqlalchemy.orm import aliased, joinedload
from flask_login import (
	current_user, login_required
)

from SIMS_Portal import db
from SIMS_Portal.models import (
	User, Assignment, Emergency, NationalSociety,
	EmergencyType, Portfolio, Story,
	Learning, Review, Availability, Log,
	AssignmentChecklist
)
from SIMS_Portal.emergencies.forms import (
	NewEmergencyForm, UpdateEmergencyForm, UpdateEmergenyChecklistForm
)
from SIMS_Portal.main import map_data
from SIMS_Portal.emergencies.utils import (
	emergency_availability_chart_data, create_response_channel,
	availability_timeframes, available_weekdays, role_group,
	cumulative_series, as_datetime, emergency_activity
)
from SIMS_Portal.permissions import (
	can_activate_emergency, can_close_emergency, can_coordinate, can_delete_emergency, can_edit_emergency,
	can_manage_emergency_checklist, can_sync_emergency_github, can_view_emergency, deny, is_admin as user_is_admin,
	is_sims_co
)
from SIMS_Portal.portfolios.utils import emergency_products_query, is_public_product
from SIMS_Portal.learnings.utils import request_learnings
from SIMS_Portal.work_requests.service import board_context as request_board_context
from SIMS_Portal.tasks.utils import GitHubSyncError, get_issues, github_issues_for_repo


emergencies = Blueprint('emergencies', __name__)

@emergencies.route('/emergencies/all')
@login_required
def view_all_emergencies():
	"""
	Every emergency (except removed ones), filterable by text, status, type and year. The
	filters are a GET form, so they live in the URL; htmx asks for just the results.
	"""
	q = (request.args.get('q') or '').strip()
	status = request.args.get('status') or ''
	type_id = request.args.get('type', type=int)
	year = request.args.get('year', type=int)

	people = db.session.query(Assignment.emergency_id, func.count(func.distinct(Assignment.user_id)).label('n')).\
		filter(Assignment.assignment_status == 'Active').group_by(Assignment.emergency_id).subquery()
	products = db.session.query(Portfolio.emergency_id, func.count(Portfolio.id).label('n')).\
		filter(Portfolio.product_status != 'Removed').group_by(Portfolio.emergency_id).subquery()
	base = db.session.query(Emergency, EmergencyType, NationalSociety, people.c.n.label('people'), products.c.n.label('products')).\
		outerjoin(EmergencyType, EmergencyType.emergency_type_go_id == Emergency.emergency_type_id).\
		outerjoin(NationalSociety, NationalSociety.ns_go_id == Emergency.emergency_location_id).\
		outerjoin(people, people.c.emergency_id == Emergency.id).\
		outerjoin(products, products.c.emergency_id == Emergency.id).\
		filter(Emergency.emergency_status != 'Removed')

	query = base
	if q:
		like = f'%{q}%'
		query = query.filter(or_(Emergency.emergency_name.ilike(like), NationalSociety.country_name.ilike(like), Emergency.emergency_glide.ilike(like), func.cast(Emergency.emergency_go_id, db.String).ilike(like)))
	if type_id:
		query = query.filter(Emergency.emergency_type_id == type_id)
	if year:
		query = query.filter(func.extract('year', Emergency.created_at) == year)
	# status counts follow the other filters, so the chips say what each would show
	status_counts = {'': 0, 'Active': 0, 'Closed': 0}
	for row_status, n in query.with_entities(Emergency.emergency_status, func.count(Emergency.id)).group_by(Emergency.emergency_status):
		status_counts[''] += n
		status_counts[row_status] = status_counts.get(row_status, 0) + n
	if status:
		query = query.filter(Emergency.emergency_status == status)
	rows = query.order_by(Emergency.created_at.desc().nullslast(), Emergency.id.desc()).all()
	active = [r for r in rows if r.Emergency.emergency_status == 'Active']
	others = [r for r in rows if r.Emergency.emergency_status != 'Active']

	types = db.session.query(EmergencyType).filter(EmergencyType.emergency_type_go_id.in_(
		db.session.query(Emergency.emergency_type_id).filter(Emergency.emergency_status != 'Removed'))).order_by(EmergencyType.emergency_type_name).all()
	years = sorted({int(y) for (y,) in db.session.query(func.extract('year', Emergency.created_at)).filter(Emergency.emergency_status != 'Removed', Emergency.created_at.isnot(None)).distinct()}, reverse=True)

	context = dict(
		active=active, others=others, total=len(rows), q=q, status=status, type_id=type_id, year=year,
		status_counts=status_counts, types=types, years=years, today=datetime.today(),
		filtered=bool(q or status or type_id or year),
	)
	if request.headers.get('HX-Request') and not request.headers.get('HX-Boosted'):
		return render_template('emergencies/_results.html', **context)
	return render_template('emergencies_all.html', title='Emergencies', **context)

@emergencies.route('/emergency/new', methods=['GET', 'POST'])
@login_required
def new_emergency():
	if not can_activate_emergency(current_user):
		return deny()
	form = NewEmergencyForm()
	if form.validate_on_submit():
		emergency = Emergency(
			emergency_name=form.emergency_name.data,
			emergency_location_id=form.emergency_location_id.data.ns_go_id,
			emergency_type_id=form.emergency_type_id.data.emergency_type_go_id,
			emergency_glide=form.emergency_glide.data,
			emergency_go_id=form.emergency_go_id.data,
			activation_details=form.activation_details.data,
			slack_channel=form.slack_channel.data or None,
			dropbox_url=form.dropbox_url.data or None,
			github_repo=form.github_repo.data or None
		)
		db.session.add(emergency)
		db.session.commit()

		# default to false
		show_slack_modal = False

		# generate a new slack channel if user did not specify it
		try:
			if emergency.slack_channel is None:
				emergency.slack_channel = create_response_channel(emergency.emergency_location_id, emergency.emergency_type_id)
				db.session.commit()

				# override and set to true if system generates slack channel
				show_slack_modal = True
		except Exception as e:
			log_message = f"[Error] new_emergency() function attempted to save the auto-generated Slack channel ID to the new emergency record but failed: {e}."
			new_log = Log(message=log_message, user_id=current_user.id)
			db.session.add(new_log)
			db.session.commit()

		# the about page's response history map includes the new emergency
		map_data.invalidate_response_history()

		log_message = f"[INFO] User {current_user.id} created emergency record: {emergency.emergency_name}."
		new_log = Log(message=log_message, user_id=current_user.id)
		db.session.add(new_log)
		db.session.commit()

		flash('New emergency successfully created.', 'success')

		return redirect(url_for('emergencies.view_emergency', id=emergency.id, show_slack_modal=show_slack_modal))
	try:
		# try to get the latest emergencies from the GO API
		latest_emergencies = Emergency.get_latest_go_emergencies()
	except:
		latest_emergencies = [{'dis_id': 0, 'dis_name': 'GO API CALL FAILED'}]
		current_app.logger.error('The GO API failed to return recent emergencies for the New Emergency form.')
	return render_template('create_emergency.html', title='Create New Emergency', form=form, latest_emergencies=latest_emergencies)

def emergency_checklist(emergency_id):
	"""
	The setup checklist assigned to an emergency: each checklist task with its sub-tasks,
	in the order they were added, plus overall progress (sub-tasks done / total).
	"""
	from SIMS_Portal.models import AssignmentSubTask, Checklist, SubTask
	assignment_checklists = AssignmentChecklist.query.filter_by(emergency_id=emergency_id).order_by(AssignmentChecklist.id.asc()).all()
	items = []
	for ac in assignment_checklists:
		checklist = db.session.get(Checklist, ac.checklist_id)
		sub_tasks = []
		for ast in AssignmentSubTask.query.filter_by(assignment_checklist_id=ac.id).order_by(AssignmentSubTask.id.asc()).all():
			sub_task = db.session.get(SubTask, ast.sub_task_id)
			sub_tasks.append({
				'id': ast.sub_task_id,
				'name': sub_task.name if sub_task else '',
				'description': sub_task.description if sub_task else '',
				'task_url': sub_task.task_url if sub_task else '',
				'task_completed': ast.task_completed,
				'task_completed_date': ast.task_completed_date,
			})
		items.append({
			'id': ac.id,
			'emergency_id': ac.emergency_id,
			'checklist_id': ac.checklist_id,
			'task_completed': ac.task_completed,
			'checklist_task_name': checklist.task_name if checklist else '',
			'checklist_task_description': checklist.task_description if checklist else '',
			'checklist_task_url': checklist.task_url if checklist else '',
			'sub_tasks': sub_tasks,
			'done': sum(1 for s in sub_tasks if s['task_completed']),
		})
	total = sum(len(i['sub_tasks']) for i in items)
	done = sum(i['done'] for i in items)
	return {'items': items, 'total': total, 'done': done, 'percent': round(done * 100 / total) if total else 0}


@emergencies.route('/emergency/<int:id>/reliefweb')
@login_required
def emergency_reliefweb(id):
	"""The "On ReliefWeb" section of an emergency page (htmx, loaded after the page)."""
	from SIMS_Portal.emergencies.reliefweb import documents_for
	emergency = db.session.get(Emergency, id)
	if emergency is None or not can_view_emergency(current_user, emergency):
		abort(404)
	found = documents_for(emergency.emergency_glide)
	if not found or not (found['visuals'] or found['documents']):
		return ''
	return render_template('emergencies/_reliefweb.html', rw=found, emergency=emergency)


@emergencies.route('/emergency/<int:id>', methods=['GET', 'POST'])
@login_required
def view_emergency(id):
	emergency_info = db.session.query(Emergency, EmergencyType, NationalSociety).\
		outerjoin(EmergencyType, EmergencyType.emergency_type_go_id == Emergency.emergency_type_id).\
		outerjoin(NationalSociety, NationalSociety.ns_go_id == Emergency.emergency_location_id).\
		filter(Emergency.id == id).first()
	# removed emergencies are for admins only
	if emergency_info is None or not can_view_emergency(current_user, emergency_info.Emergency):
		abort(404)
	emergency = emergency_info.Emergency
	is_active = emergency.emergency_status == 'Active'
	today = datetime.today()

	# coordinators whose rights are in force (see permissions.py), and admins
	user_is_sims_co = is_sims_co(current_user, emergency)
	user_can_coordinate = can_coordinate(current_user, emergency)

	# everyone on the response: active assignments, grouped into coordinators, remote
	# supporters and field / other roles (any role not in the first two, so nobody is hidden)
	team_rows = db.session.query(Assignment, User, NationalSociety).\
		join(User, User.id == Assignment.user_id).\
		outerjoin(NationalSociety, NationalSociety.ns_go_id == User.ns_id).\
		filter(Assignment.emergency_id == id, Assignment.assignment_status == 'Active').\
		order_by(User.firstname, User.lastname).all()
	team = {'coordinator': [], 'remote': [], 'field': []}
	for row in team_rows:
		team[role_group(row.Assignment.role)].append(row)
	people_ids = {row.User.id for row in team_rows}
	week_ago = (today - timedelta(days=7)).date()
	joined_this_week = len({row.User.id for row in team_rows if row.Assignment.start_date and row.Assignment.start_date >= week_ago})

	# the current user's remote support assignment: where they upload products and give learnings
	my_assignment = next((row.Assignment for row in team['remote'] if row.User.id == current_user.id), None)
	my_any_assignment = my_assignment or next((row.Assignment for row in team_rows if row.User.id == current_user.id), None)

	# availability: this week's day-by-day count, the current user's report, and who is available
	this_week_keys, next_week_keys = availability_timeframes(today)
	week_dates, frequency_count = emergency_availability_chart_data(id)
	availability_results = db.session.query(Availability).filter(
		Availability.emergency_id == id, Availability.user_id == current_user.id,
		Availability.timeframe.in_(this_week_keys)
	).order_by(Availability.created_at.desc()).first()
	available_this_week = []
	for user, availability in db.session.query(User, Availability).join(Availability, User.id == Availability.user_id).filter(
			Availability.emergency_id == id, Availability.timeframe.in_(this_week_keys)).order_by(User.firstname).all():
		available_this_week.append({'user': user, 'days': available_weekdays(availability.dates)})
	available_next_week_count = db.session.query(func.count(func.distinct(Availability.user_id))).filter(
		Availability.emergency_id == id, Availability.timeframe.in_(next_week_keys)).scalar()
	week_days = []
	for i, iso in enumerate(week_dates):
		day = datetime.strptime(iso, '%Y-%m-%d')
		week_days.append({'date': day, 'count': frequency_count[i], 'is_today': day.date() == today.date()})
	covered_days = sum(1 for d in week_days if d['count'])

	# products: members-only ones too, as this page needs a login
	emergency_products = emergency_products_query(id)
	all_products = emergency_products.options(joinedload(Portfolio.creator)).order_by(Portfolio.created_at.desc()).all()
	pending_products = [p for p in all_products if p.product_status == 'Pending Approval']
	public_count = sum(1 for p in all_products if is_public_product(p))
	product_types = sorted({p.type for p in all_products if p.type})
	# response period, for closed emergencies: activation to the last product or assignment end
	ends = [as_datetime(p.created_at) for p in all_products if p.created_at]
	ends += [as_datetime(row.Assignment.end_date) for row in team_rows if row.Assignment.end_date and row.Assignment.end_date <= today.date()]
	period_end = today if is_active else max(ends + [emergency.created_at or today])
	response_days = max(1, (period_end - emergency.created_at).days + 1) if emergency.created_at else None
	product_spark = cumulative_series([p.created_at for p in all_products], emergency.created_at, period_end)

	check_for_story = db.session.query(Story).filter(Story.emergency_id == id).first()
	existing_reviews = db.session.query(Review).filter(Review.emergency_id == id).order_by(Review.created_at.desc()).all()

	# assignment reviews (learnings), shown only above a threshold to protect who said what
	learning_count = db.session.query(Learning).join(Assignment, Assignment.id == Learning.assignment_id).filter(Assignment.emergency_id == id).count()
	learning_sql = 'SELECT AVG(overall_score) as "Overall", AVG(got_support) as "Support", AVG(internal_resource) as "Internal resources", AVG(external_resource) as "External resources", AVG(clear_tasks) as "Task clarity", AVG(field_communication) as "Field communication", AVG(clear_deadlines) as "Deadlines", AVG(coordination_tools) as "Coordination tools" FROM learning'
	this_response = db.session.execute(text(learning_sql + ' JOIN assignment ON assignment.id = learning.assignment_id WHERE assignment.emergency_id = :emergency_id'), {'emergency_id': id}).first()._asdict()
	all_responses = db.session.execute(text(learning_sql)).first()._asdict()
	learning_scores = [
		{'label': key, 'value': round(float(this_response[key] or 0), 1), 'average': round(float(all_responses[key] or 0), 1)}
		for key in this_response
	]

	# GitHub issues synced for this emergency, each with its assignees matched to
	# Portal members by GitHub username (GitHub usernames ignore case)
	issues_list = github_issues_for_repo(emergency.github_repo)
	open_issues = [i for i in issues_list if i.state == 'open']

	checklist = emergency_checklist(id) if user_can_coordinate else None

	activity = emergency_activity(
		emergency,
		[(row.Assignment, row.User) for row in team_rows],
		all_products, existing_reviews, check_for_story,
	)

	# a new emergency whose Slack channel the Portal just created
	show_slack_modal = request.args.get('show_slack_modal', False) == 'True'

	return render_template(
		'emergency.html',
		title=emergency.emergency_name,
		emergency=emergency,
		emergency_info=emergency_info,
		is_active=is_active,
		user_is_sims_co=user_is_sims_co,
		can_coordinate=user_can_coordinate,
		team=team,
		people_count=len(people_ids),
		joined_this_week=joined_this_week,
		my_assignment=my_assignment,
		my_any_assignment=my_any_assignment,
		availability_results=availability_results,
		available_this_week=available_this_week,
		available_next_week_count=available_next_week_count,
		week_days=week_days,
		covered_days=covered_days,
		current_weekday=today.weekday(),
		all_products=all_products,
		pending_products=pending_products,
		public_count=public_count,
		product_types=product_types,
		product_spark=product_spark,
		check_for_story=check_for_story,
		existing_reviews=existing_reviews,
		learning_count=learning_count,
		learning_scores=learning_scores,
		issues_list=issues_list,
		open_issues=open_issues,
		checklist=checklist,
		activity=activity,
		response_days=response_days,
		period_end=period_end,
		show_slack_modal=show_slack_modal,
		today=today,
		chk_form=UpdateEmergenyChecklistForm(),
		request_board=request_board_context(emergency, current_user),
	)

@emergencies.route('/emergency/manage_checklist/update/task/<int:emergency_id>/<int:task_id>', methods=['POST'])
@login_required
def update_task_from_emergency(emergency_id, task_id):
	emergency = db.session.get(Emergency, emergency_id)
	if emergency is None:
		abort(404)
	if not can_manage_emergency_checklist(current_user, emergency):
		return deny()
	form = UpdateEmergenyChecklistForm()

	if form.validate_on_submit():
		task_completed_bool = form.task_completed.data
		if task_completed_bool == True:
			if form.complted_at.data == None:
				task_completed_date = datetime.now()
			else:
				task_completed_date = form.complted_at.data
		else:
			task_completed_date = None

		db.session.query(AssignmentChecklist).filter(AssignmentChecklist.emergency_id == emergency_id).filter(AssignmentChecklist.checklist_id == task_id).update({"task_completed": task_completed_bool, "updated_at": task_completed_date})
		db.session.commit()
		flash('Task successfully updated.', 'success')

	return redirect(url_for('emergencies.view_emergency', id=emergency_id))

@emergencies.route('/emergency/edit/<int:id>', methods=['GET', 'POST'])
@login_required
def edit_emergency(id):
	emergency_info = db.session.get(Emergency, id)
	if emergency_info is None:
		abort(404)
	if not can_edit_emergency(current_user, emergency_info):
		return deny()
	form = UpdateEmergencyForm()
	if form.validate_on_submit():
		emergency_info.emergency_name = form.emergency_name.data
		try:
			emergency_info.emergency_location_id = form.emergency_location_id.data.ns_go_id
		except:
			pass
		try:
			selected_id = form.emergency_type_id.data.emergency_type_go_id
			db.session.query(Emergency).filter(Emergency.id==id).update({'emergency_type_id':selected_id})
		except:
			pass
		try:
			emergency_info.emergency_go_id = form.emergency_go_id.data
		except:
			pass
		emergency_info.emergency_glide = form.emergency_glide.data
		emergency_info.activation_details = form.activation_details.data
		emergency_info.slack_channel = form.slack_channel.data
		emergency_info.dropbox_url = form.dropbox_url.data
		emergency_info.github_repo = form.github_repo.data
		db.session.commit()
		flash('Emergency record updated!', 'success')

		log_message = f"[INFO] User {current_user.id} edited emergency {emergency_info.emergency_name}."
		new_log = Log(message=log_message, user_id=current_user.id)
		db.session.add(new_log)
		db.session.commit()

		return redirect(url_for('emergencies.view_emergency', id=id))
	elif request.method == 'GET':
		# preselect the current country and type (blank used to look as if they were unset)
		form.emergency_location_id.data = db.session.query(NationalSociety).filter(NationalSociety.ns_go_id == emergency_info.emergency_location_id).first()
		form.emergency_type_id.data = db.session.query(EmergencyType).filter(EmergencyType.emergency_type_go_id == emergency_info.emergency_type_id).first()
		form.emergency_name.data = emergency_info.emergency_name
		form.emergency_glide.data = emergency_info.emergency_glide
		form.emergency_go_id.data = emergency_info.emergency_go_id
		form.activation_details.data = emergency_info.activation_details
		form.slack_channel.data = emergency_info.slack_channel
		form.dropbox_url.data = emergency_info.dropbox_url
		form.github_repo.data = emergency_info.github_repo
	return render_template('emergency_edit.html', title='Edit ' + emergency_info.emergency_name, form=form, emergency_info=emergency_info)

@emergencies.route('/emergency/refresh_github/<int:id>', methods=['POST'])
@login_required
def refresh_emergency_github(id):
	emergency_github_repo = db.session.get(Emergency, id)
	if emergency_github_repo is None:
		abort(404)
	if can_sync_emergency_github(current_user, emergency_github_repo):
		try:
			get_issues(emergency_github_repo.github_repo)
			flash('Sync with GitHub issues for this emergency successful.', 'success')
		except GitHubSyncError as e:
			flash(f'Could not sync GitHub issues for this emergency. {e}', 'warning')
		return redirect(url_for('emergencies.view_emergency', id=id))
	else:
		return deny()

@emergencies.route('/emergency/gantt/<int:id>')
@login_required
def emergency_gantt(id):
	"""
	The team timeline: every active assignment on the emergency as a bar from start to end,
	coordinators first. Open-ended assignments (remote support has no end date) run to today,
	or to the end of the response once it is closed.
	"""
	emergency_info = db.session.get(Emergency, id)
	if emergency_info is None or not can_view_emergency(current_user, emergency_info):
		abort(404)
	rows = db.session.query(Assignment, User).join(User, User.id == Assignment.user_id).\
		filter(Assignment.emergency_id == id, Assignment.assignment_status == 'Active').\
		order_by(Assignment.start_date.asc()).all()
	today = datetime.today().date()
	starts = [a.start_date for a, _ in rows if a.start_date]
	ends = [a.end_date for a, _ in rows if a.end_date]
	start = min(starts + ([emergency_info.created_at.date()] if emergency_info.created_at else []), default=today)
	if emergency_info.emergency_status == 'Active':
		end = max(ends + [today])
	else:
		end = max(ends + starts + [start])
	span = max((end - start).days, 1)

	order = {'coordinator': 0, 'field': 1, 'remote': 2}
	bars = []
	for assignment, user in sorted(rows, key=lambda r: (order[role_group(r[0].role)], r[0].start_date or start)):
		a_start = assignment.start_date or start
		a_end = assignment.end_date or end
		bars.append({
			'assignment': assignment, 'user': user, 'group': role_group(assignment.role),
			'start': a_start, 'end': assignment.end_date, 'open_ended': assignment.end_date is None,
			'x': round(max((a_start - start).days, 0) / span * 100, 2),
			'w': round(max((min(a_end, end) - a_start).days, 1) / span * 100, 2),
		})
	# month ticks along the axis
	ticks = []
	month = start.replace(day=1)
	while month <= end:
		if month >= start:
			ticks.append({'label': month.strftime('%b %Y' if month.month == 1 or not ticks else '%b'), 'x': round((month - start).days / span * 100, 2)})
		month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
	today_x = round((today - start).days / span * 100, 2) if start <= today <= end else None

	return render_template('emergency_gantt.html', title='Team timeline', emergency_info=emergency_info, bars=bars,
		start=start, end=end, ticks=ticks, today_x=today_x)

@emergencies.route('/emergency/closeout/<int:id>', methods=['POST'])
@login_required
def closeout_emergency(id):
	if can_close_emergency(current_user):
		try:
			# set on the record (not a bulk update) so closed_at is recorded too; coordinator
			# rights end a set time after it (permissions.py)
			db.get_or_404(Emergency, id).emergency_status = 'Closed'
			db.session.commit()

			# request learnings from remote supporters
			request_learnings(id)

			current_app.logger.info("Emergency-{} has been closed out.".format(id))
			flash("Emergency closed out.", 'success')
		except:
			flash("Error closing emergency. Check that the emergency ID exists.")
		return redirect(url_for('main.dashboard'))
	else:
		return deny()

@emergencies.route('/emergency/delete/<int:id>', methods=['POST'])
@login_required
def delete_emergency(id):
	if can_delete_emergency(current_user):
		try:
			db.session.query(Emergency).filter(Emergency.id==id).update({'emergency_status':'Removed'})
			db.session.commit()
			flash("Emergency deleted.", 'success')

			emergency_info = db.session.query(Emergency).filter(Emergency.id==id).first()
			log_message = f"[WARNING] User {current_user.id} deleted emergency {emergency_info.emergency_name}."
			new_log = Log(message=log_message, user_id=current_user.id)
			db.session.add(new_log)
			db.session.commit()

		except:
			flash("Error deleting emergency. Check that the emergency ID exists.")
		return redirect(url_for('main.dashboard'))
	else:
		return deny()

@emergencies.route('/api/emergencies', methods=['GET'])
def api_get_emergencies():
	status_param = request.args.get('status')
	emergency_id_param = request.args.get('emergency_id')
	iso3_param = request.args.get('iso3')

	# subquery establishes custom column for assignment_counter
	subquery = (
		db.session.query(
			Assignment.emergency_id,
			func.count(Assignment.id).label("assignment_count")
		)
		.group_by(Assignment.emergency_id)
		.subquery()
	)

	# set aliases for the joined tables to distinguish
	emergency_alias = aliased(Emergency)
	emergency_type_alias = aliased(EmergencyType)
	national_society_alias = aliased(NationalSociety)

	query = (
		db.session.query(
			emergency_alias,
			emergency_type_alias.emergency_type_name,
			national_society_alias.iso3,
			national_society_alias.country_name,
			subquery.c.assignment_count
		)
		.outerjoin(subquery, emergency_alias.id == subquery.c.emergency_id)
		.join(emergency_type_alias, emergency_type_alias.id == emergency_alias.emergency_type_id)
		.join(national_society_alias, national_society_alias.ns_go_id == emergency_alias.emergency_location_id)
		.group_by(emergency_alias.id, emergency_type_alias.emergency_type_name, national_society_alias.iso3, national_society_alias.country_name, subquery.c.assignment_count)
	)

	# removed (deleted) emergencies are for admins only
	if not user_is_admin(current_user):
		query = query.filter(emergency_alias.emergency_status != 'Removed')

	if status_param:
		query = query.filter(emergency_alias.emergency_status == status_param)

	if emergency_id_param:
		query = query.filter(emergency_alias.emergency_go_id == emergency_id_param)

	if iso3_param:
		query = query.filter(national_society_alias.iso3 == iso3_param)

	emergencies = query.all()

	result = []
	for emergency, emergency_type_name, iso3, country_name, assignment_count in emergencies:
		result.append({
			'emergency_name': emergency.emergency_name,
			'go_emergency_id': emergency.emergency_go_id,
			'status': emergency.emergency_status,
			'emergency_type': emergency_type_name,
			'iso3': iso3,
			'country_name': country_name,
			'glide': emergency.emergency_glide,
			'assignment_count': assignment_count or 0  # set count to 0 if none
		})

	return jsonify(result)

@emergencies.route('/emergency/manage_checklist/update/subtask/<int:emergency_id>/<int:assignment_checklist_id>/<int:subtask_id>', methods=['POST'])
@login_required
def update_subtask_from_emergency(emergency_id, assignment_checklist_id, subtask_id):
	"""
	Mark a checklist sub-task done (or not done) from the emergency page. Coordinators and
	admins only. From htmx it answers with the refreshed checklist card and a toast;
	otherwise it redirects back to the page as before.
	"""
	from SIMS_Portal.models import AssignmentSubTask

	is_htmx = bool(request.headers.get('HX-Request'))

	def done(message, category):
		if is_htmx:
			response = make_response(render_template('emergencies/_checklist.html', checklist=emergency_checklist(emergency_id), emergency_id=emergency_id, chk_form=UpdateEmergenyChecklistForm(), today=datetime.today()))
			response.headers['HX-Trigger'] = json.dumps({'toast': {'message': message, 'tone': category}})
			return response
		flash(message, category)
		return redirect(url_for('emergencies.view_emergency', id=emergency_id))

	if not can_manage_emergency_checklist(current_user, db.session.get(Emergency, emergency_id)):
		if is_htmx:
			return '', 403
		return done('You do not have permission to edit this sub-task.', 'danger')

	ast = AssignmentSubTask.query.filter_by(assignment_checklist_id=assignment_checklist_id, sub_task_id=subtask_id).first()
	if not ast or ast.assignment_checklist.emergency_id != emergency_id:
		return done('Sub-task not found.', 'danger')

	completed = bool(request.form.get('task_completed'))
	if completed:
		try:
			completed_at = datetime.strptime(request.form.get('completed_at', ''), '%Y-%m-%d')
		except ValueError:
			completed_at = datetime.now()
		ast.task_completed = True
		ast.task_completed_date = completed_at
		ast.task_completed_by = current_user.id
	else:
		ast.task_completed = False
		ast.task_completed_date = None
	ast.updated_at = datetime.now()
	db.session.commit()

	# the checklist task is complete once all its sub-tasks are
	all_subtasks = AssignmentSubTask.query.filter_by(assignment_checklist_id=assignment_checklist_id).all()
	parent = db.session.get(AssignmentChecklist, assignment_checklist_id)
	if parent:
		parent.task_completed = all(s.task_completed for s in all_subtasks)
		parent.updated_at = datetime.now()
		db.session.commit()

	return done('Sub-task updated successfully.', 'success')
