from SIMS_Portal import db, login_manager
from flask import current_app
from itsdangerous import URLSafeTimedSerializer as Serializer
from datetime import datetime
from flask_login import UserMixin
from sqlalchemy import event
from sqlalchemy.sql import func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.hybrid import hybrid_property
import requests

# Accounts in these states can't sign in: Pending is waiting for an admin to approve it, Removed
# was deleted by its owner or an admin. 'Inactive' only means no recent login and can still sign in.
BLOCKED_ACCOUNT_STATUSES = ('Pending', 'Removed')


@login_manager.user_loader
def load_user(user_id):
	# also ends any session or remember-me cookie an account had before it was blocked
	user = db.session.get(User, int(user_id))
	if user is None or user.status in BLOCKED_ACCOUNT_STATUSES:
		return None
	return user

user_profile = db.Table('user_profile',
	db.Column('user_id', db.Integer, db.ForeignKey('user.id')),
	db.Column('profile_id', db.Integer, db.ForeignKey('profile.id')),
	db.Column('tier', db.Integer)
)

user_skill = db.Table('user_skill',
	db.Column('user_id', db.Integer, db.ForeignKey('user.id')),
	db.Column('skill_id', db.Integer, db.ForeignKey('skill.id')),
	db.UniqueConstraint('user_id', 'skill_id', name='uq_user_skill_user_skill_id'),
)

user_language = db.Table('user_language',
	db.Column('user_id', db.Integer, db.ForeignKey('user.id')),
	db.Column('language_id', db.Integer, db.ForeignKey('language.id')),
	db.UniqueConstraint('user_id', 'language_id', name='uq_user_language_user_language_id'),
)

user_badge = db.Table('user_badge',
	db.Column('user_id', db.Integer, db.ForeignKey('user.id')),
	db.Column('badge_id', db.Integer, db.ForeignKey('badge.id')),
	db.Column('assigner_id', db.Integer),
	db.Column('assigner_justify', db.Text),
	db.Column('created_date', db.DateTime, server_default=func.now()),
	db.Column('updated_date', db.DateTime, onupdate=func.now())
)

user_workinggroup = db.Table('user_workinggroup',
	db.Column('user_id', db.Integer, db.ForeignKey('user.id')),
	db.Column('workinggroup_id', db.Integer, db.ForeignKey('workinggroup.id'))
)

class Task(db.Model):
	__tablename__ = 'task'

	id = db.Column(db.Integer, primary_key=True)
	task_id = db.Column(db.Integer) # github issue id
	repo = db.Column(db.String(100))
	name = db.Column(db.String(500))
	state = db.Column(db.String(10))
	created_by_gh = db.Column(db.String(100)) # github name of creator
	url = db.Column(db.String(500))
	assignees_gh = db.Column(db.String(500), nullable=True) # list of github names of people assigned
	created_at = db.Column(db.DateTime)

	date_added = db.Column(db.DateTime, server_default=func.now())
	date_modified = db.Column(db.DateTime, onupdate=func.now())

	def __repr__(self):
		return f"Task({self.id}, {self.name}, {self.state})"

class JobRun(db.Model):
	"""One run of a background job, scheduled or started from the manual refresh page."""
	__tablename__ = 'job_run'
	__table_args__ = (db.Index('ix_job_run_job_id_started_at', 'job_id', 'started_at'),)

	id = db.Column(db.Integer, primary_key=True)
	job_id = db.Column(db.String(100), nullable=False)  # scheduler job id, or manual refresh name
	trigger = db.Column(db.String(20), nullable=False)  # 'scheduled' or 'manual'
	user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)  # who ran it, for manual runs
	started_at = db.Column(db.DateTime, nullable=False)  # UTC
	finished_at = db.Column(db.DateTime)  # UTC; empty while running, or if the process died mid-run
	status = db.Column(db.String(20), nullable=False)  # 'running', 'success' or 'failed'
	error = db.Column(db.Text)

	def __repr__(self):
		return f"JobRun({self.job_id}, {self.trigger}, {self.status})"

class Job(db.Model):
	"""A background job in the Postgres-backed queue (see SIMS_Portal/jobs). Workers claim
	rows with SELECT ... FOR UPDATE SKIP LOCKED, so several can run side by side."""
	__tablename__ = 'job'
	__table_args__ = (
		db.Index('ix_job_claim', 'queue', 'status', 'run_at'),
		db.UniqueConstraint('idempotency_key', name='uq_job_idempotency_key'),
	)

	id = db.Column(db.Integer, primary_key=True)
	name = db.Column(db.String(100), nullable=False)  # registered task name
	queue = db.Column(db.String(50), nullable=False, server_default='default')
	payload = db.Column(JSONB, nullable=False, server_default=db.text("'{}'::jsonb"))  # keyword arguments
	status = db.Column(db.String(20), nullable=False, server_default='queued')  # queued, running, succeeded, failed, cancelled
	attempts = db.Column(db.Integer, nullable=False, server_default='0')
	max_attempts = db.Column(db.Integer, nullable=False, server_default='5')
	run_at = db.Column(db.DateTime, nullable=False)  # UTC; not before this
	idempotency_key = db.Column(db.String(200))  # a second enqueue with the same key returns this job
	locked_at = db.Column(db.DateTime)  # UTC; when a worker claimed it
	locked_by = db.Column(db.String(100))  # worker id (host:pid)
	last_error = db.Column(db.Text)
	result = db.Column(JSONB)  # what the task returned, if JSON-friendly (counts, ids)
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())
	finished_at = db.Column(db.DateTime)  # UTC

	def __repr__(self):
		return f"Job({self.id}, {self.name}, {self.status}, attempt {self.attempts}/{self.max_attempts})"


class ProductAsset(db.Model):
	"""A file the Portal stores for a product (the original upload, its cover), by storage key."""
	__tablename__ = 'product_asset'
	__table_args__ = (db.Index('ix_product_asset_product_id_kind', 'product_id', 'kind'),)

	id = db.Column(db.Integer, primary_key=True)
	product_id = db.Column(db.Integer, db.ForeignKey('portfolio.id', ondelete='CASCADE'), nullable=False)
	kind = db.Column(db.String(20), nullable=False)  # 'original' or 'cover'
	storage_key = db.Column(db.String(500), nullable=False)  # key in the storage backend (S3 key or local path)
	filename = db.Column(db.String(300))  # the name the member uploaded it under
	content_type = db.Column(db.String(150))
	size_bytes = db.Column(db.BigInteger)
	width = db.Column(db.Integer)
	height = db.Column(db.Integer)
	source = db.Column(db.String(20))  # covers: 'uploaded' by the member or 'generated'
	# the version this file belongs to ('original' and 'source' files); empty means version 1
	# of a product that has never had a second version (see library/versions.py)
	version_id = db.Column(db.Integer, db.ForeignKey('product_version.id', ondelete='CASCADE'), index=True)
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())

	def __repr__(self):
		return f"ProductAsset({self.product_id}, {self.kind}, {self.storage_key})"


class ProductReviewEvent(db.Model):
	"""
	One step in a product's public-sharing review (SIMS_Portal/portfolios/reviews.py):
	the member asking again after changes, or a reviewer's decision with its reason.
	"""
	__tablename__ = 'product_review_event'
	__table_args__ = (db.Index('ix_product_review_event_product_id_created_at', 'product_id', 'created_at'),)

	id = db.Column(db.Integer, primary_key=True)
	product_id = db.Column(db.Integer, db.ForeignKey('portfolio.id', ondelete='CASCADE'), nullable=False)
	action = db.Column(db.String(20), nullable=False)  # 'requested', 'resubmitted', 'approved' or 'rejected'
	actor_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))  # reviewer or member
	reason = db.Column(db.String(50))  # rejections: a key of reviews.REJECT_REASONS
	note = db.Column(db.Text)  # the reviewer's explanation, or the member's note on what changed
	waited_seconds = db.Column(db.Integer)  # decisions: how long the request waited for it
	via = db.Column(db.String(20), nullable=False, server_default='web')  # 'web' or 'slack'
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())

	def __repr__(self):
		return f"ProductReviewEvent({self.product_id}, {self.action}, {self.actor_id})"


class ProductVersion(db.Model):
	"""
	One version of a product's file. Products start with none (their file is version 1);
	the first "upload new version" records version 1 from what is there, then version 2.
	The product keeps its id and URL; downloads serve the newest version's file.
	"""
	__tablename__ = 'product_version'
	__table_args__ = (db.UniqueConstraint('product_id', 'number', name='uq_product_version_number'),)

	id = db.Column(db.Integer, primary_key=True)
	product_id = db.Column(db.Integer, db.ForeignKey('portfolio.id', ondelete='CASCADE'), nullable=False)
	number = db.Column(db.Integer, nullable=False)
	note = db.Column(db.Text)  # the changelog entry ("fixed the legend")
	created_by_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())

	def __repr__(self):
		return f"ProductVersion({self.product_id}, v{self.number})"


class ProductTemplate(db.Model):
	"""
	A product offered for reuse in the template library: a map layout, a QGIS or ArcGIS
	project, a report or infographic template, a dashboard, a script. Its files are the
	product's ('original' and 'source' assets, by version). Members-only unless an admin
	makes it public (for openly licensed templates).
	"""
	__tablename__ = 'product_template'

	id = db.Column(db.Integer, primary_key=True)
	product_id = db.Column(db.Integer, db.ForeignKey('portfolio.id', ondelete='CASCADE'), nullable=False, unique=True)
	software = db.Column(JSONB, nullable=False, default=list, server_default=db.text("'[]'::jsonb"))
	hazards = db.Column(JSONB, nullable=False, default=list, server_default=db.text("'[]'::jsonb"))
	regions = db.Column(JSONB, nullable=False, default=list, server_default=db.text("'[]'::jsonb"))
	languages = db.Column(JSONB, nullable=False, default=list, server_default=db.text("'[]'::jsonb"))
	tags = db.Column(JSONB, nullable=False, default=list, server_default=db.text("'[]'::jsonb"))
	license = db.Column(db.String(100))
	usage_notes = db.Column(db.Text)
	public = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
	created_by_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())
	updated_at = db.Column(db.DateTime, onupdate=func.now())

	def __repr__(self):
		return f"ProductTemplate({self.product_id})"


class ProductLineage(db.Model):
	"""`product_id` was made from `source_id` (a template or an earlier product)."""
	__tablename__ = 'product_lineage'
	__table_args__ = (
		db.UniqueConstraint('product_id', 'source_id', name='uq_product_lineage_pair'),
		db.CheckConstraint('product_id <> source_id', name='ck_product_lineage_not_self'),
	)

	id = db.Column(db.Integer, primary_key=True)
	product_id = db.Column(db.Integer, db.ForeignKey('portfolio.id', ondelete='CASCADE'), nullable=False, index=True)
	source_id = db.Column(db.Integer, db.ForeignKey('portfolio.id', ondelete='CASCADE'), nullable=False, index=True)
	created_by_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())

	def __repr__(self):
		return f"ProductLineage({self.product_id} <- {self.source_id})"


class NotificationLog(db.Model):
	"""One notification sent (or skipped) through SIMS_Portal/notifications."""
	__tablename__ = 'notification_log'
	__table_args__ = (db.Index('ix_notification_log_user_id_created_at', 'user_id', 'created_at'),)

	id = db.Column(db.Integer, primary_key=True)
	user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), nullable=False)
	kind = db.Column(db.String(50), nullable=False)
	channel = db.Column(db.String(20), nullable=False)  # 'slack', 'email' or 'none'
	status = db.Column(db.String(20), nullable=False)  # 'sent', 'skipped' or 'failed'
	error = db.Column(db.Text)  # why it was skipped or failed
	job_id = db.Column(db.Integer)  # the queue job that delivered it (no FK: jobs are pruned)
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())

	def __repr__(self):
		return f"NotificationLog({self.user_id}, {self.kind}, {self.channel}, {self.status})"


class NotificationPreference(db.Model):
	"""How a member wants to hear about one kind of notification ('*' = every kind)."""
	__tablename__ = 'notification_preference'
	__table_args__ = (db.UniqueConstraint('user_id', 'kind', name='uq_notification_preference_user_kind'),)

	id = db.Column(db.Integer, primary_key=True)
	user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), nullable=False)
	kind = db.Column(db.String(50), nullable=False, server_default='*')
	channel = db.Column(db.String(20), nullable=False)  # 'auto', 'slack', 'email' or 'none'


class Log(db.Model):
	__tablename__ = 'log'

	id = db.Column(db.Integer, primary_key=True)
	message = db.Column(db.Text)
	user_id = db.Column(db.Integer)
	timestamp = db.Column(db.DateTime, default=db.func.current_timestamp())
	# filled in by the before_insert_update_log_type database trigger from the
	# message's leading [TAG] (see migration 4f2b1c9e7a30); the app doesn't set it
	log_type = db.Column(db.String(50))

	def __repr__(self):
		return f"Log({self.timestamp}: {self.message}"

class Acronym(db.Model):
	__tablename__ = 'acronym'

	id = db.Column(db.Integer, primary_key=True)
	acronym_eng = db.Column(db.String(255), nullable=True)
	def_eng = db.Column(db.Text, nullable=True)
	expl_eng = db.Column(db.Text, nullable=True)
	acronym_esp = db.Column(db.String(255), nullable=True)
	def_esp = db.Column(db.Text, nullable=True)
	expl_esp = db.Column(db.Text, nullable=True)
	acronym_fra = db.Column(db.String(255), nullable=True)
	def_fra = db.Column(db.Text, nullable=True)
	expl_fra = db.Column(db.Text, nullable=True)
	relevant_link = db.Column(db.String(), nullable=True)
	anonymous_submitter_name = db.Column(db.String(), nullable=True)
	anonymous_submitter_email = db.Column(db.String(), nullable=True)
	scope = db.Column(db.Text, nullable=True)
	field = db.Column(db.Text, nullable=True)

	associated_ns = db.Column(db.Integer, db.ForeignKey('nationalsociety.ns_go_id'))
	added_by = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
	approved_by = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)

	date_added = db.Column(db.DateTime, server_default=func.now())
	date_modified = db.Column(db.DateTime, onupdate=func.now())

	def __repr__(self):
		return f"{self.acronym_eng} - {self.def_eng}"

class Documentation(db.Model):
	__tablename__ = 'documentation'

	id = db.Column(db.Integer, primary_key=True)
	article_name = db.Column(db.String)
	url = db.Column(db.String)
	category = db.Column(db.String)
	summary = db.Column(db.String)
	featured = db.Column(db.Boolean)

	author_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
	portfolio_id = db.Column(db.Integer, db.ForeignKey('portfolio.id'))

	created_at = db.Column(db.DateTime, server_default=func.now())
	updated_at = db.Column(db.DateTime, onupdate=func.now())

class Profile(db.Model):
	__tablename__ = 'profile'

	id = db.Column(db.Integer, primary_key=True)
	name = db.Column(db.String)
	image = db.Column(db.String)

	def __repr__(self):
		return f"Profile('{self.name}')"

class Skill(db.Model):
	__tablename__ = 'skill'

	id = db.Column(db.Integer, primary_key=True)
	name = db.Column(db.String)
	category = db.Column(db.String)

	def __repr__(self):
		return f"Skill('{self.name}','{self.category}')"

class Language(db.Model):
	__tablename__ = 'language'

	id = db.Column(db.Integer, primary_key=True)
	name = db.Column(db.String)

	def __repr__(self):
		return f"Language('{self.name}')"

class Badge(db.Model):
	__tablename__ = 'badge'

	id = db.Column(db.Integer, primary_key=True)
	name = db.Column(db.String)
	badge_url = db.Column(db.String)
	description = db.Column(db.String)
	limited_edition = db.Column(db.Boolean, default=False)

	def __repr__(self):
		return f"Badge('{self.name}')"


class NationalSociety(db.Model):
	__tablename__ = 'nationalsociety'

	id = db.Column(db.Integer, primary_key=True)
	ns_name = db.Column(db.String(120), nullable=False)
	country_name = db.Column(db.String(120), nullable=False)
	ns_go_id = db.Column(db.Integer, unique=True)
	iso2 = db.Column(db.String(2))
	iso3 = db.Column(db.String(3))

	users = db.relationship('User', backref='national_society', lazy=True)
	acronyms = db.relationship('Acronym', backref='national_society', lazy=True)

	created_at = db.Column(db.DateTime, server_default=func.now())
	updated_at = db.Column(db.DateTime, onupdate=func.now())

class User(db.Model, UserMixin):
	__tablename__ = 'user'

	id = db.Column(db.Integer, primary_key=True)
	firstname = db.Column(db.String(40), nullable=False)
	lastname = db.Column(db.String(40), nullable=False)
	status = db.Column(db.String(20), default='Pending')
	birthday = db.Column(db.Date)
	email = db.Column(db.String(120), unique=True, nullable=False)
	password = db.Column(db.String(60), nullable=False)
	molnix_id = db.Column(db.Integer)
	job_title = db.Column(db.String(120))
	unit = db.Column(db.String(120))
	bio = db.Column(db.Text)
	is_admin = db.Column(db.Boolean, default=False)
	roles = db.Column(db.String(1000))
	languages = db.Column(db.String(1000))
	image_file = db.Column(db.String(200), nullable=False, default='default.png')
	slack_id = db.Column(db.String(120))
	github = db.Column(db.String(120))
	linked_in = db.Column(db.String(120))
	messaging_number_country_code = db.Column(db.Integer)
	messaging_number = db.Column(db.BigInteger)
	coordinates = db.Column(db.String(120))
	time_zone = db.Column(db.String(120))
	place_label = db.Column(db.String(120))
	private_profile = db.Column(db.Boolean, default=False)
	# True once the member's password is known to meet the current length policy
	# (set on registration, reset, change, or logging in with a long-enough one).
	# Existing accounts start False and are sent to change it; see password_policy.py.
	password_compliant = db.Column(db.Boolean, nullable=False, default=False, server_default=db.false())
	# 'v1' (classic) or 'v2' (2.0) Portal, from the switch in either UI; NULL = the site default
	ui_version = db.Column(db.String(2))

	ns_id = db.Column(db.Integer, db.ForeignKey('nationalsociety.ns_go_id'))

	assignments = db.relationship('Assignment', backref='assigned_member')
	products = db.relationship('Portfolio', backref='creator', lazy=True)
	skills = db.relationship('Skill', secondary='user_skill', backref='members_with_skill')
	profiles = db.relationship('Profile', secondary='user_profile', backref='members_with_profile')
	languages = db.relationship('Language', secondary='user_language', backref='members_with_language')
	badges = db.relationship('Badge', secondary='user_badge', backref='members_with_badge')
	working_groups = db.relationship('WorkingGroup', secondary='user_workinggroup', backref='members_with_workinggroup')

	created_at = db.Column(db.DateTime, server_default=func.now())
	updated_at = db.Column(db.DateTime, onupdate=func.now())

	def get_reset_token(self, expires_sec=1800):
		s = Serializer(current_app.config['SECRET_KEY'])
		return s.dumps({'user_id': self.id})

	@staticmethod
	def verify_reset_token(token, expires_sec=1800):
		s = Serializer(current_app.config['SECRET_KEY'])
		try:
			user_id = s.loads(token, max_age=expires_sec)['user_id']
		except:
			return None
		return db.session.get(User, user_id)

	@hybrid_property
	def fullname(self):
		return self.firstname + " " + self.lastname

	def __repr__(self):
		return f"User({self.id}, {self.firstname} {self.lastname}, {self.email})"

class Assignment(db.Model):
	__tablename__ = 'assignment'

	id = db.Column(db.Integer, primary_key=True)
	role = db.Column(db.String(100))
	start_date = db.Column(db.Date, default=datetime.utcnow)
	end_date = db.Column(db.Date)
	remote = db.Column(db.Boolean)
	assignment_details = db.Column(db.String(1000))
	assignment_status = db.Column(db.String(100), default='Active')
	availability = db.Column(db.String)
	hours = db.Column(db.Integer, default=0)

	products = db.relationship('Portfolio', backref='assignment', lazy=True)
	learning = db.relationship('Learning', backref='assignment', uselist=False)

	user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
	emergency_id = db.Column(db.Integer, db.ForeignKey('emergency.id'), default=0)

	created_at = db.Column(db.DateTime, server_default=func.now())
	updated_at = db.Column(db.DateTime, onupdate=func.now())

	def __repr__(self):
		return f"Assignment('{self.role}','{self.start_date}','{self.end_date}','{self.remote}','{self.assignment_details}')"

class Learning(db.Model):
	__tablename__ = 'learning'

	id = db.Column(db.Integer, primary_key=True)
	overall_score = db.Column(db.Integer, nullable=False)
	overall_exp = db.Column(db.String, nullable=False)
	got_support = db.Column(db.Integer)
	internal_resource = db.Column(db.Integer)
	external_resource = db.Column(db.Integer)
	field_communication = db.Column(db.Integer)
	clear_tasks = db.Column(db.Integer)
	clear_deadlines = db.Column(db.Integer)
	coordination_tools = db.Column(db.Integer)

	assignment_id = db.Column(db.Integer, db.ForeignKey('assignment.id'), unique=True)

	created_at = db.Column(db.DateTime, server_default=func.now())
	updated_at = db.Column(db.DateTime, onupdate=func.now())

class Review(db.Model):
	__tablename__ = 'review'

	id = db.Column(db.Integer, primary_key=True)
	category = db.Column(db.String, nullable=False)
	type = db.Column(db.String, nullable=False)
	title = db.Column(db.String, nullable=False)
	description = db.Column(db.Text, nullable=False)
	recommended_action = db.Column(db.Text)
	follow_up = db.Column(db.Text)
	status = db.Column(db.String, nullable=False)

	emergency_id = db.Column(db.Integer, db.ForeignKey('emergency.id'), nullable=False)

	created_at = db.Column(db.DateTime, server_default=func.now())
	updated_at = db.Column(db.DateTime, onupdate=func.now())

class WorkingGroup(db.Model):
	__tablename__ = 'workinggroup'

	id = db.Column(db.Integer, primary_key=True)
	wg_name = db.Column(db.String, nullable=False)
	wg_description = db.Column(db.Text)
	wg_url = db.Column(db.String)
	wg_external = db.Column(db.Boolean)

	created_at = db.Column(db.DateTime, server_default=func.now())
	updated_at = db.Column(db.DateTime, onupdate=func.now())

class Story(db.Model):
	__tablename__ = 'story'

	id = db.Column(db.Integer, primary_key=True)
	header_image = db.Column(db.String, nullable=False, default='default-banner.jpg')
	header_caption = db.Column(db.String, nullable=False, default='default-banner.jpg')
	entry = db.Column(db.Text)

	emergency_id = db.Column(db.Integer, db.ForeignKey('emergency.id'), default=0)

	created_at = db.Column(db.DateTime, server_default=func.now())
	updated_at = db.Column(db.DateTime, onupdate=func.now())

class Emergency(db.Model):
	__tablename__ = 'emergency'

	id = db.Column(db.Integer, primary_key=True)
	emergency_name = db.Column(db.String(100), nullable=False)
	emergency_status = db.Column(db.String(100), nullable=False, default='Active')
	emergency_glide = db.Column(db.String(20))
	emergency_go_id = db.Column(db.Integer)
	emergency_location_id = db.Column(db.Integer)
	emergency_review_id = db.Column(db.Integer)
	activation_details = db.Column(db.String(1000))
	slack_channel = db.Column(db.String)
	dropbox_url = db.Column(db.String)
	trello_url = db.Column(db.String)
	github_repo = db.Column(db.String)
	# when it was last closed out (set whenever the status becomes 'Closed', cleared if it
	# reopens); coordinator rights end a set time after it (see permissions.py)
	closed_at = db.Column(db.DateTime)

	emergency_type_id = db.Column(db.Integer, db.ForeignKey('emergencytype.id'))

	emergency_products = db.relationship('Portfolio', backref='emergency_response', lazy=True)
	reviews = db.relationship('Review', backref='related_operation', lazy=True)
	assigned_to = db.relationship('Assignment', backref='assigned_emergency', lazy=True)
	story_id = db.relationship('Story', backref='associated_story', lazy=True)

	created_at = db.Column(db.DateTime, server_default=func.now())
	updated_at = db.Column(db.DateTime, onupdate=func.now())

	@staticmethod
	def get_latest_go_emergencies():
		api_call = 'https://goadmin.ifrc.org/api/v2/event/'
		r = requests.get(api_call).json()

		output = []

		for x in r['results']:
			temp_dict = {}
			temp_dict['dis_id'] = x['id']
			temp_dict['dis_name'] = x['name']
			output.append(temp_dict)

		sorted_output = sorted(output, key=lambda d: d['dis_id'], reverse=True)[:11]

		return sorted_output

	def __repr__(self):
		return f"Emergency('{self.emergency_name}','{self.emergency_glide}','{self.emergency_go_id}','{self.emergency_location_id}','{self.emergency_type_id}','{self.emergency_review_id}','{self.activation_details}','{self.emergency_type_id}')"

@event.listens_for(Emergency.emergency_status, 'set')
def _record_closeout(emergency, value, oldvalue, initiator):
	if value == 'Closed' and oldvalue != 'Closed':
		emergency.closed_at = datetime.utcnow()
	elif value != 'Closed':
		emergency.closed_at = None

class EmergencyType(db.Model):
	__tablename__ = 'emergencytype'

	id = db.Column(db.Integer, primary_key=True)
	emergency_type_go_id = db.Column(db.Integer)
	emergency_type_name = db.Column(db.String)

	emergencies = db.relationship('Emergency', backref='emergencies_of_type')

	created_at = db.Column(db.DateTime, server_default=func.now())
	updated_at = db.Column(db.DateTime, onupdate=func.now())

class Portfolio(db.Model):
	__tablename__ = 'portfolio'

	id = db.Column(db.Integer, primary_key=True)
	title = db.Column(db.String(200), nullable=False)
	type = db.Column(db.String(100), nullable=False)
	format = db.Column(db.String(100))
	description = db.Column(db.Text)
	product_status = db.Column(db.String(100), default='Personal')
	local_file = db.Column(db.String(100), nullable=False)
	image_file = db.Column(db.String(200))
	dropbox_file = db.Column(db.String(300))
	external = db.Column(db.Boolean, default=False)
	collaborator_ids = db.Column(db.String(200))
	approver_id = db.Column(db.Integer)
	approver_message = db.Column(db.Text)
	# when public sharing was last asked for (a resubmission after changes); empty means
	# at upload, so the review wait runs from created_at
	review_requested_at = db.Column(db.DateTime)
	km_article_id = db.Column(db.Integer) # this has been retired as we moved away from int for documentation ID
	learning_site_url = db.Column(db.String(1000)) # this has replaced the km_article_id

	assignment_id = db.Column(db.Integer, db.ForeignKey('assignment.id'))
	# empty for archive products an admin uploaded without a known author
	creator_id = db.Column(db.Integer, db.ForeignKey('user.id'))
	emergency_id = db.Column(db.Integer, db.ForeignKey('emergency.id'))

	created_at = db.Column(db.DateTime, server_default=func.now())
	updated_at = db.Column(db.DateTime, onupdate=func.now())

	def __repr__(self):
		return f"Portfolio('{self.id}','{self.title}','{self.type}','{self.description}','{self.image_file}','{self.creator_id}','{self.collaborator_ids}')"

class Alert(db.Model):
	__tablename__ = 'alert'

	id = db.Column(db.Integer, primary_key=True)
	molnix_id = db.Column(db.Integer)
	alert_record_created_at = db.Column(db.DateTime)
	event = db.Column(db.String)
	role_profile = db.Column(db.String)
	rotation = db.Column(db.String)
	modality = db.Column(db.String)
	language_required = db.Column(db.String)
	molnix_status = db.Column(db.String)
	alert_status = db.Column(db.String)
	opens = db.Column(db.DateTime)
	start = db.Column(db.DateTime)
	end_time = db.Column(db.DateTime)
	sectors = db.Column(db.String)
	role_tags = db.Column(db.String)
	scope = db.Column(db.String)
	im_filter = db.Column(db.Boolean)
	iso3 = db.Column(db.String)
	country_name = db.Column(db.String)
	disaster_type_id = db.Column(db.Integer)
	disaster_type_name = db.Column(db.String)
	disaster_go_id = db.Column(db.Integer)
	ifrc_severity_level_display = db.Column(db.String)
	alert_id = db.Column(db.Integer)
	region_id = db.Column(db.Integer)

	created_at = db.Column(db.DateTime, server_default=func.now())
	updated_at = db.Column(db.DateTime, onupdate=func.now())

	def __repr__(self):
		return f"Alert('{self.event}', '{self.event}')"

class Availability(db.Model):
	__tablename__ = 'availability'

	id = db.Column(db.Integer, primary_key=True)
	timeframe = db.Column(db.String)
	dates = db.Column(db.String)

	user_id = db.Column(db.Integer, db.ForeignKey('user.id'))
	emergency_id = db.Column(db.Integer, db.ForeignKey('emergency.id'), default=0)

	created_at = db.Column(db.DateTime, server_default=func.now())
	updated_at = db.Column(db.DateTime, onupdate=func.now())

class Region(db.Model):
	__tablename__ = 'region'

	id = db.Column(db.Integer, primary_key=True)
	name = db.Column(db.String, nullable=False)

class RegionalFocalPoint(db.Model):
	__tablename__ = 'regional_focal_point'

	id = db.Column(db.Integer, primary_key=True)
	regional_id = db.Column(db.Integer, db.ForeignKey('region.id'), nullable=False)
	focal_point_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)

class Checklist(db.Model):
	__tablename__ = 'checklist'

	id = db.Column(db.Integer, primary_key=True)
	task_name = db.Column(db.String)
	task_description = db.Column(db.String)
	task_url = db.Column(db.String)
	created_at = db.Column(db.DateTime, server_default=func.now())
	updated_at = db.Column(db.DateTime, onupdate=func.now())

	sub_tasks = db.relationship('SubTask', back_populates='checklist', cascade="all, delete-orphan")


class AssignmentChecklist(db.Model):
	__tablename__ = 'assignment_checklist'

	id = db.Column(db.Integer, primary_key=True)
	emergency_id = db.Column(db.Integer, db.ForeignKey('emergency.id'))
	checklist_id = db.Column(db.Integer, db.ForeignKey('checklist.id'))
	task_completed = db.Column(db.Boolean)
	task_completed_date = db.Column(db.DateTime, nullable=True)
	created_at = db.Column(db.DateTime, server_default=func.now())
	updated_at = db.Column(db.DateTime, onupdate=func.now())
	emergency = db.relationship('Emergency', backref='assignment_checklists')
	checklist = db.relationship('Checklist', backref='assignment_checklists')
	sub_tasks = db.relationship('AssignmentSubTask', back_populates='assignment_checklist')

class SubTask(db.Model):
    __tablename__ = 'sub_task'
    id = db.Column(db.Integer, primary_key=True)
    checklist_id = db.Column(db.Integer, db.ForeignKey('checklist.id'), nullable=False)
    name = db.Column(db.String, nullable=False)
    description = db.Column(db.String)
    task_url = db.Column(db.String)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime)

    checklist = db.relationship("Checklist", back_populates="sub_tasks")

class AssignmentSubTask(db.Model):
    __tablename__ = 'assignment_sub_task'

    id = db.Column(db.Integer, primary_key=True)
    assignment_checklist_id = db.Column(db.Integer, db.ForeignKey('assignment_checklist.id'), nullable=False)
    sub_task_id = db.Column(db.Integer, db.ForeignKey('sub_task.id'), nullable=False)
    task_completed = db.Column(db.Boolean, default=False)
    task_completed_date = db.Column(db.DateTime, nullable=True)
    task_completed_by = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)

    assignment_checklist = db.relationship('AssignmentChecklist', back_populates='sub_tasks')
    sub_task = db.relationship('SubTask')
    completed_by = db.relationship('User', foreign_keys=[task_completed_by])

    created_at = db.Column(db.DateTime, server_default=func.now())
    updated_at = db.Column(db.DateTime, onupdate=func.now())



class ApiToken(db.Model):
	"""A member's personal API token for /api/v1 (see SIMS_Portal/api/tokens.py).

	Only a SHA-256 hash of the token is stored; the token itself is shown once, when
	it is created. `scopes` is a space-separated list (read, contacts, write)."""
	__tablename__ = 'api_token'
	__table_args__ = (
		db.Index('ix_api_token_token_hash', 'token_hash', unique=True),
		db.Index('ix_api_token_user_id', 'user_id'),
	)

	id = db.Column(db.Integer, primary_key=True)
	user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
	name = db.Column(db.String(100), nullable=False)
	token_prefix = db.Column(db.String(20), nullable=False)  # first characters, to recognise it in lists
	token_hash = db.Column(db.String(64), nullable=False)
	scopes = db.Column(db.String(200), nullable=False)
	created_at = db.Column(db.DateTime, server_default=func.now())
	expires_at = db.Column(db.DateTime, nullable=False)  # UTC
	last_used_at = db.Column(db.DateTime)  # UTC
	revoked_at = db.Column(db.DateTime)  # UTC

	owner = db.relationship('User', backref=db.backref('api_tokens', lazy='dynamic'))

	@property
	def scope_list(self):
		return [s for s in (self.scopes or '').split() if s]

	def __repr__(self):
		return f"ApiToken({self.id}, user {self.user_id}, {self.token_prefix})"


class SlackMessage(db.Model):
	"""An interactive Slack message the Portal sent (see SIMS_Portal/slack), so a decision taken
	from one copy (a coordinator approving a product) can update every copy in place.

	`ref` names what the buttons act on ('product_review:42', 'member_approval:17'); every
	coordinator's copy of the same request shares it. `resolved_text` is the outcome shown once
	someone has acted ("Approved by K. Example"), so a later click can say it is already done."""
	__tablename__ = 'slack_message'
	__table_args__ = (
		db.UniqueConstraint('channel', 'ts', name='uq_slack_message_channel_ts'),
		db.Index('ix_slack_message_ref', 'ref'),
	)

	id = db.Column(db.Integer, primary_key=True)
	ref = db.Column(db.String(100), nullable=False)
	user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'))  # the recipient
	channel = db.Column(db.String(40), nullable=False)  # the DM (D...) or channel id Slack answered with
	ts = db.Column(db.String(40), nullable=False)  # Slack's message timestamp: its id within the channel
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())
	resolved_at = db.Column(db.DateTime)  # UTC
	resolved_by_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))
	resolved_text = db.Column(db.Text)

	def __repr__(self):
		return f"SlackMessage({self.ref}, {self.channel}, {self.ts})"


class GoEventCache(db.Model):
	"""A cached snapshot of one IFRC GO event, kept fresh by the GO sync job (SIMS_Portal/go).

	Pages read this table only; they never call GO. `event` is the normalised event
	(name, countries, appeals, key figures, field report count), `documents` the GO
	documents for it (featured documents, appeal documents, situation reports).
	`etag` / `last_modified` make the next fetch conditional; `failures` and
	`next_attempt_at` back the sync off while GO is failing for this event."""
	__tablename__ = 'go_event_cache'

	id = db.Column(db.Integer, primary_key=True)
	go_event_id = db.Column(db.Integer, nullable=False, unique=True)
	event = db.Column(JSONB, nullable=False, server_default=db.text("'{}'::jsonb"))
	documents = db.Column(JSONB, nullable=False, server_default=db.text("'[]'::jsonb"))
	etag = db.Column(db.String(200))
	last_modified = db.Column(db.String(100))
	fetched_at = db.Column(db.DateTime)  # UTC; last time GO sent data (200)
	checked_at = db.Column(db.DateTime)  # UTC; last successful check (200 or 304)
	last_error = db.Column(db.Text)
	failures = db.Column(db.Integer, nullable=False, server_default='0')  # consecutive failed syncs
	next_attempt_at = db.Column(db.DateTime)  # UTC; no sync before this while backing off
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())

	def __repr__(self):
		return f"GoEventCache({self.go_event_id}, fetched {self.fetched_at})"


class EmergencySetupStep(db.Model):
	"""One setup step of an emergency started from the activation wizard (Slack channel,
	GitHub repo, Dropbox folder, checklist). Each runs as a job; a failed one can be
	retried without touching the emergency. See SIMS_Portal/activation."""
	__tablename__ = 'emergency_setup_step'
	__table_args__ = (db.UniqueConstraint('emergency_id', 'step', name='uq_emergency_setup_step'),)

	id = db.Column(db.Integer, primary_key=True)
	emergency_id = db.Column(db.Integer, db.ForeignKey('emergency.id', ondelete='CASCADE'), nullable=False)
	step = db.Column(db.String(20), nullable=False)  # slack, github, dropbox, checklist
	status = db.Column(db.String(20), nullable=False, server_default='queued')  # queued, running, retrying, done, failed, skipped
	options = db.Column(JSONB, nullable=False, server_default=db.text("'{}'::jsonb"))  # e.g. channel name, checklist ids
	detail = db.Column(db.Text)  # what happened, in words (shown on the setup panel)
	result_url = db.Column(db.String(500))  # link to what was made
	job_id = db.Column(db.Integer)  # the last job that ran it
	started_by = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())
	updated_at = db.Column(db.DateTime, onupdate=func.now())

	def __repr__(self):
		return f"EmergencySetupStep({self.emergency_id}, {self.step}, {self.status})"


# requests (docs/v2/11-requests.md): their own module, registered here with the rest
from SIMS_Portal.work_requests.models import (  # noqa: E402,F401
	RequestIntakeLink, WorkRequest, WorkRequestAssignee, WorkRequestEvent, work_request_product,
)

# Learn articles (docs/v2/learn/): their own module, registered here with the rest
from SIMS_Portal.learn.models import (  # noqa: E402,F401
	LearnArticle, LearnArticleAuthor, LearnCategory, LearnEditor, LearnMedia, LearnPath, LearnPathItem,
	LearnRedirect, LearnReviewEvent, LearnRevision, LearnTag, learn_article_tag,
)
