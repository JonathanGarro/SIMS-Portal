"""
A stand-in for requests.Session that serves recorded IFRC GO responses
(tests/fixtures/go/*.json), so no test ever reaches GO.

    fake = FakeGo().add('event/7421/', fixture('event_detail.json'), headers={'ETag': '"v1"'})
    app.extensions['go_session'] = fake
"""
import json
import pathlib

import requests

FIXTURES = pathlib.Path(__file__).resolve().parent / 'fixtures' / 'go'


def fixture(name):
	return json.loads((FIXTURES / name).read_text())


class FakeResponse:
	def __init__(self, status_code=200, data=None, headers=None):
		self.status_code = status_code
		self._data = data
		self.headers = headers or {}
		self.text = json.dumps(data) if data is not None else ''

	def json(self):
		if self._data is None:
			raise ValueError('no JSON')
		return self._data


class FakeGo:
	"""Routes are matched on the URL path after /api/v2/; each can be a list of
	responses served in turn (the last one repeats), or an exception to raise."""

	def __init__(self):
		self.routes = {}
		self.calls = []

	def add(self, path, data=None, status=200, headers=None, error=None):
		self.routes.setdefault(path, []).append(error or FakeResponse(status, data, headers))
		return self

	def get(self, url, params=None, headers=None, timeout=None):
		path = url.split('/api/v2/', 1)[-1]
		self.calls.append({'path': path, 'params': dict(params or {}), 'headers': dict(headers or {})})
		queue = self.routes.get(path)
		if not queue:
			return FakeResponse(404, {'detail': 'Not found.'})
		item = queue.pop(0) if len(queue) > 1 else queue[0]
		if isinstance(item, Exception):
			raise item
		return item

	def paths(self):
		return [c['path'] for c in self.calls]


class NoGo:
	"""Fails the test if anything calls GO."""

	def get(self, *args, **kwargs):
		raise AssertionError('GO was called during a page render')


def standard_go():
	return (FakeGo()
		.add('event/', fixture('event_list.json'))
		.add('event/7421/', fixture('event_detail.json'), headers={'ETag': '"v1"', 'Last-Modified': 'Sun, 06 Dec 2026 10:00:00 GMT'})
		.add('appeal_document/', fixture('appeal_documents.json'))
		.add('situation_report/', fixture('situation_reports.json')))


def go_down():
	return FakeGo().add('event/', error=requests.ConnectionError('down')).add('event/7421/', error=requests.ConnectionError('down'))
