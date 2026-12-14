"""The "On ReliefWeb" section of an emergency page (emergencies/reliefweb.py), ReliefWeb stubbed."""
import pytest

from SIMS_Portal import cache, db
from SIMS_Portal.emergencies import reliefweb
from SIMS_Portal.models import Emergency

GLIDE = 'FL-2023-000168-LBY'


def _report(title, fmt, thumb=True):
	fields = {'title': title, 'format': [{'name': fmt}], 'source': [{'shortname': 'OCHA'}],
	          'date': {'original': '2025-06-09T00:00:00+00:00'},
	          'url_alias': 'https://reliefweb.int/report/libya/' + title.lower().replace(' ', '-')}
	if thumb:
		fields['file'] = [{'preview': {'url-small': 'https://reliefweb.int/sites/default/files/x.png'}}]
	return {'id': '1', 'fields': fields}


class Resp:
	def __init__(self, body):
		self.body = body

	def json(self):
		return self.body


@pytest.fixture
def rw(app, monkeypatch):
	calls = []

	def fake_get(url, params=None, method='GET', json=None, **_):
		calls.append(json)
		formats = json['filter']['conditions'][1]['value']
		if 'Map' in formats:
			return Resp({'totalCount': 60, 'data': [_report('Flood extent map', 'Map')]})
		return Resp({'totalCount': 120, 'data': [_report('Storm Daniel Operation Update', 'Situation Report', thumb=False)]})
	monkeypatch.setattr('SIMS_Portal.watch.feeds.get', fake_get)
	monkeypatch.setitem(app.config, 'RELIEFWEB_APPNAME', 'test-app')
	cache.clear()
	yield calls
	cache.clear()


def _glide(glide=GLIDE):
	e = db.session.get(Emergency, 1)
	e.emergency_glide = glide
	db.session.commit()
	return e


def test_section_lists_maps_and_reports(member_client, rw):
	_glide()
	html = member_client.get('/emergency/1/reliefweb').get_data(as_text=True)
	assert 'On ReliefWeb' in html and 'Flood extent map' in html and 'Storm Daniel Operation Update' in html
	assert 'https://reliefweb.int/disaster/fl-2023-000168-lby' in html and '60 maps' in html
	assert rw[0]['filter']['conditions'][0] == {'field': 'disaster.glide', 'value': GLIDE}


def test_results_are_cached(member_client, rw, monkeypatch):
	class DictCache(dict):
		def set(self, key, value, timeout=None):
			self[key] = value
	monkeypatch.setattr(reliefweb, 'cache', DictCache())  # tests run with NullCache
	_glide()
	member_client.get('/emergency/1/reliefweb')
	member_client.get('/emergency/1/reliefweb')
	assert len(rw) == 2  # one visuals call and one documents call, then the cache


@pytest.mark.parametrize('glide', [None, '', 'not a glide'])
def test_no_valid_glide_means_no_section(member_client, rw, glide):
	_glide(glide)
	assert member_client.get('/emergency/1/reliefweb').get_data(as_text=True) == '' and rw == []


def test_no_appname_means_no_section(member_client, rw, app, monkeypatch):
	monkeypatch.setitem(app.config, 'RELIEFWEB_APPNAME', None)
	monkeypatch.delenv('RELIEFWEB_APPNAME', raising=False)
	_glide()
	assert member_client.get('/emergency/1/reliefweb').get_data(as_text=True) == ''


def test_reliefweb_down_hides_the_section(member_client, app, monkeypatch):
	monkeypatch.setitem(app.config, 'RELIEFWEB_APPNAME', 'test-app')
	monkeypatch.setattr('SIMS_Portal.watch.feeds.get', lambda *a, **k: (_ for _ in ()).throw(RuntimeError('down')))
	cache.clear()
	_glide()
	response = member_client.get('/emergency/1/reliefweb')
	assert response.status_code == 200 and response.get_data(as_text=True) == ''


def test_visitors_cannot_load_it(client, rw):
	_glide()
	assert client.get('/emergency/1/reliefweb').status_code in (302, 401)


def test_links_outside_reliefweb_are_dropped():
	total, items = reliefweb.parse_reports({'totalCount': 1, 'data': [{'fields': {'title': 'x', 'url_alias': 'https://evil.example/x'}}]})
	assert total == 1 and items == []


def test_emergency_page_loads_the_section_lazily(member_client, rw):
	_glide()
	html = member_client.get('/emergency/1').get_data(as_text=True)
	assert '/emergency/1/reliefweb' in html and rw == []
