"""Who may see and change what through /api/v1. Every access decision lives here.

`viewer` is the request's Principal (see auth.py): `viewer.user` is the member or
None, `viewer.is_authenticated`, `viewer.is_admin` and `viewer.has_scope(name)`.

The rules mirror what today's pages show, never more:

* Anonymous callers get only what a visitor sees on the site: emergencies that
  are not Removed (name, status, GLIDE, country, as on /about), public products
  (approved and shared externally, as on /portfolio), approved acronyms and the
  list of National Societies. Nothing about members.
* Signed-in members (session, or a token with the `read` scope) get what the
  member pages show: the directory, assignments, availability, members-only
  products. Removed emergencies and removed products stay hidden.
* Email addresses and Slack IDs: a signed-in member sees them on any profile, and
  the directory shows Slack IDs. Through the API they need the session or a
  token with the `contacts` scope, and emails only come on a single member's
  record, never in lists.
* Admin-only data (Removed emergencies, Removed products) is only for an admin's
  browser session. A token never carries admin rights, so a leaked admin token is
  no worse than a member's.

These functions are written to be swapped for the shared helpers in
SIMS_Portal/permissions.py once that lands; keep the names and signatures.
"""
from sqlalchemy import and_, or_, true

from SIMS_Portal import db
from SIMS_Portal.models import Assignment, Emergency, Portfolio, User

REMOVED = 'Removed'
CLOSED_EMERGENCY_STATUSES = ('Closed', 'Removed')
# accounts that appear in the API at all (Pending and Removed never do)
LISTED_MEMBER_STATUSES = ('Active', 'Inactive')
COORDINATOR_ROLE = 'SIMS Remote Coordinator'


# ---------- general ----------

def is_member(viewer):
	return bool(viewer.is_authenticated)


def can_see_admin_only(viewer):
	"""Removed emergencies and products: an admin in a browser session only."""
	return bool(viewer.is_admin)


def is_coordinator_for(viewer, emergency_id):
	"""SIMS Remote Coordinator on this emergency (any assignment status, as the emergency page does)."""
	if not viewer.is_authenticated:
		return False
	return db.session.query(Assignment.id).filter(
		Assignment.emergency_id == emergency_id, Assignment.user_id == viewer.user.id,
		Assignment.role == COORDINATOR_ROLE,
	).first() is not None


# ---------- emergencies ----------

def emergency_filter(viewer):
	"""SQL condition for the emergencies a viewer may list."""
	if can_see_admin_only(viewer):
		return true()
	return Emergency.emergency_status != REMOVED


def can_view_emergency(viewer, emergency):
	return emergency is not None and (emergency.emergency_status != REMOVED or can_see_admin_only(viewer))


def can_see_emergency_details(viewer):
	"""Activation details, Slack channel and GitHub repo are on the members-only emergency page."""
	return is_member(viewer)


# ---------- products ----------

def product_filter(viewer):
	"""SQL condition for the products a viewer may list (Portfolio joined to Emergency, outer)."""
	emergency_ok = or_(Emergency.id.is_(None), Emergency.emergency_status != REMOVED)
	if not viewer.is_authenticated:
		return and_(Portfolio.product_status == 'Approved', Portfolio.external.is_(True), emergency_ok)
	if can_see_admin_only(viewer):
		return true()
	return and_(Portfolio.product_status != REMOVED, emergency_ok)


def can_view_product(viewer, product, emergency):
	if product is None:
		return False
	if emergency is not None and not can_view_emergency(viewer, emergency):
		return False
	if product.product_status == REMOVED:
		return can_see_admin_only(viewer)
	if not viewer.is_authenticated:
		return product.product_status == 'Approved' and bool(product.external)
	return True


def can_see_product_author(viewer):
	"""Visitors' product pages are kept free of personal data in the API: no author."""
	return is_member(viewer)


# ---------- members ----------

def can_list_members(viewer):
	return is_member(viewer)


def member_filter(viewer):
	return User.status.in_(LISTED_MEMBER_STATUSES)


def can_view_member(viewer, member):
	return member is not None and is_member(viewer) and member.status in LISTED_MEMBER_STATUSES


def can_see_contact_details(viewer, member=None):
	"""Email and Slack ID. Always for the member's own record."""
	if not viewer.is_authenticated:
		return False
	if member is not None and member.id == viewer.user.id:
		return True
	return viewer.has_scope('contacts')


# ---------- assignments ----------

def can_list_assignments(viewer):
	return is_member(viewer)


def assignment_filter(viewer):
	"""Assignment joined to Emergency."""
	if can_see_admin_only(viewer):
		return true()
	return and_(Assignment.assignment_status != REMOVED, Emergency.emergency_status != REMOVED)


def can_view_assignment(viewer, assignment, emergency):
	if assignment is None or not is_member(viewer):
		return False
	if can_see_admin_only(viewer):
		return True
	return assignment.assignment_status != REMOVED and (emergency is None or emergency.emergency_status != REMOVED)


# ---------- availability ----------

def can_read_availability(viewer):
	"""The emergency page shows every member who is available this week."""
	return is_member(viewer)


def can_report_availability(viewer, member_id, emergency):
	"""Members report their own availability, for an emergency that is still open."""
	return (
		is_member(viewer)
		and viewer.has_scope('write')
		and member_id == viewer.user.id
		and emergency is not None
		and emergency.emergency_status not in CLOSED_EMERGENCY_STATUSES
	)


# ---------- acronyms and national societies ----------

def can_list_acronyms(viewer):
	return True


def can_list_national_societies(viewer):
	"""The registration form lists them for visitors; no personal data."""
	return True


# ---------- templates (the template library) ----------

class _ViewerAsUser:
	"""The viewer in the shape permissions.py and library/lineage.py expect, so the API
	applies the site's template rules. Admin only through a browser session, as above."""
	def __init__(self, viewer):
		self.is_authenticated = viewer.is_authenticated
		self.is_admin = can_see_admin_only(viewer)
		self.id = viewer.user.id if viewer.user is not None else None


def as_user(viewer):
	return _ViewerAsUser(viewer)


def template_filter(viewer):
	"""SQL condition for the templates a viewer may list (Portfolio with Emergency and
	ProductTemplate outer-joined): visitors get public templates and public products only."""
	from SIMS_Portal.library.lineage import listable_condition
	return listable_condition(as_user(viewer))


def can_view_template(viewer, template, product):
	from SIMS_Portal.permissions import can_view_template as rule
	return rule(as_user(viewer), template, product)


def can_download_template(viewer, template, product):
	from SIMS_Portal.permissions import can_download_template as rule
	return rule(as_user(viewer), template, product)
