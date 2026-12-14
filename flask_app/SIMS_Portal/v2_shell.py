"""Data and template helpers for the 2.0 app shell in layout.html.

The sidebar navigation, the "Active responses" list, the command palette's built-in
entries and flashed messages (shown as toasts) are built here so the rules live in
one testable place instead of in Jinja.
"""
from flask import g, get_flashed_messages, request, url_for
from flask_login import current_user

from SIMS_Portal.permissions import is_admin

# Flash categories used across the app -> toast tones
_TOAST_TONES = {
	'success': 'success',
	'danger': 'danger',
	'error': 'danger',
	'warning': 'warning',
	'info': 'info',
	'message': 'info',
	'primary': 'info',
	'secondary': 'info',
}


def _nav_item(label, endpoint_or_url, icon, match=(), **url_args):
	href = endpoint_or_url if endpoint_or_url.startswith('/') else url_for(endpoint_or_url, **url_args)
	prefixes = match or (href,)
	path = request.path
	current = path == href or any(path.startswith(p) for p in prefixes)
	return {'label': label, 'href': href, 'icon': icon, 'current': current}


def shell_nav():
	"""Sidebar sections for the signed-in member. Admin links only for admins."""
	work = [
		_nav_item('Home', 'main.dashboard', 'home', match=('/dashboard',)),
		_nav_item('Emergencies', 'emergencies.view_all_emergencies', 'siren',
		          match=('/emergencies', '/emergency/', '/assignment', '/availability', '/story', '/operation_review')),
		_nav_item('Watch', 'watch.board', 'activity', match=('/watch',)),
		_nav_item('Portfolio', 'portfolios.all_products', 'grid', match=('/all_products', '/portfolio')),
		_nav_item('Library', 'library.library_index', 'library', match=('/library',)),
		_nav_item('Members', 'users.members_all', 'users',
		          match=('/members', '/profile/view', '/badges_more', '/support_profiles')),
	]
	resources = [
		_nav_item('Learn', 'learn.index', 'book', match=('/learn', '/documentation', '/add_documentation')),
		_nav_item('Resources', 'main.resources', 'layers', match=('/resources', '/role_profile')),
		_nav_item('Acronyms', 'acronym.acronyms', 'list', match=('/acronyms', '/acronym', '/view_acronym', '/submit_acronym')),
		_nav_item('Badges', 'badges.badges', 'award', match=('/badges/',)),
		_nav_item('About SIMS', 'main.about', 'info', match=('/about',)),
	]
	sections = [{'key': 'work', 'label': None, 'items': work}, {'key': 'resources', 'label': 'Resources', 'items': resources}]
	if is_admin(current_user):
		admin = [
			_nav_item('Inbox', 'portal_admin.admin_inbox', 'inbox', match=('/admin/inbox',)),
			_nav_item('Profiles', '/admin/manage_profiles', 'users'),
			_nav_item('Approve members', '/admin/approve_members', 'check'),
			_nav_item('Badges', '/admin/assign_badge', 'award', match=('/admin/assign_badge', '/admin/upload_badges')),
			_nav_item('Reviews', '/admin/process_reviews', 'book'),
			_nav_item('Acronyms', '/admin/process_acronyms', 'list'),
			_nav_item('Skills', '/admin/edit_skills', 'briefcase'),
			_nav_item('Focal points', '/admin/assign_regional_focal_point', 'globe'),
			_nav_item('Learn editors', '/learn/manage/editors', 'book', match=('/learn/manage/editors', '/learn/manage/redirects')),
			_nav_item('Checklists', '/admin/manage_checklist', 'checkc'),
			_nav_item('Activity logs', '/admin/view_logs', 'activity'),
			_nav_item('Slack message', '/admin/send_slack_message', 'message'),
			_nav_item('Scheduled jobs', '/admin/scheduled_jobs', 'clock'),
			_nav_item('Manual refresh', '/manual_refresh', 'refresh'),
			_nav_item('Database admin', '/admin/', 'settings', match=('/admin/emergency', '/admin/user', '/admin/portfolio')),
		]
		in_admin = request.path.startswith('/admin') or request.path.startswith('/manual_refresh')
		sections.append({'key': 'admin', 'label': 'Admin', 'items': admin, 'open': in_admin})
	return sections


def shell_active_emergencies(limit=8):
	"""Active emergencies for the sidebar's "Active responses" list (newest first)."""
	if not current_user.is_authenticated:
		return []
	if '_v2_active_emergencies' not in g:
		from SIMS_Portal import db
		from SIMS_Portal.models import Emergency
		rows = (db.session.query(Emergency.id, Emergency.emergency_name, Emergency.emergency_status)
		        .filter(Emergency.emergency_status == 'Active')
		        .order_by(Emergency.created_at.desc(), Emergency.id.desc())
		        .limit(limit).all())
		path = request.path
		g._v2_active_emergencies = [
			{'id': r.id, 'name': r.emergency_name, 'status': r.emergency_status,
			 'href': f'/emergency/{r.id}', 'current': path == f'/emergency/{r.id}'}
			for r in rows
		]
	return g._v2_active_emergencies


def palette_base():
	"""Command palette entries that need no lookup: pages and actions, role-aware."""
	pages = []
	for section in shell_nav():
		for item in section['items']:
			hint = 'Admin' if section['key'] == 'admin' else ('Resources' if section['key'] == 'resources' else 'Page')
			pages.append({'label': item['label'], 'href': item['href'], 'icon': item['icon'], 'hint': hint})
	pages.append({'label': 'Your profile', 'href': url_for('users.profile'), 'icon': 'user', 'hint': 'Page'})
	pages.append({'label': 'Edit your profile', 'href': url_for('users.update_profile'), 'icon': 'edit', 'hint': 'Page'})
	actions = [
		{'label': 'Find a national society', 'action': 'ns', 'icon': 'flag', 'hint': 'Action', 'kw': 'ns country'},
		{'label': 'Use light theme', 'action': 'theme-light', 'icon': 'sun', 'hint': 'Theme', 'kw': 'appearance mode'},
		{'label': 'Use dark theme', 'action': 'theme-dark', 'icon': 'moon', 'hint': 'Theme', 'kw': 'appearance mode night'},
		{'label': 'Match system theme', 'action': 'theme-system', 'icon': 'monitor', 'hint': 'Theme', 'kw': 'appearance mode auto'},
		{'label': 'Toggle compact density', 'action': 'density', 'icon': 'rows', 'hint': 'Display', 'kw': 'compact comfortable'},
		{'label': 'Collapse or expand the sidebar', 'action': 'sidebar', 'icon': 'sidebar', 'hint': 'Display', 'kw': 'menu nav'},
		{'label': 'Sign out', 'href': url_for('users.logout'), 'icon': 'logout', 'hint': 'Account', 'kw': 'log out logout'},
	]
	return {'pages': pages, 'actions': actions, 'remote': url_for('main.palette_data')}


def palette_data_for(user):
	"""What the palette looks up on first open: emergencies, members, national societies."""
	from SIMS_Portal import db
	from SIMS_Portal.main.utils import get_ns_list
	from SIMS_Portal.models import Emergency, User

	emergencies = db.session.query(Emergency.id, Emergency.emergency_name, Emergency.emergency_status)
	if not is_admin(user):
		emergencies = emergencies.filter(Emergency.emergency_status != 'Removed')
	emergencies = emergencies.order_by(Emergency.created_at.desc(), Emergency.id.desc()).all()
	members = (db.session.query(User.id, User.firstname, User.lastname)
	           .filter(User.status == 'Active')
	           .order_by(User.firstname, User.lastname).all())
	return {
		'emergencies': [{'id': e.id, 'name': e.emergency_name, 'status': e.emergency_status} for e in emergencies],
		'members': [{'id': m.id, 'name': f'{m.firstname} {m.lastname}'.strip()} for m in members],
		'national_societies': [{'id': ns[0], 'name': ns[1], 'country': ns[2]} for ns in get_ns_list()],
	}


def take_flashes():
	"""Flashed messages for the layout's toast region, as (tone, message) pairs.

	Called by layout.html before the page content renders. From then on the
	get_flashed_messages() that older templates call returns nothing, so a message
	is shown once, as a toast, instead of also as an inline alert.
	"""
	messages = get_flashed_messages(with_categories=True)
	g._v2_flashes_taken = True
	return [(_TOAST_TONES.get(category, 'info'), message) for category, message in messages]


def _get_flashed_messages(with_categories=False, category_filter=()):
	if g.get('_v2_flashes_taken'):
		return []
	return get_flashed_messages(with_categories=with_categories, category_filter=category_filter)


def init_shell_templating(app):
	for fn in (shell_nav, shell_active_emergencies, palette_base, take_flashes):
		app.add_template_global(fn)
	app.add_template_global(_get_flashed_messages, 'get_flashed_messages')
