import markdown
from markdown.extensions import Extension

from flask import (
	request, render_template, url_for, flash, redirect,
	Blueprint, abort
)
from flask_login import (
	current_user, login_required
)
from sqlalchemy.sql import func

from SIMS_Portal import db
from SIMS_Portal.sanitize import render_markdown
from SIMS_Portal.models import (
	Story, Emergency, User, Assignment, Portfolio
)
from SIMS_Portal.stories.forms import (
	NewStoryForm, UpdateStoryForm
)
from SIMS_Portal.stories.utils import save_header
from SIMS_Portal.permissions import can_delete_story, can_view_story, can_write_story, deny

stories = Blueprint('stories', __name__)

# classes to handle custom styling based on markdown syntax
class HeadingClassExtension(Extension):
	def extendMarkdown(self, md):
		md.treeprocessors.register(HeadingClassProcessor(md), 'heading_class', 1)

class HeadingClassProcessor(markdown.treeprocessors.Treeprocessor):
	def run(self, root):
		for elem in root.iter():
			if elem.tag.startswith('h2') and len(elem.tag) == 2:
				elem.set('class', 'story_h2')
			elif elem.tag.startswith('h3') and len(elem.tag) == 2:
				elem.set('class', 'story_h3')

@stories.route('/story/<int:emergency_id>')
def view_story(emergency_id): 
	story_for_emergency = db.session.query(Story).filter(Story.emergency_id == emergency_id).first()
	# stories of removed emergencies are for admins only
	if story_for_emergency and can_view_story(current_user, db.session.get(Emergency, emergency_id)):
		story_data = story_for_emergency
		emergency_name = db.session.query(Story, Emergency).join(Emergency, Emergency.id == emergency_id).first()
		
		# alias distinct user id's as 'distinct_users'
		distinct_users = func.distinct(User.id).label('distinct_users')
		
		members_supporting = db.session.query(func.count(distinct_users)).select_from(Assignment).join(User, User.id == Assignment.user_id).join(Story, Story.emergency_id == Assignment.emergency_id).filter(Assignment.emergency_id == emergency_id, Assignment.assignment_status == 'Active').scalar()
		
		products_created = db.session.query(Portfolio, Emergency).join(Emergency, Emergency.id == Portfolio.emergency_id).filter(Emergency.id == emergency_id, Portfolio.product_status == 'Approved').count()
		
		story_data_html = render_markdown(story_data.entry, extensions=[HeadingClassExtension()])
		
		return render_template('story.html', title=emergency_name.Emergency.emergency_name + ' response story', story_data_html=story_data_html, story_data=story_data, emergency_name=emergency_name, members_supporting=members_supporting, products_created=products_created)
	else:
		return render_template('errors/404.html'), 404

@stories.route('/story/create/<int:emergency_id>', methods=["GET", "POST"])
@login_required
def create_story(emergency_id): 
	emergency = db.session.get(Emergency, emergency_id)
	if emergency is None:
		abort(404)
	if not can_write_story(current_user, emergency):
		return deny()
	form = NewStoryForm()
	check_existing = db.session.query(Story).filter(Story.emergency_id == emergency_id).all()
	if check_existing:
		flash('A story already exists for this emergency', 'danger')
		return redirect(url_for('emergencies.view_emergency', id=emergency_id))
	if request.method == 'POST':
		if form.validate_on_submit():
			if form.header_image.data:
				header_file = save_header(form.header_image.data)
			else:
				header_file = 'default-banner.png'
			story = Story(header_image=header_file, header_caption=form.header_caption.data, entry=form.entry.data, emergency_id=emergency_id)
			db.session.add(story)
			db.session.commit()
			flash('New story added!', 'success')
			return redirect(url_for('stories.view_story', emergency_id = emergency_id))
	# the form, or the form again with its errors (this used to return nothing on a failed POST)
	emergency_name = db.session.query().with_entities(Emergency.emergency_name).filter(Emergency.id == emergency_id).first()
	return render_template('story_create.html', title='Write the response story', form=form, emergency_name=emergency_name, emergency_id=emergency_id, story=None)

@stories.route('/story/edit/<int:emergency_id>', methods=["GET", "POST"])
@login_required
def edit_story(emergency_id): 
	emergency = db.session.get(Emergency, emergency_id)
	if emergency is None:
		abort(404)
	if not can_write_story(current_user, emergency):
		return deny()
	form = UpdateStoryForm()
	story = db.session.query(Story).filter(Story.emergency_id == emergency_id).first()
	if story is None:
		return redirect(url_for('stories.create_story', emergency_id=emergency_id))
	if request.method == 'POST':
		if form.header_image.data:
			header_file = save_header(form.header_image.data)
		else:
			header_file = story.header_image
		header_caption = form.header_caption.data
		story.header_image = header_file
		story.header_caption = header_caption 
		story.entry = form.entry.data
		db.session.commit()
		flash('The story has been updated', 'success')
		return redirect(url_for('stories.view_story', emergency_id=story.emergency_id))
	else:
		emergency_name = db.session.query().with_entities(Emergency.emergency_name).filter(Emergency.id == emergency_id).first()
		form.header_caption.data = story.header_caption
		form.entry.data = story.entry
		return render_template('story_edit.html', title='Edit the response story', form=form, emergency_name=emergency_name, emergency_id=emergency_id, story=story)
	
@stories.route('/story/delete/<int:emergency_id>', methods=['POST'])
@login_required
def delete_story(emergency_id):
	if can_delete_story(current_user):
		try:
			db.session.query(Story).filter(Story.emergency_id==emergency_id).delete()
			db.session.commit()
			flash("Story deleted.", 'success')
		except:
			flash("Error deleting emergency. Check that the emergency ID exists.", 'danger')
		return redirect(url_for('emergencies.view_emergency', id = emergency_id))
	else:
		return deny()
