"""The hand-written OpenAPI description (SIMS_Portal/api/v1/openapi.py) matches the
registered /api/v1 routes, and says the same about access as the code does."""
import re

import pytest

from SIMS_Portal.api.v1.openapi import build_spec

HTML_ONLY = {'api_v1.docs'}
IGNORED_METHODS = {'HEAD', 'OPTIONS'}


def _rule_path(rule):
	return re.sub(r'<(?:\w+:)?(\w+)>', r'{\1}', rule.rule[len('/api/v1'):]) or '/'


def _routes(app):
	routes = {}
	for rule in app.url_map.iter_rules():
		if rule.rule.startswith('/api/v1') and rule.endpoint not in HTML_ONLY:
			for method in rule.methods - IGNORED_METHODS:
				routes[(_rule_path(rule), method.lower())] = rule
	return routes


@pytest.fixture
def spec():
	return build_spec('http://localhost')


def test_every_route_is_documented_and_every_documented_path_exists(app, spec):
	routes = set(_routes(app))
	documented = {(path, method) for path, methods in spec['paths'].items() for method in methods}
	assert routes - documented == set(), 'routes missing from openapi.py'
	assert documented - routes == set(), 'openapi.py describes routes that do not exist'


def test_served_spec_is_the_same(client, spec):
	served = client.get('/api/v1/openapi.json').get_json()
	assert served['openapi'] == '3.1.0'
	assert served['paths'].keys() == spec['paths'].keys()


def test_path_parameters_are_declared(app, spec):
	for (path, method), rule in _routes(app).items():
		op = spec['paths'][path][method]
		declared = {p['name'] for p in op.get('parameters', []) if p.get('in') == 'path'}
		assert declared == set(rule.arguments), f'{method.upper()} {path}'


def test_documented_access_matches_the_code(app, spec):
	for (path, method), rule in _routes(app).items():
		op = spec['paths'][path][method]
		access = getattr(app.view_functions[rule.endpoint], 'api_access', None)
		if access is None:
			assert op['x-sims-access'] == 'public', f'{path} has no @require but is documented as {op["x-sims-access"]}'
			continue
		assert op['x-sims-access'] == ('member' if access['member'] else 'public'), f'{method.upper()} {path}'
		assert op['x-sims-scope'] == access['scope'], f'{method.upper()} {path}'


def test_operation_ids_are_unique(spec):
	ids = [op['operationId'] for methods in spec['paths'].values() for op in methods.values()]
	assert len(ids) == len(set(ids))


def _refs(node):
	if isinstance(node, dict):
		for key, value in node.items():
			if key == '$ref':
				yield value
			else:
				yield from _refs(value)
	elif isinstance(node, list):
		for value in node:
			yield from _refs(value)


def test_every_reference_resolves(spec):
	for ref in _refs(spec):
		assert ref.startswith('#/components/')
		node = spec
		for part in ref[2:].split('/'):
			assert part in node, f'unresolved {ref}'
			node = node[part]


def test_docs_page_lists_every_operation(client, spec):
	html = client.get('/api/v1/docs').get_data(as_text=True)
	for methods in spec['paths'].values():
		for op in methods.values():
			assert f'id="{op["operationId"]}"' in html
