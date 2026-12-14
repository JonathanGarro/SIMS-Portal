"""The Learn article lifecycle: create, save (every save is a revision), slugs and redirects,
review and publishing. Views and the importer call these; nothing here reads the request
or checks permissions (callers do, with SIMS_Portal.permissions), and nothing commits:
the caller commits once the whole action has worked.

    article = create_article(user, 'Joining P-codes in QGIS', body_markdown=md, summary=..., category=cat)
    save_revision(article, user, body_markdown=new_md, note='Fixed step 3')
    submit_for_review(article, user, note='Ready')
    publish(article, editor)          # readers now see the head revision
    change_slug(article, 'pcodes-in-qgis', editor)   # the old address 301s here
"""
from datetime import datetime

from sqlalchemy import func

from SIMS_Portal import db
from SIMS_Portal.learn import render as renderer
from SIMS_Portal.learn.models import (
	ARTICLE_TYPES, SLUG_MAX, VISIBILITIES, LearnArticle, LearnArticleAuthor, LearnCategory, LearnEditor, LearnRedirect,
	LearnReviewEvent, LearnRevision, LearnTag,
)

# first path segments under /learn that belong to pages, never to an article
RESERVED_SLUGS = frozenset({
	'manage', 'new', 'search', 'category', 'topic', 'tag', 'paths', 'path', 'media', 'p', 'render', 'paste', 'refs',
	'sitemap.xml', 'feed.xml', 'feed', 'sitemap', 'editors', 'redirects', 'help', 'api', 'static', 'import',
})


class LearnError(ValueError):
	"""An action that can't be done as asked; the message is for the member."""


class RevisionConflict(LearnError):
	"""Someone saved since the revision this edit started from (show a three-way view)."""

	def __init__(self, head):
		super().__init__('This article was changed since you opened it.')
		self.head = head


def utcnow():
	return datetime.utcnow()


# ---- slugs -----------------------------------------------------------------------------

def slugify(text):
	return renderer.slugify(text, SLUG_MAX)


def is_valid_slug(slug):
	return bool(slug) and len(slug) <= SLUG_MAX and slugify(slug) == slug and slug not in RESERVED_SLUGS


def _slug_taken(slug, exclude_id=None):
	q = db.session.query(LearnArticle.id).filter(LearnArticle.slug == slug)
	if exclude_id is not None:
		q = q.filter(LearnArticle.id != exclude_id)
	if q.first() is not None:
		return True
	# an old address of another article is taken too (it would stop redirecting)
	r = db.session.query(LearnRedirect.article_id).filter(LearnRedirect.from_path == article_path(slug)).first()
	return r is not None and r[0] != exclude_id


def unique_slug(text, exclude_id=None):
	"""A free slug from a title: 'qgis-basics', then 'qgis-basics-2', ..."""
	base = slugify(text) or 'article'
	if base in RESERVED_SLUGS:
		base = f'{base}-guide'
	slug, n = base, 2
	while _slug_taken(slug, exclude_id):
		suffix = f'-{n}'
		slug, n = base[:SLUG_MAX - len(suffix)].rstrip('-') + suffix, n + 1
	return slug


def article_path(slug):
	return f'/learn/{slug}'


# ---- lookups ---------------------------------------------------------------------------

def find_article(slug):
	"""The article at this slug, following old-slug redirects (None if there is none)."""
	article = db.session.query(LearnArticle).filter(LearnArticle.slug == slug).first()
	if article is not None:
		return article
	redirect = db.session.query(LearnRedirect).filter(LearnRedirect.from_path == article_path(slug)).first()
	return redirect.article if redirect is not None else None


def lookup_redirect(path, count_hit=True):
	"""The LearnRedirect for an old path ('/learn/old-slug'), counting the hit."""
	redirect = db.session.query(LearnRedirect).filter(LearnRedirect.from_path == path).first()
	if redirect is not None and count_hit:
		redirect.hits = (redirect.hits or 0) + 1
		redirect.last_hit_at = utcnow()
	return redirect


def readable_articles_query(viewer=None):
	"""Published articles this viewer may read, newest first (lists, search, feeds)."""
	from SIMS_Portal.permissions import is_signed_in
	q = db.session.query(LearnArticle).filter(LearnArticle.status == 'published',
		LearnArticle.published_revision_id.isnot(None))
	if not is_signed_in(viewer):
		q = q.filter(LearnArticle.visibility == 'public')
	return q.order_by(LearnArticle.last_published_at.desc().nullslast(), LearnArticle.id.desc())


def search_query(q, viewer=None):
	"""Readable articles matching a web-style query ("quoted phrase", -exclude), best first."""
	tsquery = func.websearch_to_tsquery('english', q)
	return (readable_articles_query(viewer).filter(LearnArticle.search_vector.op('@@')(tsquery))
		.order_by(None).order_by(func.ts_rank_cd(LearnArticle.search_vector, tsquery).desc(), LearnArticle.id.desc()))


# ---- creating and saving ---------------------------------------------------------------

def _meta(article):
	return {
		'slug': article.slug, 'category_id': article.category_id, 'visibility': article.visibility,
		'article_type': article.article_type, 'tags': [t.slug for t in article.tags],
	}


def _apply_render(article, title, summary, body_markdown):
	"""Copy a revision's content onto the article row and refresh the render cache."""
	result = renderer.render(body_markdown, resolve=False)
	article.title = title
	article.summary = summary
	article.body_markdown = body_markdown or ''
	article.rendered_html = result.stored_html
	article.toc = result.toc
	article.body_text = result.text
	article.word_count = result.word_count
	article.reading_minutes = result.reading_minutes
	article.renderer_version = renderer.RENDERER_VERSION
	return result


def _check_choice(value, allowed, what):
	if value not in allowed:
		raise LearnError(f'Unknown {what}: {value!r}.')


def create_article(user, title, body_markdown='', summary=None, category=None, slug=None, article_type='guide',
		visibility='public', language='en', note=None, kind='create', authors=None, legacy_wp_id=None, legacy_url=None):
	"""A new draft with its first revision. The creator is its first author unless
	``authors`` is given (see set_authors)."""
	title = (title or '').strip()
	if not title:
		raise LearnError('An article needs a title.')
	_check_choice(article_type, ARTICLE_TYPES, 'article type')
	_check_choice(visibility, VISIBILITIES, 'visibility')
	if slug is not None:
		slug = slugify(slug)
		if not is_valid_slug(slug) or _slug_taken(slug):
			raise LearnError(f'The address "{slug}" is not available.')
	article = LearnArticle(
		slug=slug or unique_slug(title), title=title, summary=summary, body_markdown=body_markdown or '',
		category_id=getattr(category, 'id', category), article_type=article_type, visibility=visibility,
		language=language, status='draft', created_by_id=getattr(user, 'id', None), legacy_wp_id=legacy_wp_id,
		legacy_url=legacy_url, toc=[],
	)
	db.session.add(article)
	db.session.flush()
	set_authors(article, authors if authors is not None else ([user] if user is not None else []))
	save_revision(article, user, title=title, summary=summary, body_markdown=body_markdown, note=note, kind=kind,
		force=True)
	return article


def save_revision(article, user, title=None, summary=None, body_markdown=None, note=None, kind='save',
		base_revision_id=None, force=False):
	"""Save an edit as a new revision (the head). Fields left as None keep the head's value.
	Returns the new revision, or the head unchanged when nothing changed (unless force).

	``base_revision_id`` is the head the editor started from: if someone saved since, this
	raises RevisionConflict instead of overwriting their work. Readers keep seeing the
	published revision until publish() is called again."""
	head = article.head_revision
	if base_revision_id is not None and head is not None and head.id != base_revision_id:
		raise RevisionConflict(head)
	title = (title if title is not None else (head.title if head else article.title) or '').strip()
	if not title:
		raise LearnError('An article needs a title.')
	summary = summary if summary is not None else (head.summary if head else article.summary)
	body = body_markdown if body_markdown is not None else (head.body_markdown if head else article.body_markdown)
	body = body or ''
	sha = renderer.body_sha256(body)
	if (not force and head is not None and head.body_sha256 == sha and head.title == title
			and (head.summary or '') == (summary or '') and head.meta == _meta(article)):
		return head
	number = (db.session.query(func.max(LearnRevision.number)).filter(LearnRevision.article_id == article.id).scalar() or 0) + 1
	revision = LearnRevision(
		article_id=article.id, number=number, title=title, summary=summary, body_markdown=body, body_sha256=sha,
		meta=_meta(article), kind=kind, note=note, base_revision_id=head.id if head else None,
		author_id=getattr(user, 'id', None),
	)
	db.session.add(revision)
	db.session.flush()
	article.head_revision = revision
	article.head_revision_id = revision.id
	if article.published_revision_id is None:
		_apply_render(article, title, summary, body)
	article.updated_at = utcnow()
	return revision


def restore_revision(article, revision, user, note=None):
	"""Make an old revision the head again, as a new 'restore' revision (history is never rewritten)."""
	if revision.article_id != article.id:
		raise LearnError('That revision belongs to another article.')
	new = save_revision(article, user, title=revision.title, summary=revision.summary,
		body_markdown=revision.body_markdown, note=note or f'Restored revision {revision.number}', kind='restore', force=True)
	log_event(article, 'restored', user, revision=new, note=note)
	return new


def update_details(article, user, category=None, visibility=None, article_type=None):
	"""Change topic, visibility or type (applies at once; logged with the next revision's meta)."""
	if category is not None:
		article.category_id = getattr(category, 'id', category) or None
	if visibility is not None:
		_check_choice(visibility, VISIBILITIES, 'visibility')
		article.visibility = visibility
	if article_type is not None:
		_check_choice(article_type, ARTICLE_TYPES, 'article type')
		article.article_type = article_type
	article.updated_at = utcnow()


def set_authors(article, authors):
	"""Credit authors in order. Each item is a User, or a display name (str) for someone
	without an account (imported authors), or a (user_or_None, display_name, role) tuple."""
	from SIMS_Portal.models import User
	article.authors.clear()
	db.session.flush()
	for position, item in enumerate(authors):
		role = 'author'
		if isinstance(item, tuple):
			user, name, role = (tuple(item) + ('author',))[:3]
		elif isinstance(item, User):
			user, name = item, None
		else:
			user, name = None, str(item)
		name = name or (f'{user.firstname} {user.lastname}'.strip() if user is not None else '')
		if not name:
			continue
		article.authors.append(LearnArticleAuthor(position=position, user_id=getattr(user, 'id', None),
			display_name=name, role=role or 'author'))
	db.session.flush()


def get_or_create_tag(name):
	slug = slugify(name)
	if not slug:
		raise LearnError(f'"{name}" is not a usable tag.')
	tag = db.session.query(LearnTag).filter(LearnTag.slug == slug).first()
	if tag is None:
		tag = LearnTag(slug=slug, name=name.strip()[:80])
		db.session.add(tag)
		db.session.flush()
	return tag


def set_tags(article, names):
	"""Replace the article's tags (creating missing ones; the editor UI decides who may)."""
	tags, seen = [], set()
	for name in names:
		tag = name if isinstance(name, LearnTag) else get_or_create_tag(name)
		if tag.id not in seen:
			seen.add(tag.id)
			tags.append(tag)
	article.tags = tags


def get_or_create_category(name, slug=None, description=None, icon=None, position=0):
	slug = slugify(slug or name)
	category = db.session.query(LearnCategory).filter(LearnCategory.slug == slug).first()
	if category is None:
		category = LearnCategory(slug=slug, name=name, description=description, icon=icon, position=position)
		db.session.add(category)
		db.session.flush()
	return category


def grant_editor(user, category=None, granted_by=None):
	"""Make a member a Learn editor, for every topic (category None) or one."""
	category_id = getattr(category, 'id', category)
	existing = db.session.query(LearnEditor).filter(LearnEditor.user_id == user.id,
		LearnEditor.category_id.is_(None) if category_id is None else LearnEditor.category_id == category_id).first()
	if existing is not None:
		return existing
	row = LearnEditor(user_id=user.id, category_id=category_id, created_by_id=getattr(granted_by, 'id', None))
	db.session.add(row)
	db.session.flush()
	return row


def revoke_editor(user, category=None):
	category_id = getattr(category, 'id', category)
	q = db.session.query(LearnEditor).filter(LearnEditor.user_id == user.id)
	q = q.filter(LearnEditor.category_id.is_(None) if category_id is None else LearnEditor.category_id == category_id)
	q.delete(synchronize_session=False)


# ---- slugs after publishing ------------------------------------------------------------

def change_slug(article, new_slug, user):
	"""Move an article to a new address. Once it has been published the old address keeps
	working: a redirect row sends it (and any older ones) to the new slug."""
	new_slug = slugify(new_slug)
	if new_slug == article.slug:
		return article
	if not is_valid_slug(new_slug) or _slug_taken(new_slug, exclude_id=article.id):
		raise LearnError(f'The address "{new_slug}" is not available.')
	old_slug = article.slug
	# reclaiming one of its own old addresses: that redirect goes away
	db.session.query(LearnRedirect).filter(LearnRedirect.from_path == article_path(new_slug),
		LearnRedirect.article_id == article.id).delete(synchronize_session=False)
	if article.published_at is not None:
		db.session.add(LearnRedirect(from_path=article_path(old_slug), article_id=article.id, source='slug_change'))
	article.slug = new_slug
	article.updated_at = utcnow()
	db.session.flush()
	log_event(article, 'slug_changed', user, note=f'{old_slug} -> {new_slug}')
	return article


# ---- workflow --------------------------------------------------------------------------

def log_event(article, action, user, revision=None, note=None):
	event = LearnReviewEvent(article_id=article.id, revision_id=getattr(revision, 'id', revision),
		action=action, actor_id=getattr(user, 'id', None), note=note)
	db.session.add(event)
	return event


def submit_for_review(article, user, note=None):
	"""Ask the editors to review the head revision."""
	if article.status == 'archived':
		raise LearnError('Archived articles can\'t be sent for review; restore it first.')
	if article.status != 'published':
		article.status = 'in_review'
	log_event(article, 'submitted', user, revision=article.head_revision_id, note=note)
	return article


def request_changes(article, user, note):
	"""Send a draft back to its authors with a note (required)."""
	if not (note or '').strip():
		raise LearnError('Say what needs to change.')
	if article.status == 'in_review':
		article.status = 'draft'
	log_event(article, 'changes_requested', user, revision=article.head_revision_id, note=note)
	return article


def publish(article, user, revision=None, note=None, now=None):
	"""Make a revision (default: the head) what readers see."""
	revision = revision or article.head_revision
	if revision is None:
		raise LearnError('There is nothing to publish yet.')
	if revision.article_id != article.id:
		raise LearnError('That revision belongs to another article.')
	now = now or utcnow()
	article.published_revision = revision
	article.published_revision_id = revision.id
	_apply_render(article, revision.title, revision.summary, revision.body_markdown)
	article.status = 'published'
	article.published_at = article.published_at or now
	article.last_published_at = now
	article.archived_at = None
	article.archived_reason = None
	log_event(article, 'published', user, revision=revision, note=note)
	return article


def unpublish(article, user, note=None):
	"""Take an article off the site; it goes back to draft with all its revisions."""
	if article.status not in ('published', 'archived'):
		raise LearnError('Only published articles can be unpublished.')
	article.status = 'draft'
	log_event(article, 'unpublished', user, revision=article.published_revision_id, note=note)
	return article


def archive(article, user, reason=None, now=None):
	"""Keep an article readable at its address, marked outdated and left out of lists and search."""
	if article.published_revision_id is None:
		raise LearnError('Only articles that have been published can be archived; delete a draft instead.')
	article.status = 'archived'
	article.archived_at = now or utcnow()
	article.archived_reason = reason
	log_event(article, 'archived', user, note=reason)
	return article


def unarchive(article, user):
	if article.status != 'archived':
		raise LearnError('This article is not archived.')
	article.status = 'published'
	article.archived_at = None
	article.archived_reason = None
	log_event(article, 'unarchived', user)
	return article


def rerender_all(only_stale=True):
	"""Rebuild the render cache of every article (after RENDERER_VERSION changes). Returns a count."""
	q = db.session.query(LearnArticle)
	if only_stale:
		q = q.filter(LearnArticle.renderer_version < renderer.RENDERER_VERSION)
	n = 0
	for article in q:
		source = article.published_revision or article.head_revision
		if source is not None:
			_apply_render(article, source.title, source.summary, source.body_markdown)
		else:
			_apply_render(article, article.title, article.summary, article.body_markdown)
		n += 1
	return n
