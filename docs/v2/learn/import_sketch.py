"""
SKETCH ONLY: not imported by the app, not registered, not tested.

Draft of the one-off `flask import-learn-sims` command described in
docs/v2/learn/04-migration.md. When it is built for real it goes into
flask_app/SIMS_Portal/cli.py (inside init_cli, like reconcile-production-schema),
with the helpers in a module such as SIMS_Portal/learn/wp_import.py.

The model names used here (Article, ArticleTopic, ArticleTag, ArticleRedirect,
ArticleMedia) and their columns are ASSUMPTIONS standing in for whatever the
learn data-model doc settles on. Each imported row carries `wp_id` (unique), which is
what makes reruns update instead of duplicate.

Usage (planned):
    flask --app run.py import-learn-sims --dry-run
    flask --app run.py import-learn-sims --authors docs/v2/learn/author_map.yml
    flask --app run.py import-learn-sims --since 2026-12-01T00:00:00   # delta run
    flask --app run.py import-learn-sims --verify-only                  # fidelity report

Environment:
    WP_BASE        default https://learn-sims.org
    WP_USER        WordPress username that owns an Application Password (optional;
    WP_APP_PASSWORD  without them only published posts and rendered HTML are visible)
"""
import csv
import hashlib
import os
import posixpath
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse, unquote

import click
import requests
import yaml  # PyYAML, for the author map file

# Converters (pick one storage format; see 04-migration.md, section 2.3)
import nh3                      # sanitiser (Rust, fast, maintained); replaces bleach
from bs4 import BeautifulSoup   # HTML clean-up before storing / converting
# from markdownify import MarkdownConverter   # only if storing Markdown

WP_BASE = os.environ.get('WP_BASE', 'https://learn-sims.org')
API = f'{WP_BASE}/wp-json/wp/v2'
OLD_HOSTS = {'learn-sims.org', 'www.learn-sims.org', '52.206.44.88'}
MEDIA_PREFIX = 'learn/media'          # storage key prefix: learn/media/2023/09/file.png
MEDIA_URL = '/learn/media/'            # public route that serves those keys
# URL scheme from 01-feasibility.md: keep WordPress slugs so redirects are a host+prefix swap
ARTICLE_URL = '/learn/{topic}/{slug}'  # canonical article path in the Portal
TOPIC_URL = '/learn/category/{slug}'
TAG_URL = '/learn/tag/{slug}'
BODY_FORMAT = 'markdown'               # or 'html' (see 04-migration.md, section 2.3)

# WordPress derivative suffix: name-1024x574.png -> name.png
DERIVATIVE = re.compile(r'-(\d+)x(\d+)(\.[a-z0-9]+)$', re.I)

ALLOWED_TAGS = {
	'p', 'br', 'hr', 'h2', 'h3', 'h4', 'h5', 'h6', 'strong', 'em', 'b', 'i', 'u', 's', 'sub', 'sup',
	'a', 'ul', 'ol', 'li', 'blockquote', 'code', 'pre', 'kbd', 'mark',
	'table', 'thead', 'tbody', 'tfoot', 'tr', 'th', 'td', 'caption',
	'figure', 'figcaption', 'img', 'iframe', 'details', 'summary',
}
ALLOWED_ATTRS = {
	'*': {'id'},                           # keep heading anchors that in-page links target
	'a': {'href', 'title'},
	'img': {'src', 'alt', 'width', 'height', 'loading'},
	'code': {'class'},                      # language-sql etc.
	'pre': {'class', 'data-lang'},
	'td': {'colspan', 'rowspan'}, 'th': {'colspan', 'rowspan', 'scope'},
	'iframe': {'src', 'title', 'allowfullscreen', 'width', 'height'},
}
IFRAME_HOSTS = {'www.youtube.com', 'www.youtube-nocookie.com', 'player.vimeo.com'}


# --------------------------------------------------------------------------- fetch

def session():
	s = requests.Session()
	s.headers['User-Agent'] = 'SIMS-Portal-import/1.0'
	if os.environ.get('WP_APP_PASSWORD'):
		s.auth = (os.environ['WP_USER'], os.environ['WP_APP_PASSWORD'])
	return s


def fetch_all(s, endpoint, **params):
	"""Page through a wp/v2 collection. context=edit (needs auth) adds raw content, emails, drafts."""
	params.setdefault('per_page', 100)
	if s.auth:
		params.setdefault('context', 'edit')
		if endpoint in ('posts', 'pages'):
			params.setdefault('status', 'any')
	page, out = 1, []
	while True:
		r = s.get(f'{API}/{endpoint}', params={**params, 'page': page}, timeout=60)
		if r.status_code == 400 and page > 1:   # past the last page
			break
		r.raise_for_status()
		out.extend(r.json())
		if page >= int(r.headers.get('X-WP-TotalPages', 1)):
			break
		page += 1
	return out


# --------------------------------------------------------------------------- authors

def load_author_map(path):
	"""
	author_map.yml:
	    author-slug: author@example.org     # wp user slug -> Portal email
	    katielilly: 123                                  # or Portal user id
	    user: null                                       # null -> fallback author
	    _fallback: 1                                     # Portal user id for unmatched authors
	"""
	if not path:
		return {}
	with open(path) as f:
		return yaml.safe_load(f) or {}


def resolve_author(wp_user, mapping, User):
	"""Manual map first, then email, then unique first+last name match. Returns (user, how)."""
	key = wp_user['slug']
	if key in mapping and mapping[key] is not None:
		v = mapping[key]
		u = User.query.get(v) if isinstance(v, int) else User.query.filter(User.email.ilike(v)).first()
		if u:
			return u, 'map'
	if wp_user.get('email'):
		u = User.query.filter(User.email.ilike(wp_user['email'])).first()
		if u:
			return u, 'email'
	parts = wp_user['name'].strip().split()
	if len(parts) >= 2:
		q = User.query.filter(User.firstname.ilike(parts[0]), User.lastname.ilike(parts[-1])).all()
		if len(q) == 1:
			return q[0], 'name'
	fb = mapping.get('_fallback')
	return (User.query.get(fb) if fb else None), 'fallback'


# --------------------------------------------------------------------------- media

def original_url(url):
	"""Map a derivative (-300x169) back to the original upload."""
	return DERIVATIVE.sub(r'\3', url)


def media_key(url):
	"""https://learn-sims.org/wp-content/uploads/2023/09/x.png -> learn/media/2023/09/x.png"""
	path = unquote(urlparse(url).path)
	_, _, rest = path.partition('/wp-content/uploads/')
	if not rest:
		return None
	return posixpath.join(MEDIA_PREFIX, rest)


def copy_media(s, storage, items, dry_run, log):
	"""
	Copy every media-library original to storage. Idempotent: skip when the object
	exists with the same size (WordPress gives filesize in media_details).
	Returns {old original URL: new public path}.
	"""
	url_map = {}
	for m in items:
		src = m['source_url'].replace('http://', 'https://')
		key = media_key(src)
		if not key:
			log.warn(f'media {m["id"]}: not under uploads: {src}')
			continue
		url_map[src] = MEDIA_URL + key[len(MEDIA_PREFIX) + 1:]
		expected = (m.get('media_details') or {}).get('filesize')
		if storage.exists(key) and (not expected or storage.size(key) == expected):
			continue
		if dry_run:
			log.info(f'would copy {src} -> {key}')
			continue
		r = s.get(src, timeout=120)
		r.raise_for_status()
		storage.put(key, r.content, content_type=m.get('mime_type'))
		log.info(f'copied {key} ({len(r.content)} bytes)')
	return url_map


# --------------------------------------------------------------------------- content

@dataclass
class Context:
	media: dict                       # old upload URL -> new path
	posts_by_slug: dict               # wp slug -> new article path
	categories: dict                  # wp cat slug -> topic slug
	tags: dict                        # wp tag slug -> tag slug
	problems: list = field(default_factory=list)


def rewrite_url(url, ctx, where):
	"""Return the Portal URL for a learn-sims.org URL, or the URL unchanged if external."""
	p = urlparse(url)
	if p.hostname not in OLD_HOSTS:
		return url
	path = unquote(p.path)
	frag = f'#{p.fragment}' if p.fragment else ''
	if '/wp-content/uploads/' in path:
		full = f'https://learn-sims.org{path}'
		new = ctx.media.get(full) or ctx.media.get(original_url(full))
		if not new:
			ctx.problems.append((where, 'missing-media', url))
			return url
		return new
	parts = [x for x in path.split('/') if x]
	if parts[:1] == ['category'] and len(parts) >= 2:
		return TOPIC_URL.format(slug=ctx.categories.get(parts[1], parts[1])) + frag
	if parts[:1] == ['tag'] and len(parts) >= 2:
		return TAG_URL.format(slug=ctx.tags.get(parts[1], parts[1])) + frag
	if parts and parts[-1] in ctx.posts_by_slug:   # /<cat>/<slug>/ and legacy /docs/<x>/<slug>
		return ctx.posts_by_slug[parts[-1]] + frag
	if len(parts) == 1 and parts[0] in ctx.categories:
		return TOPIC_URL.format(slug=ctx.categories[parts[0]]) + frag
	ctx.problems.append((where, 'unmapped-internal-link', url))
	return url


def clean_html(html, ctx, where):
	"""Rendered Gutenberg HTML -> sanitised HTML with Portal URLs."""
	soup = BeautifulSoup(html, 'html.parser')

	# highlighting-code-block plugin: <div class=hcb_wrap><pre data-lang=SQL class="prism lang-sql"><code>
	for wrap in soup.select('div.hcb_wrap'):
		pre = wrap.find('pre')
		lang = (pre.get('data-lang') or '').lower() if pre else ''
		if pre and pre.code and lang:
			pre.code['class'] = [f'language-{lang}']
		wrap.unwrap()

	for img in soup.find_all('img'):
		for attr in ('srcset', 'sizes', 'decoding', 'class', 'style'):
			img.attrs.pop(attr, None)
		img['src'] = rewrite_url(original_url(img.get('src', '')), ctx, where)
		img['loading'] = 'lazy'
		if not img.get('alt'):
			ctx.problems.append((where, 'empty-alt', img['src']))

	for a in soup.find_all('a', href=True):
		href = a['href']
		# image blocks link to the full-size file; point those at the copied original
		if '/wp-content/uploads/' in href:
			href = original_url(href)
		a['href'] = rewrite_url(href, ctx, where)

	for iframe in soup.find_all('iframe'):
		if urlparse(iframe.get('src', '')).hostname not in IFRAME_HOSTS:
			ctx.problems.append((where, 'dropped-iframe', iframe.get('src')))
			iframe.decompose()

	# WordPress layout wrappers that carry no meaning once styled by the Portal
	for div in soup.select('div.wp-block-spacer'):
		div.decompose()
	for div in soup.select('div.wp-block-buttons, div.wp-block-button, div.wp-block-columns, '
	                       'div.wp-block-column, div.wp-block-group, div.wp-block-group__inner-container'):
		div.unwrap()

	cleaned = nh3.clean(
		str(soup),
		tags=ALLOWED_TAGS,
		attributes=ALLOWED_ATTRS,
		url_schemes={'http', 'https', 'mailto'},
		link_rel='noopener noreferrer',
		strip_comments=True,
	)
	return cleaned


def to_markdown(html):
	"""Only if Markdown is the storage format. Tables, figures and iframes stay as HTML blocks."""
	from markdownify import markdownify
	return markdownify(html, heading_style='ATX', bullets='-', code_language_callback=_code_lang)


def _code_lang(el):
	cls = (el.find('code') or el).get('class') or []
	return next((c[len('language-'):] for c in cls if c.startswith('language-')), None)


# --------------------------------------------------------------------------- fidelity

def text_of(html):
	return BeautifulSoup(html, 'html.parser').get_text(' ', strip=True)


def metrics(html):
	soup = BeautifulSoup(html, 'html.parser')
	return {
		'words': len(soup.get_text(' ', strip=True).split()),
		'images': len(soup.find_all('img')),
		'links': len(soup.find_all('a', href=True)),
		'headings': len(soup.find_all(re.compile(r'^h[1-6]$'))),
		'code': len(soup.find_all('pre')),
		'tables': len(soup.find_all('table')),
	}


def parse_gmt(value):
	return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)


# --------------------------------------------------------------------------- command

def register(app):
	"""Would live inside init_cli(app) in SIMS_Portal/cli.py."""

	@app.cli.command('import-learn-sims')
	@click.option('--dry-run', is_flag=True, help='Fetch and convert, report, write nothing.')
	@click.option('--authors', type=click.Path(exists=True), help='YAML map of WordPress user slug -> Portal user.')
	@click.option('--since', help='Only posts modified after this ISO time (delta run).')
	@click.option('--skip-media', is_flag=True, help='Do not copy files (they are already there).')
	@click.option('--report', default='learn_import_report.csv', help='Where to write the fidelity report.')
	@click.option('--verify-only', is_flag=True, help='Compare WordPress with what is imported; change nothing.')
	def import_learn_sims(dry_run, authors, since, skip_media, report, verify_only):
		"""One-off: copy learn-sims.org (WordPress) into Portal articles. Safe to rerun."""
		from SIMS_Portal import db
		from SIMS_Portal.models import User, Article, ArticleTopic, ArticleTag, ArticleRedirect  # assumed
		from SIMS_Portal.storage import get_storage

		class Log:
			def info(self, m): click.echo(m)
			def warn(self, m): click.secho(m, fg='yellow')
		log = Log()

		s = session()
		storage = get_storage()
		params = {'modified_after': since} if since else {}

		wp_users = {u['id']: u for u in fetch_all(s, 'users')}
		wp_cats = fetch_all(s, 'categories')
		wp_tags = fetch_all(s, 'tags')
		wp_media = fetch_all(s, 'media')
		posts = fetch_all(s, 'posts', **params)
		log.info(f'{len(posts)} posts, {len(wp_media)} media, {len(wp_cats)} categories, '
		         f'{len(wp_tags)} tags, {len(wp_users)} users')

		# topics and tags: keep WordPress slugs, so /category/<slug>/ maps 1:1
		topics = {}
		for c in wp_cats:
			if c['slug'] == 'uncategorized':
				continue
			t = ArticleTopic.query.filter_by(wp_id=c['id']).first() or ArticleTopic(wp_id=c['id'])
			t.slug, t.name, t.description = c['slug'], c['name'], c.get('description') or None
			topics[c['id']] = t
			db.session.add(t)
		tags = {}
		for g in wp_tags:
			t = ArticleTag.query.filter_by(wp_id=g['id']).first() or ArticleTag(wp_id=g['id'])
			t.slug, t.name = g['slug'], g['name']
			tags[g['id']] = t
			db.session.add(t)

		if skip_media:
			media_map = {m['source_url']: MEDIA_URL + media_key(m['source_url'])[len(MEDIA_PREFIX) + 1:]
			             for m in wp_media if media_key(m['source_url'])}
		else:
			media_map = copy_media(s, storage, wp_media, dry_run, log)

		# paths of every post (not just this delta) so cross-links resolve
		cat_slug = {c['id']: c['slug'] for c in wp_cats}
		every = fetch_all(s, 'posts', _fields='slug,categories') if since else posts
		paths = {p['slug']: ARTICLE_URL.format(topic=cat_slug.get((p['categories'] or [0])[0], 'general'), slug=p['slug'])
		         for p in every}
		ctx = Context(media=media_map, posts_by_slug=paths,
		              categories={c['slug']: c['slug'] for c in wp_cats}, tags={g['slug']: g['slug'] for g in wp_tags})

		author_map = load_author_map(authors)
		rows = []
		for p in posts:
			where = p['link']
			src_html = p['content']['rendered']
			body = clean_html(src_html, ctx, where)
			before, after = metrics(src_html), metrics(body)
			user, how = resolve_author(wp_users.get(p['author'], {'slug': '?', 'name': '?'}), author_map, User)
			if user is None:
				ctx.problems.append((where, 'no-author', p['author']))

			a = Article.query.filter_by(wp_id=p['id']).first()
			created = a is None
			if verify_only:
				rows.append(_report_row(p, a, before, metrics(a.body_html) if a else None, how))
				continue
			if a is None:
				a = Article(wp_id=p['id'])
			elif a.edited_in_portal_at and a.edited_in_portal_at > parse_gmt(p['modified_gmt']):
				# someone already edited the Portal copy after the WordPress change: never overwrite
				ctx.problems.append((where, 'skipped-edited-in-portal', a.slug))
				continue
			a.slug = p['slug']
			a.title = BeautifulSoup(p['title']['rendered'], 'html.parser').get_text()
			a.excerpt = text_of(p['excerpt']['rendered'])[:500] or None
			a.body_html = body                      # sanitised HTML, kept for fidelity checks
			a.body = to_markdown(body) if BODY_FORMAT == 'markdown' else body
			a.source_hash = hashlib.sha256(src_html.encode()).hexdigest()
			a.status = {'publish': 'published', 'private': 'members'}.get(p['status'], 'draft')
			a.published_at = parse_gmt(p['date_gmt'])
			a.updated_at = parse_gmt(p['modified_gmt'])
			a.author_id = user.id if user else None
			a.topics = [topics[c] for c in p['categories'] if c in topics]
			a.primary_topic = topics.get(p['categories'][0]) if p['categories'] else None
			a.tags = [tags[t] for t in p['tags'] if t in tags]
			a.legacy_url = p['link']
			db.session.add(a)

			old_path = urlparse(p['link']).path
			r = ArticleRedirect.query.filter_by(old_path=old_path).first() or ArticleRedirect(old_path=old_path)
			r.target = paths[a.slug]
			db.session.add(r)
			rows.append(_report_row(p, a, before, after, how, created))

		_write_report(report, rows, ctx.problems)
		if dry_run or verify_only:
			db.session.rollback()
			log.info('No changes written.')
		else:
			db.session.commit()
			log.info(f'Committed. Report: {report}')
		bad = [x for x in rows if x['flag']]
		if bad:
			log.warn(f'{len(bad)} articles need a look (see the flag column).')


def _report_row(p, a, before, after, how, created=None):
	flag = []
	if after:
		if abs(after['words'] - before['words']) > max(5, before['words'] * 0.02):
			flag.append('words')
		for k in ('images', 'headings', 'code', 'tables'):
			if after[k] != before[k]:
				flag.append(k)
	else:
		flag.append('missing')
	return {
		'wp_id': p['id'], 'slug': p['slug'], 'old_url': p['link'], 'author_match': how,
		'created': created, **{f'wp_{k}': v for k, v in before.items()},
		**{f'portal_{k}': v for k, v in (after or {}).items()}, 'flag': ' '.join(flag),
	}


def _write_report(path, rows, problems):
	if rows:
		with open(path, 'w', newline='') as f:
			w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
			w.writeheader()
			w.writerows(rows)
	with open(path.replace('.csv', '_problems.csv'), 'w', newline='') as f:
		w = csv.writer(f)
		w.writerow(['where', 'problem', 'detail'])
		w.writerows(problems)


# --------------------------------------------------------------------------- link check

def check_links(base, articles, timeout=10):
	"""
	After import, on staging: request every href/src in every article body. Internal
	paths must return 200; external ones are reported (not fixed) if they 4xx/5xx or time out.
	Run as `flask learn-check-links --base https://staging.rcrcsims.org`.
	"""
	s = requests.Session()
	results = []
	for a in articles:
		soup = BeautifulSoup(a.body_html, 'html.parser')
		for el in soup.find_all(['a', 'img']):
			url = el.get('href') or el.get('src')
			if not url or url.startswith(('#', 'mailto:')):
				continue
			full = urljoin(base, url)
			try:
				r = s.head(full, allow_redirects=True, timeout=timeout)
				if r.status_code in (403, 405):
					r = s.get(full, allow_redirects=True, timeout=timeout, stream=True)
				status = r.status_code
			except requests.RequestException as e:
				status = type(e).__name__
			if status != 200:
				results.append((a.slug, url, status))
	return results


if __name__ == '__main__':
	sys.exit('Sketch only: see docs/v2/learn/04-migration.md')
