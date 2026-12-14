"""
Who may do what in the SIMS Portal: every access rule in one place.

Each rule is a plain function that takes the user first (``current_user`` in a view,
the token's user in the API) and the record second, and returns a bool. Nothing here
reads the request, so the same rules work in views, templates, the JSON API and
background jobs. Every rule is also a Jinja global (see ``init_app``), so a template
asks exactly what the route enforces:

    {% if can_edit_emergency(current_user, emergency) %} ... {% endif %}

Roles (there is no role table):

* **Visitor**: not signed in.
* **Member**: signed in. Pending and Removed accounts can't sign in (models.load_user).
* **SIMS Remote Coordinator** of an emergency: has a coordinator assignment on it
  whose rights are still in force (see ``coordinator_rights_conditions``).
* **Admin**: ``User.is_admin``. Can do everything, on every emergency.

Coordinator rights end:

* when the coordinator assignment is removed;
* ``SIMS_CO_DAYS_AFTER_ASSIGNMENT_END`` days after the assignment's end date
  (default 30; open-ended assignments don't expire this way);
* ``SIMS_CO_DAYS_AFTER_CLOSEOUT`` days after the emergency is closed out
  (default 30, measured from ``Emergency.closed_at``);
* at once when the emergency is removed.

Set either setting to ``None`` (or the environment variable to an empty string) to
turn that limit off. The grace periods let a coordinator finish the closeout work
(story, operational review, badges, last product reviews) after the response ends.

Views use the decorators and ``deny()``; templates use the globals. The ``/api/v1``
work should import from here rather than re-implementing any check.
"""
from datetime import date, datetime, timedelta
from functools import wraps

from flask import abort, current_app, has_request_context, render_template, request
from flask_login import current_user

COORDINATOR_ROLE = 'SIMS Remote Coordinator'
REMOVED = 'Removed'
CLOSED = 'Closed'
# accounts that can't sign in; their profiles are hidden from visitors
UNLISTED_ACCOUNT_STATUSES = ('Pending', 'Removed')

DEFAULT_SIMS_CO_DAYS_AFTER_ASSIGNMENT_END = 30
DEFAULT_SIMS_CO_DAYS_AFTER_CLOSEOUT = 30


# ---- who is this ---------------------------------------------------------------

def is_signed_in(user):
	return bool(user is not None and getattr(user, 'is_authenticated', False))


def is_admin(user):
	return is_signed_in(user) and bool(user.is_admin)


def _id(thing):
	"""An id from a record or an id."""
	return getattr(thing, 'id', thing)


def is_self(user, member):
	"""The user is this member (a User or a user id)."""
	return is_signed_in(user) and member is not None and user.id == _id(member)


# ---- coordinator rights --------------------------------------------------------

def _setting(name, default):
	try:
		return current_app.config.get(name, default)
	except RuntimeError:  # no app context
		return default


def coordinator_rights_conditions(today=None, now=None):
	"""
	SQL conditions on Assignment joined to Emergency that hold while a coordinator
	assignment still gives coordinator rights. Use with a query that joins both.
	"""
	from sqlalchemy import or_
	from SIMS_Portal.models import Assignment, Emergency

	today = today or date.today()
	now = now or datetime.utcnow()
	conditions = [
		Assignment.role == COORDINATOR_ROLE,
		or_(Assignment.assignment_status.is_(None), Assignment.assignment_status != REMOVED),
		Emergency.emergency_status != REMOVED,
	]
	after_end = _setting('SIMS_CO_DAYS_AFTER_ASSIGNMENT_END', DEFAULT_SIMS_CO_DAYS_AFTER_ASSIGNMENT_END)
	if after_end is not None:
		conditions.append(or_(Assignment.end_date.is_(None), Assignment.end_date >= today - timedelta(days=int(after_end))))
	after_close = _setting('SIMS_CO_DAYS_AFTER_CLOSEOUT', DEFAULT_SIMS_CO_DAYS_AFTER_CLOSEOUT)
	if after_close is not None:
		# a Closed emergency with no closed_at was closed before it was recorded: rights over
		conditions.append(or_(Emergency.emergency_status != CLOSED, Emergency.closed_at >= now - timedelta(days=int(after_close))))
	return conditions


def coordinator_assignments_query(emergency=None, user=None):
	"""Assignments that give coordinator rights now, optionally for one emergency or user."""
	from SIMS_Portal import db
	from SIMS_Portal.models import Assignment, Emergency

	query = db.session.query(Assignment).join(Emergency, Emergency.id == Assignment.emergency_id).filter(*coordinator_rights_conditions())
	if emergency is not None:
		query = query.filter(Assignment.emergency_id == _id(emergency))
	if user is not None:
		query = query.filter(Assignment.user_id == _id(user))
	return query


def active_coordinators(emergency):
	"""The members who are coordinators of this emergency now (for contact lists and notices)."""
	from SIMS_Portal import db
	from SIMS_Portal.models import User

	ids = {a.user_id for a in coordinator_assignments_query(emergency=emergency)}
	if not ids:
		return []
	return db.session.query(User).filter(User.id.in_(ids)).order_by(User.firstname, User.lastname).all()


def _request_cache():
	"""A per-request memo, so a page asking the same question many times queries once."""
	if not has_request_context():
		return None
	cache = getattr(request, '_sims_permissions', None)
	if cache is None:
		cache = {}
		request._sims_permissions = cache
	return cache


def coordinated_emergency_ids(user):
	"""Ids of the emergencies this user is a coordinator of now."""
	if not is_signed_in(user):
		return set()
	cache = _request_cache()
	key = ('coordinated', user.id)
	if cache is not None and key in cache:
		return cache[key]
	ids = {a.emergency_id for a in coordinator_assignments_query(user=user)}
	if cache is not None:
		cache[key] = ids
	return ids


def is_sims_co(user, emergency):
	"""The user is a SIMS Remote Coordinator of this emergency (record or id), with rights in force."""
	if not is_signed_in(user) or emergency is None:
		return False
	return _id(emergency) in coordinated_emergency_ids(user)


def can_coordinate(user, emergency):
	"""Coordinator powers on an emergency: its coordinators and admins."""
	return is_admin(user) or is_sims_co(user, emergency)


# ---- emergencies ---------------------------------------------------------------

def can_view_emergency(user, emergency):
	"""Emergency pages are for members; removed emergencies for admins only."""
	if emergency is None or not is_signed_in(user):
		return False
	if emergency.emergency_status == REMOVED:
		return is_admin(user)
	return True


def can_edit_emergency(user, emergency):
	return can_coordinate(user, emergency)


def can_manage_emergency_checklist(user, emergency):
	"""Tick the emergency's checklist tasks and sub-tasks."""
	return can_coordinate(user, emergency)


def can_sync_emergency_github(user, emergency):
	return can_coordinate(user, emergency)


def can_close_emergency(user, emergency=None):
	return is_admin(user)


def can_delete_emergency(user, emergency=None):
	return is_admin(user)


def is_regional_focal_point(user):
	"""Named as a focal point for at least one region."""
	if not is_signed_in(user):
		return False
	from SIMS_Portal import db
	from SIMS_Portal.models import RegionalFocalPoint
	return db.session.query(RegionalFocalPoint.id).filter_by(focal_point_id=user.id).first() is not None


def can_activate_emergency(user):
	"""Start a new emergency record (the activation wizard or the blank form): admins and
	regional focal points only (owner decision, 2026-12-13; before 2.0 any member could)."""
	return is_admin(user) or is_regional_focal_point(user)


def can_manage_emergency_setup(user, emergency, started_by=None):
	"""See and re-run an emergency's setup steps: its coordinators and admins, and the
	member who activated it (who is not a coordinator until someone logs that assignment)."""
	if emergency is None or not is_signed_in(user):
		return False
	if emergency.emergency_status == REMOVED:
		return is_admin(user)
	return can_coordinate(user, emergency) or (started_by is not None and is_self(user, started_by))


def can_view_story(user, emergency):
	"""Response stories are public, except for removed emergencies."""
	if emergency is None:
		return False
	return emergency.emergency_status != REMOVED or is_admin(user)


def can_write_story(user, emergency):
	return can_coordinate(user, emergency)


def can_delete_story(user, emergency=None):
	return is_admin(user)


def can_log_op_review(user, emergency):
	return can_coordinate(user, emergency)


def can_process_op_review(user, review=None):
	return is_admin(user)


def can_assign_emergency_badges(user, emergency):
	"""Award badges to the members deployed on an emergency."""
	return can_coordinate(user, emergency)


# ---- assignments ---------------------------------------------------------------

def can_create_assignment(user, emergency=None):
	"""On one emergency: its coordinators and admins. On any emergency (no emergency given): admins."""
	if emergency is None:
		return is_admin(user)
	return can_coordinate(user, emergency)


def can_edit_assignment(user, assignment):
	"""The member on it, the emergency's coordinators and admins."""
	if assignment is None:
		return False
	return is_admin(user) or is_self(user, assignment.user_id) or is_sims_co(user, assignment.emergency_id)


def can_change_coordinator_assignment(user, assignment):
	"""
	Make an assignment a coordinator one (or stop it being one), or change a coordinator
	assignment's dates: these grant or extend coordinator rights, so the member on it can't
	do it alone. The emergency's coordinators and admins can.
	"""
	return can_create_assignment(user, assignment.emergency_id)


def can_remove_assignment(user, assignment):
	if assignment is None:
		return False
	return is_admin(user) or is_self(user, assignment.user_id)


def can_upload_to_assignment(user, assignment):
	"""Upload a product credited to the assignment's member."""
	return can_edit_assignment(user, assignment)


def can_write_learning(user, assignment):
	"""The learning survey for an assignment: its member, or an admin."""
	if assignment is None:
		return False
	return is_admin(user) or is_self(user, assignment.user_id)


# ---- products ------------------------------------------------------------------

def is_public_product(product):
	"""Approved for external visitors: shown on the public portfolio and to anyone."""
	return product.product_status == 'Approved' and bool(product.external)


def can_view_product(user, product):
	"""Public products for everyone, the rest for members, removed ones for admins."""
	if product is None:
		return False
	if product.product_status == REMOVED:
		return is_admin(user)
	if is_public_product(product):
		return True
	return is_signed_in(user)


def can_edit_product(user, product):
	"""Delete a product (and any later editing): its creator, or an admin."""
	if product is None:
		return False
	return is_admin(user) or (product.creator_id is not None and is_self(user, product.creator_id))


def can_review_products(user, emergency):
	"""Approve or reject an emergency's products for public release."""
	return can_coordinate(user, emergency)


def can_upload_archive_product(user, emergency=None):
	"""Upload a product straight to an emergency with no author."""
	return is_admin(user)


# ---- documentation (learn-sims.org articles listed on /documentation) -----------

def can_add_documentation(user):
	return is_signed_in(user)


def can_set_documentation_author(user, author):
	"""Credit an article to a member: yourself, or anyone if you're an admin."""
	return is_admin(user) or (author is not None and is_self(user, author))


def can_connect_documentation(user, product):
	"""Attach a how-to article to a product: whoever may edit the product."""
	return can_edit_product(user, product)


def can_upload_product_version(user, product):
	"""Upload a new version of a product's file (it keeps its URL): its creator, or an admin."""
	return product is not None and product.product_status != REMOVED and can_edit_product(user, product)


# ---- template library ----------------------------------------------------------
# A template is a product with a ProductTemplate row. The library is members-only by
# default; an admin can make an openly licensed template public, which lets visitors see
# it and download its files. A public (approved) product that is also a template shows in
# the library for visitors too, but its source files stay members-only unless the
# template itself is public.

def _emergency_removed(product):
	from SIMS_Portal import db
	from SIMS_Portal.models import Emergency

	if product is None or not product.emergency_id:
		return False
	status = db.session.query(Emergency.emergency_status).filter(Emergency.id == product.emergency_id).scalar()
	return status == REMOVED


def can_view_template(user, template, product):
	"""The template's library page."""
	if template is None or product is None:
		return False
	if product.product_status == REMOVED or _emergency_removed(product):
		return is_admin(user)
	if is_signed_in(user):
		return True
	return bool(template.public) or is_public_product(product)


def can_download_template(user, template, product):
	"""A template's files (every version, source files included): members, or anyone when it is public."""
	if template is None or product is None:
		return False
	if product.product_status == REMOVED or _emergency_removed(product):
		return is_admin(user)
	return is_signed_in(user) or bool(template.public)


def can_add_template(user, product=None):
	"""Add a new template to the library (any member), or offer an existing product as one (its owner)."""
	if product is None:
		return is_signed_in(user)
	return product.product_status != REMOVED and can_edit_product(user, product)


def can_edit_template(user, template, product):
	"""Change a template's details, or take it out of the library: the product's owner, or an admin."""
	return template is not None and can_edit_product(user, product)


def can_publish_template(user, template=None):
	"""Make a template public (for openly licensed ones) or members-only again: admins."""
	return is_admin(user)


def can_download_product_file(user, product, asset, template=None):
	"""One stored file of a product: its file (any version) or a template's source file."""
	if product is None or asset is None or asset.product_id != product.id:
		return False
	if asset.kind == 'original' and can_view_product(user, product):
		return True
	if asset.kind in ('original', 'source'):
		if template is not None:
			return can_download_template(user, template, product)
		return is_signed_in(user) and can_view_product(user, product)
	return False


def can_edit_lineage(user, product):
	"""Say which templates or products a product was made from: whoever may edit or upload it."""
	if product is None or product.product_status == REMOVED:
		return False
	if can_edit_product(user, product):
		return True
	from SIMS_Portal import db
	from SIMS_Portal.models import Assignment
	if product.assignment_id:
		return can_upload_to_assignment(user, db.session.get(Assignment, product.assignment_id))
	return False


# ---- members -------------------------------------------------------------------

def can_view_profile(user, member):
	"""
	Public profiles for everyone; private ones, and those of pending accounts, for members
	only. A removed member is gone: admins only (see member_profile_gone).
	"""
	if member is None:
		return False
	if member.status == 'Removed':
		return is_admin(user)
	if is_signed_in(user):
		return True
	return not member.private_profile and member.status not in UNLISTED_ACCOUNT_STATUSES


def member_profile_gone(user, member):
	"""A removed member's profile answers 404 (not a login page) to everyone but admins,
	so search engines drop it."""
	return member is not None and member.status == 'Removed' and not is_admin(user)


def can_view_member_contact(user, member=None):
	"""Email addresses and Slack IDs: members only, never visitors."""
	return is_signed_in(user)


def can_view_member_private_fields(user, member):
	"""
	Account details beyond the profile page (exact coordinates, account status history,
	admin flag, password state): the member and admins.
	"""
	return is_admin(user) or is_self(user, member)


def can_edit_profile(user, member):
	return is_admin(user) or is_self(user, member)


def can_delete_account(user, member):
	return is_admin(user) or is_self(user, member)


def can_erase_member(user, member):
	"""Erasing a member's personal details for good (member_privacy.erase_member): admins,
	or the member themselves."""
	return is_admin(user) or is_self(user, member)


def can_approve_members(user):
	return is_admin(user)


# ---- acronyms ------------------------------------------------------------------

def can_view_acronym(user, acronym):
	"""Approved acronyms are public; pending submissions are for admins."""
	if acronym is None:
		return False
	return acronym.approved_by is not None or is_admin(user)


def can_edit_acronym(user, acronym):
	"""Its submitter, or an admin."""
	if acronym is None:
		return False
	return is_admin(user) or (acronym.added_by is not None and is_self(user, acronym.added_by))


def can_approve_acronyms(user):
	return is_admin(user)


# ---- requests (work asked of the network; docs/v2/11-requests.md) ----------------

def _request_emergency(work_request):
	emergency = getattr(work_request, 'emergency', None)
	if emergency is None and work_request is not None:
		from SIMS_Portal import db
		from SIMS_Portal.models import Emergency
		emergency = db.session.get(Emergency, work_request.emergency_id)
	return emergency


def is_request_assignee(user, work_request):
	return is_signed_in(user) and work_request is not None and user.id in work_request.assignee_ids


def can_view_requests(user, emergency):
	"""An emergency's requests: members who can see the emergency."""
	return can_view_emergency(user, emergency)


def can_view_request(user, work_request):
	return work_request is not None and can_view_requests(user, _request_emergency(work_request))


def can_submit_request(user, emergency):
	"""Ask for work on an emergency that is still running (not Closed or Removed)."""
	return can_view_emergency(user, emergency) and emergency.emergency_status not in (CLOSED, REMOVED)


def can_triage_request(user, work_request):
	"""Triage, assign, decline, close and reopen: the emergency's coordinators and admins."""
	return work_request is not None and can_view_request(user, work_request) and can_coordinate(user, work_request.emergency_id)


def can_work_on_request(user, work_request):
	"""Start, deliver (link a product), leave: its assignees, plus coordinators and admins."""
	if work_request is None or not can_view_request(user, work_request):
		return False
	return is_request_assignee(user, work_request) or can_coordinate(user, work_request.emergency_id)


def can_volunteer_for_request(user, work_request):
	"""Any member, on a triaged request nobody is on yet, while the emergency runs."""
	if work_request is None or not can_view_request(user, work_request):
		return False
	if work_request.status != 'triaged' or work_request.assignees:
		return False
	return _request_emergency(work_request).emergency_status not in (CLOSED, REMOVED)


def can_comment_on_request(user, work_request):
	return can_view_request(user, work_request)


def can_view_requester_contact(user, work_request):
	"""The requester's email (they may be outside the network): coordinators, admins, the requester."""
	if work_request is None:
		return False
	return can_triage_request(user, work_request) or (work_request.requester_id is not None and is_self(user, work_request.requester_id))


def can_manage_request_intake(user, emergency):
	"""Make, share and revoke the emergency's intake link for people outside the network."""
	return emergency is not None and can_view_emergency(user, emergency) and can_coordinate(user, emergency)


# ---- Learn articles (/learn; SIMS_Portal/learn, docs/v2/learn/) --------------------
# Members write drafts; Learn editors (a learn_editor row, for every topic or one topic)
# review and publish; admins can do everything. An article's authors may edit it.

def _learn_editor_scopes(user):
	"""The topic ids this user edits (None in the set = every topic)."""
	cache = _request_cache()
	key = ('learn_editor', user.id)
	if cache is not None and key in cache:
		return cache[key]
	from SIMS_Portal import db
	from SIMS_Portal.learn.models import LearnEditor
	scopes = {c for (c,) in db.session.query(LearnEditor.category_id).filter(LearnEditor.user_id == user.id)}
	if cache is not None:
		cache[key] = scopes
	return scopes


def _edits_topic(user, category_id):
	"""Admin, an editor of every topic, or of this one. An article with no topic needs an
	editor of every topic."""
	if is_admin(user):
		return True
	scopes = _learn_editor_scopes(user)
	return None in scopes or (category_id is not None and category_id in scopes)


def is_learn_editor(user, category=None):
	"""Reviews and publishes articles: admins, and members with a learn_editor row for every
	topic or for this one (a LearnCategory or id). With no category: an editor of any topic."""
	if not is_signed_in(user):
		return False
	if category is None:
		return is_admin(user) or bool(_learn_editor_scopes(user))
	return _edits_topic(user, _id(category))


def can_write_articles(user):
	"""Start a new draft: any member (Pending and Removed accounts can't sign in)."""
	return is_signed_in(user)


def is_article_author(user, article):
	"""Created the article or is credited on it."""
	if not is_signed_in(user) or article is None:
		return False
	if article.created_by_id is not None and article.created_by_id == user.id:
		return True
	return any(a.user_id == user.id for a in article.authors)


def can_edit_article(user, article):
	"""Change an article's text and details (each save is a revision; readers see it once it
	is published): its authors, editors of its topic, admins."""
	if article is None or not is_signed_in(user):
		return False
	return is_article_author(user, article) or _edits_topic(user, article.category_id)


def can_publish_article(user, article=None):
	"""Publish, unpublish, archive, and approve or send back a review: editors of the
	article's topic and admins. With no article: an editor of any topic."""
	if article is None:
		return is_learn_editor(user)
	return is_signed_in(user) and _edits_topic(user, article.category_id)


def can_read_article(user, article):
	"""Readers see published and archived articles (members-only ones need a sign-in);
	drafts and articles in review only whoever may edit them."""
	if article is None:
		return False
	if article.status in ('published', 'archived') and article.published_revision_id is not None:
		return article.visibility == 'public' or is_signed_in(user)
	return can_edit_article(user, article)


def can_manage_learn(user):
	"""Topics, learning paths, redirects and the list of Learn editors: admins."""
	return is_admin(user)


def can_review_article(user, article, revision=None):
	"""Approve and publish this revision (default: the head) without an exemption: an editor of
	its topic who didn't write the changes, unless nobody else could review them (the
	four-eyes rule, learn/review.py; minor edits and admin overrides are checked there)."""
	if not can_publish_article(user, article):
		return False
	from SIMS_Portal.learn.review import needs_second_reviewer
	return not needs_second_reviewer(user, article, revision)


# ---- uploaded files (/uploads/<key>) --------------------------------------------

def upload_visibility(key):
	"""
	Who may fetch an object from the upload bucket: 'public', 'members' or 'admins'.

	* badges/<name>: badge art, public like the badges gallery.
	* stories/<name>: response story headers, public like the stories (unless the
	  emergency is removed).
	* pictures/<name>: avatars, public when the member's profile is.
	* product covers (portfolio_cover_images/... and older '...user<id>...' names at the
	  top of the bucket): public when the product is, or when it is a public template.
	* anything else (an orphaned or unknown file): members.
	"""
	from SIMS_Portal import db
	from SIMS_Portal.models import Badge, Emergency, Portfolio, Story, User

	if not key or '..' in key.split('/'):
		return 'admins'
	if key.startswith('badges/') or db.session.query(Badge.id).filter(Badge.badge_url == key).first():
		return 'public'
	if key.startswith('stories/'):
		statuses = [s for (s,) in db.session.query(Emergency.emergency_status).join(Story, Story.emergency_id == Emergency.id).filter(Story.header_image == key)]
		if any(s != REMOVED for s in statuses):
			return 'public'
		return 'admins' if statuses else 'members'
	owners = db.session.query(User).filter(User.image_file == key).all()
	if owners:
		if all(u.status == 'Removed' for u in owners):
			return 'admins'  # a removed member's photo is gone
		return 'public' if any(can_view_profile(None, u) for u in owners) else 'members'
	products = db.session.query(Portfolio, Emergency.emergency_status).outerjoin(Emergency, Emergency.id == Portfolio.emergency_id).filter(Portfolio.image_file == key).all()
	if products:
		if any(is_public_product(p) and status != REMOVED for p, status in products):
			return 'public'
		from SIMS_Portal.models import ProductTemplate
		public_templates = {pid for (pid,) in db.session.query(ProductTemplate.product_id).filter(
			ProductTemplate.product_id.in_([p.id for p, _ in products]), ProductTemplate.public.is_(True))}
		if any(p.id in public_templates and p.product_status != REMOVED and status != REMOVED for p, status in products):
			return 'public'
		if all(p.product_status == REMOVED or status == REMOVED for p, status in products):
			return 'admins'
		return 'members'
	return 'members'


def can_view_upload(user, key):
	visibility = upload_visibility(key)
	if visibility == 'public':
		return True
	if visibility == 'members':
		return is_signed_in(user)
	return is_admin(user)


# ---- responses for views -------------------------------------------------------

def admin_contacts():
	"""Active admins, for "ask an administrator" lists."""
	from SIMS_Portal import db
	from SIMS_Portal.models import User

	return db.session.query(User).filter(User.is_admin == True, User.status == 'Active').order_by(User.firstname, User.lastname).all()  # noqa: E712


def deny(**context):
	"""
	Refuse the request: visitors are sent to sign in, members get the 403 page. Extra
	context (e.g. disaster_coordinator_query, event_name) is passed to errors/403.html.
	"""
	from SIMS_Portal import login_manager

	if not is_signed_in(current_user):
		return login_manager.unauthorized()
	if not context:
		abort(403)
	return render_template('errors/403.html', list_of_admins=admin_contacts(), **context), 403


def require_admin():
	"""For ``blueprint.before_request``: the whole blueprint is for admins."""
	from SIMS_Portal import login_manager

	if not is_signed_in(current_user):
		return login_manager.unauthorized()
	if not is_admin(current_user):
		abort(403)
	return None


def admin_required(view):
	"""Route decorator: sign-in required, then admins only (403 for members)."""
	@wraps(view)
	def wrapped(*args, **kwargs):
		refused = require_admin()
		if refused is not None:
			return refused
		return view(*args, **kwargs)
	return wrapped


# ---- templates -----------------------------------------------------------------

TEMPLATE_GLOBALS = (
	is_signed_in, is_admin, is_self, is_sims_co, can_coordinate, active_coordinators,
	can_view_emergency, can_edit_emergency, can_manage_emergency_checklist, can_sync_emergency_github,
	can_close_emergency, can_delete_emergency, can_activate_emergency, is_regional_focal_point, can_manage_emergency_setup, can_view_story, can_write_story, can_delete_story,
	can_log_op_review, can_process_op_review, can_assign_emergency_badges,
	can_create_assignment, can_edit_assignment, can_change_coordinator_assignment, can_remove_assignment,
	can_upload_to_assignment, can_write_learning,
	can_view_product, can_edit_product, can_review_products, can_upload_archive_product,
	can_add_documentation, can_set_documentation_author, can_connect_documentation,
	can_upload_product_version, can_view_template, can_download_template, can_add_template, can_edit_template,
	can_publish_template, can_download_product_file, can_edit_lineage,
	can_view_profile, can_view_member_contact, can_view_member_private_fields, can_edit_profile,
	can_delete_account, can_approve_members,
	can_view_acronym, can_edit_acronym, can_approve_acronyms,
	is_request_assignee, can_view_requests, can_view_request, can_submit_request, can_triage_request,
	can_work_on_request, can_volunteer_for_request, can_comment_on_request, can_view_requester_contact,
	can_manage_request_intake,
	is_learn_editor, can_write_articles, is_article_author, can_edit_article, can_publish_article,
	can_read_article, can_manage_learn, can_review_article,
)


def init_app(app):
	"""Make every rule a Jinja global, under its own name."""
	for rule in TEMPLATE_GLOBALS:
		app.add_template_global(rule)
