"""Learn reader (SIMS_Portal/learn/public.py): home, search, topic, tag and path pages, the
article page, feedback, media, sitemap and feed, the per-page CSP for embeds, and the
emergency "guides" fragment. Who sees what is the main thing under test."""
import re

import pytest
from flask_login import AnonymousUserMixin

from SIMS_Portal import db
from SIMS_Portal.learn import public, service
from SIMS_Portal.learn.models import LearnFeedback, LearnMedia, LearnPath, LearnPathItem
from SIMS_Portal.models import Portfolio, User
from SIMS_Portal.security import CONTENT_SECURITY_POLICY, with_frame_sources
from SIMS_Portal.storage import get_storage, set_storage
from tests.conftest import _login
from tests.learn_fixtures import make_learn_fixtures
from tests.seed import ADMIN_ID, MEMBER_ID

VISITOR = AnonymousUserMixin()
SLUG = 'joining-p-codes-in-qgis'


@pytest.fixture
def data(app):
	return make_learn_fixtures()


def _article(data, title, body='## One\n\nText.', category=None, visibility='public', tags=(), summary=None,
		article_type='guide', publish=True):
	a = service.create_article(data.author, title, body_markdown=body, summary=summary or f'About {title}.',
		category=category or data.category, visibility=visibility, article_type=article_type)
	if tags:
		service.set_tags(a, list(tags))
	if publish:
		service.publish(a, data.editor)
	db.session.flush()
	return a


def _path(data, slug, articles, status='published'):
	path = LearnPath(slug=slug, title=slug.replace('-', ' ').title(), summary='A path.', status=status)
	db.session.add(path)
	db.session.flush()
	for i, a in enumerate(articles):
		db.session.add(LearnPathItem(path_id=path.id, position=i, article_id=a.id))
	db.session.flush()
	return path


def _media(content=b'\x89PNG fake', filename='shot.png', content_type='image/png', uploader=None):
	key = f'learn/media/test/{filename}'
	get_storage().put(key, content, content_type=content_type)
	m = LearnMedia(storage_key=key, filename=filename, content_type=content_type,
		kind='image' if content_type.startswith('image/') else 'file', uploaded_by_id=getattr(uploader, 'id', None))
	db.session.add(m)
	db.session.flush()
	return m


def _text(response):
	return response.get_data(as_text=True)


# ---- home ----------------------------------------------------------------------------------

def test_home_lists_published_articles_and_topics_not_drafts(client, data):
	r = client.get('/learn')
	assert r.status_code == 200
	page = _text(r)
	assert 'Joining P-codes in QGIS' in page
	assert 'Draft mapping checklist' not in page
	assert 'Browse by topic' in page and 'Geospatial' in page
	assert '<link rel="canonical" href="https://rcrcsims.org/learn">' in page
	assert 'noindex' not in page and 'X-Robots-Tag' not in r.headers
	assert '"@type": "WebSite"' in page
	assert 'js/v2/learn.js' in page and 'learn-reader.css' in page


def test_home_hides_members_only_articles_from_visitors(client, data):
	_article(data, 'Members only secrets', visibility='members')
	assert 'Members only secrets' not in _text(client.get('/learn'))
	_login(client, MEMBER_ID)
	assert 'Members only secrets' in _text(client.get('/learn'))


def test_home_shows_paths_and_new_guide_link_for_members(client, data):
	_path(data, 'mapping-a-response', [data.published])
	page = _text(client.get('/learn'))
	assert 'Mapping A Response' in page and '/learn/paths/mapping-a-response' in page
	assert 'Log in</a> to suggest' in page
	_login(client, MEMBER_ID)
	page = _text(client.get('/learn'))
	assert 'Share what you know' in page and 'Log in</a> to suggest' not in page


def test_home_with_query_shows_results_and_is_noindex(client, data):
	r = client.get('/learn?q=qgis')
	page = _text(r)
	assert 'is-searching' in page
	assert '<mark>QGIS</mark>' in page
	assert r.headers['X-Robots-Tag'] == 'noindex, follow'
	assert '<meta name="robots" content="noindex, follow">' in page


# ---- search --------------------------------------------------------------------------------

def test_htmx_search_returns_only_the_fragment(client, data):
	r = client.get('/learn?q=pandas', headers={'HX-Request': 'true'})
	page = _text(r)
	assert r.status_code == 200
	assert '<html' not in page and 'data-q="pandas"' in page
	assert 'hx-swap-oob="true"' in page
	assert '/learn/joining-p-codes-in-qgis' in page


def test_search_page_works_without_js_and_is_noindex(client, data):
	r = client.get('/learn/search?q=qgis')
	page = _text(r)
	assert r.status_code == 200 and r.headers['X-Robots-Tag'] == 'noindex, follow'
	assert 'action="/learn/search"' in page and '1 guide for' in page
	empty = _text(client.get('/learn/search'))
	assert 'Type a word above' in empty


def test_search_ranks_title_matches_first(client, data):
	_article(data, 'Some other guide', body='## One\n\nMentions boundaries once.')
	_article(data, 'Boundaries in depth', body='## One\n\nBoundaries boundaries boundaries.')
	rows = public.search_articles('boundaries', VISITOR)['rows']
	assert rows[0]['article'].title == 'Boundaries in depth'
	assert len(rows) == 3  # the fixture article mentions boundaries in its summary


def test_search_snippets_escape_article_text(client, data):
	_article(data, 'Escaping guide', body='## One\n\nType <script>alert(1)</script> into the escaping box.')
	page = _text(client.get('/learn/search?q=escaping'))
	assert '<script>alert(1)' not in page and '<mark>escaping</mark>' in page
	# whatever ts_headline returns is escaped; only our own marks become tags
	assert str(public._marked('<b>x</b> \x02y\x03 & z')) == '&lt;b&gt;x&lt;/b&gt; <mark>y</mark> &amp; z'


def test_search_hides_members_only_and_drafts_from_visitors(client, data):
	_article(data, 'Hidden zebra guide', visibility='members', body='## One\n\nzebra')
	_article(data, 'Draft zebra guide', body='## One\n\nzebra', publish=False)
	page = _text(client.get('/learn/search?q=zebra'))
	assert '/learn/hidden-zebra-guide' not in page and '/learn/draft-zebra-guide' not in page
	_login(client, MEMBER_ID)
	page = _text(client.get('/learn/search?q=zebra'))
	assert '/learn/hidden-zebra-guide' in page and '/learn/draft-zebra-guide' not in page


def test_search_topic_filter_and_counts(client, data):
	other = service.get_or_create_category('Data transformation', position=2)
	_article(data, 'Walrus in data', body='## One\n\nwalrus', category=other)
	_article(data, 'Walrus in maps', body='## One\n\nwalrus')
	result = public.search_articles('walrus', VISITOR)
	assert result['total'] == 2 and {c.name for c, _ in result['topics']} == {'Geospatial', 'Data transformation'}
	page = _text(client.get('/learn/search?q=walrus&topic=data-transformation'))
	assert '/learn/walrus-in-data' in page and '/learn/walrus-in-maps' not in page
	assert '1 guide for “walrus” in Data transformation' in page


# ---- topic, tag and path pages -------------------------------------------------------------

def test_topic_page_filters_and_sorts(client, data):
	_article(data, 'Aardvark checklist', article_type='checklist')
	r = client.get('/learn/category/geospatial')
	page = _text(r)
	assert r.status_code == 200 and 'Joining P-codes in QGIS' in page and 'Aardvark checklist' in page
	assert 'https://rcrcsims.org/learn/category/geospatial' in page
	page = _text(client.get('/learn/category/geospatial?type=checklist'))
	assert 'Aardvark checklist' in page and 'Joining P-codes in QGIS' not in page
	page = _text(client.get('/learn/category/geospatial?sort=az'))
	assert page.index('Aardvark checklist') < page.index('Joining P-codes in QGIS')
	assert client.get('/learn/category/nope').status_code == 404


def test_thin_tag_pages_are_noindex(client, data):
	r = client.get('/learn/tag/qgis')
	assert r.status_code == 200 and r.headers['X-Robots-Tag'] == 'noindex, follow'
	assert 'Joining P-codes in QGIS' in _text(r)
	_article(data, 'Second QGIS', tags=['QGIS'])
	_article(data, 'Third QGIS', tags=['QGIS'])
	assert 'X-Robots-Tag' not in client.get('/learn/tag/qgis').headers
	assert client.get('/learn/tag/nope').status_code == 404


def test_path_pages_list_readable_items_only(client, data):
	secret = _article(data, 'Members path step', visibility='members')
	_path(data, 'first-steps', [data.published, secret])
	page = _text(client.get('/learn/paths/first-steps'))
	assert 'Joining P-codes in QGIS' in page and 'Members path step' not in page
	assert '/learn/joining-p-codes-in-qgis?path=first-steps' in page
	assert 'First Steps' in _text(client.get('/learn/paths'))
	_login(client, MEMBER_ID)
	assert 'Members path step' in _text(client.get('/learn/paths/first-steps'))


def test_unpublished_path_is_404_except_for_admins(client, data):
	_path(data, 'not-yet', [data.published], status='draft')
	assert client.get('/learn/paths/not-yet').status_code == 404
	assert 'Not Yet' not in _text(client.get('/learn/paths'))
	_login(client, ADMIN_ID)
	r = client.get('/learn/paths/not-yet')
	assert r.status_code == 200 and r.headers['X-Robots-Tag'] == 'noindex, follow'


# ---- article page --------------------------------------------------------------------------

def test_article_page_for_visitors(client, data):
	r = client.get(f'/learn/{SLUG}')
	page = _text(r)
	assert r.status_code == 200 and 'X-Robots-Tag' not in r.headers
	assert f'<link rel="canonical" href="https://rcrcsims.org/learn/{SLUG}">' in page
	assert '<title>Joining P-codes in QGIS · SIMS Learn</title>' in page
	assert '<meta property="og:type" content="article">' in page
	assert 'og:description' in page and 'article:tag' in page
	assert '"@type": "TechArticle"' in page and '"BreadcrumbList"' in page
	assert 'class="learn-crumbs"' in page                # visitors get the breadcrumb in the page
	assert 'data-copy hidden' in page                     # copy buttons wait for learn.js
	assert 'data-embed-facade' in page and '<iframe' not in page
	assert 'href="/learn/tag/qgis"' in page
	assert 'Text and code:' in page and 'Printed from rcrcsims.org/learn/' in page
	assert 'hx-get="/learn/joining-p-codes-in-qgis/feedback"' in page


def test_article_byline_links_profiles_the_viewer_may_see(client, data):
	page = _text(client.get(f'/learn/{SLUG}'))
	author = data.author
	profile = f'href="/profile/view/{author.id}" rel="author"'
	assert (profile in page) == (not author.private_profile)
	_login(client, MEMBER_ID)
	assert profile in _text(client.get(f'/learn/{SLUG}'))


def test_article_toc_needs_three_headings(client, data):
	page = _text(client.get(f'/learn/{SLUG}'))
	assert 'data-spy' in page and 'href="#join-in-qgis"' in page
	short = _article(data, 'Short one', body='## Only\n\nOne heading.')
	assert 'data-spy' not in _text(client.get(f'/learn/{short.slug}'))


def test_members_only_article(client, data):
	a = _article(data, 'Members only article', visibility='members')
	assert client.get(f'/learn/{a.slug}').status_code == 404
	_login(client, MEMBER_ID)
	r = client.get(f'/learn/{a.slug}')
	assert r.status_code == 200 and r.headers['X-Robots-Tag'] == 'noindex, follow'
	assert 'TechArticle' not in _text(r) and 'og:title' not in _text(r)


def test_drafts_are_404_for_visitors_and_noindex_for_authors(client, data):
	assert client.get('/learn/draft-mapping-checklist').status_code == 404
	_login(client, MEMBER_ID)
	r = client.get('/learn/draft-mapping-checklist')
	assert r.status_code == 200 and r.headers['X-Robots-Tag'] == 'noindex, follow'
	assert 'Not published.' in _text(r)


def test_archived_article_stays_readable_but_noindex(client, data):
	service.archive(data.published, data.editor, reason='Replaced by a newer guide.')
	db.session.flush()
	r = client.get(f'/learn/{SLUG}')
	assert r.status_code == 200 and r.headers['X-Robots-Tag'] == 'noindex, follow'
	assert 'This guide is archived' in _text(r) and 'Replaced by a newer guide.' in _text(r)
	assert 'Joining P-codes in QGIS' not in _text(client.get('/learn'))


def test_old_slug_redirects_and_keeps_the_path(client, data):
	service.change_slug(data.published, 'pcodes-in-qgis', data.editor)
	db.session.flush()
	r = client.get(f'/learn/{SLUG}?path=first-steps')
	assert r.status_code == 301 and r.headers['Location'].endswith('/learn/pcodes-in-qgis?path=first-steps')


def test_article_in_a_path_shows_position_and_neighbours(client, data):
	first = _article(data, 'Path guide one')
	last = _article(data, 'Path guide three')
	_path(data, 'mapping', [first, data.published, last])
	page = _text(client.get(f'/learn/{SLUG}?path=mapping'))
	assert 'Guide 2 of 3 in' in page
	assert 'Previous in path' in page and 'Next in path' in page
	assert '/learn/path-guide-one?path=mapping' in page


def test_related_guides_prefer_shared_tags(client, data):
	_article(data, 'Shares a tag', tags=['P-codes'], category=service.get_or_create_category('Other', position=5))
	_article(data, 'Same topic only')
	related = public.related_articles(data.published, VISITOR)
	assert [a.title for a, _ in related][:2] == ['Shares a tag', 'Same topic only']
	assert related[0][1] == 'Also about P-codes' and related[1][1] == 'Same topic'
	assert 'Related guides' in _text(client.get(f'/learn/{SLUG}'))


def test_products_made_with_a_guide_respect_product_visibility(client, data):
	product = db.session.get(Portfolio, 1)
	product.learning_site_url = f'https://rcrcsims.org/learn/{SLUG}/'
	product.product_status, product.external = 'Approved', False  # members only
	db.session.flush()
	assert 'Made with this guide' not in _text(client.get(f'/learn/{SLUG}'))
	_login(client, MEMBER_ID)
	page = _text(client.get(f'/learn/{SLUG}'))
	assert 'Made with this guide' in page and product.title in page and 'Used in 1 response' in page


def test_products_match_wordpress_addresses(client, data):
	data.published.legacy_url = 'https://learn-sims.org/geospatial/joining-p-codes/'
	product = db.session.get(Portfolio, 1)
	product.learning_site_url = 'http://www.learn-sims.org/geospatial/joining-p-codes'
	product.product_status, product.external = 'Approved', True
	db.session.flush()
	assert [a for _, a in public.products_with_guides([data.published], VISITOR)] == [data.published]


def test_feedback_counts_only_for_editors_and_authors(client, data):
	db.session.add(LearnFeedback(article_id=data.published.id, helpful=True))
	db.session.flush()
	assert 'found this helpful' not in _text(client.get(f'/learn/{SLUG}'))
	_login(client, MEMBER_ID)  # the author
	assert '1 found this helpful, 0 did not' in _text(client.get(f'/learn/{SLUG}'))


# ---- CSP: frames only on pages with embeds -------------------------------------------------

def test_csp_allows_only_the_embeds_an_article_uses(client, data):
	csp = client.get(f'/learn/{SLUG}').headers['Content-Security-Policy']
	frame = re.search(r'frame-src ([^;]+)', csp).group(1)
	assert 'https://www.youtube-nocookie.com' in frame and 'https://player.vimeo.com' in frame
	assert 'app.powerbi.com' not in frame
	plain = _article(data, 'No video here')
	for url in (f'/learn/{plain.slug}', '/learn', '/'):
		assert 'youtube' not in client.get(url).headers['Content-Security-Policy'], url


def test_with_frame_sources():
	policy = with_frame_sources(CONTENT_SECURITY_POLICY, ['https://a.example', 'https://a.example'])
	assert "frame-src 'self' https://a.example https://www.google.com" in policy
	assert "child-src 'self' https://a.example" in policy
	assert with_frame_sources(CONTENT_SECURITY_POLICY, []) == CONTENT_SECURITY_POLICY


# ---- feedback ------------------------------------------------------------------------------

def test_feedback_form_and_answers(client, data):
	r = client.get(f'/learn/{SLUG}/feedback')
	assert r.status_code == 200 and 'Did this guide help?' in _text(r) and 'name="website"' in _text(r)
	r = client.post(f'/learn/{SLUG}/feedback', data={'helpful': 'no', 'comment': ' Step 3 is out of date. '})
	assert r.status_code == 200 and 'Thanks' in _text(r)
	row = db.session.query(LearnFeedback).filter_by(article_id=data.published.id).one()
	assert row.helpful is False and row.comment == 'Step 3 is out of date.' and row.user_id is None
	assert row.revision_id == data.published.published_revision_id


def test_feedback_from_members_records_who(client, data):
	_login(client, MEMBER_ID)
	client.post(f'/learn/{SLUG}/feedback', data={'helpful': 'yes'})
	assert db.session.query(LearnFeedback).filter_by(article_id=data.published.id).one().user_id == MEMBER_ID


def test_feedback_honeypot_and_bad_input(client, data):
	r = client.post(f'/learn/{SLUG}/feedback', data={'helpful': 'yes', 'website': 'spam.example'})
	assert r.status_code == 200 and 'Thanks' in _text(r)
	assert db.session.query(LearnFeedback).count() == 0
	assert client.post(f'/learn/{SLUG}/feedback', data={'helpful': 'maybe'}).status_code == 400
	assert client.post('/learn/draft-mapping-checklist/feedback', data={'helpful': 'yes'}).status_code == 404
	assert client.get('/learn/draft-mapping-checklist/feedback').status_code == 404


# ---- media ---------------------------------------------------------------------------------

def test_media_in_a_public_article_is_public(client, data):
	m = _media()
	_article(data, 'With a picture', body=f'## One\n\n![A map](learn-media:{m.id} "Figure 1.")')
	r = client.get(f'/learn/media/{m.id}')
	assert r.status_code == 200 and r.data == b'\x89PNG fake' and r.mimetype == 'image/png'
	assert 'inline' in r.headers.get('Content-Disposition', 'inline')
	assert r.headers['X-Robots-Tag'] == 'noindex'


def test_media_id_prefix_does_not_leak(client, data):
	m = _media()
	while m.id in (1, 2):  # the fixture article uses learn-media:1 and :2
		m = _media(filename=f'n{m.id}.png')
	# learn-media:1<id> must not count as a use of learn-media:<id>
	_article(data, 'Other picture', body=f'## One\n\n![x](learn-media:{m.id}9)')
	assert client.get(f'/learn/media/{m.id}').status_code == 404


def test_media_in_members_or_draft_articles(client, data):
	members = _media(filename='members.png')
	_article(data, 'Members picture', visibility='members', body=f'![x](learn-media:{members.id})')
	draft = _media(filename='draft.png')
	_article(data, 'Draft picture', body=f'![x](learn-media:{draft.id})', publish=False)
	assert client.get(f'/learn/media/{members.id}').status_code == 404
	assert client.get(f'/learn/media/{draft.id}').status_code == 404
	_login(client, MEMBER_ID)  # a member, and the draft's author
	assert client.get(f'/learn/media/{members.id}').status_code == 200
	assert client.get(f'/learn/media/{draft.id}').status_code == 200


def test_unused_media_only_for_uploader_and_editors(client, data):
	other = User(firstname='Tomas', lastname='Sample', email='t.sample.reader@example.org', password='x' * 60,
		status='Active', password_compliant=True)
	db.session.add(other)
	db.session.flush()
	m = _media(uploader=data.editor)
	assert client.get(f'/learn/media/{m.id}').status_code == 404
	_login(client, other.id)
	assert client.get(f'/learn/media/{m.id}').status_code == 404
	_login(client, data.editor.id)
	assert client.get(f'/learn/media/{m.id}').status_code == 200


def test_media_files_download_and_svg_is_never_inline(client, data):
	svg = _media(b'<svg onload="alert(1)"/>', filename='diagram.svg', content_type='image/svg+xml')
	_article(data, 'Svg guide', body=f'![x](learn-media:{svg.id})')
	r = client.get(f'/learn/media/{svg.id}')
	assert r.status_code == 200 and r.headers['Content-Disposition'].startswith('attachment')


def test_media_variants(client, data):
	m = _media()
	get_storage().put('learn/media/test/w800.webp', b'small', content_type='image/webp')
	m.variants = {'w800': 'learn/media/test/w800.webp'}
	_article(data, 'Variant guide', body=f'![x](learn-media:{m.id})')
	assert client.get(f'/learn/media/{m.id}/w800').data == b'small'
	assert client.get(f'/learn/media/{m.id}/w1600').data == b'\x89PNG fake'  # missing variant: the original
	assert client.get(f'/learn/media/{m.id}/..%2Fx').status_code == 404
	assert client.get('/learn/media/999999').status_code == 404


def test_media_on_s3_redirects_to_a_presigned_link(app, client, data):
	m = _media()
	_article(data, 'S3 guide', body=f'![x](learn-media:{m.id})')

	class FakeS3:
		name = 's3'

		def download_response(self, key, filename=None, inline=False, content_type=None):
			from flask import redirect
			return redirect(f'https://bucket.example/{key}?sig=1&inline={inline}')

	original = get_storage()
	set_storage(app, FakeS3())
	try:
		r = client.get(f'/learn/media/{m.id}')
	finally:
		set_storage(app, original)
	assert r.status_code == 302 and r.headers['Location'].endswith(f'{m.storage_key}?sig=1&inline=True')


# ---- sitemap and feed ----------------------------------------------------------------------

def test_sitemap_lists_public_published_pages_only(client, data):
	_article(data, 'Members sitemap', visibility='members')
	archived = _article(data, 'Archived sitemap')
	service.archive(archived, data.editor)
	db.session.flush()
	r = client.get('/learn/sitemap.xml')
	body = _text(r)
	assert r.status_code == 200 and r.mimetype == 'application/xml'
	assert f'<loc>https://rcrcsims.org/learn/{SLUG}</loc>' in body
	assert '<loc>https://rcrcsims.org/learn/category/geospatial</loc>' in body
	for hidden in ('members-sitemap', 'archived-sitemap', 'draft-mapping-checklist', '/learn/tag/qgis'):
		assert hidden not in body


def test_feed_is_atom_of_public_articles(client, data):
	_article(data, 'Members feed item', visibility='members')
	r = client.get('/learn/feed.xml')
	body = _text(r)
	assert r.status_code == 200 and r.mimetype == 'application/atom+xml'
	assert '<feed xmlns="http://www.w3.org/2005/Atom">' in body and 'Joining P-codes in QGIS' in body
	assert 'Members feed item' not in body and 'Draft mapping' not in body


def test_canonical_root_can_be_configured(app, client, data):
	app.config['LEARN_CANONICAL_ROOT'] = 'https://staging.example.org/'
	try:
		assert 'href="https://staging.example.org/learn"' in _text(client.get('/learn'))
	finally:
		app.config.pop('LEARN_CANONICAL_ROOT')


# ---- Portal: an emergency's guides ---------------------------------------------------------

def test_emergency_guides_fragment(client, data):
	product = db.session.get(Portfolio, 1)
	product.learning_site_url = f'/learn/{SLUG}'
	db.session.flush()
	emergency_id = product.emergency_id
	assert client.get(f'/learn/emergency/{emergency_id}/guides').status_code == 404
	_login(client, MEMBER_ID)
	page = _text(client.get(f'/learn/emergency/{emergency_id}/guides'))
	assert 'Guides for this response' in page and 'Joining P-codes in QGIS' in page
	assert client.get('/learn/emergency/999999/guides').status_code == 404


def test_emergency_page_loads_the_guides_fragment(client, data):
	_login(client, MEMBER_ID)
	product = db.session.get(Portfolio, 1)
	assert f'/learn/emergency/{product.emergency_id}/guides' in _text(client.get(f'/emergency/{product.emergency_id}'))


# ---- the JS contract: markup learn.js relies on ---------------------------------------------

def test_reader_script_hooks_exist(app):
	with app.open_resource('static/js/v2/learn.js') as f:
		js = f.read().decode()
	for hook in ('data-copy', 'data-embed-facade', 'data-embed-src', 'learn-lightbox', 'data-spy', 'data-learn-end',
			'contains-task-list', 'htmx:afterSwap'):
		assert hook in js, hook
	assert "'/'" not in js  # the shell owns "/" (command palette)

