"""OpenAPI 3.1 description of /api/v1, kept by hand next to the routes.

tests/test_api_v1_spec.py checks that every route is described here and every
path here is a route, so the two can't drift apart. When you add an endpoint,
add it to PATHS below.
"""
from SIMS_Portal.api.tokens import SCOPES

VERSION = '1.0.0'


def _ref(name):
	return {'$ref': f'#/components/schemas/{name}'}


def _param(name):
	return {'$ref': f'#/components/parameters/{name}'}


def _query(name, description, schema=None):
	return {'name': name, 'in': 'query', 'required': False, 'description': description, 'schema': schema or {'type': 'string'}}


def _path_id(name, what):
	return {'name': name, 'in': 'path', 'required': True, 'description': f'The {what} id.', 'schema': {'type': 'integer'}}


PAGING = [_param('limit'), _param('cursor'), _param('order'), _param('fields')]
STRING = {'type': 'string'}
NULLABLE_STRING = {'type': ['string', 'null']}
NULLABLE_INT = {'type': ['integer', 'null']}
DATE = {'type': ['string', 'null'], 'format': 'date'}
DATETIME = {'type': ['string', 'null'], 'format': 'date-time'}
REF = {'type': ['object', 'null'], 'properties': {'id': {'type': 'integer'}, 'name': STRING}}


def _security(access, scope):
	if access == 'public':
		return [{}, {'session': []}, {'bearerToken': [scope]}]
	return [{'session': []}, {'bearerToken': [scope]}]


def _problem(description):
	return {'description': description, 'content': {'application/problem+json': {'schema': _ref('Problem')}}}


def _op(op_id, tag, summary, description, schema, access='public', scope='read', params=(), collection=False,
		request_body=None, extra_responses=None):
	responses = {
		'200': {
			'description': 'OK',
			'content': {'application/json': {'schema': _collection(schema) if collection else _single(schema)}},
		},
		'400': _problem('A query parameter is not valid.'),
		'429': _problem('Rate limit reached.'),
	}
	if access != 'public' or scope != 'read':
		responses['401'] = _problem('Not signed in, or the token is missing, unknown, expired or revoked.')
	responses['403'] = _problem('The token lacks the scope this endpoint needs, or the CSRF token is missing.')
	responses.update(extra_responses or {})
	op = {
		'operationId': op_id,
		'tags': [tag],
		'summary': summary,
		'description': description,
		'parameters': list(params) + (PAGING if collection else [_param('fields')]),
		'responses': responses,
		'security': _security(access, scope),
		'x-sims-access': access,
		'x-sims-scope': scope,
	}
	if request_body:
		op['requestBody'] = request_body
	return op


def _collection(schema):
	return {
		'type': 'object',
		'required': ['data', 'count', 'next_cursor'],
		'properties': {
			'data': {'type': 'array', 'items': _ref(schema)},
			'count': {'type': 'integer', 'description': 'How many records match, across all pages.'},
			'next_cursor': {'type': ['string', 'null'], 'description': 'Pass as ?cursor= for the next page; null on the last page.'},
		},
	}


def _single(schema):
	return {'type': 'object', 'required': ['data'], 'properties': {'data': _ref(schema)}}


NOT_FOUND = {'404': _problem('No such record, or you may not see it.')}

PATHS = {
	'/': {'get': {
		'operationId': 'getIndex', 'tags': ['About'], 'summary': 'API entry point',
		'description': 'Links to the documentation and the OpenAPI description, and whether the caller is signed in.',
		'security': _security('public', 'read'), 'x-sims-access': 'public', 'x-sims-scope': 'read',
		'responses': {'200': {'description': 'OK', 'content': {'application/json': {'schema': {'type': 'object'}}}}},
	}},
	'/openapi.json': {'get': {
		'operationId': 'getOpenApi', 'tags': ['About'], 'summary': 'This OpenAPI description',
		'description': 'OpenAPI 3.1, generated from the code.', 'security': [{}], 'x-sims-access': 'public', 'x-sims-scope': None,
		'responses': {'200': {'description': 'OK', 'content': {'application/json': {'schema': {'type': 'object'}}}}},
	}},
	'/me': {'get': _op(
		'getMe', 'About', 'Who you are signed in as',
		'Your own account, how you authenticated and, for a token, its scopes and expiry.',
		'Me', access='member',
	)},
	'/emergencies': {'get': _op(
		'listEmergencies', 'Emergencies', 'List emergencies',
		'Emergencies SIMS has supported. Visitors get the public fields shown on the About page; members also get '
		'activation details, the Slack channel and the GitHub repository. Removed emergencies are never listed, '
		'except to an admin in a browser session who asks for status=Removed.',
		'Emergency', collection=True, params=[
			_query('status', 'Only this status.', {'type': 'string', 'enum': ['Active', 'Alert', 'Monitoring', 'Closed', 'Removed']}),
			_query('iso3', 'Only emergencies in this country (ISO 3166 alpha-3).'),
			_query('go_id', 'Only the emergency with this IFRC GO event id.', {'type': 'integer'}),
			_query('q', 'Name or GLIDE number contains this text.'),
			_param('updated_since'),
		],
	)},
	'/emergencies/{emergency_id}': {'get': _op(
		'getEmergency', 'Emergencies', 'One emergency', 'The same fields as the list.', 'Emergency',
		params=[_path_id('emergency_id', 'emergency')], extra_responses=NOT_FOUND,
	)},
	'/emergencies/{emergency_id}/products': {'get': _op(
		'listEmergencyProducts', 'Products', "An emergency's products",
		'The products for one emergency that you may see (visitors: public ones only). Takes the same filters as /products.',
		'Product', collection=True, params=[_path_id('emergency_id', 'emergency')], extra_responses=NOT_FOUND,
	)},
	'/products': {'get': _op(
		'listProducts', 'Products', 'List products',
		'Maps, dashboards, reports and other products. Visitors get public products only (approved and shared '
		'externally), without author details. Members get every product that has not been removed, with its status and author.',
		'Product', collection=True, params=[
			_query('emergency_id', 'Only products for this emergency.', {'type': 'integer'}),
			_query('type', 'Only this product type, such as Map or Dashboard.'),
			_query('visibility', 'Who can see it on the site.', {'type': 'string', 'enum': ['public', 'pending', 'members']}),
			_query('status', 'Members only: this review status.', {'type': 'string', 'enum': ['Personal', 'Pending Approval', 'Approved', 'Rejected', 'Removed']}),
			_query('creator_id', 'Members only: products by this member.', {'type': 'integer'}),
			_query('q', 'Title or description contains this text.'),
			_param('updated_since'),
		],
	)},
	'/products/{product_id}': {'get': _op(
		'getProduct', 'Products', 'One product', 'The same fields as the list.', 'Product',
		params=[_path_id('product_id', 'product')], extra_responses=NOT_FOUND,
	)},
	'/templates': {'get': _op(
		'listTemplates', 'Templates', 'List library templates',
		'Reusable templates from the template library: map layouts, QGIS and ArcGIS projects, report and infographic '
		'templates, dashboards and scripts, with their versions and how often they were reused. Visitors get public '
		'templates (openly licensed, shared by an admin) and public products only; members get every template that '
		'has not been removed. File download links are included only when you may download the files.',
		'Template', collection=True, params=[
			_query('software', 'Needs this software.', {'type': 'string', 'enum': ['QGIS', 'ArcGIS Pro', 'ArcGIS Online', 'Adobe Illustrator', 'Adobe InDesign', 'Excel', 'Power BI', 'Tableau', 'Python', 'R', 'Kobo', 'ODK', 'Figma', 'Canva', 'Word', 'PowerPoint', 'Other']}),
			_query('type', 'Only this product type, such as Map or Dashboard.'),
			_query('hazard', 'Suits this hazard (templates for any hazard are included).'),
			_query('region', 'For this region (global templates are included).'),
			_query('language', 'In this language.'),
			_query('public', 'Only public (true) or members-only (false) templates.', {'type': 'boolean'}),
			_query('q', 'Title or description contains this text.'),
		],
	)},
	'/templates/{template_id}': {'get': _op(
		'getTemplate', 'Templates', 'One template', 'The same fields as the list. The id is the product id.', 'Template',
		params=[_path_id('template_id', 'template')], extra_responses=NOT_FOUND,
	)},
	'/templates/{template_id}/derived': {'get': _op(
		'listTemplateDerived', 'Templates', 'Products made from a template',
		'Products whose authors said they were made from this template, that you may see. Takes the same filters as /products.',
		'Product', collection=True, params=[_path_id('template_id', 'template')], extra_responses=NOT_FOUND,
	)},
	'/members': {'get': _op(
		'listMembers', 'Members', 'Member directory',
		'Active members (status=all adds inactive ones) with directory fields. Members only. slack_id is included '
		'with a session or a token with the contacts scope; email addresses are never in the list.',
		'Member', access='member', collection=True, params=[
			_query('q', 'Name, job title, National Society, skill or language contains these words.'),
			_query('skill', 'Has this skill (exact name).'),
			_query('language', 'Speaks this language (exact name).'),
			_query('profile', 'Has this support profile (exact name).'),
			_query('ns', 'Belongs to the National Society with this GO id.', {'type': 'integer'}),
			_query('status', 'active (default) or all (adds inactive members).', {'type': 'string', 'enum': ['active', 'all']}),
			_query('deployed', 'Only members on a current assignment.', {'type': 'boolean'}),
		],
	)},
	'/members/{member_id}': {'get': _op(
		'getMember', 'Members', 'One member',
		'Directory fields plus bio, location and links. email and slack_id are included with a session, a token '
		'with the contacts scope, or for your own record.',
		'MemberDetail', access='member', params=[_path_id('member_id', 'member')], extra_responses=NOT_FOUND,
	)},
	'/assignments': {'get': _op(
		'listAssignments', 'Assignments', 'List assignments',
		'Who is supporting which emergency, in which role. Members only. Removed assignments and assignments on removed emergencies are hidden.',
		'Assignment', access='member', collection=True, params=[
			_query('emergency_id', 'Only this emergency.', {'type': 'integer'}),
			_query('member_id', 'Only this member.', {'type': 'integer'}),
			_query('status', 'Only this status.', {'type': 'string', 'enum': ['Active', 'Inactive', 'Closed', 'Removed']}),
			_query('current', 'Only assignments running today on an open emergency.', {'type': 'boolean'}),
			_param('updated_since'),
		],
	)},
	'/assignments/{assignment_id}': {'get': _op(
		'getAssignment', 'Assignments', 'One assignment', 'The same fields as the list.', 'Assignment',
		access='member', params=[_path_id('assignment_id', 'assignment')], extra_responses=NOT_FOUND,
	)},
	'/availability': {
		'get': _op(
			'listAvailability', 'Availability', 'Who is available',
			'Members\' reported availability for this week or next, as shown on the emergency page. Members only.',
			'Availability', access='member', collection=True, params=[
				_query('emergency_id', 'Only this emergency.', {'type': 'integer'}),
				_query('member_id', 'Only this member.', {'type': 'integer'}),
				_query('week', 'this (default) or next.', {'type': 'string', 'enum': ['this', 'next']}),
			],
		),
		'put': _op(
			'reportAvailability', 'Availability', 'Report your availability',
			'Sets your own availability for one emergency and week, replacing what you reported before. An empty '
			'days list means you are not available. The emergency must still be open. Needs the write scope; '
			'from the browser, send the CSRF token in X-CSRFToken.',
			'Availability', access='member', scope='write',
			request_body={'required': True, 'content': {'application/json': {'schema': _ref('AvailabilityInput')}}},
			extra_responses={
				'404': _problem('No such emergency.'),
				'415': _problem('The body is not JSON.'),
				'422': _problem('A field is not valid; see errors.'),
			},
		),
	},
	'/requests': {'get': _op(
		'listRequests', 'Requests', 'List requests',
		'Work asked of the SIMS network: maps, dashboards and analysis for one emergency, with who is on it and what was '
		'delivered. Members only. Requests on removed emergencies are hidden. The requester\'s email is included only for '
		'the emergency\'s coordinators (and the requester), with a session or a token with the contacts scope.',
		'Request', access='member', collection=True, params=[
			_query('emergency_id', 'Only this emergency.', {'type': 'integer'}),
			_query('status', 'This status, or open (new to in progress) or done (delivered, closed, declined).',
				{'type': 'string', 'enum': ['new', 'triaged', 'assigned', 'in_progress', 'delivered', 'closed', 'declined', 'open', 'done']}),
			_query('priority', 'Only this priority.', {'type': 'string', 'enum': ['urgent', 'high', 'normal', 'low']}),
			_query('assignee_id', 'Only requests this member is on.', {'type': 'integer'}),
			_param('updated_since'),
		],
	)},
	'/requests/{request_id}': {'get': _op(
		'getRequest', 'Requests', 'One request', 'The same fields as the list.', 'Request',
		access='member', params=[_path_id('request_id', 'request')], extra_responses=NOT_FOUND,
	)},
	'/requests/{request_id}/status': {'post': _op(
		'updateRequestStatus', 'Requests', 'Move a request through its lifecycle',
		'Set status to triaged (accept a new request, or reopen a done one), in_progress, closed or declined. '
		'Coordinators of the emergency triage, close, decline and reopen; the people on the request (and coordinators) '
		'start it. A reason is required to decline, or to close a request that was not delivered. assigned and '
		'delivered are not set here: assigning someone, or linking the product that answers it, sets them. '
		'Needs the write scope; from the browser, send the CSRF token in X-CSRFToken.',
		'Request', access='member', scope='write', params=[_path_id('request_id', 'request')],
		request_body={'required': True, 'content': {'application/json': {'schema': _ref('RequestStatusInput')}}},
		extra_responses={
			'404': _problem('No such request, or you may not see it.'),
			'409': _problem('The request can not move to that status from where it is now.'),
			'415': _problem('The body is not JSON.'),
			'422': _problem('A field is not valid, or a reason is needed; see errors.'),
		},
	)},
	'/acronyms': {'get': _op(
		'listAcronyms', 'Acronyms', 'List acronyms',
		'Approved acronyms in English, French and Spanish. Public.',
		'Acronym', collection=True, params=[_query('q', 'Acronym or definition contains this text, in any language.'), _param('updated_since')],
	)},
	'/acronyms/{acronym_id}': {'get': _op(
		'getAcronym', 'Acronyms', 'One acronym', 'The same fields as the list.', 'Acronym',
		params=[_path_id('acronym_id', 'acronym')], extra_responses=NOT_FOUND,
	)},
	'/national-societies': {'get': _op(
		'listNationalSocieties', 'National Societies', 'List National Societies',
		'National Societies and other organisations members belong to. Public.',
		'NationalSociety', collection=True, params=[_query('q', 'Name or country contains this text.'), _query('iso3', 'Country (ISO 3166 alpha-3).')],
	)},
}

SCHEMAS = {
	'Problem': {
		'type': 'object',
		'description': 'RFC 9457 problem details.',
		'required': ['type', 'title', 'status', 'code'],
		'properties': {
			'type': STRING, 'title': STRING, 'status': {'type': 'integer'},
			'code': {'type': 'string', 'description': 'Stable machine-readable name, such as not_found, invalid_token or insufficient_scope.'},
			'detail': STRING,
			'parameter': {'type': 'string', 'description': 'For invalid_parameter: which one.'},
			'errors': {'type': 'object', 'additionalProperties': STRING, 'description': 'For invalid_input: field -> message.'},
		},
	},
	'Me': {
		'type': 'object',
		'properties': {
			'id': {'type': 'integer'}, 'name': STRING, 'email': STRING, 'slack_id': NULLABLE_STRING,
			'is_admin': {'type': 'boolean', 'description': 'Admin rights apply only in a browser session, never through a token.'},
			'auth': {'type': 'string', 'enum': ['session', 'token']},
			'scopes': {'type': 'array', 'items': STRING},
			'token': {'type': ['object', 'null'], 'properties': {'id': {'type': 'integer'}, 'name': STRING, 'prefix': STRING, 'expires_at': DATETIME}},
		},
	},
	'Emergency': {
		'type': 'object',
		'required': ['id', 'name', 'status'],
		'properties': {
			'id': {'type': 'integer'}, 'name': STRING,
			'status': {'type': 'string', 'enum': ['Active', 'Alert', 'Monitoring', 'Closed', 'Removed']},
			'glide': NULLABLE_STRING, 'go_id': NULLABLE_INT, 'type': NULLABLE_STRING,
			'country': {'type': ['object', 'null'], 'properties': {'name': STRING, 'iso3': NULLABLE_STRING}},
			'created_at': DATETIME, 'updated_at': DATETIME,
			'activation_details': {**NULLABLE_STRING, 'description': 'Members only.'},
			'slack_channel': {**NULLABLE_STRING, 'description': 'Members only.'},
			'github_repo': {**NULLABLE_STRING, 'description': 'Members only.'},
			'url': {'type': 'string', 'format': 'uri', 'description': 'Members only: the emergency page.'},
		},
	},
	'Product': {
		'type': 'object',
		'required': ['id', 'title', 'visibility'],
		'properties': {
			'id': {'type': 'integer'}, 'title': STRING, 'type': NULLABLE_STRING, 'format': NULLABLE_STRING,
			'description': NULLABLE_STRING,
			'visibility': {'type': 'string', 'enum': ['public', 'pending', 'members']},
			'emergency': REF, 'cover_url': {'type': ['string', 'null'], 'format': 'uri'},
			'created_at': DATETIME, 'updated_at': DATETIME, 'url': {'type': 'string', 'format': 'uri'},
			'status': {**NULLABLE_STRING, 'description': 'Members only.'},
			'creator': {**REF, 'description': 'Members only.'},
		},
	},
	'Template': {
		'type': 'object',
		'required': ['id', 'title', 'public'],
		'properties': {
			'id': {'type': 'integer', 'description': 'The product id; the page is /library/{id}.'},
			'title': STRING, 'type': NULLABLE_STRING, 'format': NULLABLE_STRING, 'description': NULLABLE_STRING,
			'software': {'type': 'array', 'items': STRING}, 'hazards': {'type': 'array', 'items': STRING},
			'regions': {'type': 'array', 'items': STRING}, 'languages': {'type': 'array', 'items': STRING},
			'tags': {'type': 'array', 'items': STRING},
			'license': NULLABLE_STRING, 'usage_notes': NULLABLE_STRING,
			'public': {'type': 'boolean', 'description': 'Visitors can see and download it.'},
			'emergency': REF, 'cover_url': {'type': ['string', 'null'], 'format': 'uri'},
			'used_in': {'type': 'integer', 'description': 'Products made from it that you may see.'},
			'derived_from': {'type': 'array', 'items': {'type': 'object', 'properties': {'id': {'type': 'integer'}, 'title': STRING, 'is_template': {'type': 'boolean'}}}},
			'current_version': {'oneOf': [{'type': 'null'}, _ref('TemplateVersion')]},
			'versions': {'type': 'array', 'items': _ref('TemplateVersion'), 'description': 'Newest first.'},
			'downloadable': {'type': 'boolean', 'description': 'Whether you may download its files.'},
			'created_at': DATETIME, 'updated_at': DATETIME, 'url': {'type': 'string', 'format': 'uri'},
			'creator': {**REF, 'description': 'Members only.'},
		},
	},
	'TemplateVersion': {
		'type': 'object',
		'properties': {
			'number': {'type': 'integer'}, 'note': {**NULLABLE_STRING, 'description': 'What changed.'}, 'created_at': DATETIME,
			'files': {'type': 'array', 'items': {'type': 'object', 'properties': {
				'id': {'type': 'integer'}, 'kind': {'type': 'string', 'enum': ['original', 'source']},
				'filename': NULLABLE_STRING, 'size_bytes': NULLABLE_INT,
				'download_url': {'type': ['string', 'null'], 'format': 'uri', 'description': 'Null when you may not download it.'},
			}}},
		},
	},
	'Member': {
		'type': 'object',
		'required': ['id', 'name'],
		'properties': {
			'id': {'type': 'integer'}, 'name': STRING, 'first_name': STRING, 'last_name': STRING,
			'status': {'type': 'string', 'enum': ['Active', 'Inactive']},
			'job_title': NULLABLE_STRING,
			'national_society': {'type': ['object', 'null'], 'properties': {'go_id': {'type': 'integer'}, 'name': STRING}},
			'photo_url': {'type': ['string', 'null'], 'format': 'uri'},
			'languages': {'type': 'array', 'items': STRING}, 'skills': {'type': 'array', 'items': STRING},
			'profiles': {'type': 'array', 'items': STRING}, 'deployed': {'type': 'boolean'},
			'url': {'type': 'string', 'format': 'uri'},
			'slack_id': {**NULLABLE_STRING, 'description': 'Session, contacts scope, or your own record only.'},
		},
	},
	'MemberDetail': {
		'allOf': [_ref('Member'), {
			'type': 'object',
			'properties': {
				'bio': NULLABLE_STRING, 'location': NULLABLE_STRING, 'time_zone': NULLABLE_STRING,
				'github': NULLABLE_STRING, 'linkedin': NULLABLE_STRING,
				'email': {'type': 'string', 'description': 'Session, contacts scope, or your own record only.'},
			},
		}],
	},
	'Assignment': {
		'type': 'object',
		'required': ['id'],
		'properties': {
			'id': {'type': 'integer'}, 'role': NULLABLE_STRING, 'status': NULLABLE_STRING,
			'start_date': DATE, 'end_date': DATE, 'remote': {'type': ['boolean', 'null']}, 'details': NULLABLE_STRING,
			'emergency': REF, 'member': REF, 'created_at': DATETIME, 'updated_at': DATETIME,
			'url': {'type': 'string', 'format': 'uri'},
		},
	},
	'Availability': {
		'type': 'object',
		'properties': {
			'id': {'type': 'integer'}, 'member': REF, 'emergency': REF,
			'week': {'type': 'string', 'enum': ['this', 'next']},
			'week_key': {'type': 'string', 'description': 'ISO week, such as 2026-W50.'},
			'days': {'type': 'array', 'items': {'type': 'string', 'enum': ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']}},
			'updated_at': DATETIME,
		},
	},
	'AvailabilityInput': {
		'type': 'object',
		'required': ['emergency_id', 'days'],
		'properties': {
			'emergency_id': {'type': 'integer'},
			'week': {'type': 'string', 'enum': ['this', 'next'], 'default': 'this'},
			'days': {'type': 'array', 'items': {'type': 'string', 'enum': ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']}},
		},
		'example': {'emergency_id': 12, 'week': 'next', 'days': ['Monday', 'Wednesday']},
	},
	'Request': {
		'type': 'object',
		'required': ['id', 'title', 'status', 'priority'],
		'properties': {
			'id': {'type': 'integer'}, 'title': STRING, 'details': NULLABLE_STRING, 'product_type': NULLABLE_STRING,
			'priority': {'type': 'string', 'enum': ['urgent', 'high', 'normal', 'low']},
			'due_date': DATE,
			'status': {'type': 'string', 'enum': ['new', 'triaged', 'assigned', 'in_progress', 'delivered', 'closed', 'declined']},
			'status_reason': {**NULLABLE_STRING, 'description': 'Why it was declined, or closed without delivery.'},
			'emergency': REF,
			'requester': {'type': 'object', 'properties': {
				'name': NULLABLE_STRING,
				'org_type': {'type': ['string', 'null'], 'enum': ['ns', 'ifrc', 'partner', 'field', 'sims', None]},
				'org': NULLABLE_STRING, 'member': REF,
				'email': {**NULLABLE_STRING, 'description': "The emergency's coordinators and the requester only; session or contacts scope."},
			}},
			'source': {'type': 'string', 'enum': ['portal', 'intake', 'api']},
			'assignees': {'type': 'array', 'items': {'type': 'object', 'properties': {'id': {'type': 'integer'}, 'name': STRING, 'volunteered': {'type': 'boolean'}}}},
			'products': {'type': 'array', 'items': {'type': 'object', 'properties': {'id': {'type': 'integer'}, 'title': STRING}}},
			'created_at': DATETIME, 'updated_at': DATETIME, 'triaged_at': DATETIME,
			'delivered_at': {**DATETIME, 'description': 'When the first product was linked.'}, 'closed_at': DATETIME,
			'url': {'type': 'string', 'format': 'uri'},
		},
	},
	'RequestStatusInput': {
		'type': 'object',
		'required': ['status'],
		'properties': {
			'status': {'type': 'string', 'enum': ['triaged', 'in_progress', 'closed', 'declined']},
			'reason': {'type': 'string', 'description': 'Required to decline, or to close without a delivery.'},
		},
		'example': {'status': 'declined', 'reason': 'Out of scope for remote support; the field team has a GIS officer.'},
	},
	'Acronym': {
		'type': 'object',
		'properties': {
			'id': {'type': 'integer'},
			'acronym': {'type': 'object', 'properties': {'en': NULLABLE_STRING, 'fr': NULLABLE_STRING, 'es': NULLABLE_STRING}},
			'definition': {'type': 'object', 'properties': {'en': NULLABLE_STRING, 'fr': NULLABLE_STRING, 'es': NULLABLE_STRING}},
			'explanation': {'type': 'object', 'properties': {'en': NULLABLE_STRING, 'fr': NULLABLE_STRING, 'es': NULLABLE_STRING}},
			'link': {'type': ['string', 'null'], 'format': 'uri'}, 'scope': NULLABLE_STRING, 'field': NULLABLE_STRING,
			'national_society_go_id': NULLABLE_INT, 'url': {'type': 'string', 'format': 'uri'},
		},
	},
	'NationalSociety': {
		'type': 'object',
		'properties': {
			'id': {'type': 'integer'}, 'go_id': NULLABLE_INT, 'name': STRING, 'country': STRING,
			'iso2': NULLABLE_STRING, 'iso3': NULLABLE_STRING,
		},
	},
}

PARAMETERS = {
	'limit': _query('limit', 'Records per page, 1 to 200 (default 50).', {'type': 'integer', 'minimum': 1, 'maximum': 200, 'default': 50}),
	'cursor': _query('cursor', 'next_cursor from the previous page.'),
	'order': _query('order', 'By id: asc (oldest first, default) or desc.', {'type': 'string', 'enum': ['asc', 'desc'], 'default': 'asc'}),
	'fields': _query('fields', 'Comma-separated fields to return (id is always included).'),
	'updated_since': _query('updated_since', 'Only records created or changed at or after this ISO 8601 date or date-time (UTC if no offset).', {'type': 'string', 'format': 'date-time'}),
}

DESCRIPTION = """\
Read access to SIMS Portal data for partners, dashboards and scripts, and a few writes for members.

**Authentication.** Public endpoints work without signing in and return only what a visitor sees on the site.
Everything else needs either the browser session (the site's own pages) or a personal API token, created on
your profile's API tokens page and sent as `Authorization: Bearer <token>`. Tokens have scopes, expire, and can
be revoked at any time. A token never carries admin rights.

**Collections** return `{"data": [...], "count": n, "next_cursor": "..."}`. Pass `next_cursor` back as `?cursor=`.

**Errors** use RFC 9457 problem details (`application/problem+json`) with a stable `code`.

**Rate limits** apply per token, per member, or per IP address for anonymous callers; a `429` means wait and retry.

**Caching.** GET responses carry an `ETag`; send it back in `If-None-Match` to get a `304` when nothing changed.
"""


def build_spec(base_url=''):
	return {
		'openapi': '3.1.0',
		'info': {
			'title': 'SIMS Portal API',
			'version': VERSION,
			'description': DESCRIPTION,
			'contact': {'name': 'SIMS Portal admins', 'url': f'{base_url}/portal_admins'},
		},
		'servers': [{'url': f'{base_url}/api/v1'}],
		'tags': [{'name': name} for name in ('About', 'Emergencies', 'Products', 'Templates', 'Members', 'Assignments', 'Availability', 'Requests', 'Acronyms', 'National Societies')],
		'paths': PATHS,
		'components': {
			'schemas': SCHEMAS,
			'parameters': PARAMETERS,
			'securitySchemes': {
				'bearerToken': {
					'type': 'http', 'scheme': 'bearer', 'bearerFormat': 'sims_pat_...',
					'description': 'Personal API token. Scopes: ' + '; '.join(f'{k}: {v}' for k, v in SCOPES.items()),
				},
				'session': {
					'type': 'apiKey', 'in': 'cookie', 'name': 'session',
					'description': 'The site\'s own login session. Writes need the CSRF token in the X-CSRFToken header.',
				},
			},
		},
	}


def operations(spec):
	"""Flattened (tag, path, method, operation) for the docs page, in spec order."""
	result = []
	for path, methods in spec['paths'].items():
		for method, op in methods.items():
			params = []
			for p in op.get('parameters', []):
				if '$ref' in p:
					p = spec['components']['parameters'][p['$ref'].rsplit('/', 1)[-1]]
				params.append(p)
			result.append({'tag': op['tags'][0], 'path': path, 'method': method, 'op': op, 'params': params})
	return result
