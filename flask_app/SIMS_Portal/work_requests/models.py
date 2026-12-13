"""Requests: work asked of the SIMS network for one emergency (docs/v2/11-requests.md).

Imported at the end of SIMS_Portal/models.py, so the tables are registered with the
rest. The lifecycle lives in service.py; access rules in SIMS_Portal/permissions.py.
"""
from sqlalchemy import false
from sqlalchemy.sql import func

from SIMS_Portal import db

STATUSES = ('new', 'triaged', 'assigned', 'in_progress', 'delivered', 'closed', 'declined')
OPEN_STATUSES = ('new', 'triaged', 'assigned', 'in_progress')
DONE_STATUSES = ('delivered', 'closed', 'declined')
STATUS_LABELS = {
	'new': 'New', 'triaged': 'Triaged', 'assigned': 'Assigned', 'in_progress': 'In progress',
	'delivered': 'Delivered', 'closed': 'Closed', 'declined': 'Declined',
}
PRIORITIES = ('urgent', 'high', 'normal', 'low')
PRIORITY_LABELS = {'urgent': 'Urgent', 'high': 'High', 'normal': 'Normal', 'low': 'Low'}
# who asked: the organisation type
REQUESTER_TYPES = ('ns', 'ifrc', 'partner', 'field', 'sims')
REQUESTER_TYPE_LABELS = {
	'ns': 'National Society', 'ifrc': 'IFRC', 'partner': 'Partner organisation',
	'field': 'Field team', 'sims': 'SIMS',
}
SOURCES = ('portal', 'intake', 'api')
# the product types of the upload form (portfolios/forms.py), so requests and products line up
PRODUCT_TYPES = ('Map', 'Infographic', 'Dashboard', 'Mobile Data Collection', 'Assessment', 'Internal Analysis',
	'External Report', 'Code Snippet', 'Other')

work_request_product = db.Table(
	'work_request_product',
	db.Column('request_id', db.Integer, db.ForeignKey('work_request.id', ondelete='CASCADE'), primary_key=True),
	db.Column('product_id', db.Integer, db.ForeignKey('portfolio.id', ondelete='CASCADE'), primary_key=True),
	db.Column('linked_by_id', db.Integer, db.ForeignKey('user.id', ondelete='SET NULL')),
	db.Column('linked_at', db.DateTime, nullable=False, server_default=func.now()),
)


class WorkRequestAssignee(db.Model):
	"""A member working on a request."""
	__tablename__ = 'work_request_assignee'
	__table_args__ = (db.UniqueConstraint('request_id', 'user_id', name='uq_work_request_assignee'),)

	id = db.Column(db.Integer, primary_key=True)
	request_id = db.Column(db.Integer, db.ForeignKey('work_request.id', ondelete='CASCADE'), nullable=False)
	user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), nullable=False, index=True)
	added_by_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))
	volunteered = db.Column(db.Boolean, nullable=False, server_default=false())
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())

	user = db.relationship('User', foreign_keys=[user_id])


class WorkRequest(db.Model):
	"""One request for work on an emergency: a map, a dashboard, an analysis."""
	__tablename__ = 'work_request'
	__table_args__ = (
		db.Index('ix_work_request_emergency_status', 'emergency_id', 'status'),
		db.CheckConstraint(f"status IN ({', '.join(repr(s) for s in STATUSES)})", name='ck_work_request_status'),
		db.CheckConstraint(f"priority IN ({', '.join(repr(p) for p in PRIORITIES)})", name='ck_work_request_priority'),
	)

	id = db.Column(db.Integer, primary_key=True)
	emergency_id = db.Column(db.Integer, db.ForeignKey('emergency.id', ondelete='CASCADE'), nullable=False)
	title = db.Column(db.String(200), nullable=False)
	details = db.Column(db.Text)
	product_type = db.Column(db.String(100))
	priority = db.Column(db.String(20), nullable=False, server_default='normal', default='normal')
	due_date = db.Column(db.Date)

	# who asked
	requester_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))
	requester_name = db.Column(db.String(200))
	requester_org_type = db.Column(db.String(20))
	requester_org = db.Column(db.String(200))
	requester_email = db.Column(db.String(200))  # coordinators, admins and the requester only
	source = db.Column(db.String(20), nullable=False, server_default='portal', default='portal')
	intake_link_id = db.Column(db.Integer, db.ForeignKey('request_intake_link.id', ondelete='SET NULL'))

	status = db.Column(db.String(20), nullable=False, server_default='new', default='new')
	status_reason = db.Column(db.Text)  # why it was declined, or closed without delivery

	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())
	updated_at = db.Column(db.DateTime, onupdate=func.now())
	triaged_at = db.Column(db.DateTime)
	delivered_at = db.Column(db.DateTime)  # first product linked: the delivery metric
	closed_at = db.Column(db.DateTime)  # closed or declined

	emergency = db.relationship('Emergency', backref=db.backref('work_requests', lazy='dynamic', passive_deletes=True))
	requester = db.relationship('User', foreign_keys=[requester_id])
	assignees = db.relationship('WorkRequestAssignee', backref='request', cascade='all, delete-orphan',
		passive_deletes=True, order_by='WorkRequestAssignee.created_at')
	products = db.relationship('Portfolio', secondary=work_request_product, order_by='Portfolio.id',
		backref=db.backref('work_requests', lazy='select'))
	events = db.relationship('WorkRequestEvent', backref='request', cascade='all, delete-orphan',
		passive_deletes=True, order_by='WorkRequestEvent.id')

	@property
	def is_open(self):
		return self.status in OPEN_STATUSES

	@property
	def status_label(self):
		return STATUS_LABELS.get(self.status, self.status)

	@property
	def priority_label(self):
		return PRIORITY_LABELS.get(self.priority, self.priority)

	@property
	def requester_type_label(self):
		return REQUESTER_TYPE_LABELS.get(self.requester_org_type)

	@property
	def assignee_ids(self):
		return {a.user_id for a in self.assignees}

	@property
	def assigned_users(self):
		return [a.user for a in self.assignees]

	def __repr__(self):
		return f"WorkRequest({self.id}, emergency {self.emergency_id}, {self.status})"


class WorkRequestEvent(db.Model):
	"""One thing that happened to a request: created, status change, (un)assigned,
	volunteered, product linked, or a comment. Append-only: the request's history."""
	__tablename__ = 'work_request_event'
	__table_args__ = (db.Index('ix_work_request_event_request_id', 'request_id', 'id'),)

	id = db.Column(db.Integer, primary_key=True)
	request_id = db.Column(db.Integer, db.ForeignKey('work_request.id', ondelete='CASCADE'), nullable=False)
	user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))  # none: someone outside the network
	kind = db.Column(db.String(20), nullable=False)  # created, status, assigned, unassigned, volunteered, product, comment
	from_status = db.Column(db.String(20))
	to_status = db.Column(db.String(20))
	subject_user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))  # who was (un)assigned
	product_id = db.Column(db.Integer, db.ForeignKey('portfolio.id', ondelete='SET NULL'))
	body = db.Column(db.Text)  # comment text, or the reason for a status change
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())

	user = db.relationship('User', foreign_keys=[user_id])
	subject_user = db.relationship('User', foreign_keys=[subject_user_id])
	product = db.relationship('Portfolio', foreign_keys=[product_id])


class RequestIntakeLink(db.Model):
	"""The link a coordinator shares so people outside the network can ask for work on one
	emergency. Only one is live per emergency: making a new one revokes the old."""
	__tablename__ = 'request_intake_link'
	__table_args__ = (
		db.Index('ix_request_intake_link_token_hash', 'token_hash', unique=True),
		db.Index('ix_request_intake_link_emergency_id', 'emergency_id'),
	)

	id = db.Column(db.Integer, primary_key=True)
	emergency_id = db.Column(db.Integer, db.ForeignKey('emergency.id', ondelete='CASCADE'), nullable=False)
	# sha256 of the token in the link; the link itself is shown once, when it is made
	token_hash = db.Column(db.String(64), nullable=False)
	created_by_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())
	revoked_at = db.Column(db.DateTime)
	revoked_by_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))
	last_used_at = db.Column(db.DateTime)
	use_count = db.Column(db.Integer, nullable=False, server_default='0', default=0)

	emergency = db.relationship('Emergency')
	created_by = db.relationship('User', foreign_keys=[created_by_id])

	raw_token = None  # set only on the link just made, never stored

	@property
	def is_live(self):
		return self.revoked_at is None

	def __repr__(self):
		return f"RequestIntakeLink({self.id}, emergency {self.emergency_id}, {'live' if self.is_live else 'revoked'})"
