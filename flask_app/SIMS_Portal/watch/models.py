"""Tables for the watch board. Kept beside the feature; imported by watch.routes, so they
are registered whenever the app is built (and so `flask db check` sees them)."""
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.sql import func

from SIMS_Portal import db


class WatchEvent(db.Model):
	"""A hazard seen in an outside feed (GDACS, ReliefWeb). Not an emergency: a cached
	snapshot, keyed by the source's own id, updated in place on every poll."""
	__tablename__ = 'watch_event'
	__table_args__ = (
		db.UniqueConstraint('source', 'source_id', name='uq_watch_event_source'),
		db.Index('ix_watch_event_level_seen', 'alert_level', 'last_seen_at'),
		db.Index('ix_watch_event_glide', 'glide'),
	)

	id = db.Column(db.Integer, primary_key=True)
	source = db.Column(db.String(20), nullable=False)  # 'gdacs' or 'reliefweb'
	source_id = db.Column(db.String(50), nullable=False)  # GDACS: event type + id ('TC1001356'); ReliefWeb: disaster id
	hazard = db.Column(db.String(4), nullable=False)  # GDACS type code (regions.HAZARDS)
	name = db.Column(db.String(300), nullable=False)
	alert_level = db.Column(db.String(10))  # Green, Orange, Red; empty for ReliefWeb
	alert_score = db.Column(db.Float)
	episode_id = db.Column(db.Integer)
	countries = db.Column(JSONB, nullable=False, server_default=db.text("'[]'::jsonb"))  # [{"iso3", "name"}]
	iso3s = db.Column(ARRAY(db.String(3)), nullable=False, server_default='{}')
	population = db.Column(db.BigInteger)  # people exposed, where the source gives it
	population_text = db.Column(db.String(300))
	severity_text = db.Column(db.String(300))
	glide = db.Column(db.String(40))
	url = db.Column(db.String(500))  # the source's report page
	links = db.Column(JSONB, nullable=False, server_default=db.text("'{}'::jsonb"))  # other sources for the same event: {"reliefweb": url}
	latitude = db.Column(db.Float)
	longitude = db.Column(db.Float)
	from_date = db.Column(db.DateTime)  # UTC
	to_date = db.Column(db.DateTime)
	is_current = db.Column(db.Boolean, nullable=False, server_default=db.true())
	source_modified_at = db.Column(db.DateTime)  # when the source last changed it
	level_changed_at = db.Column(db.DateTime)  # when alert_level last changed here (or first seen)
	first_seen_at = db.Column(db.DateTime, nullable=False, server_default=func.now())
	last_seen_at = db.Column(db.DateTime, nullable=False, server_default=func.now())
	# the SIMS emergency started for it (set by the activation wizard); matching also
	# falls back to GLIDE and country + dates
	emergency_id = db.Column(db.Integer, db.ForeignKey('emergency.id', ondelete='SET NULL'))

	def __repr__(self):
		return f"WatchEvent({self.source}:{self.source_id}, {self.alert_level})"


class WatchRule(db.Model):
	"""A member follows a hazard type, an IFRC region or a country (ISO3)."""
	__tablename__ = 'watch_rule'
	__table_args__ = (db.UniqueConstraint('user_id', 'kind', 'value', name='uq_watch_rule_user_kind_value'),)

	id = db.Column(db.Integer, primary_key=True)
	user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), nullable=False, index=True)
	kind = db.Column(db.String(10), nullable=False)  # 'hazard', 'region' or 'country'
	value = db.Column(db.String(20), nullable=False)
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())

	def __repr__(self):
		return f"WatchRule({self.user_id}, {self.kind}={self.value})"


class WatchNotice(db.Model):
	"""The highest alert level a member has been told about for an event: they hear again
	only when it goes higher (Orange, then Red), never twice for the same level."""
	__tablename__ = 'watch_notice'
	__table_args__ = (db.UniqueConstraint('event_id', 'user_id', name='uq_watch_notice_event_user'),)

	id = db.Column(db.Integer, primary_key=True)
	event_id = db.Column(db.Integer, db.ForeignKey('watch_event.id', ondelete='CASCADE'), nullable=False)
	user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), nullable=False)
	alert_level = db.Column(db.String(10), nullable=False)
	notified_at = db.Column(db.DateTime, nullable=False, server_default=func.now())


class WatchSource(db.Model):
	"""How polling a feed is going: for "updated 12 min ago" and for backing off on errors."""
	__tablename__ = 'watch_source'

	source = db.Column(db.String(20), primary_key=True)  # 'gdacs' or 'reliefweb'
	last_attempt_at = db.Column(db.DateTime)
	last_success_at = db.Column(db.DateTime)
	failures = db.Column(db.Integer, nullable=False, server_default='0')  # in a row
	next_attempt_at = db.Column(db.DateTime)  # backing off until then
	last_error = db.Column(db.Text)
	events_seen = db.Column(db.Integer)  # in the last successful poll
