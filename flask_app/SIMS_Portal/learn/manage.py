"""Learn authoring, review and administration (docs/v2/learn/02-editor.md, the editor mockup
docs/v2/mockups/learn-editor.html). Every state change goes through learn/service.py; access
rules come from SIMS_Portal.permissions; the four-eyes rule from learn/review.py.

Routes (blueprint 'learn', mounted at /learn):

    GET        /manage                          learn.manage          articles you may edit, by tab
    GET, POST  /new                             learn.new             start a draft
    GET        /<id>/edit                       learn.edit            the editor
    POST       /<id>/save                       learn.save            a new revision (+ details); 409 on conflict
    POST       /<id>/autosave                   learn.autosave        rolling unsaved copy (not a revision)
    POST       /<id>/autosave/discard           learn.discard_autosave
    POST       /render                          learn.render_preview  htmx: preview + checks + outline
    POST       /paste                           learn.paste           clipboard HTML -> Markdown
    GET        /refs                            learn.refs            [[ autocomplete (JSON)
    POST       /media                           learn.upload_media    image or file upload (JSON)
    POST       /<id>/submit                     learn.submit          ask for review (saves first)
    POST       /<id>/publish                    learn.publish         editors; four-eyes rule
    POST       /<id>/request-changes            learn.request_changes editors; a note is required
    POST       /<id>/unpublish | archive | unarchive | delete
    GET        /<id>/revisions?from=&to=        learn.revisions       history drawer + diff (fragment)
    POST       /<id>/revisions/<n>/restore      learn.restore
    GET        /<id>/preview?rev=&as=visitor    learn.preview         full-page preview
    GET, POST  /manage/editors                  learn.editors         admins: the learn-editor role
    GET, POST  /manage/redirects                learn.redirects       admins: old addresses
"""
import re
from datetime import datetime, timedelta

from flask import abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func, or_, select

from SIMS_Portal import db, limiter
from SIMS_Portal import permissions as perm
from SIMS_Portal.learn import checks as checks_mod
from SIMS_Portal.learn import diff as diff_mod
from SIMS_Portal.learn import render as renderer
from SIMS_Portal.learn import review, service, uploads
from SIMS_Portal.learn.blueprint import learn
from SIMS_Portal.learn.convert import html_to_markdown
from SIMS_Portal.learn.models import (
	ARTICLE_TYPE_LABELS, ARTICLE_TYPES, LearnArticle, LearnArticleAuthor, LearnArticleSeo, LearnAutosave, LearnCategory,
	LearnEditor, LearnRedirect, LearnReviewEvent, LearnRevision, LearnTag,
)

TABS = (('all', 'All'), ('mine', 'Mine'), ('review', 'Needs review'), ('drafts', 'Drafts'), ('published', 'Published'),
	('archived', 'Archived'))
SORTS = {'updated': 'Recently updated', 'title': 'Title', 'published': 'Recently published'}
PAGE_SIZE = 25
MAX_TAGS = 8
MAX_BODY = 400_000
MAX_PASTE = 2_000_000
EDITING_WINDOW = timedelta(minutes=2)
WORKFLOW_ACTIONS = ('submitted', 'changes_requested', 'published', 'unpublished')


# ---- helpers ---------------------------------------------------------------------------

def _article(article_id):
	article = db.session.get(LearnArticle, article_id)
	if article is None:
		abort(404)
	return article


def _editable(article_id):
	article = _article(article_id)
	if not perm.can_edit_article(current_user, article):
		abort(403)
	return article


def _publishable(article_id):
	article = _article(article_id)
	if not perm.can_publish_article(current_user, article):
		abort(403)
	return article


def _wants_json():
	return request.headers.get('X-Requested-With') == 'fetch' or request.accept_mimetypes.best == 'application/json'


def _back(article, anchor=None):
	return redirect(url_for('learn.edit', article_id=article.id) + (f'#{anchor}' if anchor else ''))


def _int(value):
	try:
		return int(value)
	except (TypeError, ValueError):
		return None


def _clock(when):
	return when.strftime('%H:%M') if when else ''


def _day(when):
	if when is None:
		return ''
	now = datetime.utcnow()
	if when.date() == now.date():
		return f'today {when:%H:%M}'
	return f'{when.day} {when:%b %Y}'


def name_of(user):
	return f'{user.firstname} {user.lastname}'.strip() if user is not None else 'Someone'


def _categories():
	return db.session.query(LearnCategory).order_by(LearnCategory.position, LearnCategory.name).all()


def _category_names():
	return {c.id: c.name for c in _categories()}


def _latest_workflow():
	"""Subquery: each article's latest workflow event (submitted, changes requested, ...)."""
	return (select(LearnReviewEvent.article_id, LearnReviewEvent.action, LearnReviewEvent.created_at)
		.where(LearnReviewEvent.action.in_(WORKFLOW_ACTIONS))
		.distinct(LearnReviewEvent.article_id)
		.order_by(LearnReviewEvent.article_id, LearnReviewEvent.id.desc())
		.subquery())


def pending_review(article):
	"""Waiting for an editor: in review, or published with submitted changes."""
	if article.status == 'in_review':
		return True
	if article.status != 'published' or not article.has_unpublished_changes:
		return False
	last = (article.events.filter(LearnReviewEvent.action.in_(WORKFLOW_ACTIONS))
		.order_by(None).order_by(LearnReviewEvent.id.desc()).first())
	return last is not None and last.action == 'submitted'


def _last_event(article, action):
	return article.events.filter(LearnReviewEvent.action == action).order_by(None).order_by(LearnReviewEvent.id.desc()).first()


# ---- the manage list -------------------------------------------------------------------

def _visible_articles(user):
	"""Articles this member may edit: admins all; editors their topics; everyone their own."""
	q = db.session.query(LearnArticle)
	if perm.is_admin(user):
		return q
	authored = or_(LearnArticle.created_by_id == user.id, LearnArticle.id.in_(
		select(LearnArticleAuthor.article_id).where(LearnArticleAuthor.user_id == user.id)))
	scopes = perm._learn_editor_scopes(user)
	if None in scopes:
		return q
	if scopes:
		return q.filter(or_(authored, LearnArticle.category_id.in_(scopes)))
	return q.filter(authored)


def _mine_filter(user):
	return or_(LearnArticle.created_by_id == user.id, LearnArticle.id.in_(
		select(LearnArticleAuthor.article_id).where(LearnArticleAuthor.user_id == user.id)))


def _tab_filter(q, tab, user, latest):
	if tab == 'mine':
		return q.filter(_mine_filter(user))
	if tab == 'review':
		return q.outerjoin(latest, latest.c.article_id == LearnArticle.id).filter(or_(
			LearnArticle.status == 'in_review',
			(LearnArticle.status == 'published') & (LearnArticle.head_revision_id != LearnArticle.published_revision_id)
			& (latest.c.action == 'submitted')))
	if tab == 'drafts':
		return q.filter(LearnArticle.status == 'draft')
	if tab == 'published':
		return q.filter(LearnArticle.status == 'published')
	if tab == 'archived':
		return q.filter(LearnArticle.status == 'archived')
	return q


def _search_filter(q, text):
	like = f'%{text}%'
	return q.filter(or_(LearnArticle.title.ilike(like), LearnArticle.slug.ilike(like), LearnArticle.summary.ilike(like),
		LearnArticle.id.in_(select(LearnArticleAuthor.article_id).where(LearnArticleAuthor.display_name.ilike(like))),
		LearnArticle.id.in_(select(LearnArticle.id).join(LearnArticle.tags).where(LearnTag.name.ilike(like)))))


def _list_args():
	tab = request.args.get('tab') if request.args.get('tab') in dict(TABS) else 'all'
	sort = request.args.get('sort') if request.args.get('sort') in SORTS else 'updated'
	article_type = request.args.get('type') if request.args.get('type') in ARTICLE_TYPES else None
	return {'tab': tab, 'q': (request.args.get('q') or '').strip()[:100], 'topic': _int(request.args.get('topic')),
		'type': article_type, 'sort': sort, 'page': max(1, min(_int(request.args.get('page')) or 1, 40))}


def _row_checks(article):
	head = article.head_revision
	body = head.body_markdown if head else article.body_markdown
	result = checks_mod.run_checks(body, title=head.title if head else None, summary=head.summary if head else None,
		article=article, viewer=current_user)
	return result


@learn.route('/manage')
@login_required
def manage():
	args = _list_args()
	base = _visible_articles(current_user)
	latest = _latest_workflow()
	counts = {key: _tab_filter(base, key, current_user, latest).order_by(None).count() for key, _ in TABS}
	q = _tab_filter(base, args['tab'], current_user, latest)
	if args['q']:
		q = _search_filter(q, args['q'])
	if args['topic']:
		q = q.filter(LearnArticle.category_id == args['topic'])
	if args['type']:
		q = q.filter(LearnArticle.article_type == args['type'])
	order = {'title': (LearnArticle.title,), 'published': (LearnArticle.last_published_at.desc().nullslast(),)}
	q = q.order_by(*order.get(args['sort'], (LearnArticle.updated_at.desc(),)), LearnArticle.id.desc())
	total = q.count()
	articles = q.limit(PAGE_SIZE * args['page']).all()
	rows = [{'article': a, 'checks': _row_checks(a), 'pending': pending_review(a)} for a in articles]
	tab_items = [(key, label, url_for('learn.manage', tab=key), counts[key]) for key, label in TABS]
	ctx = dict(args=args, rows=rows, total=total, counts=counts, tab_items=tab_items, sorts=SORTS,
		categories=_categories(), type_labels=ARTICLE_TYPE_LABELS, more=total > len(articles))
	if request.headers.get('HX-Request') and not request.headers.get('HX-History-Restore-Request'):
		return render_template('learn/manage/_list.html', **ctx)
	queue = []
	if perm.is_learn_editor(current_user):
		queue = [a for a in _tab_filter(base, 'review', current_user, latest).order_by(LearnArticle.updated_at).limit(5)
			if perm.can_publish_article(current_user, a)]
	oldest = queue[0] if queue else None
	return render_template('learn/manage/index.html', title='Manage articles', queue=queue, oldest=oldest,
		waiting_since={a.id: _waiting_since(a) for a in queue}, **ctx)


def _waiting_since(article):
	event = _last_event(article, 'submitted')
	return event.created_at if event else article.updated_at


# ---- new article -----------------------------------------------------------------------

@learn.route('/new', methods=['GET', 'POST'])
@login_required
def new():
	if not perm.can_write_articles(current_user):
		abort(403)
	error = None
	form = {'title': '', 'article_type': 'guide', 'category_id': None, 'visibility': 'public'}
	if request.method == 'POST':
		form = {'title': (request.form.get('title') or '').strip()[:200],
			'article_type': request.form.get('article_type') or 'guide',
			'category_id': _int(request.form.get('category_id')),
			'visibility': request.form.get('visibility') or 'public'}
		category = db.session.get(LearnCategory, form['category_id']) if form['category_id'] else None
		try:
			article = service.create_article(current_user, form['title'], category=category,
				article_type=form['article_type'], visibility=form['visibility'])
			db.session.commit()
			return redirect(url_for('learn.edit', article_id=article.id))
		except service.LearnError as e:
			db.session.rollback()
			error = str(e)
	return render_template('learn/manage/new.html', title='New article', form=form, error=error,
		categories=_categories(), type_labels=ARTICLE_TYPE_LABELS), (400 if error else 200)


# ---- the editor ------------------------------------------------------------------------

def _own_autosave(article):
	return db.session.get(LearnAutosave, (article.id, current_user.id))


def _others_editing(article):
	since = datetime.utcnow() - EDITING_WINDOW
	rows = article.autosaves.filter(LearnAutosave.user_id != current_user.id, LearnAutosave.saved_at >= since).all()
	return [name_of(r.user) for r in rows]


def _differs(autosave, head):
	if head is None:
		return True
	return ((autosave.title or '') != (head.title or '') or (autosave.summary or '') != (head.summary or '')
		or (autosave.body_markdown or '') != (head.body_markdown or ''))


def _review_state(article, head):
	"""What the Review panel offers this editor for the head revision."""
	if not perm.can_publish_article(current_user, article) or head is None:
		return None
	if article.status == 'archived':
		return None
	live = article.published_revision_id == head.id and article.status == 'published'
	problem, note = review.publish_problem(current_user, article, head)
	own = review.own_changes(current_user, article, head)
	return {
		'live': live, 'problem': problem, 'note': note, 'own': own,
		'minor_possible': own and problem is not None and review.is_minor_change(article, head),
		'override_possible': own and problem is not None and perm.is_admin(current_user),
		'reviewers': review.other_reviewers(article, current_user) if own else [],
	}


def _editor_context(article, values=None, conflict=None):
	head = article.head_revision
	values = values or {}
	autosave = _own_autosave(article)
	offer_restore = autosave is not None and _differs(autosave, head) and not values
	title = values.get('title', head.title if head else article.title)
	summary = values.get('summary', head.summary if head else article.summary)
	body = values.get('body_markdown', head.body_markdown if head else article.body_markdown)
	preview = renderer.render(body, viewer=current_user)
	result = checks_mod.run_checks(body, title=title, summary=summary, article=article, viewer=current_user)
	revisions = article.revisions.limit(5).all()
	changes = _last_event(article, 'changes_requested')
	submitted = _last_event(article, 'submitted')
	show_changes = (changes is not None and (submitted is None or changes.id > submitted.id)
		and article.status in ('draft', 'published'))
	return dict(
		title=f'Edit: {article.title}', article=article, head=head, form_title=title, form_summary=summary,
		form_body=body, base_revision_id=values.get('base_revision_id', head.id if head else None),
		preview=preview, checks=result, outline=preview.toc, autosave=autosave, offer_restore=offer_restore,
		others=_others_editing(article), revisions=revisions, revision_count=article.revisions.count(),
		categories=_categories(), type_labels=ARTICLE_TYPE_LABELS, all_tags=db.session.query(LearnTag).order_by(LearnTag.name).all(),
		pending=pending_review(article), review=_review_state(article, head), changes=changes if show_changes else None,
		can_publish=perm.can_publish_article(current_user, article), can_change_address=_may_change_live_details(article),
		seo=article.seo, conflict=conflict, name_of=name_of, day=_day, clock=_clock,
		can_create_tags=perm.is_learn_editor(current_user),
	)


@learn.route('/<int:article_id>/edit')
@login_required
def edit(article_id):
	article = _editable(article_id)
	values = None
	if request.args.get('restore') == 'autosave':
		autosave = _own_autosave(article)
		if autosave is not None:
			values = {'title': autosave.title or article.title, 'summary': autosave.summary,
				'body_markdown': autosave.body_markdown, 'base_revision_id': autosave.base_revision_id}
	return render_template('learn/manage/editor.html', restored=values is not None, **_editor_context(article, values))


# ---- saving ----------------------------------------------------------------------------

def _may_change_live_details(article):
	"""Address, visibility and topic of a published article change what readers get at once,
	so only its editors may change them; before the first publish its authors may too."""
	return article.published_revision_id is None or perm.can_publish_article(current_user, article)


def _form_tags():
	raw = request.form.getlist('tags')
	if len(raw) == 1 and ',' in raw[0]:
		raw = raw[0].split(',')
	names, seen = [], set()
	for name in raw:
		name = re.sub(r'\s+', ' ', name or '').strip()[:80]
		slug = service.slugify(name)
		if slug and slug not in seen:
			seen.add(slug)
			names.append(name)
	return names


def _apply_tags(article, names):
	"""Existing tags by slug; new ones only for Learn editors. Returns the names left out."""
	tags, skipped = [], []
	for name in names[:MAX_TAGS]:
		tag = db.session.query(LearnTag).filter(LearnTag.slug == service.slugify(name)).first()
		if tag is None and perm.is_learn_editor(current_user):
			tag = service.get_or_create_tag(name)
		if tag is None:
			skipped.append(name)
		else:
			tags.append(tag)
	skipped += names[MAX_TAGS:]
	if [t.id for t in tags] != [t.id for t in article.tags]:
		service.set_tags(article, tags)
	return skipped


def _apply_authors(article):
	"""Authors from the form: 'u:<user id>' for members, 'a:<author row id>' to keep a credit
	without an account (imported authors)."""
	from SIMS_Portal.models import User
	values = request.form.getlist('authors')
	if not values:
		return
	existing = {a.id: a for a in article.authors}
	items, seen = [], set()
	for value in values[:12]:
		kind, _, ident = value.partition(':')
		ident = _int(ident)
		if kind == 'u' and ident and ('u', ident) not in seen:
			user = db.session.get(User, ident)
			if user is not None and (user.status == 'Active' or any(a.user_id == ident for a in article.authors)):
				role = next((a.role for a in article.authors if a.user_id == ident), 'author')
				items.append((user, None, role))
				seen.add(('u', ident))
		elif kind == 'a' and ident in existing and ('a', ident) not in seen:
			row = existing[ident]
			items.append((row.user, row.display_name, row.role))
			seen.add(('a', ident))
	if not items:
		raise service.LearnError('An article needs at least one author.')
	current = [(a.user_id, a.display_name, a.role) for a in article.authors]
	wanted = [(getattr(u, 'id', None), n or name_of(u), r) for u, n, r in items]
	if current != wanted:
		service.set_authors(article, items)


def _apply_seo():
	seo_title = (request.form.get('seo_title') or '').strip()[:120] or None
	seo_description = (request.form.get('seo_description') or '').strip()[:300] or None
	noindex = request.form.get('noindex') in ('1', 'on', 'true')
	return seo_title, seo_description, noindex


def _save_seo(article):
	if 'seo_title' not in request.form and 'seo_description' not in request.form:
		return
	seo_title, seo_description, noindex = _apply_seo()
	row = article.seo
	if not (seo_title or seo_description or noindex):
		if row is not None:
			db.session.delete(row)
		return
	if row is None:
		row = LearnArticleSeo(article_id=article.id)
		db.session.add(row)
		article.seo = row
	row.seo_title, row.seo_description, row.noindex = seo_title, seo_description, noindex


def _apply_details(article):
	"""Topic, type, visibility, address, tags, authors and SEO from the editor form.
	Returns a list of notes for the member (tags left out)."""
	form = request.form
	notes = []
	live_ok = _may_change_live_details(article)
	if 'category_id' in form:
		category_id = _int(form.get('category_id'))
		if category_id is not None and db.session.get(LearnCategory, category_id) is None:
			raise service.LearnError('Unknown topic.')
		if category_id != article.category_id:
			if not live_ok:
				raise service.LearnError('Only an editor can move a published article to another topic.')
			service.update_details(article, current_user, category=category_id or 0)
	if form.get('article_type') and form['article_type'] != article.article_type:
		service.update_details(article, current_user, article_type=form['article_type'])
	if form.get('visibility') and form['visibility'] != article.visibility:
		if not live_ok:
			raise service.LearnError('Only an editor can change who can read a published article.')
		service.update_details(article, current_user, visibility=form['visibility'])
	slug = (form.get('slug') or '').strip()
	if slug and slug != article.slug:
		if not live_ok:
			raise service.LearnError('Only an editor can change the address of a published article.')
		service.change_slug(article, slug, current_user)
	if 'tags' in form:
		skipped = _apply_tags(article, _form_tags())
		if skipped:
			notes.append(f'Not added (only Learn editors create tags, at most {MAX_TAGS}): {", ".join(skipped)}.')
	_apply_authors(article)
	_save_seo(article)
	return notes


def _save_from_form(article):
	"""Apply the editor form: details, then a new revision when the text changed. Returns
	(revision, notes). Raises LearnError / RevisionConflict (the caller rolls back)."""
	form = request.form
	body = form.get('body_markdown')
	if body is not None and len(body) > MAX_BODY:
		raise service.LearnError('This article is too long to save (over 400,000 characters).')
	notes = _apply_details(article)
	db.session.flush()
	revision = service.save_revision(article, current_user, title=form.get('title'), summary=form.get('summary'),
		body_markdown=body.replace('\r\n', '\n') if body is not None else None, note=(form.get('note') or '').strip()[:500] or None,
		base_revision_id=_int(form.get('base_revision_id')))
	autosave = _own_autosave(article)
	if autosave is not None:
		db.session.delete(autosave)
	return revision, notes


def _save_json(article, revision, notes):
	return jsonify({
		'ok': True, 'revision_id': revision.id, 'number': revision.number, 'saved_at': _clock(revision.created_at or datetime.utcnow()),
		'message': ' '.join([f'Saved as revision {revision.number}.'] + notes), 'slug': article.slug,
		'status': article.status, 'unpublished_changes': article.has_unpublished_changes,
		'revision_count': article.revisions.count(),
	})


@learn.route('/<int:article_id>/save', methods=['POST'])
@login_required
def save(article_id):
	article = _editable(article_id)
	try:
		revision, notes = _save_from_form(article)
		db.session.commit()
	except service.RevisionConflict as e:
		db.session.rollback()
		head = db.session.get(LearnArticle, article_id).head_revision
		message = (f'{name_of(head.author)} saved revision {head.number} while you were editing. Your text is kept '
			'below: copy what you need, then reload to see theirs.')
		if _wants_json():
			return jsonify({'ok': False, 'conflict': True, 'message': message, 'head_number': e.head.number}), 409
		article = _article(article_id)
		values = {k: request.form.get(k, '') for k in ('title', 'summary', 'body_markdown')}
		values['base_revision_id'] = _int(request.form.get('base_revision_id'))
		return render_template('learn/manage/editor.html', restored=False,
			**_editor_context(article, values, conflict=message)), 409
	except service.LearnError as e:
		db.session.rollback()
		if _wants_json():
			return jsonify({'ok': False, 'message': str(e)}), 400
		flash(str(e), 'danger')
		return _back(_article(article_id))
	if _wants_json():
		return _save_json(article, revision, notes)
	flash(' '.join([f'Saved as revision {revision.number}.'] + notes), 'success')
	return _back(article)


@learn.route('/<int:article_id>/autosave', methods=['POST'])
@login_required
def autosave(article_id):
	article = _editable(article_id)
	body = (request.form.get('body_markdown') or '').replace('\r\n', '\n')[:MAX_BODY]
	row = _own_autosave(article)
	head = article.head_revision
	if row is None:
		row = LearnAutosave(article_id=article.id, user_id=current_user.id)
		db.session.add(row)
	row.title = (request.form.get('title') or '')[:200]
	row.summary = request.form.get('summary')
	row.body_markdown = body
	row.base_revision_id = _int(request.form.get('base_revision_id'))
	row.saved_at = datetime.utcnow()
	if not _differs(row, head):
		db.session.delete(row)
	db.session.commit()
	return jsonify({'ok': True, 'saved_at': _clock(datetime.utcnow()), 'others': _others_editing(article)})


@learn.route('/<int:article_id>/autosave/discard', methods=['POST'])
@login_required
def discard_autosave(article_id):
	article = _editable(article_id)
	row = _own_autosave(article)
	if row is not None:
		db.session.delete(row)
		db.session.commit()
	flash('Unsaved changes discarded.', 'info')
	return _back(article)


# ---- preview, paste, [[ autocomplete -------------------------------------------------------

@learn.route('/render', methods=['POST'])
@login_required
def render_preview():
	if not perm.can_write_articles(current_user):
		abort(403)
	article = None
	if request.form.get('article_id'):
		article = _editable(_int(request.form.get('article_id')) or 0)
	body = (request.form.get('body_markdown') or '')[:MAX_BODY]
	viewer = None if request.form.get('preview_as') == 'visitor' else current_user
	result = renderer.render(body, viewer=viewer)
	tags = _form_tags() if 'tags' in request.form else None
	slug = (request.form.get('slug') or '').strip() or None
	check = checks_mod.run_checks(body, title=request.form.get('title'), summary=request.form.get('summary'),
		article=article, viewer=current_user, slug=slug if article is None or slug != article.slug else None,
		category_id=_int(request.form.get('category_id')), tag_count=len(tags) if tags is not None else None,
		visibility=request.form.get('visibility') or None)
	review_state = _review_state(article, article.head_revision) if article is not None else None
	return render_template('learn/manage/_preview.html', preview=result, checks=check, outline=result.toc,
		rendered_at=_clock(datetime.utcnow()), article=article, review=review_state)


@learn.route('/paste', methods=['POST'])
@login_required
def paste():
	if not perm.can_write_articles(current_user):
		abort(403)
	html = request.form.get('html') or ''
	if len(html) > MAX_PASTE:
		return jsonify({'ok': False, 'message': 'That is too much to paste at once.'}), 413
	return jsonify({'ok': True, 'markdown': html_to_markdown(html)})


REF_LIMIT = 6


def _ref_articles(q):
	like = f'%{q}%'
	rows = (db.session.query(LearnArticle).filter(or_(LearnArticle.title.ilike(like), LearnArticle.slug.ilike(like)))
		.order_by(LearnArticle.title).limit(REF_LIMIT * 3))
	return [{'kind': 'article', 'target': a.slug, 'label': a.title, 'sub': a.status_label} for a in rows
		if perm.can_read_article(current_user, a) or perm.can_edit_article(current_user, a)][:REF_LIMIT]


def _ref_products(q):
	from SIMS_Portal.models import Portfolio
	query = db.session.query(Portfolio).filter(Portfolio.title.ilike(f'%{q}%'))
	if q.isdigit():
		query = db.session.query(Portfolio).filter(or_(Portfolio.id == int(q), Portfolio.title.ilike(f'%{q}%')))
	rows = query.order_by(Portfolio.id.desc()).limit(REF_LIMIT * 3)
	return [{'kind': 'product', 'target': str(p.id), 'label': p.title, 'sub': p.type} for p in rows
		if perm.can_view_product(current_user, p)][:REF_LIMIT]


def _ref_emergencies(q):
	from SIMS_Portal.models import Emergency
	rows = (db.session.query(Emergency).filter(Emergency.emergency_name.ilike(f'%{q}%'))
		.order_by(Emergency.id.desc()).limit(REF_LIMIT * 3))
	return [{'kind': 'emergency', 'target': str(e.id), 'label': e.emergency_name, 'sub': e.emergency_status} for e in rows
		if perm.can_view_emergency(current_user, e)][:REF_LIMIT]


def _ref_members(q):
	from SIMS_Portal.models import User
	like = f'%{q}%'
	rows = (db.session.query(User).filter(User.status == 'Active', or_(User.firstname.ilike(like), User.lastname.ilike(like),
		func.concat(User.firstname, ' ', User.lastname).ilike(like))).order_by(User.firstname, User.lastname).limit(REF_LIMIT * 3))
	return [{'kind': 'member', 'target': str(u.id), 'label': name_of(u), 'sub': 'Member'} for u in rows
		if perm.can_view_profile(current_user, u)][:REF_LIMIT]


def _ref_badges(q):
	from SIMS_Portal.models import Badge
	rows = db.session.query(Badge).filter(Badge.name.ilike(f'%{q}%')).order_by(Badge.name).limit(REF_LIMIT)
	return [{'kind': 'badge', 'target': str(b.id), 'label': b.name, 'sub': 'Badge'} for b in rows]


_REF_SOURCES = {'article': _ref_articles, 'product': _ref_products, 'emergency': _ref_emergencies,
	'member': _ref_members, 'badge': _ref_badges}


@learn.route('/refs')
@login_required
def refs():
	"""[[ autocomplete: Portal records this member may see, as {kind, target, label, sub}."""
	if not perm.can_write_articles(current_user):
		abort(403)
	q = (request.args.get('q') or '').strip()[:80]
	kind = request.args.get('kind')
	kinds = [kind] if kind in _REF_SOURCES else list(_REF_SOURCES)
	results = []
	if q:
		for k in kinds:
			results.extend(_REF_SOURCES[k](q))
	return jsonify({'results': results[:20]})


# ---- media ----------------------------------------------------------------------------

@learn.route('/media', methods=['POST'])
@login_required
@limiter.limit('120 per hour', key_func=lambda: f'learn-media:{current_user.get_id()}')
def upload_media():
	if not perm.can_write_articles(current_user):
		abort(403)
	if request.form.get('article_id'):
		_editable(_int(request.form.get('article_id')) or 0)
	try:
		media = uploads.save_upload(request.files.get('file'), current_user,
			default_alt=(request.form.get('alt') or '').strip()[:300] or None)
		db.session.commit()
	except uploads.UploadError as e:
		db.session.rollback()
		return jsonify({'ok': False, 'message': str(e)}), 400
	return jsonify({'ok': True, 'id': media.id, 'kind': media.kind, 'filename': media.filename,
		'markdown': uploads.markdown_for(media), 'url': renderer.media_url(media.id),
		'size': uploads.human_size(media.size_bytes)})


# ---- workflow -------------------------------------------------------------------------

def _flash_back(article, message, tone='success', anchor=None):
	flash(message, tone)
	return _back(article, anchor)


@learn.route('/<int:article_id>/submit', methods=['POST'])
@login_required
def submit(article_id):
	article = _editable(article_id)
	try:
		if 'body_markdown' in request.form:
			_save_from_form(article)
			db.session.flush()
		if article.status == 'published' and not article.has_unpublished_changes:
			raise service.LearnError('There are no changes to review: the live version is the latest.')
		if pending_review(article):
			raise service.LearnError('This is already waiting for review.')
		service.submit_for_review(article, current_user, note=(request.form.get('review_note') or '').strip()[:1000] or None)
		db.session.commit()
	except service.RevisionConflict:
		db.session.rollback()
		return _flash_back(_article(article_id), 'Someone saved a newer version while you were editing; reload, then submit.', 'danger')
	except service.LearnError as e:
		db.session.rollback()
		return _flash_back(_article(article_id), str(e), 'danger')
	return _flash_back(article, 'Sent for review. Editors of this topic will see it in their queue.')


def _revision_param(article):
	revision_id = _int(request.form.get('revision_id'))
	if revision_id is None:
		return article.head_revision
	revision = db.session.get(LearnRevision, revision_id)
	if revision is None or revision.article_id != article.id:
		abort(400)
	return revision


@learn.route('/<int:article_id>/publish', methods=['POST'])
@login_required
def publish(article_id):
	article = _publishable(article_id)
	revision = _revision_param(article)
	if revision is None:
		return _flash_back(article, 'There is nothing to publish yet.', 'danger')
	result = checks_mod.run_checks(revision.body_markdown, title=revision.title, summary=revision.summary, article=article,
		viewer=current_user)
	if result.blockers:
		return _flash_back(article, 'Fix these first: ' + '; '.join(c.title for c in result.blockers) + '.', 'danger', 'review')
	problem, note = review.publish_problem(current_user, article, revision, minor=request.form.get('minor') == '1',
		override_reason=request.form.get('override_reason'))
	if problem:
		return _flash_back(article, problem, 'danger', 'review')
	comment = (request.form.get('note') or '').strip()[:1000]
	try:
		service.publish(article, current_user, revision=revision, note=' '.join(p for p in (note, comment) if p) or None)
		db.session.commit()
	except service.LearnError as e:
		db.session.rollback()
		return _flash_back(article, str(e), 'danger')
	return _flash_back(article, f'Published revision {revision.number}. Readers see it now.')


@learn.route('/<int:article_id>/request-changes', methods=['POST'])
@login_required
def request_changes(article_id):
	article = _publishable(article_id)
	try:
		service.request_changes(article, current_user, (request.form.get('note') or '').strip()[:2000])
		db.session.commit()
	except service.LearnError as e:
		db.session.rollback()
		return _flash_back(article, str(e), 'danger', 'review')
	return _flash_back(article, 'Sent back to the authors with your note.')


@learn.route('/<int:article_id>/unpublish', methods=['POST'])
@login_required
def unpublish(article_id):
	article = _publishable(article_id)
	try:
		service.unpublish(article, current_user, note=(request.form.get('note') or '').strip()[:1000] or None)
		db.session.commit()
	except service.LearnError as e:
		db.session.rollback()
		return _flash_back(article, str(e), 'danger')
	return _flash_back(article, 'Unpublished: it is a draft again and readers can no longer open it.')


@learn.route('/<int:article_id>/archive', methods=['POST'])
@login_required
def archive(article_id):
	article = _publishable(article_id)
	try:
		service.archive(article, current_user, reason=(request.form.get('reason') or '').strip()[:1000] or None)
		db.session.commit()
	except service.LearnError as e:
		db.session.rollback()
		return _flash_back(article, str(e), 'danger')
	return _flash_back(article, 'Archived: it stays readable with an "outdated" notice, out of lists and search.')


@learn.route('/<int:article_id>/unarchive', methods=['POST'])
@login_required
def unarchive(article_id):
	article = _publishable(article_id)
	try:
		service.unarchive(article, current_user)
		db.session.commit()
	except service.LearnError as e:
		db.session.rollback()
		return _flash_back(article, str(e), 'danger')
	return _flash_back(article, 'Restored from the archive: it is published again.')


@learn.route('/<int:article_id>/delete', methods=['POST'])
@login_required
def delete(article_id):
	article = _article(article_id)
	if not perm.is_admin(current_user):
		abort(403)
	if article.published_at is not None:
		return _flash_back(article, 'Published articles are archived, not deleted.', 'danger')
	title = article.title
	article.head_revision_id = article.published_revision_id = None
	db.session.flush()
	db.session.delete(article)
	db.session.commit()
	flash(f'Deleted the draft "{title}".', 'success')
	return redirect(url_for('learn.manage'))


# ---- revisions ------------------------------------------------------------------------

@learn.route('/<int:article_id>/revisions')
@login_required
def revisions(article_id):
	article = _editable(article_id)
	all_revisions = article.revisions.all()
	by_number = {r.number: r for r in all_revisions}
	head, published = article.head_revision, article.published_revision
	to_rev = by_number.get(_int(request.args.get('to'))) or head
	default_from = published if published is not None and published.id != getattr(to_rev, 'id', None) else None
	if default_from is None and to_rev is not None:
		default_from = next((r for r in all_revisions if r.number < to_rev.number), None)
	from_rev = by_number.get(_int(request.args.get('from'))) if request.args.get('from') else default_from
	diff = diff_mod.diff_revisions(from_rev, to_rev, _category_names()) if to_rev is not None else None
	return render_template('learn/manage/_history.html', article=article, revisions=all_revisions, head=head,
		published=published, from_rev=from_rev, to_rev=to_rev, diff=diff, name_of=name_of, day=_day)


@learn.route('/<int:article_id>/revisions/<int:number>/restore', methods=['POST'])
@login_required
def restore(article_id, number):
	article = _editable(article_id)
	revision = article.revisions.filter(LearnRevision.number == number).first()
	if revision is None:
		abort(404)
	new = service.restore_revision(article, revision, current_user)
	db.session.commit()
	tail = ' It goes through review like any other change.' if article.published_revision_id else ''
	return _flash_back(article, f'Restored revision {number} as revision {new.number}.{tail}')


@learn.route('/<int:article_id>/preview')
@login_required
def preview(article_id):
	article = _editable(article_id)
	revision = article.revisions.filter(LearnRevision.number == _int(request.args.get('rev'))).first() \
		if request.args.get('rev') else article.head_revision
	if revision is None:
		abort(404)
	as_visitor = request.args.get('as') == 'visitor'
	result = renderer.render(revision.body_markdown, viewer=None if as_visitor else current_user)
	return render_template('learn/manage/preview.html', title=f'Preview: {revision.title}', article=article,
		revision=revision, result=result, as_visitor=as_visitor)


# ---- admin: editors and redirects -----------------------------------------------------

def _admin_only():
	if not perm.can_manage_learn(current_user):
		abort(403)


@learn.route('/manage/editors', methods=['GET', 'POST'])
@login_required
def editors():
	from SIMS_Portal.models import Log, User
	_admin_only()
	if request.method == 'POST':
		user = db.session.get(User, _int(request.form.get('user_id')) or 0)
		category_id = _int(request.form.get('category_id'))
		category = db.session.get(LearnCategory, category_id) if category_id else None
		if user is None or user.status != 'Active' or (category_id and category is None):
			flash('Choose an active member and a topic.', 'danger')
		else:
			service.grant_editor(user, category, granted_by=current_user)
			scope = category.name if category else 'every topic'
			db.session.add(Log(message=f'[INFO] {name_of(user)} was made a Learn editor for {scope}.', user_id=current_user.id))
			db.session.commit()
			flash(f'{name_of(user)} is now a Learn editor for {scope}.', 'success')
		return redirect(url_for('learn.editors'))
	rows = (db.session.query(LearnEditor).join(User, User.id == LearnEditor.user_id)
		.order_by(User.firstname, User.lastname, LearnEditor.category_id.nullsfirst()).all())
	members = (db.session.query(User).filter(User.status == 'Active').order_by(User.firstname, User.lastname).all())
	admins = [u for u in members if u.is_admin]
	return render_template('learn/manage/editors.html', title='Learn editors', rows=rows, members=members, admins=admins,
		categories=_categories(), name_of=name_of)


@learn.route('/manage/editors/<int:editor_id>/revoke', methods=['POST'])
@login_required
def revoke_editor(editor_id):
	from SIMS_Portal.models import Log
	_admin_only()
	row = db.session.get(LearnEditor, editor_id)
	if row is None:
		abort(404)
	scope = row.category.name if row.category else 'every topic'
	who = name_of(row.user)
	service.revoke_editor(row.user, row.category_id)
	db.session.add(Log(message=f'[INFO] {who} is no longer a Learn editor for {scope}.', user_id=current_user.id))
	db.session.commit()
	flash(f'{who} is no longer a Learn editor for {scope}.', 'success')
	return redirect(url_for('learn.editors'))


_PATH_RE = re.compile(r'^/[\w\-./%?=&+~]{1,490}$')


@learn.route('/manage/redirects', methods=['GET', 'POST'])
@login_required
def redirects():
	_admin_only()
	if request.method == 'POST':
		from_path = (request.form.get('from_path') or '').strip()
		target = (request.form.get('target') or '').strip()
		article = service.find_article(target.removeprefix('/learn/').strip('/')) if target else None
		problem = None
		if not _PATH_RE.match(from_path) or '..' in from_path:
			problem = 'The old address must be a path starting with / (for example /learn/old-name).'
		elif db.session.query(LearnRedirect.id).filter(LearnRedirect.from_path == from_path).first():
			problem = 'That old address already redirects somewhere.'
		elif from_path.startswith('/learn/') and db.session.query(LearnArticle.id).filter(
				LearnArticle.slug == from_path[len('/learn/'):].strip('/')).first():
			problem = 'An article lives at that address.'
		elif article is None and not re.match(r'^(https://|/(?!/))', target):
			problem = 'Point it at an article (its address or slug), a path on this site or an https:// address.'
		if problem:
			flash(problem, 'danger')
		else:
			db.session.add(LearnRedirect(from_path=from_path, article_id=getattr(article, 'id', None),
				to_url=None if article is not None else target, source='manual'))
			db.session.commit()
			flash(f'{from_path} now redirects.', 'success')
		return redirect(url_for('learn.redirects'))
	q = (request.args.get('q') or '').strip()[:100]
	query = db.session.query(LearnRedirect)
	if q:
		query = query.filter(LearnRedirect.from_path.ilike(f'%{q}%'))
	rows = query.order_by(LearnRedirect.hits.desc(), LearnRedirect.from_path).limit(500).all()
	return render_template('learn/manage/redirects.html', title='Learn redirects', rows=rows, q=q,
		total=db.session.query(func.count(LearnRedirect.id)).scalar())


@learn.route('/manage/redirects/<int:redirect_id>/delete', methods=['POST'])
@login_required
def delete_redirect(redirect_id):
	_admin_only()
	row = db.session.get(LearnRedirect, redirect_id)
	if row is None:
		abort(404)
	db.session.delete(row)
	db.session.commit()
	flash(f'Removed the redirect from {row.from_path}.', 'success')
	return redirect(url_for('learn.redirects'))


def status_badges(article, pending=None):
	"""(label, tone, icon) badges for an article's state, for lists and the editor."""
	pending = pending_review(article) if pending is None else pending
	out = []
	if article.status == 'published':
		out.append(('Published', 'success', 'check'))
		if article.has_unpublished_changes:
			out.append(('Changes in review', 'warning', 'clock') if pending else ('Unpublished changes', 'warning', 'edit'))
	elif article.status == 'in_review':
		out.append(('In review', 'warning', 'clock'))
	elif article.status == 'archived':
		out.append(('Archived', 'removed', None))
	else:
		out.append(('Draft', 'neutral', 'edit'))
	return out


@learn.app_template_global('learn_status_badges')
def _status_badges_global(article, pending=None):
	return status_badges(article, pending)

