from flask import current_app
from flask_wtf import FlaskForm
from flask_wtf.file import FileField, FileRequired, MultipleFileField
from wtforms import SelectField, SelectMultipleField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, Length, Optional

from SIMS_Portal.library.vocab import HAZARDS, LANGUAGES, LICENSES, REGIONS, SOFTWARE


class _Multi(SelectMultipleField):
	"""Checkbox lists: an unknown value is dropped rather than failing the whole form."""
	def pre_validate(self, form):
		allowed = {value for value, _ in self.choices}
		self.data = [v for v in (self.data or []) if v in allowed]


def _choices(values):
	return [(v, v) for v in values]


class TemplateForm(FlaskForm):
	"""A new template (with its file), or an existing product offered as one (file optional)."""
	title = StringField('Title', validators=[DataRequired(), Length(max=200)])
	type = SelectField('Product type', validators=[DataRequired()])
	description = TextAreaField('What it is', validators=[DataRequired()])
	file = FileField('Template file')
	source_files = MultipleFileField('Source files')
	software = _Multi('Software', choices=_choices(SOFTWARE))
	hazards = _Multi('Hazards', choices=_choices(HAZARDS))
	regions = _Multi('Regions', choices=_choices(REGIONS))
	languages = _Multi('Languages', choices=_choices(LANGUAGES))
	tags = StringField('Tags', validators=[Optional(), Length(max=400)])
	license = SelectField('Licence', choices=LICENSES, validators=[Optional()])
	usage_notes = TextAreaField('How to use it', validators=[Optional(), Length(max=5000)])
	submit = SubmitField('Save template')

	def __init__(self, *args, require_file=True, **kwargs):
		super().__init__(*args, **kwargs)
		self.type.choices = [('', 'Choose a type')] + _choices(current_app.config['PORTFOLIO_TYPES'])
		if require_file:
			self.file.validators = [FileRequired('Choose the template file to upload.')]


class VersionForm(FlaskForm):
	file = FileField('New file', validators=[FileRequired('Choose the new file.')])
	note = TextAreaField('What changed', validators=[Optional(), Length(max=2000)])
	source_files = MultipleFileField('Source files')
	image_file = FileField('New cover image')
	submit = SubmitField('Upload version')

