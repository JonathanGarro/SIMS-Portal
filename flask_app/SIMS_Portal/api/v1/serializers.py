"""JSON shapes for /api/v1. Each takes the viewer and adds fields only as access.py allows.

Dates are ISO 8601 (`2026-12-13`); timestamps are ISO 8601 UTC (`2026-12-13T08:00:00Z`).
`url` is the record's page on the site.
"""
from flask import url_for

from SIMS_Portal.acronym.utils import safe_web_url
from SIMS_Portal.api.v1 import access
from SIMS_Portal.portfolios.utils import product_cover_url, product_visibility


def iso_date(value):
	return value.isoformat() if value else None


def iso_time(value):
	if not value:
		return None
	return value.replace(microsecond=0).isoformat() + 'Z'


def _name(user):
	return f'{user.firstname} {user.lastname}' if user else None


def person_ref(user):
	if user is None:
		return None
	return {'id': user.id, 'name': _name(user)}


def emergency_ref(emergency):
	if emergency is None:
		return None
	return {'id': emergency.id, 'name': emergency.emergency_name}


def emergency(viewer, emergency, type_name=None, ns=None):
	data = {
		'id': emergency.id,
		'name': emergency.emergency_name,
		'status': emergency.emergency_status,
		'glide': emergency.emergency_glide,
		'go_id': emergency.emergency_go_id,
		'type': type_name,
		'country': {'name': ns.country_name, 'iso3': ns.iso3} if ns else None,
		'created_at': iso_time(emergency.created_at),
		'updated_at': iso_time(emergency.updated_at),
	}
	if access.can_see_emergency_details(viewer):
		data.update({
			'activation_details': emergency.activation_details,
			'slack_channel': emergency.slack_channel,
			'github_repo': emergency.github_repo,
			'url': url_for('emergencies.view_emergency', id=emergency.id, _external=True),
		})
	return data


def product(viewer, product, emergency=None, creator=None):
	data = {
		'id': product.id,
		'title': product.title,
		'type': product.type,
		'format': product.format,
		'description': product.description,
		'visibility': product_visibility(product),
		'emergency': emergency_ref(emergency),
		'cover_url': _absolute(product_cover_url(product)),
		'created_at': iso_time(product.created_at),
		'updated_at': iso_time(product.updated_at),
		'url': url_for('portfolios.view_portfolio', id=product.id, _external=True),
	}
	if access.can_see_product_author(viewer):
		data['status'] = product.product_status
		data['creator'] = person_ref(creator)
	return data


def member(viewer, row, detail=None):
	"""`row` is a users.directory.DirectoryMember; `detail` the User for a single record."""
	data = {
		'id': row.id,
		'name': row.name,
		'first_name': row.firstname,
		'last_name': row.lastname,
		'status': row.status,
		'job_title': row.job_title,
		'national_society': {'go_id': row.ns_go_id, 'name': row.ns_name} if row.ns_go_id is not None else None,
		'photo_url': _absolute(row.photo),
		'languages': row.languages,
		'skills': row.skills,
		'profiles': row.profiles,
		'deployed': row.deployed,
		'url': url_for('users.view_profile', id=row.id, _external=True),
	}
	contacts = access.can_see_contact_details(viewer, detail or row)
	if contacts:
		data['slack_id'] = row.slack_id
	if detail is not None:
		data.update({
			'bio': detail.bio,
			'location': detail.place_label,
			'time_zone': detail.time_zone,
			'github': detail.github,
			'linkedin': detail.linked_in,
		})
		if contacts:
			data['email'] = detail.email
	return data


def assignment(viewer, assignment, emergency=None, user=None):
	return {
		'id': assignment.id,
		'role': assignment.role,
		'status': assignment.assignment_status,
		'start_date': iso_date(assignment.start_date),
		'end_date': iso_date(assignment.end_date),
		'remote': assignment.remote,
		'details': assignment.assignment_details,
		'emergency': emergency_ref(emergency),
		'member': person_ref(user),
		'created_at': iso_time(assignment.created_at),
		'updated_at': iso_time(assignment.updated_at),
		'url': url_for('assignments.view_assignment', id=assignment.id, _external=True),
	}


def availability(viewer, record, user, emergency, week, week_key, days):
	return {
		'id': record.id,
		'member': person_ref(user),
		'emergency': emergency_ref(emergency),
		'week': week,
		'week_key': week_key,
		'days': days,
		'updated_at': iso_time(record.updated_at or record.created_at),
	}


def acronym(viewer, acronym):
	return {
		'id': acronym.id,
		'acronym': {'en': acronym.acronym_eng, 'fr': acronym.acronym_fra, 'es': acronym.acronym_esp},
		'definition': {'en': acronym.def_eng, 'fr': acronym.def_fra, 'es': acronym.def_esp},
		'explanation': {'en': acronym.expl_eng, 'fr': acronym.expl_fra, 'es': acronym.expl_esp},
		'link': safe_web_url(acronym.relevant_link),
		'scope': acronym.scope,
		'field': acronym.field,
		'national_society_go_id': acronym.associated_ns,
		'url': url_for('acronym.view_acronym', id=acronym.id, _external=True),
	}


def national_society(viewer, ns):
	return {
		'id': ns.id,
		'go_id': ns.ns_go_id,
		'name': ns.ns_name,
		'country': ns.country_name,
		'iso2': ns.iso2,
		'iso3': ns.iso3,
	}


def _absolute(path):
	if not path:
		return None
	if path.startswith('http://') or path.startswith('https://'):
		return path
	from flask import request
	return request.host_url.rstrip('/') + path
