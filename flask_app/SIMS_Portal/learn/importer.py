"""WordPress (WXR) import into Learn: `flask learn import-wxr` and `flask learn export-redirects`.

Plan: docs/v2/learn/04-migration.md. The HTML -> Markdown conversion is in learn/wp_convert.py;
this module does the database side, the media copy, the redirect map and the report.

    flask learn import-wxr export.xml --dry-run                      # convert and report, write nothing
    flask learn import-wxr export.xml --media-from-site \\
        --authors instance/learn_author_map.yml --publish            # the real run (safe to repeat)
    flask learn export-redirects --format csv --output redirects.csv # for the learn-sims.org CloudFront function

What it does, per run (one transaction; --dry-run rolls it back):

1. Authors: WordPress users -> Portal users, by the --authors map, then e-mail, then a unique
   first + last name match. Unmatched authors are credited by their WordPress display name
   (a LearnArticleAuthor row without a user). The map file holds e-mails: keep it out of git
   (instance/ is ignored). Format, keyed by WordPress login:

       some.login: 12                 # Portal user id
       other.login: someone@example.org
       third.login: "SIMS team"       # credit this display name, no account
       fourth.login: null             # don't match; use the WordPress display name

2. Topics and tags: each WordPress category used by an imported post becomes a topic (same
   slug); the article's topic is the category in its permalink. Tags keep their slugs.
3. Media: every media-library original is copied into storage (keys learn/media/wp/YYYY/MM/<file>)
   as a LearnMedia row (legacy_url = the upload URL). Files come from the download cache, and
   with --media-from-site from https://learn-sims.org itself (throttled; nothing else is
   fetched). Images on the raw server IP are fetched from the domain instead.
4. Posts: published posts become articles (drafts and private posts with content become Portal
   drafts; empty ones are skipped). Body links to the old site are rewritten to /learn/<slug>,
   learn-media:<id>, /learn/category/<slug> and /learn/tag/<slug>; #anchors follow the new
   heading ids. Publish and modified dates are kept. With --publish, articles that were
   published on WordPress are published here (once; later runs republish only unedited ones).
5. Idempotency: keyed on the WordPress post id (LearnImportRecord). A rerun saves a new 'import'
   revision only when the converted content changed, and leaves an article alone when its head
   revision is no longer the one the import wrote (someone edited it in the Portal).
6. Redirects: every old address (permalinks under each category, /?p=<id>, old slugs, /docs/...
   paths, attachment pages, uploads, category, tag and feed archives, pages) becomes a
   LearnRedirect(source='wordpress'). Manual and slug-change rows are never overwritten.
7. Report: a Markdown fidelity report (--report) with public display names only, never e-mails.
"""
import csv
import hashlib
import io
import json
import mimetypes
import os
import posixpath
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import parse_qs, quote, unquote, urlparse

import click

from SIMS_Portal import db
from SIMS_Portal.learn import render as renderer
from SIMS_Portal.learn import service
from SIMS_Portal.learn import wp_convert as wp
from SIMS_Portal.learn.models import (
	LearnArticle, LearnCategory, LearnImportRecord, LearnMedia, LearnRedirect, LearnTag,
)

MEDIA_PREFIX = 'learn/media/wp'
USER_AGENT = 'SIMS-Portal-Learn-import/1.0 (one-off migration of the SIMS Learning site)'
DEFAULT_REPORT = 'docs/v2/learn/06-import-report.md'
IMPORT_NOTE = 'Imported from learn-sims.org'
FEED = '/learn/feed.xml'
HOME = '/learn'
# a draft with less text than this is "empty" (the WordPress drafts are titles and a heading)
MIN_DRAFT_WORDS = 25
_LEFTOVER = re.compile(r'52\.206\.44\.88|wp-block|hcb_|learn-sims\.org/wp-content|\]\(https?://(?:www\.)?learn-sims\.org')


# ---- downloads -------------------------------------------------------------------------

class SiteDownloader:
	"""Fetches files from the old site's public URLs, with an on-disk cache.

	Only https://learn-sims.org is ever requested (raw-IP and http URLs are rewritten to it).
	Without ``allow_network`` only the cache is read. Requests are spaced by ``throttle`` seconds."""

	def __init__(self, cache_dir, allow_network=False, throttle=0.5, session=None, echo=None):
		self.cache_dir = cache_dir
		self.allow_network = allow_network
		self.throttle = throttle
		self._session = session
		self._last = 0.0
		self.echo = echo or (lambda message: None)
		self.fetched = 0
		self.cached = 0
		self.failed = []

	@property
	def session(self):
		if self._session is None:
			import requests
			self._session = requests.Session()
			self._session.headers['User-Agent'] = USER_AGENT
		return self._session

	@staticmethod
	def site_url(url):
		"""The https://learn-sims.org form of an old-site URL, or None for any other host."""
		parsed = urlparse(url or '')
		host = (parsed.hostname or '').lower()
		if host not in wp.WP_HOSTS:
			return None
		return wp.SITE + quote(unquote(parsed.path), safe="/@:+,;=!$&'()*~")

	def _cache_path(self, url):
		path = unquote(urlparse(url).path).lstrip('/')
		parts = [p for p in path.split('/') if p not in ('', '.', '..')]
		return os.path.join(self.cache_dir, 'learn-sims.org', *parts) if parts else None

	def fetch(self, url):
		url = self.site_url(url)
		if url is None:
			return None
		path = self._cache_path(url) if self.cache_dir else None
		if path and os.path.isfile(path):
			self.cached += 1
			with open(path, 'rb') as f:
				return f.read()
		if not self.allow_network:
			return None
		wait = self.throttle - (time.monotonic() - self._last)
		if wait > 0:
			time.sleep(wait)
		self._last = time.monotonic()
		try:
			response = self.session.get(url, timeout=60)
		except Exception as e:  # network trouble is reported, not fatal
			self.failed.append((url, type(e).__name__))
			return None
		if response.status_code != 200:
			self.failed.append((url, response.status_code))
			return None
		data = response.content
		self.fetched += 1
		if path:
			os.makedirs(os.path.dirname(path), exist_ok=True)
			with open(path, 'wb') as f:
				f.write(data)
		self.echo(f'  fetched {url} ({len(data):,} bytes)')
		return data


# ---- authors ---------------------------------------------------------------------------

@dataclass
class AuthorMatch:
	user: object  # User or None
	display_name: str
	how: str  # map, email, name, map-name, unmatched

	def credit(self):
		if self.user is not None:
			return (self.user, self.display_name, 'author')
		return self.display_name


def load_author_map(path):
	if not path:
		return {}
	import yaml
	with open(path) as f:
		data = yaml.safe_load(f) or {}
	if not isinstance(data, dict):
		raise click.ClickException(f'{path}: expected "wordpress-login: value" lines.')
	return {str(k): v for k, v in data.items()}


def match_author(author, mapping):
	"""A WxrAuthor -> AuthorMatch. Order: map file, e-mail, unique first + last name."""
	from SIMS_Portal.models import User
	name = author.name
	if author.login in mapping:
		value = mapping[author.login]
		if value is None:
			return AuthorMatch(None, name, 'unmatched')
		if isinstance(value, int) or (isinstance(value, str) and value.strip().isdigit()):
			user = db.session.get(User, int(value))
			if user is not None:
				return AuthorMatch(user, _user_name(user), 'map')
		elif isinstance(value, str) and '@' in value:
			user = db.session.query(User).filter(User.email.ilike(value.strip())).first()
			if user is not None:
				return AuthorMatch(user, _user_name(user), 'map')
		elif isinstance(value, str) and value.strip():
			return AuthorMatch(None, value.strip(), 'map-name')
	if author.email:
		user = db.session.query(User).filter(User.email.ilike(author.email)).first()
		if user is not None:
			return AuthorMatch(user, _user_name(user), 'email')
	first, last = author.first_name, author.last_name
	if not (first and last):
		parts = (author.display_name or '').split()
		if len(parts) >= 2:
			first, last = parts[0], parts[-1]
	if first and last:
		found = db.session.query(User).filter(User.firstname.ilike(first), User.lastname.ilike(last)).all()
		if len(found) > 1:
			found = [u for u in found if u.status == 'Active']
		if len(found) == 1:
			return AuthorMatch(found[0], _user_name(found[0]), 'name')
	return AuthorMatch(None, name, 'unmatched')


def _user_name(user):
	return f'{user.firstname} {user.lastname}'.strip()


# ---- media -----------------------------------------------------------------------------

def media_key(upload_url):
	"""https://learn-sims.org/wp-content/uploads/2023/09/x.png -> learn/media/wp/2023/09/x.png"""
	path = unquote(urlparse(upload_url).path)
	rest = path.split(wp.UPLOADS, 1)[1] if wp.UPLOADS in path else posixpath.basename(path)
	parts = [re.sub(r'[\\\x00]', '_', p) for p in rest.split('/') if p not in ('', '.', '..')]
	return posixpath.join(MEDIA_PREFIX, *parts)


def _image_size(data):
	try:
		from PIL import Image
		with Image.open(io.BytesIO(data)) as im:
			return im.size
	except Exception:
		return None, None


class MediaLibrary:
	"""LearnMedia rows for the old site's uploads, found by attachment id or URL."""

	def __init__(self, importer):
		self.importer = importer
		self.by_attachment = {}
		self.by_url = {}
		self.missing = {}  # url -> reason
		self.aliases = {}  # other upload URLs seen in posts -> LearnMedia
		self.created = 0
		self.updated = 0
		self.reused = 0

	def add_attachment(self, item):
		url = wp.canonical_upload_url(item.attachment_url)
		if not url:
			self.missing[item.attachment_url] = 'not an upload URL'
			return None
		width, height, _ = wp.attachment_dimensions(item)
		media = self.ensure(url, alt=item.meta_one('_wp_attachment_image_alt') or None,
			caption=wp.plain_excerpt(item.excerpt, 500), width=width, height=height, created=item.date_gmt)
		if media is not None:
			self.by_attachment[item.id] = media
		return media

	def ensure(self, url, alt=None, caption=None, width=None, height=None, created=None):
		"""The LearnMedia for this upload URL, copying the file into storage if needed."""
		if url in self.by_url:
			return self.by_url[url]
		imp = self.importer
		key = media_key(url)
		media = db.session.query(LearnMedia).filter(LearnMedia.legacy_url == url).first()
		have_file = media is not None and not imp.dry_run and imp.storage.exists(media.storage_key)
		data = None
		if not have_file and not imp.dry_run:
			data = imp.downloader.fetch(url)
			if data is None:
				self.missing[url] = 'not downloaded'
				if media is None:
					return None
		filename = posixpath.basename(key)
		content_type = mimetypes.guess_type(filename)[0] or 'application/octet-stream'
		if media is None:
			media = LearnMedia(storage_key=key, legacy_url=url, filename=filename[:255], variants={})
			if created:
				media.created_at = created
			db.session.add(media)
			self.created += 1
		elif data is not None:
			self.updated += 1
		else:
			self.reused += 1
		media.content_type = content_type
		media.kind = 'image' if content_type.startswith('image/') and content_type != 'image/svg+xml' else 'file'
		if alt and not media.default_alt:
			media.default_alt = alt.strip()
		if caption and not media.caption:
			media.caption = caption
		if data is not None:
			imp.storage.put(media.storage_key, data, content_type=content_type)
			media.size_bytes = len(data)
			media.sha256 = hashlib.sha256(data).hexdigest()
			if media.kind == 'image':
				w, h = _image_size(data)
				media.width, media.height = w or width, h or height
		elif media.width is None and width:
			media.width, media.height = width, height
		db.session.flush()
		self.by_url[url] = media
		return media

	def find(self, url, attachment_id=None):
		"""(media, how) for an image or file URL in a post, fetching uploads the library lacks."""
		canonical = wp.canonical_upload_url(url)
		media, how = self._find(canonical, attachment_id)
		if media is not None and canonical and canonical != media.legacy_url:
			self.aliases[canonical] = media  # a resized copy or another spelling: redirect it too
		return media, how

	def _find(self, canonical, attachment_id):
		# Gutenberg's wp-image-<id> class names the attachment, whatever size the src shows
		if attachment_id and attachment_id in self.by_attachment:
			return self.by_attachment[attachment_id], 'attachment'
		if canonical is None:
			return None, 'external'
		for candidate in (canonical, wp.original_upload_url(canonical)):
			if candidate in self.by_url:
				return self.by_url[candidate], 'library'
		# not in the media library export: copy the file itself (raw-IP images live here too)
		for candidate in dict.fromkeys((canonical, wp.original_upload_url(canonical))):
			media = self.ensure(candidate)
			if media is not None:
				return media, 'fetched'
		return None, 'missing'


# ---- link resolution -------------------------------------------------------------------

class ImportResolver(wp.LinkResolver):
	"""Rewrites old-site URLs while one post is converted."""

	def __init__(self, importer):
		self.imp = importer

	def link(self, url):
		url = (url or '').strip()
		if not url:
			return '', None
		if url.startswith('#'):
			return url, None
		if not wp.is_wp_url(url):
			return url, None
		upload = wp.canonical_upload_url(url)
		if upload:
			media, how = self.imp.media.find(upload)
			if media is not None:
				return f'learn-media:{media.id}', None
			return self.imp.domain_url(url), 'missing-media'
		target = self.imp.resolve_path(url)
		if target:
			return target, None
		return self.imp.domain_url(url), 'unmapped-internal-link'

	def image(self, url, attachment_id=None):
		url = (url or '').strip()
		if not url:
			return '', 'image-without-src'
		if not wp.is_wp_url(url):
			return url, 'external-image'
		media, how = self.imp.media.find(url, attachment_id)
		if media is not None:
			return f'learn-media:{media.id}', None
		return self.imp.domain_url(url), ('raw-ip-image-unresolved' if wp.RAW_IP_HOST in url else 'missing-media')


# ---- the import ------------------------------------------------------------------------

@dataclass
class PostOutcome:
	post: object
	action: str  # created, updated, unchanged, skipped-edited, skipped-empty, skipped-status
	article: object = None
	authors: list = field(default_factory=list)
	result: object = None
	before: dict = field(default_factory=dict)
	after: dict = field(default_factory=dict)
	issues: list = field(default_factory=list)
	published: bool = False


class WxrImporter:
	def __init__(self, site, storage, downloader, author_map=None, dry_run=False, publish=False, actor=None,
			echo=None):
		self.site = site
		self.storage = storage
		self.downloader = downloader
		self.author_map = author_map or {}
		self.dry_run = dry_run
		self.publish = publish
		self.actor = actor
		self.echo = echo or (lambda message: None)
		self.media = MediaLibrary(self)
		self.outcomes = []
		self.authors = {}  # login -> AuthorMatch
		self.topics = {}  # category nicename -> LearnCategory
		self.tags = {}  # tag nicename -> LearnTag
		self.slugs = {}  # wp post id -> article slug
		self.post_by_slug = {}  # any WordPress slug (current or old) -> wp post id
		self.redirects = {'created': 0, 'updated': 0, 'kept': 0}
		self.docs_paths = set()
		self.derivative_urls = {}  # url seen in content -> media id

	# -- helpers --

	@staticmethod
	def domain_url(url):
		"""An old-site URL on the domain (never the raw IP), https."""
		parsed = urlparse(url)
		path = parsed.path or '/'
		out = wp.SITE + path
		if parsed.query:
			out += '?' + parsed.query
		if parsed.fragment:
			out += '#' + parsed.fragment
		return out

	def importable(self, post):
		if post.status == 'publish':
			return True
		if post.status in ('draft', 'pending', 'private', 'future') and (post.title or '').strip():
			text = wp.BeautifulSoup(post.content or '', 'html.parser').get_text(' ')
			return wp.word_count(text) >= MIN_DRAFT_WORDS
		return False

	def primary_category(self, post):
		parts = [p for p in unquote(post.path).split('/') if p]
		names = [c for c, _ in post.categories]
		if parts and parts[0] in names and parts[0] != 'uncategorized':
			return parts[0]
		return next((c for c in names if c != 'uncategorized'), None)

	def resolve_path(self, url):
		"""/learn/... for an old-site page URL, or None."""
		parsed = urlparse(url)
		query = parse_qs(parsed.query)
		for key in ('p', 'page_id', 'attachment_id'):
			if key in query and query[key][0].isdigit():
				wp_id = int(query[key][0])
				if wp_id in self.slugs:
					return service.article_path(self.slugs[wp_id]) + self._fragment(parsed)
				return HOME
		if 's' in query:
			return f'/learn/search?q={quote(query["s"][0])}'
		parts = [p for p in unquote(parsed.path).split('/') if p]
		while parts and (parts[-1] in ('amp', 'feed', 'embed', 'trackback') or parts[-1].isdigit() and len(parts) > 1
				and parts[-2] == 'page'):
			parts = parts[:-2] if parts[-1].isdigit() else parts[:-1]
		frag = self._fragment(parsed)
		if not parts:
			return HOME
		if 'attachment' in parts:
			parts = parts[:parts.index('attachment')]
			if not parts:
				return HOME
		if parts[0] == 'category' and len(parts) >= 2:
			topic = self.topics.get(parts[-1])
			return f'/learn/category/{topic.slug}' if topic else HOME
		if parts[0] == 'tag' and len(parts) >= 2:
			tag = self.tags.get(parts[1])
			return f'/learn/tag/{tag.slug}' if tag else HOME
		if parts[0] in ('author', 'wp-admin'):
			return HOME
		if parts[0] == 'docs' and wp.is_wp_url(url):
			self.docs_paths.add(self._normal_path(parsed.path))
		slug = parts[-1]
		if slug in self.post_by_slug:
			return service.article_path(self.slugs[self.post_by_slug[slug]]) + frag
		if len(parts) == 1 and parts[0] in self.site.categories:
			topic = self.topics.get(parts[0])
			return f'/learn/category/{topic.slug}' if topic else HOME
		if any(p.link and urlparse(p.link).path.strip('/') == '/'.join(parts) for p in self.site.pages):
			return HOME
		return None

	@staticmethod
	def _fragment(parsed):
		return f'#{parsed.fragment}' if parsed.fragment else ''

	@staticmethod
	def _normal_path(path):
		path = '/' + '/'.join(p for p in (path or '').split('/') if p)
		return path if path == '/' else path + '/'

	# -- steps --

	def run(self):
		posts = [p for p in self.site.posts if p.id]
		importable = [p for p in posts if self.importable(p)]
		for p in posts:
			if p not in importable:
				self.outcomes.append(PostOutcome(p, 'skipped-empty' if p.status != 'trash' else 'skipped-status'))
		self.match_authors()
		self.make_taxonomy(importable)
		self.echo(f'Media: {len(self.site.attachments)} attachments in the export')
		for item in self.site.attachments:
			self.media.add_attachment(item)
		self.assign_slugs(importable)
		converted = self.convert(importable)
		self.fix_fragments(converted)
		for post, result in converted:
			self.upsert(post, result)
		self.write_redirects()
		db.session.flush()
		return self

	def match_authors(self):
		for login, author in self.site.authors.items():
			self.authors[login] = match_author(author, self.author_map)

	def make_taxonomy(self, posts):
		used_cats, used_tags = Counter(), Counter()
		for p in posts:
			for nicename, _ in p.categories:
				used_cats[nicename] += 1
			for nicename, _ in p.tags:
				used_tags[nicename] += 1
		for position, nicename in enumerate(sorted(used_cats, key=lambda c: self.site.categories.get(c, {}).get('name', c))):
			if nicename == 'uncategorized':
				continue
			info = self.site.categories.get(nicename, {'name': nicename, 'description': None})
			slug = service.slugify(nicename) or service.slugify(info['name'])
			topic = db.session.query(LearnCategory).filter(LearnCategory.slug == slug).first()
			if topic is None:
				topic = LearnCategory(slug=slug, name=info['name'][:120], description=info.get('description'),
					position=position)
				db.session.add(topic)
				db.session.flush()
			self.topics[nicename] = topic
		for nicename in used_tags:
			name = self.site.tags.get(nicename) or next((n for p in posts for s, n in p.tags if s == nicename), nicename)
			slug = service.slugify(nicename) or service.slugify(name)
			if not slug:
				continue
			tag = db.session.query(LearnTag).filter(LearnTag.slug == slug).first()
			if tag is None:
				tag = LearnTag(slug=slug, name=name[:80])
				db.session.add(tag)
				db.session.flush()
			self.tags[nicename] = tag

	def assign_slugs(self, posts):
		for p in posts:
			article = db.session.query(LearnArticle).filter(LearnArticle.legacy_wp_id == p.id).first()
			if article is not None:
				slug = article.slug
			else:
				wanted = service.slugify(p.slug) or service.slugify(p.title) or f'article-{p.id}'
				if not service.is_valid_slug(wanted) or service._slug_taken(wanted) or wanted in self.slugs.values():
					slug = service.unique_slug(wanted)
					while slug in self.slugs.values():
						slug = service.unique_slug(f'{wanted}-{p.id}')
				else:
					slug = wanted
			self.slugs[p.id] = slug
			for s in [p.slug] + list(p.meta.get('_wp_old_slug', [])):
				if s:
					self.post_by_slug.setdefault(unquote(s), p.id)

	def convert(self, posts):
		resolver = ImportResolver(self)
		out = []
		for p in posts:
			result = wp.convert_html(p.content, resolver, blocks=self.site.reusable_blocks)
			out.append((p, result))
		return out

	def fix_fragments(self, converted):
		"""Point #anchors (in-page and to other articles) at the new heading ids."""
		headings = {}
		for p, result in converted:
			rendered = renderer.render(result.markdown, resolve=False)
			new = wp.rendered_heading_ids(rendered.stored_html)
			headings[self.slugs[p.id]] = (wp.anchor_map(result.headings, new), [i for i, _ in new])
		pattern = re.compile(r'\]\((?P<path>/learn/(?P<slug>[a-z0-9-]+))?#(?P<frag>[^)\s"]+)(?P<rest>(?: "[^"]*")?)\)')
		for p, result in converted:
			own = self.slugs[p.id]

			def swap(m, own=own, result=result):
				slug = m.group('slug') or own
				if slug not in headings:
					return m.group(0)
				mapping, ids = headings[slug]
				new = wp.resolve_fragment(m.group('frag'), mapping, ids)
				if new is None:
					result.issues.append(('broken-anchor', f'{m.group("path") or ""}#{m.group("frag")}'))
					return m.group(0)
				return '](' + (m.group('path') or '') + f'#{new}{m.group("rest")})'
			result.markdown = pattern.sub(swap, result.markdown)
			# old WordPress ids that changed (Portal templates may link to them)
			mapping, _ = headings[own]
			result.anchor_changes = {old: new for old, new in mapping.items() if old != new}

	def upsert(self, post, result):
		outcome = PostOutcome(post, 'unchanged', result=result, issues=list(result.issues))
		self.outcomes.append(outcome)
		match = self.authors.get(post.creator) or AuthorMatch(None, post.creator or 'Unknown', 'unmatched')
		outcome.authors = [match]
		title = (post.title or '').strip() or f'Untitled ({post.id})'
		title = title[:200]
		summary = wp.plain_excerpt(post.excerpt)
		markdown = result.markdown
		md_sha = renderer.body_sha256(markdown)
		src_sha = hashlib.sha256((post.content or '').encode('utf-8')).hexdigest()
		topic = self.topics.get(self.primary_category(post) or '')
		tags = [self.tags[n] for n, _ in post.tags if n in self.tags]
		visibility = 'members' if post.status == 'private' else 'public'
		modified = post.modified_gmt or post.date_gmt
		article = db.session.query(LearnArticle).filter(LearnArticle.legacy_wp_id == post.id).first()
		record = db.session.query(LearnImportRecord).filter(LearnImportRecord.wp_post_id == post.id).first()
		if article is not None and (record is None or record.import_revision_id is None
				or article.head_revision_id != record.import_revision_id):
			outcome.action, outcome.article = 'skipped-edited', article
			self._metrics(outcome, post, article.body_markdown)
			return
		if article is None:
			article = service.create_article(None, title, body_markdown=markdown, summary=summary, category=topic,
				slug=self.slugs[post.id], visibility=visibility, note=IMPORT_NOTE, kind='import',
				authors=[match.credit()], legacy_wp_id=post.id, legacy_url=self.domain_url(post.link))
			service.set_tags(article, tags)
			if post.date_gmt:
				article.created_at = post.date_gmt
			revision = article.head_revision
			if modified:
				revision.created_at = modified
			record = LearnImportRecord(article_id=article.id, wp_post_id=post.id)
			db.session.add(record)
			outcome.action = 'created'
		else:
			head = article.head_revision
			# topic, tags and authors: only while they are still what the last import set
			if _applied(article) == (record.report or {}).get('applied'):
				article.category_id = topic.id if topic else None
				service.set_tags(article, tags)
				service.set_authors(article, [match.credit()])
				article.visibility = visibility
			changed = (head is None or head.body_sha256 != md_sha or head.title != title
				or (head.summary or '') != (summary or ''))
			if changed:
				revision = service.save_revision(article, None, title=title, summary=summary, body_markdown=markdown,
					note=f'{IMPORT_NOTE} (WordPress edit of {modified:%Y-%m-%d})' if modified else IMPORT_NOTE,
					kind='import', force=True)
				if modified:
					revision.created_at = modified
				outcome.action = 'updated'
			else:
				revision = head
		article.legacy_url = self.domain_url(post.link)
		if modified:
			article.updated_at = modified
		record.wp_status = post.status
		record.wp_modified_gmt = modified
		record.source_sha256 = src_sha
		record.markdown_sha256 = md_sha
		record.import_revision_id = revision.id
		record.source_html = post.content
		record.updated_at = datetime.utcnow()
		outcome.article = article
		db.session.flush()
		if self.publish and post.status == 'publish':
			outcome.published = self._publish(article, post, revision)
		self._metrics(outcome, post, markdown)
		db.session.flush()
		record.report = {
			'before': outcome.before, 'after': outcome.after, 'issues': outcome.issues,
			'missing_alt': result.missing_alt, 'images': result.images, 'author_match': match.how,
			'anchor_changes': getattr(result, 'anchor_changes', {}), 'applied': _applied(article),
		}

	def _publish(self, article, post, revision):
		first = article.published_revision_id is None and article.status in ('draft', 'in_review')
		again = article.status == 'published' and article.published_revision_id != revision.id
		if not (first or again):
			return False
		service.publish(article, self.actor, revision=revision, note=IMPORT_NOTE)
		if first and post.date_gmt:
			article.published_at = post.date_gmt
		article.last_published_at = post.modified_gmt or post.date_gmt or article.last_published_at
		if post.modified_gmt:
			article.updated_at = post.modified_gmt
		return True

	def _metrics(self, outcome, post, markdown):
		outcome.before = wp.html_metrics(wp.expand_reusable_blocks(post.content, self.site.reusable_blocks))
		rendered = renderer.render(markdown, resolve=False)
		outcome.after = wp.rendered_metrics(rendered.stored_html)
		for found in sorted(set(_LEFTOVER.findall(markdown))):
			outcome.issues.append(('leftover', found.lstrip('](')))

	# -- redirects --

	def redirect_rows(self):
		"""[(from_path, article_id or None, to_url or None)] for the whole old site."""
		rows = {}

		def add(path, article=None, to=None):
			if not path:
				return
			path = path if path.startswith('/') else '/' + path
			path = path[:500]
			rows.setdefault(path, (article, to))

		articles = {o.post.id: o.article for o in self.outcomes if o.article is not None}
		for post in self.site.posts:
			article = articles.get(post.id)
			if article is None:
				continue
			add(f'/?p={post.id}', article)
			link = urlparse(post.link or '')
			if not post.slug or link.query or link.path.strip('/') == '':
				continue  # a draft without a pretty permalink
			raw_slug = link.path.rstrip('/').rsplit('/', 1)[-1] or quote(post.slug)
			add(self._normal_path(link.path), article)
			cats = [c for c, _ in post.categories] or ['uncategorized']
			for slug in dict.fromkeys([raw_slug] + [quote(s) for s in post.meta.get('_wp_old_slug', []) if s]):
				for cat in cats:
					add(f'/{cat}/{slug}/', article)
				add(f'/docs/{cats[0]}/{slug}/', article)
				add(f'/docs/sims-portal-documentation/{slug}/', article)
		for path in sorted(self.docs_paths):
			target = self.resolve_path(wp.SITE + path)
			if target and target.startswith('/learn/') and target != HOME:
				slug = target.split('#')[0][len('/learn/'):]
				article = next((a for a in articles.values() if a.slug == slug), None)
				if article is not None:
					add(path, article)
		for item in self.site.attachments:
			parent = articles.get(item.parent)
			page = self._normal_path(urlparse(item.link).path) if item.link else None
			if page and page != '/':
				add(page, parent, None if parent else HOME)
			add(f'/?attachment_id={item.id}', parent, None if parent else HOME)
			upload = wp.canonical_upload_url(item.attachment_url)
			media = self.media.by_url.get(upload) if upload else None
			if media is not None and media.id:
				add(urlparse(upload).path, to=renderer.media_url(media.id))
		for url, media in list(self.media.by_url.items()) + list(self.media.aliases.items()):
			if media.id:
				add(urlparse(url).path, to=renderer.media_url(media.id))
		for nicename in self.site.categories:
			topic = self.topics.get(nicename)
			target = f'/learn/category/{topic.slug}' if topic else HOME
			add(f'/category/{nicename}/', to=target)
			add(f'/{nicename}/', to=target)
			add(f'/category/{nicename}/feed/', to=FEED)
		for nicename in self.site.tags:
			tag = self.tags.get(nicename)
			add(f'/tag/{nicename}/', to=f'/learn/tag/{tag.slug}' if tag else HOME)
			add(f'/tag/{nicename}/feed/', to=FEED)
		for page in self.site.pages:
			if page.link:
				add(self._normal_path(urlparse(page.link).path), to=HOME)
			add(f'/?page_id={page.id}', to=HOME)
		for path in ('/feed/', '/comments/feed/', '/rss/', '/atom/'):
			add(path, to=FEED)
		for path in ('/sitemap.xml', '/wp-sitemap.xml', '/sitemap_index.xml'):
			add(path, to='/learn/sitemap.xml')
		add('/', to=HOME)
		return rows

	def write_redirects(self):
		for path, (article, to) in self.redirect_rows().items():
			existing = db.session.query(LearnRedirect).filter(LearnRedirect.from_path == path).first()
			article_id = getattr(article, 'id', None)
			if existing is None:
				db.session.add(LearnRedirect(from_path=path, article_id=article_id, to_url=None if article_id else to,
					status_code=301, source='wordpress'))
				self.redirects['created'] += 1
			elif existing.source != 'wordpress':
				self.redirects['kept'] += 1
			elif existing.article_id != article_id or (existing.to_url or None) != (None if article_id else to):
				existing.article_id = article_id
				existing.to_url = None if article_id else to
				self.redirects['updated'] += 1
		db.session.flush()


def _applied(article):
	"""The topic, tags and credits an article has now (compared with what the import set)."""
	return {
		'category_id': article.category_id,
		'tags': sorted(t.id for t in article.tags),
		'authors': [[a.user_id, a.display_name] for a in article.authors],
	}


# ---- redirect export -------------------------------------------------------------------

def redirect_map(source='wordpress'):
	"""[{'from': path, 'to': url, 'status': 301}] for the old domain's redirect function."""
	q = db.session.query(LearnRedirect)
	if source:
		q = q.filter(LearnRedirect.source == source)
	out = []
	for r in q.order_by(LearnRedirect.from_path):
		to = service.article_path(r.article.slug) if r.article is not None else r.to_url
		if to:
			out.append({'from': r.from_path, 'to': to, 'status': r.status_code or 301})
	return out


def write_redirect_map(rows, fmt, stream):
	if fmt == 'json':
		json.dump({'base': 'https://rcrcsims.org', 'redirects': rows}, stream, indent=1, ensure_ascii=False)
		stream.write('\n')
	else:
		w = csv.writer(stream)
		w.writerow(['from', 'to', 'status'])
		for r in rows:
			w.writerow([r['from'], r['to'], r['status']])


# ---- report ----------------------------------------------------------------------------

def _drift(before, after):
	flags = []
	if before and after:
		if abs(after['words'] - before['words']) > max(5, before['words'] * 0.02):
			flags.append('words')
		for k in ('images', 'headings', 'code', 'tables'):
			if after[k] != before[k]:
				flags.append(k)
	return flags


def _md(text):
	return str(text).replace('|', '\\|').replace('\n', ' ')


def build_report(imp, source_name, run_at=None):
	"""The Markdown fidelity report. Author identities are public display names only."""
	run_at = run_at or datetime.utcnow()
	outcomes = imp.outcomes
	done = [o for o in outcomes if o.article is not None]
	actions = Counter(o.action for o in outcomes)
	issues = defaultdict(list)
	for o in done:
		for kind, detail in o.issues:
			issues[kind].append((o, detail))
	lines = [
		'# Learn 06: WordPress import report',
		'',
		f'Generated by `flask learn import-wxr` on {run_at:%Y-%m-%d %H:%M} UTC from `{source_name}`'
		+ (' (dry run: nothing was written)' if imp.dry_run else '') + '. Rerun the command to refresh it. '
		'Authors are shown by their public display names; e-mail addresses and logins are never written here.',
		'',
		'## Summary',
		'',
		'| | Count |',
		'|---|---|',
		f'| WordPress posts in the export | {len(imp.site.posts)} |',
		f'| Articles created | {actions["created"]} |',
		f'| Articles updated (WordPress content changed) | {actions["updated"]} |',
		f'| Articles unchanged | {actions["unchanged"]} |',
		f'| Skipped: edited in the Portal since the last import | {actions["skipped-edited"]} |',
		f'| Skipped: empty drafts | {actions["skipped-empty"]} |',
		f'| Published by this run | {sum(1 for o in outcomes if o.published)} |',
		f'| Topics | {len(imp.topics)} |',
		f'| Tags | {len(imp.tags)} |',
		f'| Media (library files) | {len(imp.media.by_attachment)} of {len(imp.site.attachments)} |',
		f'| Media rows created / refreshed / reused | {imp.media.created} / {imp.media.updated} / {imp.media.reused} |',
		f'| Files fetched from the site / read from cache | {imp.downloader.fetched} / {imp.downloader.cached} |',
		f'| Redirects created / updated / kept (manual) | {imp.redirects["created"]} / {imp.redirects["updated"]} / '
		f'{imp.redirects["kept"]} |',
		f'| Pages in the export (not imported) | {len(imp.site.pages)} |',
		'',
	]
	before_words = sum(o.before.get('words', 0) for o in done)
	after_words = sum(o.after.get('words', 0) for o in done)
	images = sum(o.result.images for o in done if o.result)
	missing_alt = sum(o.result.missing_alt for o in done if o.result)
	lines += [
		f'Words: {before_words:,} on WordPress, {after_words:,} rendered. Images: {images}, of which '
		f'{missing_alt} have no alt text.',
		'',
		'## Articles',
		'',
		'Before = WordPress HTML, after = the rendered Learn article. Words are counted the same way on both '
		'sides (rendered text includes captions and callout titles, so small gains are normal). '
		'"Flags" lists counts that differ (words: more than 2% or 5 words).',
		'',
		'| WP id | Article | Author | Status | Words | Images | Links | Issues | Flags |',
		'|---|---|---|---|---|---|---|---|---|',
	]
	for o in sorted(done, key=lambda o: o.post.id):
		a, b, c = o.before, o.after, o.article
		author = ', '.join(m.display_name for m in o.authors)
		real_issues = [k for k, _ in o.issues if k not in ('external-image',)]
		lines.append(
			f'| {o.post.id} | [{_md(c.title)}](/learn/{c.slug}) | {_md(author)} | {o.action}, {c.status} | '
			f'{a.get("words", 0)} → {b.get("words", 0)} | {a.get("images", 0)} → {b.get("images", 0)} | '
			f'{a.get("links", 0)} → {b.get("links", 0)} | {len(real_issues) or ""} | {" ".join(_drift(a, b))} |')
	lines.append('')

	def section(title, intro, kinds):
		found = [(o, k, d) for k in kinds for o, d in issues.get(k, [])]
		lines.extend([f'## {title}', '', intro, ''])
		if not found:
			lines.extend(['None.', ''])
			return
		for o, k, d in sorted(found, key=lambda x: (x[0].post.id, x[1], x[2])):
			lines.append(f'- {o.post.id} `{o.article.slug}`: {k}: {_md(d)[:160]}')
		lines.append('')

	unconverted = sorted(k for k in issues if k.startswith('unconverted:'))
	section('Unconverted HTML', 'Elements the converter did not recognise or had to simplify (their text is '
		'kept), and leftovers in the Markdown: links to the old site, the raw server IP, WordPress block markup.',
		unconverted + ['leftover', 'dropped-iframe', 'embed-not-allow-listed', 'heading-without-text',
			'table-merged-cells', 'table-cell-flattened', 'table-without-header'])
	lines.extend(['## Missing alt text', '',
		'Images without alt text, per article. Write it during review (the editor shows the image).', ''])
	alt_rows = [(o, o.result.missing_alt, o.result.images) for o in done if o.result and o.result.missing_alt]
	if alt_rows:
		lines.extend(['| Article | Missing / images |', '|---|---|'])
		for o, missing, total in sorted(alt_rows, key=lambda r: -r[1]):
			lines.append(f'| `{o.article.slug}` | {missing} / {total} |')
	else:
		lines.append('None.')
	lines.append('')
	section('Broken or unmapped links', 'Old-site links that could not be pointed at a Learn page or file, '
		'images that could not be copied, and #anchors with no matching heading. External links were not checked '
		'(the import makes no requests to other sites).',
		['unmapped-internal-link', 'missing-media', 'raw-ip-image-unresolved', 'broken-anchor', 'image-without-src'])
	section('Images left on other sites', 'Images hosted elsewhere (kept as they are; consider uploading a copy).',
		['external-image'])
	lines.extend(['## Downloads on Dropbox and Google Drive', '',
		'Files that live outside WordPress. They still work only while the owner\'s share link does; consider '
		'uploading them to Learn.', ''])
	dl = [(o, label, url, kind) for o in done if o.result for label, url, kind in o.result.downloads
		if kind in ('Dropbox', 'Google Drive')]
	if dl:
		lines.extend(['| Article | Where | Link text | URL |', '|---|---|---|---|'])
		for o, label, url, kind in sorted(dl, key=lambda r: r[0].post.id):
			lines.append(f'| `{o.article.slug}` | {kind} | {_md(label)} | {_md(url)} |')
	else:
		lines.append('None.')
	lines.append('')
	lines.extend(['## Heading anchors that changed', '',
		'WordPress heading ids that the Learn renderer spells differently (ids come from the heading text). Links '
		'inside imported articles were rewritten; links from elsewhere (Portal templates, documents) that use the old '
		'`#id` need the new one.', ''])
	changes = [(o, old, new) for o in done if o.result for old, new in getattr(o.result, 'anchor_changes', {}).items()]
	if changes:
		lines.extend(['| Article | Old id | New id |', '|---|---|---|'])
		for o, old, new in sorted(changes, key=lambda r: r[0].post.id):
			lines.append(f'| `{o.article.slug}` | `{old}` | `{new}` |')
	else:
		lines.append('None.')
	lines.append('')
	matches = Counter()
	unmatched = Counter()
	for o in done:
		for m in o.authors:
			matches[m.how] += 1
			if m.user is None:
				unmatched[m.display_name] += 1
	lines.extend(['## Authors', '',
		'How WordPress authors were matched to Portal members (per article): '
		+ ', '.join(f'{k} {v}' for k, v in sorted(matches.items())) + '. Unmatched authors are credited by '
		'display name without a profile link; add them to the `--authors` map file (kept outside git) to link them.',
		''])
	if unmatched:
		lines.extend(['| Unmatched author (display name) | Articles |', '|---|---|'])
		for name, n in sorted(unmatched.items()):
			lines.append(f'| {_md(name)} | {n} |')
	else:
		lines.append('Every author was matched.')
	lines.append('')
	skipped = [o for o in outcomes if o.action.startswith('skipped')]
	lines.extend(['## Skipped posts', ''])
	if skipped:
		for o in sorted(skipped, key=lambda o: o.post.id):
			why = {'skipped-edited': 'edited in the Portal since the last import',
				'skipped-empty': f'{o.post.status}, no content', 'skipped-status': o.post.status}[o.action]
			lines.append(f'- {o.post.id} "{_md(o.post.title or "(untitled)")}": {why}')
	else:
		lines.append('None.')
	lines.append('')
	lines.extend(['## Pages', '', 'WordPress pages are not imported (none has article content); their addresses '
		'redirect to /learn.', '', '| WP id | Title | Status | Characters |', '|---|---|---|---|'])
	for p in sorted(imp.site.pages, key=lambda p: p.id):
		lines.append(f'| {p.id} | {_md(p.title or "(untitled)")} | {p.status} | {len(p.content or "")} |')
	lines.append('')
	if imp.media.missing or imp.downloader.failed:
		lines.extend(['## Media not copied', ''])
		for url, why in sorted(imp.media.missing.items()):
			lines.append(f'- {_md(url)}: {why}')
		lines.append('')
	lines.extend(['## Redirects', '',
		f'{len(redirect_map())} WordPress redirects are stored in `learn_redirect` (source `wordpress`). Export them '
		'for the learn-sims.org redirect function with `flask learn export-redirects --format csv` (or `json`). '
		'Paths are stored as WordPress wrote them, with a trailing slash; the function should match with and '
		'without it. Rules the table cannot hold (search `?s=`, author archives, `/page/N/`, resized upload '
		'copies not used in posts) are mechanical rules for the function (04-migration.md section 3.2).', ''])
	return '\n'.join(lines).rstrip() + '\n'


# ---- CLI -------------------------------------------------------------------------------

def run_import(path, storage, downloader, authors=None, dry_run=False, publish=False, actor=None, echo=None):
	"""Parse a WXR file and import it (no commit; the caller commits or rolls back)."""
	with open(path, 'rb') as f:
		site = wp.parse_wxr(f.read())
	return WxrImporter(site, storage, downloader, author_map=load_author_map(authors) if isinstance(authors, str)
		else (authors or {}), dry_run=dry_run, publish=publish, actor=actor, echo=echo).run()


def register_cli(group):
	"""Add `flask learn import-wxr` and `flask learn export-redirects` to the `flask learn` group."""

	@group.command('import-wxr')
	@click.argument('wxr_file', type=click.Path(exists=True, dir_okay=False))
	@click.option('--media-from-site', is_flag=True, help='Download media missing from the cache from https://learn-sims.org.')
	@click.option('--dry-run', is_flag=True, help='Convert and report; roll everything back and write no files.')
	@click.option('--authors', type=click.Path(exists=True, dir_okay=False),
		help='YAML map of WordPress login -> Portal user id, e-mail or display name (keep it out of git).')
	@click.option('--report', default=None, help=f'Write the Markdown fidelity report here (e.g. {DEFAULT_REPORT}).')
	@click.option('--media-cache', default=None,
		help='Download cache folder (default: $LEARN_MEDIA_CACHE or <instance>/learn-media-cache).')
	@click.option('--publish', is_flag=True, help='Publish articles that are published on WordPress.')
	@click.option('--as-user', 'as_user', type=int, default=None, help='Portal user id recorded as the publisher.')
	@click.option('--throttle', type=float, default=0.5, show_default=True, help='Seconds between downloads.')
	def import_wxr(wxr_file, media_from_site, dry_run, authors, report, media_cache, publish, as_user, throttle):
		"""Import a WordPress export (WXR) into Learn. Safe to rerun."""
		from flask import current_app
		from SIMS_Portal.models import User
		from SIMS_Portal.storage import get_storage
		cache = media_cache or os.environ.get('LEARN_MEDIA_CACHE') or os.path.join(current_app.instance_path,
			'learn-media-cache')
		downloader = SiteDownloader(cache, allow_network=media_from_site and not dry_run, throttle=throttle,
			echo=click.echo)
		actor = db.session.get(User, as_user) if as_user else None
		if as_user and actor is None:
			raise click.ClickException(f'No user {as_user}.')
		try:
			imp = run_import(wxr_file, get_storage(), downloader, authors=authors, dry_run=dry_run, publish=publish,
				actor=actor, echo=click.echo)
			text = build_report(imp, os.path.basename(wxr_file)) if report else None
		except Exception:
			db.session.rollback()
			raise
		if dry_run:
			db.session.rollback()
		else:
			db.session.commit()
		actions = Counter(o.action for o in imp.outcomes)
		click.echo(', '.join(f'{k}: {v}' for k, v in sorted(actions.items())))
		click.echo(f'topics {len(imp.topics)}, tags {len(imp.tags)}, media {len(imp.media.by_url)}, '
			f'redirects +{imp.redirects["created"]} ~{imp.redirects["updated"]}, '
			f'published {sum(1 for o in imp.outcomes if o.published)}')
		if imp.downloader.failed:
			click.secho(f'{len(imp.downloader.failed)} download(s) failed', fg='yellow')
		if report:
			os.makedirs(os.path.dirname(os.path.abspath(report)), exist_ok=True)
			with open(report, 'w') as f:
				f.write(text)
			click.echo(f'Report: {report}')
		click.echo('Dry run: nothing written.' if dry_run else 'Committed.')

	@group.command('export-redirects')
	@click.option('--format', 'fmt', type=click.Choice(['csv', 'json']), default='csv', show_default=True)
	@click.option('--output', default='-', help='File to write (default: stdout).')
	@click.option('--all-sources', is_flag=True, help='Include slug-change and manual redirects too.')
	def export_redirects(fmt, output, all_sources):
		"""Write the learn-sims.org redirect map (old path -> new /learn URL)."""
		rows = redirect_map(None if all_sources else 'wordpress')
		if output == '-':
			stream = click.get_text_stream('stdout')
			write_redirect_map(rows, fmt, stream)
		else:
			with open(output, 'w', newline='') as f:
				write_redirect_map(rows, fmt, f)
			click.echo(f'{len(rows)} redirects -> {output}', err=True)

	return group
