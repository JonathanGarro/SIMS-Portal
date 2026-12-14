"""Learn editor: the manage list, the editor, saving and autosave, preview sanitising, paste
conversion, [[ autocomplete, uploads, the review workflow with the four-eyes rule, revisions
(diff, restore), slug redirects, and the admin pages for editors and redirects."""
import io
import re

import pytest
from PIL import Image

from SIMS_Portal import db
from SIMS_Portal.learn import checks, review, service
from SIMS_Portal.learn import diff as diff_mod
from SIMS_Portal.learn.convert import html_to_markdown
from SIMS_Portal.learn.models import (
	LearnArticle, LearnAutosave, LearnEditor, LearnMedia, LearnRedirect, LearnReviewEvent, LearnRevision,
)
from SIMS_Portal.models import User
from tests.conftest import _login
from tests.learn_fixtures import make_learn_fixtures
from tests.seed import ADMIN_ID, MEMBER_ID

GOOD_SUMMARY = 'A summary that is long enough to pass the publishing checks for Learn articles.'


@pytest.fixture
def data(app):
	# committed (to the test's savepoint, still rolled back afterwards) so that a route that
	# rolls back after an error doesn't take the fixture rows with it
	fixtures = make_learn_fixtures()
	db.session.commit()
	return fixtures


def _member(first='Tomas', last='Sample', email='t.sample@example.org'):
	user = User(firstname=first, lastname=last, email=email, password='x' * 60, status='Active', password_compliant=True)
	db.session.add(user)
	db.session.flush()
	return user


def _ready_draft(data, author=None, body='## Steps\n\nDo the thing.'):
	"""A draft that passes every blocker check (topic, tag, summary, title)."""
	article = service.create_article(author or data.author, 'Making a 3W map', body_markdown=body, summary=GOOD_SUMMARY,
		category=data.category)
	service.set_tags(article, ['QGIS'])
	db.session.flush()
	return article


def _form(article, **extra):
	head = article.head_revision
	form = {'title': head.title, 'summary': head.summary or '', 'body_markdown': head.body_markdown,
		'base_revision_id': str(head.id)}
	form.update(extra)
	return form


# ---- access -------------------------------------------------------------------------------

def test_manage_needs_sign_in(client, data):
	assert client.get('/learn/manage').status_code in (302, 401)
	assert client.get(f'/learn/{data.draft.id}/edit').status_code in (302, 401)


def test_member_sees_only_their_articles_in_manage(client, data):
	other = _member()
	theirs = service.create_article(other, 'Someone else draft')
	db.session.flush()
	html = _login(client, MEMBER_ID).get('/learn/manage').get_data(as_text=True)
	assert 'Draft mapping checklist' in html and 'Someone else draft' not in html
	html = _login(client, other.id).get('/learn/manage').get_data(as_text=True)
	assert 'Someone else draft' in html and 'Draft mapping checklist' not in html
	assert client.get(f'/learn/{data.draft.id}/edit').status_code == 403
	assert client.get(f'/learn/{theirs.id}/edit').status_code == 200


def test_manage_tabs_filters_and_htmx_fragment(client, data):
	c = _login(client, ADMIN_ID)
	html = c.get('/learn/manage?tab=drafts').get_data(as_text=True)
	assert 'Draft mapping checklist' in html and 'Joining P-codes in QGIS' not in html
	html = c.get('/learn/manage?tab=published&q=p-codes').get_data(as_text=True)
	assert 'Joining P-codes in QGIS' in html
	frag = c.get('/learn/manage?q=checklist', headers={'HX-Request': 'true'}).get_data(as_text=True)
	assert frag.lstrip().startswith('<div id="lrn-results"') and 'Draft mapping checklist' in frag


def test_editor_renders_for_author_with_preview_and_checks(client, data):
	html = _login(client, MEMBER_ID).get(f'/learn/{data.draft.id}/edit').get_data(as_text=True)
	assert 'name="body_markdown"' in html and 'Publishing checks' in html and 'No tags' in html
	assert 'Submit for review' in html and 'Publish revision' not in html  # authors don't publish
	assert 'csrf_token' in html


def test_new_article_creates_a_draft(client, data):
	c = _login(client, MEMBER_ID)
	assert c.get('/learn/new').status_code == 200
	r = c.post('/learn/new', data={'title': 'Kobo form basics', 'article_type': 'tutorial', 'category_id': str(data.category.id)})
	assert r.status_code == 302
	article = db.session.query(LearnArticle).filter_by(slug='kobo-form-basics').one()
	assert article.status == 'draft' and article.article_type == 'tutorial' and article.authors[0].user_id == MEMBER_ID
	assert c.post('/learn/new', data={'title': ''}).status_code == 400


# ---- saving -------------------------------------------------------------------------------

def test_save_creates_a_revision_and_applies_details(client, data):
	article = data.draft
	c = _login(client, MEMBER_ID)
	before = article.revisions.count()
	r = c.post(f'/learn/{article.id}/save', data=_form(article, body_markdown='## Checks\n\nNew text.', note='Rewrote',
		tags='QGIS', article_type='guide', seo_title='Custom', noindex='1'), headers={'X-Requested-With': 'fetch'})
	assert r.status_code == 200 and r.get_json()['ok']
	db.session.refresh(article)
	assert article.revisions.count() == before + 1
	assert article.head_revision.body_markdown == '## Checks\n\nNew text.' and article.head_revision.note == 'Rewrote'
	assert [t.name for t in article.tags] == ['QGIS'] and article.article_type == 'guide'
	assert article.seo.seo_title == 'Custom' and article.seo.noindex


def test_members_cannot_create_new_tags_but_editors_can(client, data):
	article = data.draft
	r = _login(client, MEMBER_ID).post(f'/learn/{article.id}/save', data=_form(article, tags='Brand new tag'),
		headers={'X-Requested-With': 'fetch'})
	assert 'Not added' in r.get_json()['message'] and not article.tags
	_login(client, data.editor.id).post(f'/learn/{article.id}/save', data=_form(article, tags='Brand new tag'),
		headers={'X-Requested-With': 'fetch'})
	db.session.refresh(article)
	assert [t.name for t in article.tags] == ['Brand new tag']


def test_stale_save_is_refused_with_409(client, data):
	article = data.draft
	stale = article.head_revision_id
	service.save_revision(article, data.editor, body_markdown='Editor changed it.')
	db.session.commit()
	c = _login(client, MEMBER_ID)
	r = c.post(f'/learn/{article.id}/save', data=_form(article, base_revision_id=str(stale), body_markdown='Mine'),
		headers={'X-Requested-With': 'fetch'})
	assert r.status_code == 409 and r.get_json()['conflict']
	r = c.post(f'/learn/{article.id}/save', data=_form(article, base_revision_id=str(stale), body_markdown='Mine kept'))
	assert r.status_code == 409 and 'Mine kept' in r.get_data(as_text=True)
	db.session.refresh(article)
	assert article.head_revision.body_markdown == 'Editor changed it.'


def test_saving_a_published_article_keeps_readers_on_the_live_version(client, data):
	article = data.published
	live = article.body_markdown
	_login(client, MEMBER_ID).post(f'/learn/{article.id}/save', data=_form(article, body_markdown='Rewritten'))
	db.session.refresh(article)
	assert article.body_markdown == live and article.has_unpublished_changes


def test_authors_cannot_change_the_address_or_visibility_of_a_published_article(client, data):
	article = data.published
	c = _login(client, MEMBER_ID)
	r = c.post(f'/learn/{article.id}/save', data=_form(article, slug='new-address'), headers={'X-Requested-With': 'fetch'})
	assert r.status_code == 400
	r = c.post(f'/learn/{article.id}/save', data=_form(article, visibility='members'), headers={'X-Requested-With': 'fetch'})
	assert r.status_code == 400
	db.session.refresh(article)
	assert article.slug == 'joining-p-codes-in-qgis' and article.visibility == 'public'


def test_editor_slug_change_writes_a_redirect(client, data):
	article = data.published
	r = _login(client, data.editor.id).post(f'/learn/{article.id}/save', data=_form(article, slug='pcodes-in-qgis'),
		headers={'X-Requested-With': 'fetch'})
	assert r.status_code == 200
	redirect = db.session.query(LearnRedirect).filter_by(from_path='/learn/joining-p-codes-in-qgis').one()
	assert redirect.article_id == article.id and article.slug == 'pcodes-in-qgis'


def test_authors_can_be_replaced_but_not_emptied(client, data):
	article = data.draft
	other = _member()
	db.session.commit()
	c = _login(client, MEMBER_ID)
	c.post(f'/learn/{article.id}/save', data={**_form(article), 'authors': [f'u:{MEMBER_ID}', f'u:{other.id}']})
	db.session.refresh(article)
	assert [a.user_id for a in article.authors] == [MEMBER_ID, other.id]
	r = c.post(f'/learn/{article.id}/save', data={**_form(article), 'authors': ['u:999999']}, headers={'X-Requested-With': 'fetch'})
	assert r.status_code == 400


def test_autosave_is_not_a_revision_and_can_be_restored_or_discarded(client, data):
	article = data.draft
	c = _login(client, MEMBER_ID)
	before = article.revisions.count()
	r = c.post(f'/learn/{article.id}/autosave', data=_form(article, body_markdown='Unsaved words'))
	assert r.get_json()['ok'] and article.revisions.count() == before
	assert db.session.get(LearnAutosave, (article.id, MEMBER_ID)).body_markdown == 'Unsaved words'
	assert 'never saved' in c.get(f'/learn/{article.id}/edit').get_data(as_text=True)
	assert 'Unsaved words' in c.get(f'/learn/{article.id}/edit?restore=autosave').get_data(as_text=True)
	html = _login(client, data.editor.id).get(f'/learn/{article.id}/edit').get_data(as_text=True)
	assert 'also editing' in html
	_login(client, MEMBER_ID).post(f'/learn/{article.id}/autosave/discard')
	assert db.session.get(LearnAutosave, (article.id, MEMBER_ID)) is None


# ---- preview, paste, refs -------------------------------------------------------------------

@pytest.mark.parametrize('markdown', [
	'<script>alert(1)</script>', '<img src=x onerror=alert(1)>', '[x](javascript:alert(1))',
	'<iframe src="https://evil.example"></iframe>', '![x](data:image/svg+xml;base64,PHN2Zz4=)',
])
def test_preview_goes_through_the_sanitiser(client, data, markdown):
	html = _login(client, MEMBER_ID).post('/learn/render', data={'body_markdown': markdown}).get_data(as_text=True)
	assert not re.search(r'<(script|iframe|img)\b', html)
	assert not re.search(r'(href|src)="\s*(javascript|data):', html.lower())


def test_preview_returns_checks_outline_and_respects_viewer(client, data):
	c = _login(client, MEMBER_ID)
	html = c.post('/learn/render', data={'body_markdown': '# Big\n\n## Part one\n\n![](https://ex.org/a.png)',
		'article_id': data.draft.id, 'title': 'T', 'summary': ''}).get_data(as_text=True)
	assert 'id="lrn-checks" hx-swap-oob="true"' in html and 'Part one' in html
	assert 'without alt text' in html and 'No summary' in html and 'H1 heading' in html
	member_view = c.post('/learn/render', data={'body_markdown': f'[[member:{MEMBER_ID}]]'}).get_data(as_text=True)
	assert 'class="portal"' in member_view
	other = _login(client, ADMIN_ID).post('/learn/render', data={'body_markdown': '[[emergency:1]]', 'preview_as': 'visitor'})
	assert other.status_code == 200


def test_preview_needs_edit_rights_on_the_article(client, data):
	other = _member()
	r = _login(client, other.id).post('/learn/render', data={'body_markdown': 'x', 'article_id': data.draft.id})
	assert r.status_code == 403


def test_paste_converts_google_docs_html():
	md = html_to_markdown('<b id="docs-internal-guid-1" style="font-weight:normal"><h1>Title</h1>'
		'<p><span style="font-weight:700">Bold</span> and <a href="javascript:x">bad</a> <a href="https://ex.org">ok</a></p>'
		'<ul><li>One</li><li>Two</li></ul><script>alert(1)</script></b>')
	assert '## Title' in md and '**Bold**' in md and '[ok](https://ex.org)' in md
	assert 'javascript' not in md and 'alert' not in md and '- One\n- Two' in md


def test_paste_route(client, data):
	r = _login(client, MEMBER_ID).post('/learn/paste', data={'html': '<p><em>hi</em></p>'})
	assert r.get_json() == {'ok': True, 'markdown': '_hi_'}


def test_refs_autocomplete_respects_visibility(client, data):
	c = _login(client, MEMBER_ID)
	results = c.get('/learn/refs?q=p-codes&kind=article').get_json()['results']
	assert results[0] == {'kind': 'article', 'target': 'joining-p-codes-in-qgis', 'label': 'Joining P-codes in QGIS', 'sub': 'Published'}
	other = _member()
	assert _login(client, other.id).get('/learn/refs?q=mapping&kind=article').get_json()['results'] == []
	assert client.get('/learn/refs?q=').get_json() == {'results': []}


# ---- uploads -----------------------------------------------------------------------------

def _png(size=(1800, 900), exif=False):
	buf = io.BytesIO()
	img = Image.new('RGB', size, (200, 30, 40))
	kwargs = {}
	if exif:
		ex = Image.Exif()
		ex[0x010F] = 'FictionCam'
		kwargs['exif'] = ex.tobytes()
	img.save(buf, format='JPEG' if exif else 'PNG', **kwargs)
	return buf.getvalue()


def test_image_upload_strips_exif_makes_variants_and_dedupes(client, data):
	c = _login(client, MEMBER_ID)
	r = c.post('/learn/media', data={'file': (io.BytesIO(_png(exif=True)), 'shot.jpg'), 'article_id': data.draft.id},
		content_type='multipart/form-data')
	body = r.get_json()
	assert r.status_code == 200 and body['markdown'] == f'![](learn-media:{body["id"]})'
	media = db.session.get(LearnMedia, body['id'])
	assert media.kind == 'image' and set(media.variants) == {'w800', 'w1600'} and media.storage_key.startswith('learn/media/')
	from SIMS_Portal.storage import get_storage
	stored, _ = get_storage().read(media.storage_key)
	assert not Image.open(io.BytesIO(stored)).getexif()
	again = c.post('/learn/media', data={'file': (io.BytesIO(_png(exif=True)), 'copy.jpg')}, content_type='multipart/form-data')
	assert again.get_json()['id'] == media.id


@pytest.mark.parametrize('name,payload,message', [
	('evil.svg', b'<svg onload="alert(1)"/>', 'SVG'),
	('page.html', b'<script>alert(1)</script>', 'can\'t be uploaded'),
	('fake.png', b'not an image at all', 'not an image'),
	('empty.pdf', b'', 'empty'),
])
def test_bad_uploads_are_refused(client, data, name, payload, message):
	r = _login(client, MEMBER_ID).post('/learn/media', data={'file': (io.BytesIO(payload), name)},
		content_type='multipart/form-data')
	assert r.status_code == 400 and message in r.get_json()['message']


def test_file_upload_gives_a_download_snippet(client, data):
	r = _login(client, MEMBER_ID).post('/learn/media', data={'file': (io.BytesIO(b'%PDF-1.4 fictional'), 'Guide.pdf')},
		content_type='multipart/form-data')
	assert r.get_json()['markdown'].startswith('::download[Guide.pdf](learn-media:')


def test_upload_to_someone_elses_article_is_refused(client, data):
	other = _member()
	r = _login(client, other.id).post('/learn/media', data={'file': (io.BytesIO(_png()), 'a.png'), 'article_id': data.draft.id},
		content_type='multipart/form-data')
	assert r.status_code == 403


# ---- workflow and four eyes ---------------------------------------------------------------

def test_submit_then_editor_publishes(client, data):
	article = _ready_draft(data)
	c = _login(client, MEMBER_ID)
	c.post(f'/learn/{article.id}/submit', data={'review_note': 'Ready'})
	assert article.status == 'in_review'
	assert c.post(f'/learn/{article.id}/publish').status_code == 403  # authors can't publish
	html = _login(client, data.editor.id).get('/learn/manage?tab=review').get_data(as_text=True)
	assert 'Making a 3W map' in html
	r = client.post(f'/learn/{article.id}/publish', data={'revision_id': article.head_revision_id})
	assert r.status_code == 302
	db.session.refresh(article)
	assert article.status == 'published' and article.published_revision_id == article.head_revision_id


def test_submit_saves_the_form_first(client, data):
	article = _ready_draft(data)
	_login(client, MEMBER_ID).post(f'/learn/{article.id}/submit', data=_form(article, body_markdown='## Steps\n\nSaved on submit.'))
	db.session.refresh(article)
	assert article.status == 'in_review' and 'Saved on submit' in article.head_revision.body_markdown


def test_blockers_stop_publishing(client, data):
	r = _login(client, data.editor.id).post(f'/learn/{data.draft.id}/publish', follow_redirects=True)
	assert 'Fix these first' in r.get_data(as_text=True) and data.draft.status == 'draft'


def test_four_eyes_editor_cannot_publish_own_changes(client, data):
	article = _ready_draft(data, author=data.editor)
	assert review.needs_second_reviewer(data.editor, article)
	r = _login(client, data.editor.id).post(f'/learn/{article.id}/publish', follow_redirects=True)
	assert 'another editor' in r.get_data(as_text=True)
	db.session.refresh(article)
	assert article.status == 'draft'
	# a different editor may
	second = _member('Kara', 'Example', 'k.example@example.org')
	service.grant_editor(second)
	db.session.flush()
	_login(client, second.id).post(f'/learn/{article.id}/publish')
	db.session.refresh(article)
	assert article.status == 'published'


def test_four_eyes_counts_edits_by_the_editor_on_someone_elses_article(client, data):
	article = data.published
	service.save_revision(article, data.editor, body_markdown=article.body_markdown + '\n\nA whole new section of text, ' * 20)
	db.session.flush()
	r = _login(client, data.editor.id).post(f'/learn/{article.id}/publish', follow_redirects=True)
	assert 'another editor' in r.get_data(as_text=True) and article.has_unpublished_changes


def test_minor_edit_exemption(client, data):
	article = data.published
	service.save_revision(article, data.editor, body_markdown=article.body_markdown.replace('Fictionland is', 'Fictionland was'))
	db.session.flush()
	assert review.is_minor_change(article)
	c = _login(client, data.editor.id)
	c.post(f'/learn/{article.id}/publish', data={'minor': '1'})
	db.session.refresh(article)
	assert not article.has_unpublished_changes
	event = article.events.filter(LearnReviewEvent.action == 'published').order_by(None).order_by(LearnReviewEvent.id.desc()).first()
	assert 'Minor edit' in event.note


def test_minor_flag_refused_for_big_changes(client, data):
	article = data.published
	service.save_revision(article, data.editor, body_markdown='## Completely different\n\nNew.')
	db.session.flush()
	r = _login(client, data.editor.id).post(f'/learn/{article.id}/publish', data={'minor': '1'}, follow_redirects=True)
	assert 'too big' in r.get_data(as_text=True) and article.has_unpublished_changes


def test_admin_override_needs_a_reason(client, data):
	admin = db.session.get(User, ADMIN_ID)
	article = _ready_draft(data, author=admin)
	c = _login(client, ADMIN_ID)
	c.post(f'/learn/{article.id}/publish')
	assert article.status == 'draft'  # the Learn editor fixture could review it
	c.post(f'/learn/{article.id}/publish', data={'override_reason': 'Urgent fix for a response'})
	db.session.refresh(article)
	assert article.status == 'published'
	event = article.events.filter(LearnReviewEvent.action == 'published').first()
	assert 'Admin override: Urgent fix' in event.note


def test_sole_editor_may_publish_own_work(app, data):
	article = _ready_draft(data, author=data.editor)
	assert review.other_reviewers(article, data.editor)  # the seeded admin
	db.session.query(User).filter(User.is_admin.is_(True)).update({'is_admin': False})
	assert review.publish_problem(data.editor, article)[0] is None


def test_request_changes_needs_a_note_and_is_shown_to_authors(client, data):
	article = _ready_draft(data)
	service.submit_for_review(article, data.author)
	db.session.commit()
	c = _login(client, data.editor.id)
	c.post(f'/learn/{article.id}/request-changes', data={'note': ''})
	assert article.status == 'in_review'
	c.post(f'/learn/{article.id}/request-changes', data={'note': 'Add a screenshot of step 2.'})
	assert article.status == 'draft'
	assert 'Add a screenshot of step 2.' in _login(client, MEMBER_ID).get(f'/learn/{article.id}/edit').get_data(as_text=True)


def test_unpublish_archive_unarchive(client, data):
	article = data.published
	c = _login(client, data.editor.id)
	c.post(f'/learn/{article.id}/archive', data={'reason': 'Replaced'})
	assert article.status == 'archived' and article.archived_reason == 'Replaced'
	c.post(f'/learn/{article.id}/unarchive')
	assert article.status == 'published'
	c.post(f'/learn/{article.id}/unpublish')
	assert article.status == 'draft'
	assert _login(client, MEMBER_ID).post(f'/learn/{article.id}/archive').status_code == 403


def test_only_admins_delete_and_only_unpublished_drafts(client, data):
	assert _login(client, MEMBER_ID).post(f'/learn/{data.draft.id}/delete').status_code == 403
	c = _login(client, ADMIN_ID)
	c.post(f'/learn/{data.published.id}/delete')
	assert db.session.get(LearnArticle, data.published.id) is not None
	draft_id = data.draft.id
	c.post(f'/learn/{draft_id}/delete')
	db.session.expire_all()
	assert db.session.get(LearnArticle, draft_id) is None
	assert db.session.query(LearnRevision).filter_by(article_id=draft_id).count() == 0


# ---- revisions -----------------------------------------------------------------------------

def test_history_diff_and_restore(client, data):
	article = data.draft
	first = article.head_revision
	service.save_revision(article, data.author, body_markdown='## Checks\n\nStill writing this <b>now</b>.', title='Draft map checklist')
	db.session.flush()
	c = _login(client, MEMBER_ID)
	html = c.get(f'/learn/{article.id}/revisions?from={first.number}&to={first.number + 1}').get_data(as_text=True)
	assert '<ins>' in html and '&lt;b&gt;' in html and '<b>now' not in html
	assert 'Draft map checklist' in html  # title change listed
	r = c.post(f'/learn/{article.id}/revisions/{first.number}/restore')
	assert r.status_code == 302
	db.session.refresh(article)
	assert article.head_revision.kind == 'restore' and article.head_revision.body_markdown == first.body_markdown
	assert article.revisions.count() == 3
	assert _member().id and c.get(f'/learn/{article.id}/preview?rev=1').status_code == 200


def test_text_diff_marks_changed_words():
	d = diff_mod.text_diff('one two three\nkeep', 'one 2 three\nkeep\nadded')
	kinds = [r.kind for r in d.rows]
	assert 'hunk' in kinds and d.added == 2 and d.removed == 1
	assert any('<ins>2</ins>' in str(r.html) for r in d.rows) and any('<del>two</del>' in str(r.html) for r in d.rows)


def test_revisions_need_edit_rights(client, data):
	other = _member()
	c = _login(client, other.id)
	assert c.get(f'/learn/{data.draft.id}/revisions').status_code == 403
	assert c.post(f'/learn/{data.draft.id}/revisions/1/restore').status_code == 403


# ---- checks ------------------------------------------------------------------------------

def test_checks_flag_problems(app, data):
	result = checks.run_checks('# H1\n\n#### Deep\n\n![](learn-media:1)\n\n::embed[x](https://evil.example/video)\n\n'
		'[[product:999999]] [file](https://drive.google.com/x)', title='T', summary='short', article=data.draft)
	keys = {c.key for c in result.items if not c.ok}
	assert {'summary', 'headings', 'alt', 'embeds', 'refs', 'shares', 'taxonomy'} <= keys
	ok = checks.run_checks(data.published.body_markdown, article=data.published)
	assert not ok.blockers


# ---- admin -------------------------------------------------------------------------------

def test_admin_grants_and_revokes_editors(client, data):
	other = _member()
	assert _login(client, MEMBER_ID).get('/learn/manage/editors').status_code == 403
	c = _login(client, ADMIN_ID)
	assert 'Lena Demo' in c.get('/learn/manage/editors').get_data(as_text=True)
	c.post('/learn/manage/editors', data={'user_id': other.id, 'category_id': data.category.id})
	row = db.session.query(LearnEditor).filter_by(user_id=other.id).one()
	assert row.category_id == data.category.id
	c.post(f'/learn/manage/editors/{row.id}/revoke')
	assert db.session.query(LearnEditor).filter_by(user_id=other.id).count() == 0


def test_admin_manages_redirects(client, data):
	assert _login(client, data.editor.id).get('/learn/manage/redirects').status_code == 403
	c = _login(client, ADMIN_ID)
	c.post('/learn/manage/redirects', data={'from_path': '/learn/old-pcodes', 'target': 'joining-p-codes-in-qgis'})
	row = db.session.query(LearnRedirect).filter_by(from_path='/learn/old-pcodes').one()
	assert row.article_id == data.published.id and row.source == 'manual'
	c.post('/learn/manage/redirects', data={'from_path': '/learn/joining-p-codes-in-qgis', 'target': 'https://ex.org'})
	assert db.session.query(LearnRedirect).filter_by(from_path='/learn/joining-p-codes-in-qgis').count() == 0
	c.post('/learn/manage/redirects', data={'from_path': '/learn/x', 'target': 'javascript:alert(1)'})
	assert db.session.query(LearnRedirect).filter_by(from_path='/learn/x').count() == 0
	assert 'old-pcodes' in c.get('/learn/manage/redirects').get_data(as_text=True)
	c.post(f'/learn/manage/redirects/{row.id}/delete')
	assert db.session.get(LearnRedirect, row.id) is None


# ---- CSRF --------------------------------------------------------------------------------

@pytest.fixture
def csrf_enabled(app):
	app.config['WTF_CSRF_ENABLED'] = True
	yield
	app.config['WTF_CSRF_ENABLED'] = False


@pytest.mark.parametrize('path', ['/learn/{id}/save', '/learn/{id}/autosave', '/learn/render', '/learn/paste', '/learn/media',
	'/learn/{id}/submit', '/learn/{id}/publish', '/learn/{id}/request-changes', '/learn/{id}/unpublish',
	'/learn/{id}/archive', '/learn/{id}/delete', '/learn/{id}/revisions/1/restore', '/learn/manage/editors',
	'/learn/manage/redirects', '/learn/new'])
def test_every_post_needs_a_csrf_token(client, data, csrf_enabled, path):
	r = _login(client, ADMIN_ID).post(path.format(id=data.draft.id), data={'title': 'x', 'body_markdown': 'x'})
	assert r.status_code == 400


def test_editor_page_carries_csrf_tokens(client, data, csrf_enabled):
	html = _login(client, ADMIN_ID).get(f'/learn/{data.draft.id}/edit').get_data(as_text=True)
	assert html.count('name="csrf_token"') >= 8 and 'name="csrf-token"' in html
