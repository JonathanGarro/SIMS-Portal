"""Member directory (/members/all) and profile page helpers.

The directory loads every member row once (a few hundred at most) with their skills,
languages and support profiles aggregated, then filters in Python. That keeps the
filters simple and lets the htmx live search reuse the same function.
"""
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import func, or_

from SIMS_Portal import db
from SIMS_Portal.models import (
	Assignment, Emergency, Language, NationalSociety, Profile, Skill, User,
	user_language, user_profile, user_skill,
)

DEFAULT_IMAGE = 'default.png'
# an assignment only counts as current while its emergency is still open: many old
# assignments were never closed and have no end date
CLOSED_EMERGENCY_STATUSES = ('Closed', 'Removed')


def avatar_url(image_file):
	"""The profile photo URL, or None for the default silhouette (initials show instead)."""
	if not image_file or image_file == DEFAULT_IMAGE:
		return None
	return '/uploads/' + image_file


# members per page: every card's photo is fetched through the app, so a long first page is slow
DIRECTORY_PAGE_SIZE = 24


def _page_number(value):
	try:
		return min(max(int(value), 1), 1000)
	except (TypeError, ValueError):
		return 1


def _split(value):
	return [part for part in (value or '').split(', ') if part]


@dataclass
class DirectoryFilters:
	q: str = ''
	skill: str = ''
	language: str = ''
	ns: str = ''
	profile: str = ''
	show_all: bool = False
	deployed: bool = False
	view: str = 'cards'
	page: int = 1

	@classmethod
	def from_args(cls, args):
		view = args.get('view', 'cards')
		return cls(
			q=(args.get('q') or '').strip(),
			skill=(args.get('skill') or '').strip(),
			language=(args.get('language') or '').strip(),
			ns=(args.get('ns') or '').strip(),
			profile=(args.get('profile') or '').strip(),
			show_all=args.get('show') == 'all',
			deployed=args.get('deployed') == '1',
			view=view if view in ('cards', 'table') else 'cards',
			page=_page_number(args.get('page')),
		)

	@property
	def active_count(self):
		return sum(1 for value in (self.q, self.skill, self.language, self.ns, self.profile, self.deployed) if value)

	def args(self, **overrides):
		"""Query-string arguments for links that keep the current filters."""
		values = {
			'q': self.q, 'skill': self.skill, 'language': self.language, 'ns': self.ns,
			'profile': self.profile, 'show': 'all' if self.show_all else '',
			'deployed': '1' if self.deployed else '', 'view': self.view if self.view != 'cards' else '',
		}
		values.update(overrides)
		return {key: value for key, value in values.items() if value}


@dataclass
class DirectoryMember:
	id: int
	firstname: str
	lastname: str
	status: str
	job_title: str
	slack_id: str
	image_file: str
	ns_name: str
	ns_go_id: int
	languages: list = field(default_factory=list)
	skills: list = field(default_factory=list)
	profiles: list = field(default_factory=list)
	deployed: bool = False

	@property
	def name(self):
		return f'{self.firstname} {self.lastname}'

	@property
	def photo(self):
		return avatar_url(self.image_file)

	def matches_text(self, needle):
		haystack = ' '.join([self.name, self.job_title or '', self.ns_name or '', *self.languages, *self.skills, *self.profiles])
		return all(word in haystack.lower() for word in needle.lower().split())


def deployed_member_ids():
	"""Members with an active assignment on an emergency that has not been removed."""
	today = date.today()
	rows = db.session.query(Assignment.user_id).join(Emergency, Emergency.id == Assignment.emergency_id).filter(
		Assignment.assignment_status == 'Active',
		Emergency.emergency_status.notin_(CLOSED_EMERGENCY_STATUSES),
		or_(Assignment.end_date.is_(None), Assignment.end_date >= today),
		or_(Assignment.start_date.is_(None), Assignment.start_date <= today),
	).distinct().all()
	return {row.user_id for row in rows}


def directory_members(filters):
	statuses = ['Active', 'Inactive'] if filters.show_all else ['Active']
	rows = db.session.query(
		User.id, User.firstname, User.lastname, User.status, User.job_title, User.slack_id,
		User.image_file, NationalSociety.ns_name, NationalSociety.ns_go_id,
		func.string_agg(func.distinct(Language.name), ', ').label('languages'),
		func.string_agg(func.distinct(Skill.name), ', ').label('skills'),
		func.string_agg(func.distinct(Profile.name), ', ').label('profiles'),
	).join(NationalSociety, NationalSociety.ns_go_id == User.ns_id
	).outerjoin(user_language, user_language.c.user_id == User.id
	).outerjoin(Language, Language.id == user_language.c.language_id
	).outerjoin(user_profile, user_profile.c.user_id == User.id
	).outerjoin(Profile, Profile.id == user_profile.c.profile_id
	).outerjoin(user_skill, user_skill.c.user_id == User.id
	).outerjoin(Skill, Skill.id == user_skill.c.skill_id
	).filter(User.status.in_(statuses)
	).group_by(User.id, NationalSociety.ns_name, NationalSociety.ns_go_id
	).order_by(User.firstname, User.lastname
	).all()

	on_assignment = deployed_member_ids()
	members = [
		DirectoryMember(
			id=row.id, firstname=row.firstname, lastname=row.lastname, status=row.status,
			job_title=row.job_title, slack_id=row.slack_id, image_file=row.image_file,
			ns_name=row.ns_name, ns_go_id=row.ns_go_id, languages=_split(row.languages),
			skills=_split(row.skills), profiles=_split(row.profiles), deployed=row.id in on_assignment,
		)
		for row in rows
	]
	return members


def filter_members(members, filters):
	result = members
	if filters.skill:
		result = [m for m in result if filters.skill in m.skills]
	if filters.language:
		result = [m for m in result if filters.language in m.languages]
	if filters.profile:
		result = [m for m in result if filters.profile in m.profiles]
	if filters.ns:
		result = [m for m in result if str(m.ns_go_id) == filters.ns]
	if filters.deployed:
		result = [m for m in result if m.deployed]
	if filters.q:
		result = [m for m in result if m.matches_text(filters.q)]
	return result


def directory_facets(members):
	"""Choices for the filter selects, limited to values some listed member has."""
	skills, languages, profiles, societies = set(), set(), set(), {}
	for m in members:
		skills.update(m.skills)
		languages.update(m.languages)
		profiles.update(m.profiles)
		if m.ns_go_id is not None:
			societies[m.ns_go_id] = m.ns_name
	return {
		'skills': sorted(skills, key=str.lower),
		'languages': sorted(languages, key=str.lower),
		'profiles': sorted(profiles, key=str.lower),
		'societies': sorted(societies.items(), key=lambda item: (item[1] or '').lower()),
	}


def skill_groups():
	"""All skills grouped by category, for the profile edit form."""
	groups = {}
	for skill in Skill.query.order_by(Skill.category, Skill.name).all():
		groups.setdefault(skill.category or 'Other', []).append(skill.name)
	return sorted(groups.items(), key=lambda item: (item[0] == 'Other', item[0].lower()))


def profile_checklist(user):
	"""Profile completeness items for the member's own profile: (label, done, hint)."""
	return [
		('Photo', bool(avatar_url(user.image_file)), 'Upload one, or use your Slack photo.'),
		('Role', bool(user.job_title), 'Add your job title.'),
		('Bio', bool((user.bio or '').strip()), 'A few lines on what you do.'),
		('Skills', bool(user.skills), 'Pick the skills you can help others with.'),
		('Languages', bool(user.languages), 'List the languages you work in.'),
		('Slack ID', bool(user.slack_id), 'Needed for notifications and approvals.'),
		('Location', bool(user.place_label), 'Your city helps with time zones.'),
	]


def sort_assignment_history(rows):
	"""Newest first; rows are (User, Assignment, Emergency) tuples."""
	return sorted(rows, key=lambda row: (row.Assignment.start_date or date.min), reverse=True)


def is_current_assignment(assignment, emergency, today=None):
	today = today or date.today()
	return (
		assignment.assignment_status == 'Active'
		and emergency.emergency_status not in CLOSED_EMERGENCY_STATUSES
		and (assignment.start_date is None or assignment.start_date <= today)
		and (assignment.end_date is None or assignment.end_date >= today)
	)


__all__ = [
	'DirectoryFilters', 'avatar_url', 'directory_members', 'filter_members', 'directory_facets',
	'skill_groups', 'profile_checklist', 'sort_assignment_history', 'is_current_assignment',
	'deployed_member_ids',
]
