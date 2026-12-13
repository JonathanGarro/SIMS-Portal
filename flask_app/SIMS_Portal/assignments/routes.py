
from flask import (
	request, render_template, url_for, flash, Blueprint, current_app, redirect, abort
)
from flask_login import (
	current_user, login_required
)

from SIMS_Portal.permissions import (
	COORDINATOR_ROLE, admin_required, can_change_coordinator_assignment, can_create_assignment,
	can_edit_assignment, can_remove_assignment, deny
)
from SIMS_Portal.models import Assignment, User, Emergency, Portfolio, Log
from SIMS_Portal.users.utils import send_slack_dm
from SIMS_Portal import db
from SIMS_Portal.assignments.forms import (
	NewAssignmentForm, UpdateAssignmentForm
)

assignments = Blueprint('assignments', __name__)

@assignments.route('/assignment/new', methods=['GET', 'POST'])
@admin_required
def new_assignment():
	# can create an assignment on any emergency, so admins only; coordinators use
	# /assignment/new/<emergency id>, which checks they coordinate that emergency
	form = NewAssignmentForm()
	if form.validate_on_submit():
		assignment = Assignment(user_id=form.user_id.data.id, emergency_id=form.emergency_id.data.id, start_date=form.start_date.data, end_date=form.end_date.data, role=form.role.data, assignment_details=form.assignment_details.data, remote=form.remote.data)
		db.session.add(assignment)
		db.session.commit()
		flash('New assignment successfully created.', 'success')
		
		log_message = f"[INFO] User {current_user.id} created an assignment for {assignment.user_id}."
		new_log = Log(message=log_message, user_id=current_user.id)
		db.session.add(new_log)
		db.session.commit()
		
		return redirect(url_for('main.dashboard'))
	return render_template('create_assignment.html', title='New Assignment', form=form)

@assignments.route('/assignment/new/<int:dis_id>', methods=['GET', 'POST'])
@login_required
def new_assignment_from_disaster(dis_id):
	emergency_info = db.session.get(Emergency, dis_id)
	if emergency_info is None:
		abort(404)
	if not can_create_assignment(current_user, emergency_info):
		return deny()
	existing_supporters = db.session.query(Emergency, Assignment).join(Assignment, Assignment.emergency_id == Emergency.id).filter(Emergency.id == dis_id, Assignment.role == 'Remote IM Support').all()
	
	existing_supporters_ids = [assignment.user_id for _, assignment in existing_supporters]
	
	form = NewAssignmentForm()

	if request.method == 'POST':
		assignment = Assignment(
			user_id=form.user_id.data.id, 
			emergency_id=dis_id, 
			start_date=form.start_date.data, 
			end_date=form.end_date.data, 
			role=form.role.data, 
			assignment_details=form.assignment_details.data, 
			remote=form.remote.data)
		
		# check that remote IM supporter not already assigned
		if form.role.data == "Remote IM Support" and form.user_id.data.id in existing_supporters_ids:
			flash("That member is already assigned as a remote supporter", "danger")
			return redirect(url_for('assignments.new_assignment_from_disaster', dis_id=dis_id))
		
		# enforce dates on all other types of assignments
		if form.role.data != "Remote IM Support" and not form.end_date.data:
			flash("This assignment role requires start and end dates", "danger")
			return redirect(url_for('assignments.new_assignment_from_disaster', dis_id=dis_id))
		
		db.session.add(assignment)
		db.session.commit()
		
		log_message = f"[INFO] User {current_user.id} created an assignment for user {assignment.user_id}."
		new_log = Log(message=log_message, user_id=current_user.id)
		db.session.add(new_log)
		db.session.commit()
		
		# attempt to send slack message to user after successful assignment creation
		try:
			this_user = db.session.query(User).filter(User.id == form.user_id.data.id).first()
			message = 'Hi {}, you have been assigned to the {} response operation in the SIMS Portal. Be sure to use the <{}/assignment/{}|Report Availability feature on your assignment> to help the SIMS Remote Coordinator better plan for coverage of important tasks! '.format(this_user.firstname, emergency_info.emergency_name, current_app.config['ROOT_URL'], str(assignment.id))
			send_slack_dm(message, this_user.slack_id)
			
		# skip slack message if slack is down or user doesn't have slack ID filled in
		except Exception as e:
			current_app.logger.error('Slack message to user #{}: {}'.format(form.user_id.data.id, e))
		flash('New assignment successfully created.', 'success')
		return redirect(url_for('emergencies.view_emergency', id=dis_id))
	return render_template('create_assignment_from_disaster.html', title='New Assignment', form=form, emergency_info=emergency_info)

@assignments.route('/assignment/<int:id>')
@login_required
def view_assignment(id):
	assignment_info = db.session.query(Assignment, User, Emergency).join(User).join(Emergency).filter(Assignment.id == id).first()
	if assignment_info is None:
		abort(404)
	
	assignment_portfolio = db.session.query(Portfolio).filter(Portfolio.assignment_id==id, Portfolio.product_status != 'Removed').all()
	count_assignment_portfolio = len(assignment_portfolio)
	
	return render_template('assignment_view.html', assignment_info=assignment_info, assignment_portfolio=assignment_portfolio, count_assignment_portfolio=count_assignment_portfolio)

@assignments.route('/assignment/edit/<int:id>', methods=['GET', 'POST'])
@login_required
def edit_assignment(id):
	assignment_info = db.session.query(Assignment, User, Emergency).join(User).join(Emergency).filter(Assignment.id == id).first()
	if assignment_info is None:
		abort(404)
	this_assignment = assignment_info.Assignment
	# the same people the assignment page offers "Edit Assignment" to
	if not can_edit_assignment(current_user, this_assignment):
		return deny()
	form = UpdateAssignmentForm(role=this_assignment.role, start_date=this_assignment.start_date, end_date=this_assignment.end_date, assignment_details=this_assignment.assignment_details, hours=this_assignment.hours)

	if form.validate_on_submit():
		# a member editing their own assignment can't make themselves a coordinator, or
		# extend a coordinator assignment (and with it their coordinator rights)
		changes_coordinator_terms = (
			COORDINATOR_ROLE in (form.role.data, this_assignment.role)
			and (form.role.data != this_assignment.role or form.start_date.data != this_assignment.start_date or form.end_date.data != this_assignment.end_date)
		)
		if changes_coordinator_terms and not can_change_coordinator_assignment(current_user, this_assignment):
			flash("Only this emergency's coordinators or an administrator can change the role or dates of a SIMS Remote Coordinator assignment.", 'danger')
			return render_template('assignment_edit.html', form=form, assignment_info=assignment_info), 403
		this_assignment.role = form.role.data
		this_assignment.start_date = form.start_date.data
		this_assignment.end_date = form.end_date.data
		this_assignment.assignment_details = form.assignment_details.data
		this_assignment.hours = form.hours.data
		db.session.commit()
		flash('Assignment record updated!', 'success')
		
		log_message = f"[INFO] User {current_user.id} edited an assignment for {this_assignment.user_id}."
		new_log = Log(message=log_message, user_id=current_user.id)
		db.session.add(new_log)
		db.session.commit()
		
		return redirect(url_for('assignments.view_assignment', id=this_assignment.id))
	
	return render_template('assignment_edit.html', form=form, assignment_info=assignment_info)

@assignments.route('/assignment/delete/<int:id>', methods=['POST'])
@login_required
def delete_assignment(id):
	user_assignment = db.session.query(Assignment, User).join(User, User.id == Assignment.user_id).filter(Assignment.id == id).first()
	if user_assignment is None:
		abort(404)
	if can_remove_assignment(current_user, user_assignment.Assignment):
		try:
			db.session.query(Assignment).filter(Assignment.id==id).update({'assignment_status':'Removed'})
			db.session.commit()
			flash("Assignment deleted.", 'success')
			
			log_message = f"[WARNING] User {current_user.id} deleted assignment {user_assignment.Assignment.id} for user {user_assignment.User.id}."
			new_log = Log(message=log_message, user_id=current_user.id)
			db.session.add(new_log)
			db.session.commit()
		except:
			flash("Error deleting assignment. Check that the assignment ID exists.")
		return redirect(url_for('main.dashboard'))
	else:
		return deny()
