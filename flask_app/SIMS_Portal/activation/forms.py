from flask_wtf import FlaskForm
from sqlalchemy import asc
from wtforms import BooleanField, HiddenField, IntegerField, SelectMultipleField, StringField, TextAreaField
from wtforms.validators import DataRequired, Length, Optional
from wtforms.widgets import CheckboxInput, ListWidget
from wtforms_sqlalchemy.fields import QuerySelectField

from SIMS_Portal.models import Checklist, EmergencyType, NationalSociety


class MultiCheckboxField(SelectMultipleField):
	widget = ListWidget(prefix_label=False)
	option_widget = CheckboxInput()


class ActivationForm(FlaskForm):
	go_event_id = IntegerField('GO event', validators=[DataRequired()])
	emergency_name = StringField('Emergency name', validators=[DataRequired(), Length(min=5, max=100)])
	emergency_location_id = QuerySelectField(
		'Affected country (primary)', query_factory=lambda: NationalSociety.query.order_by(asc(NationalSociety.country_name)).all(),
		get_label='country_name', allow_blank=True, validators=[DataRequired()])
	emergency_type_id = QuerySelectField(
		'Emergency type', query_factory=lambda: EmergencyType.query.order_by(asc(EmergencyType.emergency_type_name)).all(),
		get_label='emergency_type_name', allow_blank=True, validators=[DataRequired()])
	emergency_glide = StringField('GLIDE number', validators=[Optional(), Length(max=20)])
	activation_details = TextAreaField('SIMS activation details', validators=[DataRequired(), Length(max=1000)])

	setup_slack = BooleanField('Create a Slack channel', default=True)
	slack_name = StringField('Channel name', validators=[Optional(), Length(max=80)])
	setup_github = BooleanField('Create a GitHub repository', default=True)
	github_name = StringField('Repository name', validators=[Optional(), Length(max=100)])
	setup_dropbox = BooleanField('Create a Dropbox folder', default=True)
	dropbox_name = StringField('Folder name', validators=[Optional(), Length(max=200)])
	setup_checklist = BooleanField('Assign the setup checklist', default=True)
	checklist_ids = MultiCheckboxField('Checklist tasks', coerce=int)

	confirm_duplicate = BooleanField('Create another record for this GO event anyway')
	step = HiddenField()

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.checklist_ids.choices = [(c.id, c.task_name or f'Checklist {c.id}') for c in Checklist.query.order_by(Checklist.id).all()]
