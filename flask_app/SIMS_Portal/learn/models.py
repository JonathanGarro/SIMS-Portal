"""Learn: the article system that replaces learn-sims.org (docs/v2/learn/, 05-build-notes.md).

Imported at the end of SIMS_Portal/models.py, so the tables are registered with the rest.
The lifecycle (saving, slugs, review, publishing) lives in service.py; the Markdown
renderer in render.py; access rules in SIMS_Portal/permissions.py (the "learn" section).

How content flows:

* Every save writes an immutable ``LearnRevision`` (full Markdown snapshot) and moves
  ``LearnArticle.head_revision_id`` to it.
* ``published_revision_id`` is what readers see. The article row carries a denormalised
  copy of that revision (title, summary, body_markdown) plus its render cache
  (rendered_html, toc, body_text, word_count, reading_minutes) for lists, search and the
  article page. Before the first publish the copy follows the head revision instead, so
  drafts show their latest title in lists. Editing a published article therefore never
  changes what readers see until it is published again.
* ``search_vector`` is a generated tsvector over title (A), summary (B) and body_text (C),
  with a GIN index. Query it with ``websearch_to_tsquery('english', q)``.

Phase 2 agents: add your own models at the end of this file, in your marked section, and
your schema changes in your reserved migration (see 05-build-notes.md).
"""
from sqlalchemy import Computed, false
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.sql import func

from SIMS_Portal import db

STATUSES = ('draft', 'in_review', 'published', 'archived')
STATUS_LABELS = {'draft': 'Draft', 'in_review': 'In review', 'published': 'Published', 'archived': 'Archived'}
# readers see published and archived articles (archived ones with an "outdated" banner)
READABLE_STATUSES = ('published', 'archived')
VISIBILITIES = ('public', 'members')
ARTICLE_TYPES = ('guide', 'tutorial', 'reference', 'checklist')
ARTICLE_TYPE_LABELS = {'guide': 'Guide', 'tutorial': 'Tutorial', 'reference': 'Reference', 'checklist': 'Checklist'}
REVISION_KINDS = ('create', 'save', 'restore', 'import', 'minor')
AUTHOR_ROLES = ('author', 'contributor')
REVIEW_ACTIONS = ('submitted', 'changes_requested', 'published', 'unpublished', 'archived', 'unarchived',
	'slug_changed', 'restored')
REDIRECT_SOURCES = ('slug_change', 'wordpress', 'manual')
MEDIA_KINDS = ('image', 'file')
SLUG_MAX = 80

_SEARCH_EXPRESSION = (
	"setweight(to_tsvector('english'::regconfig, coalesce(title, '')), 'A') || "
	"setweight(to_tsvector('english'::regconfig, coalesce(summary, '')), 'B') || "
	"setweight(to_tsvector('english'::regconfig, coalesce(body_text, '')), 'C')"
)


def _in(column, values):
	return f"{column} IN ({', '.join(repr(v) for v in values)})"


learn_article_tag = db.Table(
	'learn_article_tag',
	db.Column('article_id', db.Integer, db.ForeignKey('learn_article.id', ondelete='CASCADE'), primary_key=True),
	db.Column('tag_id', db.Integer, db.ForeignKey('learn_tag.id', ondelete='CASCADE'), primary_key=True, index=True),
)


class LearnCategory(db.Model):
	"""A topic ("Topic" in the UI): exactly one per article, managed by admins. Not in URLs."""
	__tablename__ = 'learn_category'

	id = db.Column(db.Integer, primary_key=True)
	slug = db.Column(db.String(SLUG_MAX), nullable=False, unique=True)
	name = db.Column(db.String(120), nullable=False)
	description = db.Column(db.Text)
	icon = db.Column(db.String(40))  # an i-* name from templates/v2/icons.html
	position = db.Column(db.Integer, nullable=False, server_default='0', default=0)
	review_interval_months = db.Column(db.Integer, nullable=False, server_default='12', default=12)
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())

	def __repr__(self):
		return f"LearnCategory({self.id}, {self.slug})"


class LearnTag(db.Model):
	"""A tag (QGIS, Kobo, P-codes...). Members pick existing ones; editors create and merge."""
	__tablename__ = 'learn_tag'

	id = db.Column(db.Integer, primary_key=True)
	slug = db.Column(db.String(SLUG_MAX), nullable=False, unique=True)
	name = db.Column(db.String(80), nullable=False)
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())

	def __repr__(self):
		return f"LearnTag({self.id}, {self.slug})"


class LearnArticle(db.Model):
	"""One article at /learn/<slug>."""
	__tablename__ = 'learn_article'
	__table_args__ = (
		db.CheckConstraint(_in('status', STATUSES), name='ck_learn_article_status'),
		db.CheckConstraint(_in('visibility', VISIBILITIES), name='ck_learn_article_visibility'),
		db.CheckConstraint(_in('article_type', ARTICLE_TYPES), name='ck_learn_article_type'),
		db.Index('ix_learn_article_status_published', 'status', 'published_at'),
		db.Index('ix_learn_article_search', 'search_vector', postgresql_using='gin'),
	)

	id = db.Column(db.Integer, primary_key=True)
	slug = db.Column(db.String(SLUG_MAX), nullable=False, unique=True)
	status = db.Column(db.String(12), nullable=False, server_default='draft', default='draft')
	visibility = db.Column(db.String(8), nullable=False, server_default='public', default='public')
	article_type = db.Column(db.String(12), nullable=False, server_default='guide', default='guide')
	category_id = db.Column(db.Integer, db.ForeignKey('learn_category.id', ondelete='SET NULL'), index=True)
	language = db.Column(db.String(8), nullable=False, server_default='en', default='en')

	head_revision_id = db.Column(db.Integer, db.ForeignKey('learn_revision.id', ondelete='SET NULL', use_alter=True,
		name='fk_learn_article_head_revision'))
	published_revision_id = db.Column(db.Integer, db.ForeignKey('learn_revision.id', ondelete='SET NULL', use_alter=True,
		name='fk_learn_article_published_revision'))

	# denormalised from the published revision (from the head one until the first publish)
	title = db.Column(db.String(200), nullable=False)
	summary = db.Column(db.Text)
	body_markdown = db.Column(db.Text, nullable=False, server_default='', default='')
	# render cache (render.render(...).stored_html); finalise per viewer with render.finalize
	rendered_html = db.Column(db.Text)
	toc = db.Column(JSONB, nullable=False, server_default=db.text("'[]'::jsonb"), default=list)
	body_text = db.Column(db.Text)
	word_count = db.Column(db.Integer, nullable=False, server_default='0', default=0)
	reading_minutes = db.Column(db.Integer, nullable=False, server_default='1', default=1)
	renderer_version = db.Column(db.Integer, nullable=False, server_default='0', default=0)
	search_vector = db.Column(TSVECTOR, Computed(_SEARCH_EXPRESSION, persisted=True))

	# lifecycle (UTC)
	published_at = db.Column(db.DateTime)  # first publish; stays set when unpublished
	last_published_at = db.Column(db.DateTime)
	archived_at = db.Column(db.DateTime)
	archived_reason = db.Column(db.Text)
	created_by_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())
	updated_at = db.Column(db.DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

	# WordPress import (idempotency and the old-URL map)
	legacy_wp_id = db.Column(db.Integer, unique=True)
	legacy_url = db.Column(db.Text)

	category = db.relationship('LearnCategory', backref=db.backref('articles', lazy='dynamic'))
	created_by = db.relationship('User', foreign_keys=[created_by_id])
	head_revision = db.relationship('LearnRevision', foreign_keys=[head_revision_id], post_update=True)
	published_revision = db.relationship('LearnRevision', foreign_keys=[published_revision_id], post_update=True)
	tags = db.relationship('LearnTag', secondary=learn_article_tag, order_by='LearnTag.name',
		backref=db.backref('articles', lazy='dynamic'))
	authors = db.relationship('LearnArticleAuthor', order_by='LearnArticleAuthor.position',
		cascade='all, delete-orphan', back_populates='article')

	@property
	def is_published(self):
		return self.status == 'published'

	@property
	def is_readable(self):
		"""Published or archived: has a public URL (subject to visibility)."""
		return self.status in READABLE_STATUSES and self.published_revision_id is not None

	@property
	def has_unpublished_changes(self):
		return self.published_revision_id is not None and self.head_revision_id != self.published_revision_id

	@property
	def status_label(self):
		return STATUS_LABELS.get(self.status, self.status)

	@property
	def type_label(self):
		return ARTICLE_TYPE_LABELS.get(self.article_type, self.article_type)

	def __repr__(self):
		return f"LearnArticle({self.id}, {self.slug}, {self.status})"


class LearnRevision(db.Model):
	"""An immutable snapshot, written on every save. Restoring writes a new one (kind 'restore')."""
	__tablename__ = 'learn_revision'
	__table_args__ = (
		db.UniqueConstraint('article_id', 'number', name='uq_learn_revision_number'),
		db.CheckConstraint(_in('kind', REVISION_KINDS), name='ck_learn_revision_kind'),
	)

	id = db.Column(db.Integer, primary_key=True)
	article_id = db.Column(db.Integer, db.ForeignKey('learn_article.id', ondelete='CASCADE'), nullable=False)
	number = db.Column(db.Integer, nullable=False)  # 1, 2, 3... per article
	title = db.Column(db.String(200), nullable=False)
	summary = db.Column(db.Text)
	body_markdown = db.Column(db.Text, nullable=False, server_default='', default='')
	body_sha256 = db.Column(db.String(64), nullable=False)
	# metadata at the time (slug, category, tags, visibility, type), for diffs
	meta = db.Column(JSONB, nullable=False, server_default=db.text("'{}'::jsonb"), default=dict)
	kind = db.Column(db.String(10), nullable=False, server_default='save', default='save')
	note = db.Column(db.Text)  # change summary
	base_revision_id = db.Column(db.Integer, db.ForeignKey('learn_revision.id', ondelete='SET NULL'))
	author_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())

	article = db.relationship('LearnArticle', foreign_keys=[article_id],
		backref=db.backref('revisions', lazy='dynamic', order_by='LearnRevision.number.desc()',
			cascade='all, delete-orphan', passive_deletes=True))
	author = db.relationship('User', foreign_keys=[author_id])

	def __repr__(self):
		return f"LearnRevision({self.article_id}#{self.number}, {self.kind})"


class LearnArticleAuthor(db.Model):
	"""A credited author, in order. user_id is NULL for imported authors without an account;
	display_name is a snapshot, so a removed member's articles stay credited by name."""
	__tablename__ = 'learn_article_author'
	__table_args__ = (
		db.UniqueConstraint('article_id', 'position', name='uq_learn_article_author_position'),
		db.CheckConstraint(_in('role', AUTHOR_ROLES), name='ck_learn_article_author_role'),
	)

	id = db.Column(db.Integer, primary_key=True)
	article_id = db.Column(db.Integer, db.ForeignKey('learn_article.id', ondelete='CASCADE'), nullable=False)
	position = db.Column(db.Integer, nullable=False, server_default='0', default=0)
	user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'), index=True)
	display_name = db.Column(db.String(200), nullable=False)
	role = db.Column(db.String(12), nullable=False, server_default='author', default='author')

	article = db.relationship('LearnArticle', back_populates='authors')
	user = db.relationship('User', foreign_keys=[user_id])

	def __repr__(self):
		return f"LearnArticleAuthor({self.article_id}, {self.position}, {self.display_name})"


class LearnEditor(db.Model):
	"""The learn-editor role: reviews and publishes articles. category_id NULL = every topic.
	Data-derived like RegionalFocalPoint (there is no role table); admins are always editors."""
	__tablename__ = 'learn_editor'
	__table_args__ = (db.UniqueConstraint('user_id', 'category_id', name='uq_learn_editor'),)

	id = db.Column(db.Integer, primary_key=True)
	user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), nullable=False, index=True)
	category_id = db.Column(db.Integer, db.ForeignKey('learn_category.id', ondelete='CASCADE'))
	created_by_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())

	user = db.relationship('User', foreign_keys=[user_id])
	category = db.relationship('LearnCategory')

	def __repr__(self):
		return f"LearnEditor(user {self.user_id}, category {self.category_id})"


class LearnReviewEvent(db.Model):
	"""One step in an article's workflow (submitted, published, archived...), like ProductReviewEvent."""
	__tablename__ = 'learn_review_event'
	__table_args__ = (
		db.Index('ix_learn_review_event_article', 'article_id', 'created_at'),
		db.CheckConstraint(_in('action', REVIEW_ACTIONS), name='ck_learn_review_event_action'),
	)

	id = db.Column(db.Integer, primary_key=True)
	article_id = db.Column(db.Integer, db.ForeignKey('learn_article.id', ondelete='CASCADE'), nullable=False)
	revision_id = db.Column(db.Integer, db.ForeignKey('learn_revision.id', ondelete='SET NULL'))
	action = db.Column(db.String(20), nullable=False)
	actor_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))
	note = db.Column(db.Text)
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())

	article = db.relationship('LearnArticle', backref=db.backref('events', lazy='dynamic',
		order_by='LearnReviewEvent.created_at.desc()', cascade='all, delete-orphan', passive_deletes=True))
	actor = db.relationship('User', foreign_keys=[actor_id])


class LearnRedirect(db.Model):
	"""An old address that now lives elsewhere: '/learn/<old-slug>' after a slug change, or a
	WordPress permalink ('/<category>/<slug>/') kept for the learn-sims.org redirect map."""
	__tablename__ = 'learn_redirect'
	__table_args__ = (db.CheckConstraint(_in('source', REDIRECT_SOURCES), name='ck_learn_redirect_source'),)

	id = db.Column(db.Integer, primary_key=True)
	from_path = db.Column(db.String(500), nullable=False, unique=True)
	article_id = db.Column(db.Integer, db.ForeignKey('learn_article.id', ondelete='CASCADE'), index=True)
	to_url = db.Column(db.Text)  # when it doesn't point at an article
	status_code = db.Column(db.SmallInteger, nullable=False, server_default='301', default=301)
	hits = db.Column(db.Integer, nullable=False, server_default='0', default=0)
	last_hit_at = db.Column(db.DateTime)
	source = db.Column(db.String(12), nullable=False, server_default='slug_change', default='slug_change')
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())

	article = db.relationship('LearnArticle', backref=db.backref('redirects', lazy='dynamic',
		cascade='all, delete-orphan', passive_deletes=True))

	def __repr__(self):
		return f"LearnRedirect({self.from_path} -> {self.article_id or self.to_url})"


class LearnMedia(db.Model):
	"""An uploaded image or file, referenced from Markdown as learn-media:<id> and served at
	/learn/media/<id>. Stored through SIMS_Portal.storage under learn/media/... keys."""
	__tablename__ = 'learn_media'
	__table_args__ = (db.CheckConstraint(_in('kind', MEDIA_KINDS), name='ck_learn_media_kind'),)

	id = db.Column(db.Integer, primary_key=True)
	storage_key = db.Column(db.String(500), nullable=False)
	kind = db.Column(db.String(8), nullable=False, server_default='image', default='image')
	filename = db.Column(db.String(255), nullable=False)
	content_type = db.Column(db.String(120))
	size_bytes = db.Column(db.BigInteger)
	width = db.Column(db.Integer)
	height = db.Column(db.Integer)
	variants = db.Column(JSONB, nullable=False, server_default=db.text("'{}'::jsonb"), default=dict)  # {"w800": key}
	sha256 = db.Column(db.String(64), index=True)
	default_alt = db.Column(db.Text)
	caption = db.Column(db.Text)
	legacy_url = db.Column(db.Text)  # the wp-content/uploads address it was imported from
	uploaded_by_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())

	uploaded_by = db.relationship('User', foreign_keys=[uploaded_by_id])

	def __repr__(self):
		return f"LearnMedia({self.id}, {self.filename})"


class LearnPath(db.Model):
	"""A learning path: an ordered series of articles ("GIS: from zero to basemap")."""
	__tablename__ = 'learn_path'
	__table_args__ = (db.CheckConstraint("status IN ('draft', 'published')", name='ck_learn_path_status'),)

	id = db.Column(db.Integer, primary_key=True)
	slug = db.Column(db.String(SLUG_MAX), nullable=False, unique=True)
	title = db.Column(db.String(200), nullable=False)
	summary = db.Column(db.Text)
	status = db.Column(db.String(12), nullable=False, server_default='draft', default='draft')
	position = db.Column(db.Integer, nullable=False, server_default='0', default=0)
	created_by_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())
	updated_at = db.Column(db.DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

	items = db.relationship('LearnPathItem', order_by='LearnPathItem.position', cascade='all, delete-orphan',
		back_populates='path')


class LearnPathItem(db.Model):
	__tablename__ = 'learn_path_item'
	__table_args__ = (db.UniqueConstraint('path_id', 'position', name='uq_learn_path_item_position'),)

	id = db.Column(db.Integer, primary_key=True)
	path_id = db.Column(db.Integer, db.ForeignKey('learn_path.id', ondelete='CASCADE'), nullable=False)
	position = db.Column(db.Integer, nullable=False)
	article_id = db.Column(db.Integer, db.ForeignKey('learn_article.id', ondelete='CASCADE'), nullable=False, index=True)
	section_label = db.Column(db.String(120))
	optional = db.Column(db.Boolean, nullable=False, server_default=false(), default=False)

	path = db.relationship('LearnPath', back_populates='items')
	article = db.relationship('LearnArticle')


# ---- phase 2: reader agent models (learn/public.py) ------------------------------
# Schema changes go in migrations/versions/n2b4d6f8a0c1_learn_reader.py.

class LearnFeedback(db.Model):
	"""One answer to "Did this guide help?" at the end of an article. Visitors may answer
	(rate-limited, honeypot); user_id is set for members. The comment is optional and goes
	to the article's authors and editors only, never shown on the page."""
	__tablename__ = 'learn_feedback'
	__table_args__ = (db.Index('ix_learn_feedback_article', 'article_id', 'created_at'),)

	id = db.Column(db.Integer, primary_key=True)
	article_id = db.Column(db.Integer, db.ForeignKey('learn_article.id', ondelete='CASCADE'), nullable=False)
	# the revision readers saw when they answered
	revision_id = db.Column(db.Integer, db.ForeignKey('learn_revision.id', ondelete='SET NULL'))
	helpful = db.Column(db.Boolean, nullable=False)
	comment = db.Column(db.Text)
	user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='SET NULL'))
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())

	article = db.relationship('LearnArticle', backref=db.backref('feedback', lazy='dynamic',
		cascade='all, delete-orphan', passive_deletes=True))

	def __repr__(self):
		return f"LearnFeedback({self.article_id}, {'yes' if self.helpful else 'no'})"


# ---- phase 2: editor agent models (learn/manage.py) ------------------------------
# Schema in migrations/versions/n3c5e7a9b1d2_learn_editor.py.

class LearnAutosave(db.Model):
	"""The editor's rolling unsaved copy: one row per member per article, upserted every few
	seconds while typing. Not a revision; an explicit Save writes the revision and clears it.
	Also tells others "L. Demo is also editing" (a row saved in the last two minutes)."""
	__tablename__ = 'learn_autosave'

	article_id = db.Column(db.Integer, db.ForeignKey('learn_article.id', ondelete='CASCADE'), primary_key=True)
	user_id = db.Column(db.Integer, db.ForeignKey('user.id', ondelete='CASCADE'), primary_key=True)
	title = db.Column(db.String(200))
	summary = db.Column(db.Text)
	body_markdown = db.Column(db.Text, nullable=False, server_default='', default='')
	base_revision_id = db.Column(db.Integer, db.ForeignKey('learn_revision.id', ondelete='SET NULL'))
	saved_at = db.Column(db.DateTime, nullable=False, server_default=func.now())

	article = db.relationship('LearnArticle', backref=db.backref('autosaves', lazy='dynamic',
		cascade='all, delete-orphan', passive_deletes=True))
	user = db.relationship('User', foreign_keys=[user_id])


class LearnArticleSeo(db.Model):
	"""Search and sharing overrides for an article (02-editor.md section 10); all optional.
	Read it as ``article.seo`` (None when nothing was set). Applies at once, like the topic."""
	__tablename__ = 'learn_article_seo'

	article_id = db.Column(db.Integer, db.ForeignKey('learn_article.id', ondelete='CASCADE'), primary_key=True)
	seo_title = db.Column(db.String(120))        # default: the article title
	seo_description = db.Column(db.String(300))  # default: the summary
	noindex = db.Column(db.Boolean, nullable=False, server_default=false(), default=False)
	updated_at = db.Column(db.DateTime, nullable=False, server_default=func.now(), onupdate=func.now())

	article = db.relationship('LearnArticle', backref=db.backref('seo', uselist=False, cascade='all, delete-orphan',
		passive_deletes=True))


# ---- phase 2: importer agent models (learn/importer.py) --------------------------
# Schema changes (if any) go in n4d6f8b0c2e3_learn_importer.py.

class LearnImportRecord(db.Model):
	"""What the WordPress import last wrote for one post, so reruns update instead of
	duplicating and never overwrite work done in the Portal since: when the article's head
	revision is no longer ``import_revision_id``, someone edited it here and the importer
	leaves it alone (and says so in its report). ``source_html`` keeps the WordPress HTML for
	the fidelity check and for reviewers until the migration is signed off."""
	__tablename__ = 'learn_import_record'

	id = db.Column(db.Integer, primary_key=True)
	article_id = db.Column(db.Integer, db.ForeignKey('learn_article.id', ondelete='CASCADE'), nullable=False,
		unique=True)
	wp_post_id = db.Column(db.Integer, nullable=False, unique=True)
	wp_status = db.Column(db.String(20))
	wp_modified_gmt = db.Column(db.DateTime)
	source_sha256 = db.Column(db.String(64))  # of the WordPress content
	markdown_sha256 = db.Column(db.String(64))  # of the Markdown the converter made from it
	import_revision_id = db.Column(db.Integer, db.ForeignKey('learn_revision.id', ondelete='SET NULL'))
	source_html = db.Column(db.Text)
	report = db.Column(JSONB, nullable=False, server_default=db.text("'{}'::jsonb"), default=dict)
	created_at = db.Column(db.DateTime, nullable=False, server_default=func.now())
	updated_at = db.Column(db.DateTime, nullable=False, server_default=func.now())

	article = db.relationship('LearnArticle', backref=db.backref('import_record', uselist=False,
		cascade='all, delete-orphan', passive_deletes=True))
	import_revision = db.relationship('LearnRevision', foreign_keys=[import_revision_id])

	def __repr__(self):
		return f"LearnImportRecord(wp {self.wp_post_id} -> article {self.article_id})"
