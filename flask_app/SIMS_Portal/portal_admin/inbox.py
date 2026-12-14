"""The admin inbox: everything currently waiting on an admin, gathered from existing data.

Each queue is a dict the template renders as one card:

	key        stable id (used for the card's DOM id and in tests)
	title      what is waiting
	count      how many items are waiting
	oldest     naive UTC datetime of the longest-waiting item (or None)
	age        that wait in words ("3 days")
	href       where the admin deals with it
	action     the link's label
	items      up to PREVIEW items: dicts with label, sub, when (naive UTC) and href
	empty      what the card says when nothing is waiting
	tone       'attention' when the oldest item has waited past STALE_AFTER

Nothing here writes to the database.
"""
from datetime import datetime, timedelta

from sqlalchemy import func, or_

from SIMS_Portal import db
from SIMS_Portal.models import Acronym, Emergency, JobRun, Log, NationalSociety, Portfolio, Review, User

PREVIEW = 3
STALE_AFTER = timedelta(days=5)   # matches the workflow doc's escalation point for reviews
JOB_WINDOW = timedelta(days=30)   # job runs older than this are history, not something to act on
LOG_ERROR_WINDOW = timedelta(days=7)
STALE_RUN_AFTER = timedelta(hours=2)  # same rule as the Scheduled Jobs page


def wait_in_words(then, now=None):
	"""'just now', '45 min', '5 h', '1 day', '12 days', '3 months', '2 years'."""
	if then is None:
		return None
	now = now or datetime.utcnow()
	seconds = max(0, int((now - then).total_seconds()))
	if seconds < 60:
		return 'just now'
	minutes = seconds // 60
	if minutes < 60:
		return f'{minutes} min'
	hours = minutes // 60
	if hours < 24:
		return f'{hours} h'
	days = hours // 24
	if days < 60:
		return f'{days} day' if days == 1 else f'{days} days'
	months = days // 30
	if months < 24:
		return f'{months} months'
	return f'{days // 365} years'


def _queue(key, title, count, oldest, href, action, items, empty, now):
	return {
		'key': key, 'title': title, 'count': count, 'oldest': oldest,
		'age': wait_in_words(oldest, now) if count else None,
		'href': href, 'action': action, 'items': items, 'empty': empty,
		'tone': 'attention' if count and oldest and now - oldest > STALE_AFTER else None,
	}


def _pending_members(now):
	base = db.session.query(User).filter(User.status == 'Pending')
	count = base.count()
	oldest = base.with_entities(func.min(User.created_at)).scalar()
	rows = (db.session.query(User, NationalSociety.ns_name)
	        .outerjoin(NationalSociety, NationalSociety.ns_go_id == User.ns_id)
	        .filter(User.status == 'Pending')
	        .order_by(User.created_at.asc().nullslast(), User.id).limit(PREVIEW).all())
	items = [{'label': user.fullname, 'sub': ns_name, 'when': user.created_at,
	          'href': f'/profile/view/{user.id}'} for user, ns_name in rows]
	return _queue('members', 'Members awaiting approval', count, oldest, '/admin/approve_members',
	              'Review registrations', items, 'No registrations waiting.', now)


def _pending_products(now):
	"""
	Products asking to be shared publicly, grouped by emergency (approval is per emergency).
	The wait runs from the latest request (a resubmission resets it), and each emergency's
	line says how many have waited past the 48-hour review target.
	"""
	from SIMS_Portal.portfolios.reviews import REMIND_AFTER_HOURS

	since = func.coalesce(Portfolio.review_requested_at, Portfolio.created_at)
	overdue = func.count(Portfolio.id).filter(since < now - timedelta(hours=REMIND_AFTER_HOURS))
	groups = (db.session.query(Emergency.id, Emergency.emergency_name, func.count(Portfolio.id), func.min(since), overdue)
	          .join(Portfolio, Portfolio.emergency_id == Emergency.id)
	          .filter(Portfolio.product_status == 'Pending Approval')
	          .group_by(Emergency.id, Emergency.emergency_name)
	          .order_by(func.min(since).asc().nullslast())
	          .all())
	count = sum(n for _, _, n, _, _ in groups)
	dates = [d for _, _, _, d, _ in groups if d]
	oldest = min(dates) if dates else None

	def sub(n, late):
		text = f'{n} product' + ('' if n == 1 else 's')
		return text + (f', {late} waiting over {REMIND_AFTER_HOURS} h' if late else '')

	items = [{'label': name, 'sub': sub(n, late), 'when': first,
	          'href': f'/portfolio/review/{emergency_id}'} for emergency_id, name, n, first, late in groups[:PREVIEW]]
	href = items[0]['href'] if len(groups) == 1 else None
	queue = _queue('products', 'Products awaiting public sharing', count, oldest, href,
	               'Open the review page', items, 'No products waiting for review.', now)
	queue['groups'] = len(groups)
	queue['overdue'] = sum(late for *_, late in groups)
	return queue


def _open_reviews(now):
	base = db.session.query(Review).filter(Review.status == 'Open')
	count = base.count()
	oldest = base.with_entities(func.min(Review.created_at)).scalar()
	rows = (db.session.query(Review, Emergency.emergency_name)
	        .join(Emergency, Emergency.id == Review.emergency_id)
	        .filter(Review.status == 'Open')
	        .order_by(Review.created_at.asc().nullslast(), Review.id).limit(PREVIEW).all())
	items = [{'label': review.title, 'sub': name, 'when': review.created_at,
	          'href': f'/operation_review/process/{review.id}'} for review, name in rows]
	return _queue('reviews', 'Operational reviews to process', count, oldest, '/admin/process_reviews',
	              'Process reviews', items, 'No review items waiting.', now)


def _pending_acronyms(now):
	base = db.session.query(Acronym).filter(Acronym.approved_by.is_(None))
	count = base.count()
	oldest = base.with_entities(func.min(Acronym.date_added)).scalar()
	rows = base.order_by(Acronym.date_added.asc().nullslast(), Acronym.id).limit(PREVIEW).all()
	items = [{'label': a.acronym_eng or a.acronym_fra or a.acronym_esp or 'Untitled acronym',
	          'sub': a.def_eng or a.def_fra or a.def_esp, 'when': a.date_added,
	          'href': f'/view_acronym/{a.id}'} for a in rows]
	return _queue('acronyms', 'Acronyms to process', count, oldest, '/admin/process_acronyms',
	              'Process acronyms', items, 'No acronyms waiting.', now)


def _failed_jobs(now, titles):
	"""Jobs whose most recent run (in the last 30 days) failed or never finished."""
	latest = (db.session.query(JobRun.job_id, func.max(JobRun.started_at).label('started_at'))
	          .filter(JobRun.started_at >= now - JOB_WINDOW)
	          .group_by(JobRun.job_id).subquery())
	runs = (db.session.query(JobRun)
	        .join(latest, (latest.c.job_id == JobRun.job_id) & (latest.c.started_at == JobRun.started_at))
	        .order_by(JobRun.started_at.asc()).all())
	broken = []
	for run in runs:
		if run.status == 'failed':
			broken.append((run, 'Failed'))
		elif run.status == 'running' and now - run.started_at > STALE_RUN_AFTER:
			broken.append((run, "Didn't finish"))
	oldest = broken[0][0].started_at if broken else None
	items = [{'label': titles.get(run.job_id, run.job_id), 'sub': f'{state}: {run.error}' if run.error else state,
	          'when': run.started_at, 'href': '/admin/scheduled_jobs'} for run, state in broken[:PREVIEW]]
	return _queue('jobs', 'Failed background jobs', len(broken), oldest, '/admin/scheduled_jobs',
	              'Open scheduled jobs', items, 'Every job’s last run succeeded.', now)


def _recent_errors(now):
	since = now - LOG_ERROR_WINDOW
	base = db.session.query(Log).filter(
		Log.timestamp >= since,
		or_(func.upper(Log.log_type) == 'ERROR', Log.message.ilike('[ERROR]%')),
	)
	count = base.count()
	latest = base.with_entities(func.max(Log.timestamp)).scalar()
	queue = _queue('errors', 'Errors logged this week', count, None, '/admin/view_logs?severity=ERROR&days=7',
	               'View error logs', [], 'No errors logged in the last 7 days.', now)
	queue['latest'] = wait_in_words(latest, now) if count else None
	return queue


def admin_inbox(now=None):
	"""Every admin queue, in the order the inbox shows them."""
	from SIMS_Portal.portal_admin.routes import MANUAL_REFRESH_TITLES
	from SIMS_Portal.scheduler import JOB_DESCRIPTIONS

	now = now or datetime.utcnow()
	titles = {**MANUAL_REFRESH_TITLES, **{job_id: title for job_id, (title, _) in JOB_DESCRIPTIONS.items()}}
	return [
		_pending_members(now),
		_pending_products(now),
		_open_reviews(now),
		_pending_acronyms(now),
		_failed_jobs(now, titles),
		_recent_errors(now),
	]


def admin_inbox_count(queues=None):
	"""Items that need an admin to act (logged errors are information, so they don't count)."""
	queues = queues if queues is not None else admin_inbox()
	return sum(q['count'] for q in queues if q['key'] != 'errors')
