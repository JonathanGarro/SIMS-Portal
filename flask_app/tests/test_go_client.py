"""The IFRC GO client: request shapes, error handling, normalising and the search cache.
Recorded responses only (tests/go_fakes.py); nothing reaches GO."""
import pytest
import requests

from SIMS_Portal.go.client import (
	GoClient, GoNotFound, GoUnavailable, cached_search, clear_search_cache, go_date, normalise_documents,
	normalise_event, plain_text,
)
from tests.go_fakes import FakeGo, fixture, standard_go


@pytest.fixture
def go(app):
	fake = standard_go()
	app.extensions['go_session'] = fake
	clear_search_cache()
	yield fake
	app.extensions.pop('go_session', None)
	clear_search_cache()


def client(fake, token=None):
	return GoClient('https://go.example/api/v2/', token=token, session=fake)


def test_list_event_is_normalised():
	event = normalise_event(fixture('event_list.json')['results'][0])
	assert event['id'] == 7421 and event['dtype_id'] == 1 and event['dtype_name'] == 'Flood'
	assert event['countries'] == [{'id': 1, 'iso3': 'TST', 'name': 'Testland', 'society_name': 'Test Red Cross'}]
	assert event['glide'] == 'FL-2026-000123-TST' and event['disaster_start_date'] == '2026-12-01'
	assert event['appeal_codes'] == ['MDRTS001']
	assert event['appeals'][0]['type'] == 'DREF' and event['appeals'][0]['amount_requested'] == 750000
	assert event['field_reports_count'] == 2 and event['field_reports_latest'] == '2026-12-06'
	assert event['summary'] == 'Heavy rain caused the Example River to flood & displace families.'
	assert event['severity'] == 'Orange'


def test_detail_event_with_dtype_as_a_bare_id():
	event = normalise_event(fixture('event_detail.json'))
	assert event['dtype_id'] == 1 and event['dtype_name'] is None
	assert [k['label'] for k in event['key_figures']] == ['people affected', 'districts flooded']
	assert event['featured_documents'][0]['url'].endswith('map.pdf')
	assert event['links'][0]['title'] == 'Government situation page'


def test_normalise_tolerates_missing_and_odd_fields():
	event = normalise_event({'id': 1, 'dtype': None, 'countries': None, 'appeals': [None, {'code': 'X', 'amount_requested': 'n/a'}]})
	assert event['countries'] == [] and event['appeals'][0]['amount_requested'] is None and event['glide'] is None


def test_helpers():
	assert go_date('2026-12-10T00:00:00Z') == '2026-12-10' and go_date(None) is None and go_date('garbage') is None
	assert plain_text('<p>a&nbsp;b</p>  <b>c</b>') == 'a b c'
	assert plain_text('word ' * 50, limit=20).endswith('…')


def test_search_sends_search_and_ordering(go):
	results = client(go).search_events('flood', limit=5)
	assert [r['id'] for r in results] == [7421, 7400]
	assert go.calls[0]['params'] == {'limit': 5, 'ordering': '-disaster_start_date', 'search': 'flood'}
	assert go.calls[0]['headers']['Accept'] == 'application/json'
	assert 'Authorization' not in go.calls[0]['headers']


def test_a_number_is_looked_up_as_a_go_id(go):
	results = client(go).search_events('7421')
	assert go.paths() == ['event/7421/'] and results[0]['name'].startswith('TST: Flood')


def test_unknown_number_falls_back_to_text_search():
	fake = FakeGo().add('event/', {'results': []})
	assert client(fake).search_events('123') == []
	assert fake.paths() == ['event/123/', 'event/']


def test_token_and_conditional_headers():
	fake = FakeGo().add('event/7421/', status=304, headers={'ETag': '"v2"'})
	response = client(fake, token='secret').event_response(7421, etag='"v1"', last_modified='Sun, 06 Dec 2026 10:00:00 GMT')
	sent = fake.calls[0]['headers']
	assert sent['Authorization'] == 'Token secret' and sent['If-None-Match'] == '"v1"'
	assert sent['If-Modified-Since'] == 'Sun, 06 Dec 2026 10:00:00 GMT'
	assert response.not_modified and response.etag == '"v2"'


@pytest.mark.parametrize('status', [429, 500, 502, 503, 504, 401, 403, 400])
def test_error_statuses_raise_go_unavailable(status):
	fake = FakeGo().add('event/', {'detail': 'x'}, status=status, headers={'Retry-After': '120'})
	with pytest.raises(GoUnavailable) as e:
		client(fake).search_events('')
	assert e.value.status == status
	if status == 429:
		assert e.value.retry_after == 120


def test_not_found_and_network_errors():
	with pytest.raises(GoNotFound):
		client(FakeGo()).event(1)
	fake = FakeGo().add('event/', error=requests.Timeout('slow'))
	with pytest.raises(GoUnavailable, match='Could not reach IFRC GO'):
		client(fake).search_events('x')
	fake = FakeGo().add('event/', error=OSError('blocked'))
	with pytest.raises(GoUnavailable):
		client(fake).search_events('x')


def test_non_json_is_an_error():
	fake = FakeGo()
	fake.routes['event/'] = [__import__('tests.go_fakes', fromlist=['FakeResponse']).FakeResponse(200, None)]
	with pytest.raises(GoUnavailable, match='not JSON'):
		client(fake).search_events('x')


def test_disabled_when_no_base_url():
	with pytest.raises(GoUnavailable, match='not configured'):
		GoClient('')


def test_search_is_cached(app, go):
	first = cached_search('flood', now=1000)
	second = cached_search('FLOOD ', now=1100)
	assert first == second and len(go.calls) == 1
	cached_search('flood', now=1000 + app.config['GO_SEARCH_CACHE_SECONDS'] + 1)
	assert len(go.calls) == 2


def test_documents_keep_only_this_events_appeals_and_reports():
	event = normalise_event(fixture('event_detail.json'))
	docs = normalise_documents(event, fixture('appeal_documents.json')['results'], fixture('situation_reports.json')['results'])
	titles = [d['title'] for d in docs]
	assert 'Another event entirely (MDRXX025)' not in titles
	assert titles[:3] == ['Testland - Floods (MDRTS001) Operations update 1', 'Testland floods situation report 2',
	                      'Testland - Floods (MDRTS001) DREF operation']
	assert docs[1]['type'] == 'Situation Report' and docs[-1]['source'] == 'featured'
	other = normalise_documents(event, [], [{'event': 1, 'name': 'x', 'document_url': 'https://example.org/x'}])
	assert all(d['source'] != 'sitrep' for d in other)
