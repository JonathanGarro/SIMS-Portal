"""Learn WordPress import (learn/wp_convert.py, learn/importer.py): block conversion, media
copying and URL rewriting (with a stubbed downloader), author matching, idempotency,
the redirect map and the CLI. The WXR fixture is invented (tests/fixtures/learn/)."""
import io
import json
import os
import re


from SIMS_Portal import db
from SIMS_Portal.learn import importer as imp_mod
from SIMS_Portal.learn import render as renderer
from SIMS_Portal.learn import service
from SIMS_Portal.learn import wp_convert as wp
from SIMS_Portal.learn.models import (
	LearnArticle, LearnCategory, LearnImportRecord, LearnMedia, LearnRedirect, LearnRevision, LearnTag,
)
from SIMS_Portal.models import User
from SIMS_Portal.storage import get_storage
from tests.seed import ADMIN_ID, MEMBER_ID

FIXTURE = os.path.join(os.path.dirname(__file__), 'fixtures', 'learn', 'sample.wxr.xml')


def _png():
	from PIL import Image
	buf = io.BytesIO()
	Image.new('RGB', (3, 2), (0, 90, 200)).save(buf, format='PNG')
	return buf.getvalue()


PNG = _png()
SITE_URL = imp_mod.SiteDownloader.site_url
FILES = {
	'https://learn-sims.org/wp-content/uploads/2024/02/river-map.png': PNG,
	'https://learn-sims.org/wp-content/uploads/2024/02/legend.png': PNG,
	'https://learn-sims.org/wp-content/uploads/2024/02/handout.pdf': b'%PDF-1.4 invented',
	'https://learn-sims.org/wp-content/uploads/2024/03/stray.png': PNG,
}


class FakeDownloader:
	"""Stands in for SiteDownloader: serves FILES, records what was asked for."""

	def __init__(self, files=None):
		self.files = dict(FILES if files is None else files)
		self.requested = []
		self.fetched = self.cached = 0
		self.failed = []

	def fetch(self, url):
		url = SITE_URL(url)
		self.requested.append(url)
		if url in self.files:
			self.fetched += 1
			return self.files[url]
		self.failed.append((url, 404))
		return None


def convert(html, resolver=None):
	return wp.convert_html(html, resolver)


def md(html):
	return convert(html).markdown


def rendered(markdown):
	return str(renderer.render(markdown, resolve=False).stored_html)


def run(app, downloader=None, **kwargs):
	return imp_mod.run_import(FIXTURE, get_storage(app), downloader or FakeDownloader(), **kwargs)


def article(wp_id):
	return db.session.query(LearnArticle).filter(LearnArticle.legacy_wp_id == wp_id).first()


# ---- the export ------------------------------------------------------------------------

def test_parse_wxr_reads_every_part():
	site = wp.parse_wxr(open(FIXTURE, 'rb').read())
	assert [p.id for p in site.posts] == [101, 102, 103, 104]
	assert [p.id for p in site.pages] == [5]
	assert {a.id for a in site.attachments} == {201, 202, 203}
	assert site.reusable_blocks[301].strip().startswith('<!-- wp:paragraph')
	assert site.authors['max.member'].name == 'Max M.'
	assert site.categories['geo-things'] == {'name': 'Geo Things', 'description': 'Maps of Fictionland.', 'parent': ''} \
		or site.categories['geo-things']['name'] == 'Geo Things'
	post = site.posts[0]
	assert post.categories[0] == ('geo-things', 'Geo Things') and ('python', 'Python') in post.tags
	assert post.date_gmt.year == 2023 and post.modified_gmt.year == 2024
	assert site.posts[2].date_gmt is None  # 0000-00-00
	assert site.posts[1].meta['_wp_old_slug'] == ['river-labels-old']
	assert wp.attachment_dimensions(site.attachments[0]) == (2, 2, 70)


# ---- conversion, block by block --------------------------------------------------------

def test_paragraph_inline_formatting_and_escaping():
	out = md('<p>Use <strong>bold </strong>and <em>em</em>, <code>a`b</code>, <s>old</s>, <kbd>Ctrl+C</kbd>, '
		'a_b, *stars*, [x] and <a href="https://example.org/a b" title="T">a link</a>.<br>Next line</p>')
	assert '**bold** and *em*' in out
	assert '``a`b``' in out
	assert '~~old~~' in out
	assert '[[kbd:Ctrl+C]]' in out
	assert 'a_b' in out and r'\*stars\*' in out and r'\[x\]' in out
	assert '[a link](https://example.org/a%20b "T")' in out
	assert 'link\\\nNext line' in out.replace('.\\', 'link\\') or '\\\nNext line' in out


def test_text_that_looks_like_markdown_stays_text():
	out = md('<p># not a heading</p><p>1. not a list</p><p>::embed[x](y)</p><p>&gt; not a quote</p>'
		'<p>[[member:1]]</p>')
	html = rendered(out)
	assert '<h1' not in html and '<ol' not in html and '<blockquote' not in html and 'sims-' not in html
	assert '# not a heading' in html and '[[member:1]]' in html


def test_headings_shift_and_keep_old_ids():
	result = convert('<h1>Top</h1><h2 id="old-id">Second <a href="#old-id">#</a></h2><h3>Third</h3>'
		'<h2 id="pic"><img src="https://example.org/x.png" alt=""></h2>')
	assert result.markdown.startswith('## Top\n\n## Second\n\n### Third')
	assert '![](https://example.org/x.png)' in result.markdown  # a heading holding only an image
	assert result.headings[1] == {'old_id': 'old-id', 'text': 'Second'}


def test_lists_nest_and_keep_their_start():
	out = md('<ul><li>One<ul><li>Nested</li></ul></li><li>Two</li></ul><ol start="3"><li>Three</li><li>Four</li></ol>'
		'<ul><li>Next list</li></ul><ul><li>Adjacent list</li></ul>')
	assert '- One\n  - Nested\n- Two' in out
	assert '3. Three\n4. Four' in out
	html = rendered(out)
	assert '<ol start="3">' in html
	assert html.count('<ul>') == 4  # the two adjacent lists stay apart


def test_code_blocks_keep_language_and_text():
	out = md('<div class="hcb_wrap"><pre class="prism lang-python" data-lang="Python"><code>x = [1] &amp; 2\n'
		'```\nprint(x)</code></pre></div><pre class="wp-block-code"><code>&#91;section]</code></pre>'
		'<div class="hcb_wrap"><pre class="prism lang-plain"><code>plain</code></pre></div>')
	assert '````python\nx = [1] & 2\n```\nprint(x)\n````' in out
	assert '```\n[section]\n```' in out
	assert '```text\nplain\n```' in out
	html = rendered(out)
	assert 'learn-code' in html and 'Python' in html


def test_tables_become_gfm_with_alignment_and_caption():
	out = md('<figure class="wp-block-table"><table><thead><tr><th class="has-text-align-left" data-align="left">A</th>'
		'<th>B | C</th></tr></thead><tbody><tr><td>1<br>2</td><td><ul><li>x</li><li>y</li></ul></td></tr></tbody></table>'
		'<figcaption>Totals</figcaption></figure>')
	assert '| A | B \\| C |\n| :--- | --- |\n| 1 2 | x; y |' in out
	assert out.rstrip().endswith('*Totals*')
	assert '<table>' in rendered(out)


def test_table_without_header_gets_an_empty_one():
	result = convert('<table><tr><td>a</td><td>b</td></tr></table>')
	assert result.markdown.startswith('|  |  |\n| --- | --- |\n| a | b |')
	assert ('table-without-header', 'empty header row added') in result.issues


def test_images_become_figures_with_captions_and_missing_alt_is_counted():
	result = convert('<figure class="wp-block-image"><img src="https://example.org/a.png" alt=""/>'
		'<figcaption>A caption</figcaption></figure><p><img src="https://example.org/b.png" alt="B"></p>')
	assert '![](https://example.org/a.png "A caption")' in result.markdown
	assert '![B](https://example.org/b.png)' in result.markdown
	assert result.images == 2 and result.missing_alt == 1
	assert rendered(result.markdown).count('<figure class="learn-fig">') == 2


def test_bootstrap_alerts_become_callouts():
	out = md('<div class="alert alert-primary" role="alert"> <span class="fw-bold">Tip</span>: Save <b>often</b>. </div>'
		'<br><div class="alert alert-secondary"><span class="fw-bold">Data protection</span>: Totals only.</div>'
		'<div class="alert alert-warning">No label here.</div>')
	assert ':::tip\nSave **often**.\n:::' in out
	assert ':::note Data protection\nTotals only.\n:::' in out
	assert ':::warning\nNo label here.\n:::' in out
	html = rendered(out)
	assert 'learn-callout--tip' in html and 'learn-callout--warning' in html


def test_buttons_become_download_cards_or_links():
	result = convert('<div class="wp-block-buttons"><div class="wp-block-button"><a class="wp-block-button__link" '
		'href="https://www.dropbox.com/s/x/data.zip?dl=0">Get [data]</a></div><div class="wp-block-button">'
		'<a class="wp-block-button__link" href="https://example.org/page">Read more</a></div></div>')
	assert '::download[Get (data)](https://www.dropbox.com/s/x/data.zip?dl=0)' in result.markdown
	assert '[Read more](https://example.org/page)' in result.markdown
	assert result.downloads == [('Get (data)', 'https://www.dropbox.com/s/x/data.zip?dl=0', 'Dropbox')]
	assert 'learn-file' in rendered(result.markdown)


def test_quote_layout_blocks_embed_details_and_reusable_blocks():
	html = ('<blockquote class="wp-block-quote"><p>Words.</p><cite>Someone</cite></blockquote>'
		'<div class="wp-block-columns"><div class="wp-block-column"><div class="wp-block-group"><p>In a column.</p>'
		'</div></div></div><div style="height:30px" class="wp-block-spacer"></div><hr class="wp-block-separator"/>'
		'<figure class="wp-block-embed"><div class="wp-block-embed__wrapper">\nhttps://www.youtube.com/watch?v=abcdefghijk\n'
		'</div><figcaption>Watch</figcaption></figure><details><summary>More</summary><p>Hidden.</p></details>'
		'<!-- wp:block {"ref":7} /-->')
	out = wp.convert_html(html, blocks={7: '<p>Reused.</p>'}).markdown
	assert '> Words.\n>\n> — Someone' in out
	assert 'In a column.' in out and 'spacer' not in out
	assert '\n---\n' in out
	assert '::embed[Watch](https://www.youtube.com/watch?v=abcdefghijk)' in out
	assert ':::details More\nHidden.\n:::' in out
	assert out.rstrip().endswith('Reused.')
	html_out = rendered(out)
	assert '<blockquote>' in html_out and '<hr>' in html_out and 'sims-embed' in html_out and 'learn-details' in html_out


def test_unknown_elements_are_reported_and_scripts_dropped():
	result = convert('<p>a <blink>b</blink></p><script>alert(1)</script><iframe src="https://evil.example/x"></iframe>')
	kinds = [k for k, _ in result.issues]
	assert 'unconverted:blink' in kinds and 'unconverted:script' in kinds and 'dropped-iframe' in kinds
	assert 'alert(1)' not in result.markdown and 'a b' in result.markdown


def test_url_helpers():
	assert wp.canonical_upload_url('http://52.206.44.88/wp-content/uploads/2023/01/a%20b.png') == \
		'https://learn-sims.org/wp-content/uploads/2023/01/a b.png'
	assert wp.canonical_upload_url('https://example.org/wp-content/uploads/x.png') is None
	assert wp.original_upload_url('https://x/y/name-1024x574.png') == 'https://x/y/name.png'
	assert imp_mod.SiteDownloader.site_url('http://52.206.44.88/wp-content/uploads/a b.png') == \
		'https://learn-sims.org/wp-content/uploads/a%20b.png'
	assert imp_mod.SiteDownloader.site_url('https://example.org/x.png') is None
	assert imp_mod.media_key('https://learn-sims.org/wp-content/uploads/2024/02/x.png') == 'learn/media/wp/2024/02/x.png'
	assert wp.resolve_fragment('scenario-8ea5467c-d455-4aeb-904f-cd30a8a6ea15', {}, ['scenario']) == 'scenario'


def test_site_downloader_reads_its_cache_and_never_fetches_other_hosts(tmp_path):
	cached = tmp_path / 'learn-sims.org' / 'wp-content' / 'uploads' / 'a.png'
	cached.parent.mkdir(parents=True)
	cached.write_bytes(b'cached')
	d = imp_mod.SiteDownloader(str(tmp_path), allow_network=False)
	assert d.fetch('http://52.206.44.88/wp-content/uploads/a.png') == b'cached'
	assert d.fetch('https://learn-sims.org/wp-content/uploads/missing.png') is None  # no network allowed
	assert d.fetch('https://example.org/wp-content/uploads/a.png') is None


# ---- the import ------------------------------------------------------------------------

def test_import_creates_articles_topics_tags_and_media(app):
	downloader = FakeDownloader()
	imp = run(app, downloader)
	actions = {o.post.id: o.action for o in imp.outcomes}
	assert actions == {101: 'created', 102: 'created', 103: 'skipped-empty', 104: 'created'}
	rivers, labels, draft = article(101), article(102), article(104)
	assert rivers.slug == 'mapping-fictionland-rivers' and rivers.status == 'draft'
	assert rivers.title == 'Mapping Fictionland rivers' and rivers.summary == 'How to map the rivers of Fictionland.'
	assert rivers.category.slug == 'geo-things' and labels.category.slug == 'web-things'
	assert sorted(t.slug for t in rivers.tags) == ['python', 'qgis-tips']
	assert db.session.query(LearnTag).filter(LearnTag.slug == 'unused').first() is None
	assert db.session.query(LearnCategory).filter(LearnCategory.slug == 'uncategorized').first() is None
	assert rivers.created_at.year == 2023 and rivers.head_revision.kind == 'import'
	assert rivers.head_revision.created_at.year == 2024
	assert rivers.legacy_url == 'https://learn-sims.org/geo-things/mapping-fictionland-rivers/'
	assert draft.title == 'Half-written flood guide' and draft.slug == 'half-written-flood-guide'
	record = db.session.query(LearnImportRecord).filter(LearnImportRecord.wp_post_id == 101).one()
	assert record.import_revision_id == rivers.head_revision_id and '<!-- wp:paragraph' in record.source_html
	assert record.report['after']['images'] >= 4

	# media: library originals plus the raw-IP image fetched from the domain, all in storage
	media = {m.legacy_url: m for m in db.session.query(LearnMedia)}
	map_, legend, handout = (media[f'https://learn-sims.org/wp-content/uploads/2024/02/{n}']
		for n in ('river-map.png', 'legend.png', 'handout.pdf'))
	stray = media['https://learn-sims.org/wp-content/uploads/2024/03/stray.png']
	assert map_.kind == 'image' and (map_.width, map_.height) == (3, 2) and map_.default_alt == 'Rivers of Fictionland'
	assert handout.kind == 'file' and handout.caption == 'A one-page handout.' and handout.content_type == 'application/pdf'
	assert map_.storage_key == 'learn/media/wp/2024/02/river-map.png'
	assert get_storage(app).read(map_.storage_key)[0] == PNG
	assert all('52.206.44.88' not in u for u in downloader.requested)

	body = rivers.body_markdown
	# images and files point at Learn media (the 1024 copy and the raw IP are fixed)
	assert f'![Map of the rivers](learn-media:{map_.id} "The river map")' in body
	assert f'![](learn-media:{legend.id})' in body and f'![](learn-media:{stray.id})' in body
	assert f'::download[Handout (PDF)](learn-media:{handout.id})' in body
	assert 'learn-sims.org' not in body and '52.206.44.88' not in body and 'wp-content' not in body
	# links to the old site follow the new addresses, anchors included
	assert '[the label guide](/learn/styling-river-labels#placing-the-labels)' in body
	assert '[the old docs page](/learn/styling-river-labels)' in body
	assert '[the start](#before-you-begin)' in body
	assert '(/learn/category/geo-things)' in body and '(/learn/tag/qgis-tips)' in body
	assert 'Shared footer paragraph.' in body
	html = rivers.rendered_html
	assert 'learn-callout--tip' in html and 'learn-code' in html and 'sims-embed' in html and 'learn-file' in html
	# a link to a page that no longer exists stays on the old domain and is reported
	issues = dict((o.post.id, o.issues) for o in imp.outcomes)
	assert ('unmapped-internal-link', 'https://learn-sims.org/no-such-thing/') in issues[102]
	assert '(https://learn-sims.org/no-such-thing/)' in labels.body_markdown


def test_rerun_is_idempotent(app):
	run(app)
	counts = (db.session.query(LearnArticle).count(), db.session.query(LearnRevision).count(),
		db.session.query(LearnMedia).count(), db.session.query(LearnRedirect).count(),
		db.session.query(LearnTag).count(), db.session.query(LearnCategory).count())
	heads = {a.id: a.head_revision_id for a in db.session.query(LearnArticle)}
	downloader = FakeDownloader()
	imp = run(app, downloader)
	assert {o.action for o in imp.outcomes if o.article is not None} == {'unchanged'}
	assert counts == (db.session.query(LearnArticle).count(), db.session.query(LearnRevision).count(),
		db.session.query(LearnMedia).count(), db.session.query(LearnRedirect).count(),
		db.session.query(LearnTag).count(), db.session.query(LearnCategory).count())
	assert heads == {a.id: a.head_revision_id for a in db.session.query(LearnArticle)}
	assert downloader.requested == []  # files already in storage are not fetched again
	assert imp.redirects == {'created': 0, 'updated': 0, 'kept': 0}


def test_rerun_updates_changed_posts_but_not_portal_edits(app, monkeypatch):
	run(app, publish=True)
	labels, rivers = article(102), article(101)
	member = db.session.get(User, MEMBER_ID)
	service.save_revision(rivers, member, body_markdown=rivers.body_markdown + '\nFixed in the Portal.\n')
	edited_head = rivers.head_revision_id

	original = wp.parse_wxr

	def changed(data):
		site = original(data)
		for post in site.posts:
			post.content = post.content.replace('Labels make rivers readable.', 'Labels make rivers easy to read.')
			post.content = post.content.replace('Rivers in', 'All rivers in')
		return site
	monkeypatch.setattr(wp, 'parse_wxr', changed)
	imp = run(app, publish=True)
	actions = {o.post.id: o.action for o in imp.outcomes}
	assert actions[102] == 'updated' and actions[101] == 'skipped-edited'
	assert labels.head_revision.kind == 'import' and labels.revisions.count() == 2
	assert 'easy to read' in labels.body_markdown and labels.published_revision_id == labels.head_revision_id
	assert rivers.head_revision_id == edited_head and 'Fixed in the Portal.' in rivers.head_revision.body_markdown
	assert 'All rivers' not in rivers.head_revision.body_markdown


def test_publish_keeps_wordpress_dates_and_leaves_drafts(app):
	imp = run(app, publish=True, actor=db.session.get(User, ADMIN_ID))
	rivers, draft = article(101), article(104)
	assert rivers.status == 'published' and rivers.published_revision_id == rivers.head_revision_id
	assert rivers.published_at.strftime('%Y-%m-%d %H:%M:%S') == '2023-03-04 05:06:07'
	assert rivers.last_published_at.strftime('%Y-%m-%d') == '2024-05-06'
	assert rivers.events.first().action == 'published' and rivers.events.first().actor_id == ADMIN_ID
	assert draft.status == 'draft' and draft.published_revision_id is None
	assert sum(1 for o in imp.outcomes if o.published) == 2
	# published once: a rerun doesn't publish again
	again = run(app, publish=True)
	assert not any(o.published for o in again.outcomes)


def test_authors_match_by_email_then_name_else_display_name(app):
	run(app)
	rivers, labels, draft = article(101), article(102), article(104)
	assert [(a.user_id, a.display_name) for a in rivers.authors] == [(MEMBER_ID, 'Max Member')]  # e-mail, any case
	assert [(a.user_id, a.display_name) for a in draft.authors] == [(ADMIN_ID, 'Ada Admin')]  # name
	assert [(a.user_id, a.display_name) for a in labels.authors] == [(None, 'Gus Guest')]  # unmatched


def test_author_map_overrides(app, tmp_path):
	mapping = tmp_path / 'authors.yml'
	mapping.write_text('guest.writer: 1\nmax.member: "SIMS team"\nada: null\n')
	run(app, authors=str(mapping))
	assert [(a.user_id, a.display_name) for a in article(102).authors] == [(ADMIN_ID, 'Ada Admin')]
	assert [(a.user_id, a.display_name) for a in article(101).authors] == [(None, 'SIMS team')]
	assert [(a.user_id, a.display_name) for a in article(104).authors] == [(None, 'Ada Admin')]


def test_rerun_with_a_map_relinks_authors_unless_changed_in_the_portal(app, tmp_path):
	run(app)
	mapping = tmp_path / 'authors.yml'
	mapping.write_text('guest.writer: 1\n')
	run(app, authors=str(mapping))
	assert article(102).authors[0].user_id == ADMIN_ID
	service.set_authors(article(102), ['Someone Else'])
	mapping.write_text('guest.writer: 2\n')
	run(app, authors=str(mapping))
	assert [a.display_name for a in article(102).authors] == ['Someone Else']


def _redirects():
	return {r.from_path: (r.article.slug if r.article else r.to_url) for r in
		db.session.query(LearnRedirect).filter(LearnRedirect.source == 'wordpress')}


def test_redirect_map_covers_the_old_site(app):
	run(app)
	r = _redirects()
	map_ = db.session.query(LearnMedia).filter(LearnMedia.legacy_url.like('%river-map.png')).one()
	assert r['/geo-things/mapping-fictionland-rivers/'] == 'mapping-fictionland-rivers'
	assert r['/web-things/mapping-fictionland-rivers/'] == 'mapping-fictionland-rivers'  # second category
	assert r['/?p=101'] == 'mapping-fictionland-rivers'
	assert r['/web-things/river-labels-old/'] == 'styling-river-labels'  # _wp_old_slug
	assert r['/docs/fiction-docs/styling-river-labels/'] == 'styling-river-labels'  # seen in a post
	assert r['/geo-things/mapping-fictionland-rivers/attachment/river-map/'] == 'mapping-fictionland-rivers'
	assert r['/legend/'] == '/learn'  # attachment page without a parent post
	assert r['/wp-content/uploads/2024/02/river-map.png'] == f'/learn/media/{map_.id}'
	assert r['/wp-content/uploads/2024/02/river-map-1024x683.png'] == f'/learn/media/{map_.id}'  # resized copy in a post
	assert r['/category/geo-things/'] == '/learn/category/geo-things'
	assert r['/geo-things/'] == '/learn/category/geo-things'
	assert r['/category/uncategorized/'] == '/learn'
	assert r['/tag/qgis-tips/'] == '/learn/tag/qgis-tips' and r['/tag/unused/'] == '/learn'
	assert r['/sample-page/'] == '/learn' and r['/feed/'] == '/learn/feed.xml' and r['/'] == '/learn'
	assert '/?p=103' not in r  # the empty draft has no article


def test_manual_redirects_are_never_overwritten(app):
	db.session.add(LearnRedirect(from_path='/tag/python/', to_url='/learn/search?q=python', source='manual'))
	db.session.flush()
	imp = run(app)
	row = db.session.query(LearnRedirect).filter(LearnRedirect.from_path == '/tag/python/').one()
	assert row.source == 'manual' and row.to_url == '/learn/search?q=python' and imp.redirects['kept'] == 1


def test_dry_run_writes_no_files(app):
	downloader = FakeDownloader()
	imp = run(app, downloader, dry_run=True)
	assert downloader.requested == []
	assert article(101) is not None  # rows exist in the session (the CLI rolls them back)
	assert imp.dry_run


# ---- CLI and report --------------------------------------------------------------------

def test_cli_import_report_and_export(app, tmp_path, monkeypatch):
	monkeypatch.setattr(imp_mod, 'SiteDownloader', lambda *a, **k: FakeDownloader())
	runner = app.test_cli_runner()
	report = tmp_path / 'report.md'
	result = runner.invoke(args=['learn', 'import-wxr', FIXTURE, '--dry-run', '--report', str(report)])
	assert result.exit_code == 0, result.output
	assert 'Dry run: nothing written.' in result.output
	assert article(101) is None
	result = runner.invoke(args=['learn', 'import-wxr', FIXTURE, '--media-from-site', '--publish',
		'--report', str(report), '--media-cache', str(tmp_path / 'cache')])
	assert result.exit_code == 0, result.output
	assert article(101).status == 'published'
	text = report.read_text()
	assert '# Learn 06: WordPress import report' in text
	assert 'Gus Guest' in text and 'mapping-fictionland-rivers' in text
	assert '@' not in text.replace('`@', '')  # no e-mail addresses
	assert 'guest.writer' not in text and 'max.member' not in text  # no logins
	assert 'Dropbox' in text and 'no-such-thing' in text

	out = runner.invoke(args=['learn', 'export-redirects', '--format', 'json'])
	assert out.exit_code == 0, out.output
	data = json.loads(out.output)
	assert {'from': '/?p=102', 'to': '/learn/styling-river-labels', 'status': 301} in data['redirects']
	csv_file = tmp_path / 'r.csv'
	out = runner.invoke(args=['learn', 'export-redirects', '--output', str(csv_file)])
	assert out.exit_code == 0
	lines = csv_file.read_text().splitlines()
	assert lines[0] == 'from,to,status' and '/geo-things/,/learn/category/geo-things,301' in lines


def test_imported_articles_render_without_leftovers(app):
	run(app, publish=True)
	for a in db.session.query(LearnArticle).filter(LearnArticle.legacy_wp_id.isnot(None)):
		html = a.rendered_html
		assert not re.search(r'&lt;(?:div|span|figure|p)\b', html), a.slug  # no HTML shown as text
		assert 'wp-block' not in a.body_markdown and 'hcb_' not in a.body_markdown
