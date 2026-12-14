"""Learn foundation: the renderer (every extension, and that article text can never inject
markup), the lifecycle service, the access rules and the two placeholder routes."""
import re

import pytest
from flask_login import AnonymousUserMixin

from SIMS_Portal import db
from SIMS_Portal import permissions as perm
from SIMS_Portal.learn import render as renderer
from SIMS_Portal.learn import service
from SIMS_Portal.learn.models import LearnArticle, LearnRedirect, LearnReviewEvent, LearnRevision
from SIMS_Portal.models import Portfolio, User
from tests.conftest import _login
from tests.learn_fixtures import EVERY_EXTENSION_MARKDOWN, make_editor, make_learn_fixtures
from tests.seed import ADMIN_ID, MEMBER_ID

VISITOR = AnonymousUserMixin()


def _user(user_id):
	return db.session.get(User, user_id)


def _other_member():
	user = User(firstname='Tomas', lastname='Sample', email='t.sample@example.org', password='x' * 60, status='Active',
		password_compliant=True)
	db.session.add(user)
	db.session.flush()
	return user


def html(markdown, viewer=None):
	return str(renderer.render(markdown, viewer=viewer).html)


# ---- render: safety ----------------------------------------------------------------------

@pytest.mark.parametrize('markdown', [
	'<script>alert(1)</script>',
	'Hello <img src=x onerror=alert(1)> there',
	'<iframe src="https://evil.example/"></iframe>',
	'<div onclick="alert(1)">x</div>',
	'<a href="javascript:alert(1)">x</a>',
	'<svg><script>alert(1)</script></svg>',
	'<style>body{display:none}</style>',
	'<!-- comment --><b>bold</b>',
])
def test_raw_html_is_shown_as_text_never_rendered(app, markdown):
	out = html(markdown)
	assert not re.search(r'<(script|img|iframe|div onclick|svg|style|b>)', out.replace('<div class="learn-', '')), out
	assert '&lt;' in out


@pytest.mark.parametrize('markdown', [
	'[click](javascript:alert(1))',
	'[click](JaVaScRiPt:alert(1))',
	'[click](vbscript:msgbox(1))',
	'[click](data:text/html;base64,PHNjcmlwdD4=)',
	'<javascript:alert(1)>',
	'![x](javascript:alert(1))',
	'![x](data:image/svg+xml;base64,PHN2Zz4=)',
	'[click](  javascript:alert(1) )',
	'::download[Get it](javascript:alert(1))',
	'::embed[Watch](javascript:alert(1))',
	'[ref]\n\n[ref]: javascript:alert(1)',
])
def test_dangerous_urls_never_become_links_or_images(app, markdown):
	out = html(markdown).lower()
	assert not re.search(r'(href|src)="\s*(javascript|vbscript|data):', out), out
	assert '<img' not in out and 'data-embed-src' not in out


@pytest.mark.parametrize('markdown', [
	'## Heading <script>x</script>',
	':::tip <img src=x onerror=alert(1)>\nbody\n:::',
	':::details <script>x</script>\nbody\n:::',
	'[[member:2|<img src=x onerror=alert(1)>]]',
	'[[product:999|<script>x</script>]]',
	'::download[<script>x</script>](https://example.org/file.zip)',
	'::embed[<script>x</script>](https://youtu.be/dQw4w9WgXcQ)',
	'```python title="<script>x</script>"\n</code></pre><script>alert(1)</script>\n```',
	'![<script>x</script>](https://example.org/a.png "<script>x</script>")',
])
def test_text_in_every_extension_is_escaped(app, markdown):
	out = html(markdown, viewer=_user(ADMIN_ID))
	assert '<script' not in out and '<img src="x"' not in out and 'onerror="' not in out, out


def test_iframes_only_come_from_the_allow_list_and_only_as_facades(app):
	out = html('::embed[Talk](https://evil.example/embed/1)\n\nhttps://evil.example/watch?v=dQw4w9WgXcQ\n\n'
		'::embed[Video](https://www.youtube.com/watch?v=dQw4w9WgXcQ)')
	assert '<iframe' not in out
	assert out.count('data-embed-src=') == 1
	assert 'data-embed-src="https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ"' in out
	assert 'href="https://evil.example/embed/1"' in out  # an ordinary link, not an embed


def test_placeholders_typed_by_an_author_stay_text(app):
	out = html('<sims-embed data-provider="youtube" data-ref="dQw4w9WgXcQ">x</sims-embed> <sims-copy></sims-copy>')
	assert 'data-embed-src' not in out and '<button' not in out and '&lt;sims-embed' in out


def test_markup_from_the_sanitiser_has_no_event_handlers_or_styles(app):
	out = html(EVERY_EXTENSION_MARKDOWN, viewer=_user(MEMBER_ID))
	assert not re.search(r'\son\w+=', out)
	assert 'style=' not in out


# ---- render: each extension ----------------------------------------------------------------

@pytest.mark.parametrize('kind,word', [('note', 'Note'), ('tip', 'Tip'), ('warning', 'Warning'), ('caution', 'Caution')])
def test_callouts_have_an_icon_a_word_and_a_role(app, kind, word):
	out = html(f':::{kind}\nBody text.\n:::')
	assert f'<aside class="learn-callout learn-callout--{kind}" role="note">' in out
	assert f'<p class="learn-callout__title">{word}</p>' in out
	assert '<svg class="ui-icon"' in out and '<p>Body text.</p>' in out


def test_callout_with_its_own_title(app):
	assert '<p class="learn-callout__title">Before you start</p>' in html(':::tip Before you start\nx\n:::')


def test_details_and_steps(app):
	out = html(':::details Show the script\nHidden **text**\n:::\n\n:::steps\n1. One\n2. Two\n:::\n\n1. Plain list')
	assert '<details class="learn-details"><summary>Show the script</summary>' in out and '<strong>text</strong>' in out
	assert out.count('<ol class="learn-steps">') == 1 and '<ol>' in out


def test_code_is_highlighted_on_the_server_with_a_label_file_and_copy_button(app):
	out = html('```python title="clean.py"\nimport pandas as pd  # note\n```')
	assert '<span class="learn-code__lang">Python</span><span class="learn-code__file">clean.py</span>' in out
	assert '<span class="kn">import</span>' in out and '<span class="c1"># note</span>' in out
	assert 'data-copy hidden' in out and '<pre tabindex="0"' in out


def test_output_and_unknown_languages(app):
	output = html('```output\n3 rows\n```')
	assert 'learn-code learn-code--output' in output and 'data-copy' not in output
	unknown = html('```nosuchlang\nx < y\n```')
	assert 'x &lt; y' in unknown and '<span class="learn-code__lang">Nosuchlang</span>' in unknown


def test_tables_scroll_inside_a_labelled_region(app):
	out = html('| a | b |\n|---|--:|\n| 1 | 2 |')
	assert '<div class="learn-table" role="region" tabindex="0"><table>' in out and '<td align="right">2</td>' in out


def test_task_lists_and_footnotes(app):
	out = html('- [ ] todo\n- [x] done\n\nText.[^1]\n\n[^1]: The note.')
	assert 'class="task-list-item-checkbox"' in out and 'checked' in out and 'type="checkbox"' in out
	assert 'class="footnote-ref"' in out and 'id="fn1"' in out


def test_lone_image_becomes_a_figure_and_media_refs_point_at_learn_media(app):
	result = renderer.render('![A dialog](learn-media:7 "Figure 1. The dialog.")\n\nText ![inline](learn-media:8) here.')
	out = str(result.html)
	assert '<figure class="learn-fig"><img src="/learn/media/7" alt="A dialog" loading="lazy"><figcaption>Figure 1. The dialog.</figcaption></figure>' in out
	assert '<img src="/learn/media/8" alt="inline"' in out
	assert result.media_ids == [7, 8]


def test_download_cards(app):
	out = html('::download[Practice files](learn-media:3)\n\n::download[Styles](https://example.org/s.zip)')
	assert 'href="/learn/media/3" download' in out and '<span class="learn-file__name">Practice files</span>' in out
	assert '<span class="learn-file__meta">example.org</span>' in out


def test_library_download_respects_product_visibility(app):
	member = html('::download[product:1]', viewer=_user(MEMBER_ID))
	assert 'Test Map' in member and 'href="/portfolio/view/1"' in member
	visitor = html('::download[product:1]', viewer=VISITOR)  # the seeded product isn't public
	assert 'Test Map' not in visitor and 'a SIMS product' in visitor


def test_embeds_are_click_to_load_facades(app):
	result = renderer.render('::embed[Joining P-codes](https://youtu.be/dQw4w9WgXcQ)\n\nhttps://vimeo.com/123456789')
	out = str(result.html)
	assert result.embeds == [('youtube', 'dQw4w9WgXcQ'), ('vimeo', '123456789')]
	assert 'href="https://www.youtube.com/watch?v=dQw4w9WgXcQ" data-embed-facade' in out
	assert 'data-embed-src="https://player.vimeo.com/video/123456789?dnt=1"' in out
	assert 'Loads from YouTube only when you press play.' in out and '<b>Joining P-codes</b>' in out


@pytest.mark.parametrize('url,provider', [
	('https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10', 'youtube'),
	('https://youtube.com/shorts/dQw4w9WgXcQ', 'youtube'),
	('https://docs.google.com/presentation/d/e/2PACX-1vQabcdefghijklmnopqrstuvwxyz/pub?start=false', 'slides'),
	('https://app.powerbi.com/view?r=example-report-id-not-a-key', 'powerbi'),
	('https://storymaps.arcgis.com/stories/0123456789abcdef0123456789abcdef', 'storymaps'),
	('https://public.flourish.studio/visualisation/1234567/', 'flourish'),
])
def test_embed_allow_list(url, provider):
	assert renderer.match_embed(url)[0].key == provider


@pytest.mark.parametrize('url', [
	'https://youtube.com.evil.example/watch?v=dQw4w9WgXcQ', 'https://evil.example/?u=https://youtu.be/dQw4w9WgXcQ',
	'http://vimeo.com/abc', 'https://docs.google.com/document/d/abc/edit', 'javascript:alert(1)//youtu.be/dQw4w9WgXcQ',
])
def test_embed_allow_list_rejects_lookalikes(url):
	assert renderer.match_embed(url) is None


def test_portal_links_resolve_for_members(app):
	out = html('[[member:2]] [[emergency:1]] [[product:1|the map]] [[badge:1]] [[kbd:Ctrl+Shift+P]]', viewer=_user(MEMBER_ID))
	assert '<a class="portal" href="/profile/view/2">Max Member</a>' in out
	assert '<a class="portal" href="/emergency/1">Test Flood</a>' in out
	assert '<a class="portal" href="/portfolio/view/1">the map</a>' in out
	assert '<a class="portal" href="/badges">Test Badge</a>' in out
	assert '<kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>P</kbd>' in out


def test_portal_links_hidden_from_a_visitor_are_plain_text(app):
	out = html('[[emergency:1]] and [[emergency:1|the flood]] and [[product:1]] and [[member:2]]', viewer=VISITOR)
	assert 'Test Flood' not in out and 'an emergency' in out and 'the flood' in out
	assert 'Test Map' not in out and 'a SIMS product' in out
	assert 'href="/profile/view/2"' in out  # a public profile stays linked


def test_portal_links_to_missing_or_removed_targets_are_plain_text(app):
	product = db.session.get(Portfolio, 1)
	product.product_status = 'Removed'
	out = html('[[product:1]] [[member:9999|K. Example]] [[emergency:9999]] [[article:no-such-article]]', viewer=_user(MEMBER_ID))
	assert '<a' not in out
	assert 'a SIMS product' in out and 'K. Example' in out and 'an emergency' in out and 'another Learn article' in out


def test_unknown_or_malformed_refs_stay_literal(app):
	out = html('[[user:2]] [[member:abc]] [[article:Bad Slug]]')
	assert '[[user:2]]' in out and '[[member:abc]]' in out and '[[article:Bad Slug]]' in out


def test_article_links_follow_publication(app):
	data = make_learn_fixtures()
	viewer = _user(MEMBER_ID)
	assert '<a class="portal" href="/learn/joining-p-codes-in-qgis">' in html('[[article:joining-p-codes-in-qgis]]', VISITOR)
	# a draft: only those who may edit it get a link
	assert '<a' not in html('[[article:draft-mapping-checklist|x]]', VISITOR)
	assert 'href="/learn/draft-mapping-checklist"' in html('[[article:draft-mapping-checklist|x]]', viewer)
	service.change_slug(data.published, 'p-codes-in-qgis', data.editor)
	assert 'href="/learn/p-codes-in-qgis"' in html('[[article:joining-p-codes-in-qgis]]', VISITOR)


def test_headings_get_stable_unique_ids_and_a_toc(app):
	result = renderer.render('## Before you start\n\n## Before you start\n\n### Main\n\n#### Deep\n\n## Fn notes')
	ids = [t['id'] for t in result.toc]
	assert ids == ['before-you-start', 'before-you-start-2', 'main-section', 'fn-notes-section']
	assert [t['level'] for t in result.toc] == [2, 2, 3, 2]
	out = str(result.html)
	assert '<h2 id="before-you-start">Before you start<a class="learn-anchor" href="#before-you-start"' in out
	assert 'aria-label="Link to section: Before you start"' in out and '<h4 id="deep">' in out


def test_text_word_count_and_reading_time(app):
	result = renderer.render('## Title\n\n' + 'word ' * 450 + '\n\n```python\nx = 1\n```')
	assert result.word_count == 453 and result.reading_minutes == 3
	assert result.text.startswith('Title word word') and 'x = 1' in result.text
	assert renderer.reading_minutes(0) == 1


def test_stored_html_is_viewer_independent_and_finalize_matches_render(app):
	result = renderer.render(EVERY_EXTENSION_MARKDOWN, viewer=_user(MEMBER_ID))
	assert '<sims-ref' in result.stored_html and '<sims-embed' in result.stored_html and 'Test Map' not in result.stored_html
	assert renderer.finalize(result.stored_html, _user(MEMBER_ID)) == result.html
	assert renderer.finalize('', None) == ''


def test_slugify():
	assert renderer.slugify('Créer une carte (QGIS) — étape 2!') == 'creer-une-carte-qgis-etape-2'
	assert len(renderer.slugify('word ' * 40, 80)) <= 80


# ---- service ------------------------------------------------------------------------------

def test_create_writes_the_first_revision_and_credits_the_author(app):
	author = _user(MEMBER_ID)
	article = service.create_article(author, 'Mapping with QGIS', body_markdown='## One\n\nText.', summary='S.')
	assert article.slug == 'mapping-with-qgis' and article.status == 'draft'
	assert article.head_revision.number == 1 and article.head_revision.kind == 'create'
	assert [a.display_name for a in article.authors] == ['Max Member']
	assert article.toc == [{'level': 2, 'id': 'one', 'text': 'One'}] and article.word_count == 2
	assert service.create_article(author, 'Mapping with QGIS').slug == 'mapping-with-qgis-2'


def test_reserved_and_taken_slugs(app):
	author = _user(MEMBER_ID)
	assert service.create_article(author, 'Manage').slug == 'manage-guide'
	with pytest.raises(service.LearnError):
		service.create_article(author, 'Other', slug='manage')
	assert not service.is_valid_slug('Not A Slug') and service.is_valid_slug('a-slug')


def test_every_save_is_a_revision_and_no_op_saves_are_skipped(app):
	author = _user(MEMBER_ID)
	article = service.create_article(author, 'Revisions', body_markdown='One')
	second = service.save_revision(article, author, body_markdown='Two', note='Edit')
	assert second.number == 2 and article.head_revision_id == second.id and article.body_markdown == 'Two'
	assert service.save_revision(article, author, body_markdown='Two') is second
	assert article.revisions.count() == 2
	with pytest.raises(service.RevisionConflict):
		service.save_revision(article, author, body_markdown='Three', base_revision_id=second.id - 1)
	restored = service.restore_revision(article, db.session.query(LearnRevision).filter_by(article_id=article.id, number=1).one(), author)
	assert restored.number == 3 and restored.kind == 'restore' and article.body_markdown == 'One'


def test_edits_to_a_published_article_wait_for_the_next_publish(app):
	data = make_learn_fixtures()
	article = data.published
	service.save_revision(article, data.author, title='New title', body_markdown='Changed.')
	assert article.title == 'Joining P-codes in QGIS' and article.has_unpublished_changes
	service.publish(article, data.editor)
	assert article.title == 'New title' and not article.has_unpublished_changes and 'Changed.' in article.rendered_html


def test_workflow_states_and_events(app):
	data = make_learn_fixtures()
	draft = data.draft
	service.submit_for_review(draft, data.author, note='Ready')
	assert draft.status == 'in_review'
	service.request_changes(draft, data.editor, note='Add a screenshot')
	assert draft.status == 'draft'
	with pytest.raises(service.LearnError):
		service.request_changes(draft, data.editor, note=' ')
	with pytest.raises(service.LearnError):
		service.archive(draft, data.editor)
	service.publish(draft, data.editor)
	assert draft.status == 'published' and draft.published_at is not None
	service.archive(draft, data.editor, reason='Replaced')
	assert draft.status == 'archived' and draft.is_readable
	service.unarchive(draft, data.editor)
	service.unpublish(draft, data.editor)
	assert draft.status == 'draft'
	actions = [e.action for e in db.session.query(LearnReviewEvent).filter_by(article_id=draft.id).order_by(LearnReviewEvent.id)]
	assert actions == ['submitted', 'changes_requested', 'published', 'archived', 'unarchived', 'unpublished']


def test_slug_change_redirects_only_once_published(app):
	data = make_learn_fixtures()
	service.change_slug(data.draft, 'mapping-checklist', data.author)
	assert db.session.query(LearnRedirect).filter_by(article_id=data.draft.id).count() == 0
	service.change_slug(data.published, 'p-codes-in-qgis', data.editor)
	service.change_slug(data.published, 'p-codes-qgis', data.editor)
	paths = sorted(r.from_path for r in data.published.redirects)
	assert paths == ['/learn/joining-p-codes-in-qgis', '/learn/p-codes-in-qgis']
	with pytest.raises(service.LearnError):  # another article's old address is taken
		service.change_slug(data.draft, 'joining-p-codes-in-qgis', data.author)
	service.change_slug(data.published, 'joining-p-codes-in-qgis', data.editor)  # reclaiming its own
	assert data.published.slug == 'joining-p-codes-in-qgis'
	assert sorted(r.from_path for r in data.published.redirects) == ['/learn/p-codes-in-qgis', '/learn/p-codes-qgis']


def test_tags_authors_and_full_text_search(app):
	data = make_learn_fixtures()
	assert sorted(t.name for t in data.published.tags) == ['P-codes', 'QGIS']
	service.set_authors(data.published, [data.author, 'K. Example (imported)', (None, 'L. Demo', 'contributor')])
	assert [(a.display_name, a.user_id, a.role) for a in data.published.authors] == [
		('Max Member', MEMBER_ID, 'author'), ('K. Example (imported)', None, 'author'), ('L. Demo', None, 'contributor')]
	db.session.flush()
	found = service.search_query('pandas boundaries', VISITOR).all()
	assert found == [data.published]
	assert service.search_query('"still writing"', _user(MEMBER_ID)).all() == []  # drafts aren't searchable


# ---- permissions -------------------------------------------------------------------------

def test_learn_roles(app):
	data = make_learn_fixtures()
	member, admin, other = _user(MEMBER_ID), _user(ADMIN_ID), _other_member()
	assert perm.can_write_articles(member) and not perm.can_write_articles(VISITOR)
	assert perm.can_edit_article(member, data.draft) and not perm.can_edit_article(other, data.draft)
	assert perm.can_edit_article(data.editor, data.draft) and perm.can_edit_article(admin, data.draft)
	assert not perm.can_publish_article(member, data.draft) and perm.can_publish_article(data.editor, data.draft)
	assert perm.can_publish_article(admin) and not perm.can_publish_article(VISITOR)
	assert perm.is_learn_editor(data.editor) and not perm.is_learn_editor(member)
	assert perm.can_manage_learn(admin) and not perm.can_manage_learn(data.editor)


def test_topic_scoped_editors(app):
	data = make_learn_fixtures()
	other_topic = service.get_or_create_category('Data')
	scoped = _other_member()
	service.grant_editor(scoped, other_topic)
	assert perm.is_learn_editor(scoped, other_topic) and not perm.is_learn_editor(scoped, data.category)
	assert not perm.can_publish_article(scoped, data.draft)
	service.revoke_editor(scoped, other_topic)


def test_who_can_read_what(app):
	data = make_learn_fixtures()
	member, other = _user(MEMBER_ID), _other_member()
	assert perm.can_read_article(VISITOR, data.published)
	assert not perm.can_read_article(VISITOR, data.draft) and not perm.can_read_article(other, data.draft)
	assert perm.can_read_article(member, data.draft) and perm.can_read_article(data.editor, data.draft)
	data.published.visibility = 'members'
	assert not perm.can_read_article(VISITOR, data.published) and perm.can_read_article(other, data.published)


def test_rules_are_template_globals(app):
	for name in ('can_write_articles', 'can_edit_article', 'can_publish_article', 'can_read_article', 'is_learn_editor'):
		assert name in app.jinja_env.globals


# ---- routes ------------------------------------------------------------------------------

def test_index_lists_published_articles_only(client):
	make_learn_fixtures()
	page = client.get('/learn').get_data(as_text=True)
	assert 'Joining P-codes in QGIS' in page and 'Draft mapping checklist' not in page
	assert 'css/v2/pages/learn.css' in page


def test_article_page_for_a_visitor(client):
	make_learn_fixtures()
	response = client.get('/learn/joining-p-codes-in-qgis')
	page = response.get_data(as_text=True)
	assert response.status_code == 200
	assert re.search(r'<h1[^>]*>Joining P-codes in QGIS</h1>', page) and 'class="learn-prose"' in page
	assert 'learn-callout--tip' in page and 'data-embed-src="https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ"' in page
	assert 'Test Flood' not in page and 'the test flood' in page  # emergencies are for members
	assert 'href="#before-you-start"' in page


def test_drafts_are_404_unless_you_may_edit_them(app):
	make_learn_fixtures()
	other = _other_member()
	assert app.test_client().get('/learn/draft-mapping-checklist').status_code == 404
	assert _login(app.test_client(), other.id).get('/learn/draft-mapping-checklist').status_code == 404
	author_view = _login(app.test_client(), MEMBER_ID).get('/learn/draft-mapping-checklist')
	assert author_view.status_code == 200 and 'Not published' in author_view.get_data(as_text=True)
	assert _login(app.test_client(), make_editor().id).get('/learn/draft-mapping-checklist').status_code == 200


def test_members_only_articles_need_a_sign_in(app):
	data = make_learn_fixtures()
	data.published.visibility = 'members'
	db.session.flush()
	assert app.test_client().get('/learn/joining-p-codes-in-qgis').status_code == 404
	assert 'Joining P-codes' not in app.test_client().get('/learn').get_data(as_text=True)
	assert _login(app.test_client(), MEMBER_ID).get('/learn/joining-p-codes-in-qgis').status_code == 200


def test_old_slugs_redirect_permanently(client):
	data = make_learn_fixtures()
	service.change_slug(data.published, 'p-codes-in-qgis', data.editor)
	db.session.flush()
	response = client.get('/learn/joining-p-codes-in-qgis')
	assert response.status_code == 301 and response.headers['Location'].endswith('/learn/p-codes-in-qgis')
	assert db.session.query(LearnRedirect).filter_by(from_path='/learn/joining-p-codes-in-qgis').one().hits == 1
	assert client.get('/learn/no-such-article').status_code == 404


def test_old_slug_of_an_unpublished_article_is_404(client):
	data = make_learn_fixtures()
	service.change_slug(data.published, 'p-codes-in-qgis', data.editor)
	service.unpublish(data.published, data.editor)
	db.session.flush()
	assert client.get('/learn/joining-p-codes-in-qgis').status_code == 404


def test_archived_articles_stay_readable_with_a_notice(client):
	data = make_learn_fixtures()
	service.archive(data.published, data.editor, reason='Replaced')
	db.session.flush()
	page = client.get('/learn/joining-p-codes-in-qgis').get_data(as_text=True)
	assert 'archived and may be out of date' in page
	assert 'Joining P-codes' not in client.get('/learn').get_data(as_text=True)


def test_sidebar_links_to_learn(member_client):
	page = member_client.get('/learn').get_data(as_text=True)
	assert re.search(r'href="/learn"[^>]*aria-current="page"', page)


def test_rerender_cli(app):
	data = make_learn_fixtures()
	data.published.renderer_version = 0
	db.session.flush()
	assert service.rerender_all() >= 1 and data.published.renderer_version == renderer.RENDERER_VERSION
	assert db.session.query(LearnArticle).filter(LearnArticle.renderer_version < renderer.RENDERER_VERSION).count() == 0


# ---- old learn-sims.org links (learn_href) ----------------------------------------------

def test_learn_href_maps_old_links_to_learn(app):
	from flask import url_for

	from SIMS_Portal.learn.public import learn_href
	f = make_learn_fixtures()
	db.session.add_all([
		LearnRedirect(from_path='/geospatial/joining-p-codes/', article_id=f.published.id, source='wordpress'),
		LearnRedirect(from_path='/geospatial/draft-checklist/', article_id=f.draft.id, source='wordpress'),
	])
	db.session.commit()
	with app.test_request_context():
		slug = f.published.slug
		assert learn_href('https://learn-sims.org/geospatial/joining-p-codes/') == f'/learn/{slug}'
		assert learn_href('https://www.learn-sims.org/Geospatial/joining-p-codes#step-2') == f'/learn/{slug}#step-2'
		assert learn_href('learn-sims.org/geospatial/joining-p-codes') == f'/learn/{slug}'
		assert learn_href(f'https://learn-sims.org/category/{f.category.slug}/') == f'/learn/category/{f.category.slug}'
		assert learn_href('https://learn-sims.org/') == url_for('learn.index')
		# unpublished, unknown, and other sites stay as they are
		assert learn_href('https://learn-sims.org/geospatial/draft-checklist/') == 'https://learn-sims.org/geospatial/draft-checklist/'
		assert learn_href('https://learn-sims.org/nowhere/') == 'https://learn-sims.org/nowhere/'
		# a renamed category: no redirect row, but the post slug still names the article
		assert learn_href(f'https://learn-sims.org/old-category/{slug}') == f'/learn/{slug}'
		assert learn_href(f'https://learn-sims.org/old-category/{f.draft.slug}/') == f'https://learn-sims.org/old-category/{f.draft.slug}/'
		assert learn_href('https://learn-sims.org/category/unknown/') == 'https://learn-sims.org/category/unknown/'
		assert learn_href('https://example.org/geospatial/joining-p-codes/') == 'https://example.org/geospatial/joining-p-codes/'
		assert learn_href(None) == ''


def test_templates_send_old_links_to_learn(member_client):
	f = make_learn_fixtures()
	db.session.add(LearnRedirect(from_path='/portal-documentation/acronym-index/', article_id=f.published.id, source='wordpress'))
	db.session.commit()
	html = member_client.get('/acronyms').get_data(as_text=True)
	assert f'/learn/{f.published.slug}' in html and 'learn-sims.org/portal-documentation/acronym-index' not in html
