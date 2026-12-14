"""Learn reader views (phase 2, reader agent). Design: docs/v2/learn/03-reader.md and the
mockups docs/v2/mockups/learn-index.html and learn-article.html.

    GET  /learn                          learn.index      home; ?q= shows live search results
    GET  /learn/search                   learn.search     full search page (noindex)
    GET  /learn/category/<slug>          learn.topic      one topic (sort, type filter)
    GET  /learn/tag/<slug>               learn.tag        one tag (noindex under 3 articles)
    GET  /learn/paths                    learn.paths      learning paths
    GET  /learn/paths/<slug>             learn.path       one path
    GET  /learn/<slug>                   learn.article    an article; old slugs 301
    GET  /learn/<slug>/feedback          learn.feedback_form   "Did this guide help?" (htmx fragment)
    POST /learn/<slug>/feedback          learn.feedback        record an answer
    GET  /learn/media/<id>[/<variant>]   learn.media      an uploaded image or file
    GET  /learn/sitemap.xml, /feed.xml   learn.sitemap, learn.feed
    GET  /learn/emergency/<id>/guides    learn.emergency_guides  fragment for an emergency's Learning tab

Who sees what: every list goes through service.readable_articles_query (published, and
members-only articles for members); single articles through permissions.can_read_article.
Search, thin tags, archived, members-only and unpublished pages are noindex. Article pages
that embed video allow just those players in frame-src (security.allow_frames).
"""
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from flask import abort, current_app, make_response, redirect, render_template, request, url_for
from flask_login import current_user
from markupsafe import Markup, escape
from sqlalchemy import func
from werkzeug.routing import BuildError

from SIMS_Portal import db, limiter
from SIMS_Portal import permissions as perm
from SIMS_Portal.learn import render as renderer
from SIMS_Portal.learn import service
from SIMS_Portal.learn.blueprint import learn
from SIMS_Portal.learn.models import (
	ARTICLE_TYPE_LABELS, ARTICLE_TYPES, LearnArticle, LearnCategory, LearnFeedback, LearnMedia,
	LearnPath, LearnPathItem, LearnRedirect, LearnReviewEvent, LearnRevision, LearnTag, learn_article_tag,
)
from SIMS_Portal.security import allow_frames

# canonical URLs point at production wherever the page is served from (staging is noindex)
PRODUCTION_ROOT = 'https://rcrcsims.org'
SITE_NAME = 'SIMS Learn'
LICENCE = ('CC BY-NC-SA 4.0', 'https://creativecommons.org/licenses/by-nc-sa/4.0/')
SLACK_URL = 'https://sims-ifrc.slack.com/'
TOPIC_HUES = 6           # --viz-1 .. --viz-6
TOC_MIN_ITEMS = 3        # the "On this page" box needs something to navigate
THIN_TAG = 3             # tag pages with fewer articles are noindex
NEW_DAYS = 60            # "New" badge on the home page
FEED_SIZE = 30
SEARCH_LIMIT = 50
MEDIA_INLINE_TYPES = ('image/png', 'image/jpeg', 'image/gif', 'image/webp', 'image/avif')
_VARIANT_RE = re.compile(r'^[a-z0-9_-]{1,20}$')
_EMBED_RE = re.compile(r'<sims-embed data-provider="([a-z]+)"')
_ICON_RE = re.compile(r'id="i-([a-z0-9-]+)"')

# the six role profiles (main.view_role_profile) for "Find guides for your role"
ROLE_PROFILES = (
	('geo', 'Geospatial', 'map'), ('datatrans', 'Data transformation', 'code'), ('infodes', 'Information design', 'edit'),
	('webviz', 'Web visualization', 'chart'), ('mobdata', 'Mobile data collection', 'phone'),
	('simsco', 'SIMS Remote Coordinator', 'users'),
)
POPULAR_SEARCHES = ('QGIS', 'Python', 'Power BI', 'Kobo', 'Excel')
SORTS = {'updated': 'Recently updated', 'az': 'A to Z'}


def _origin(url):
	parts = urlsplit(url)
	return f'{parts.scheme}://{parts.netloc}'


# what frame-src must allow for each embed provider (only on pages that use it)
EMBED_ORIGINS = {p.key: _origin(p.embed) for p in renderer.EMBED_PROVIDERS}


# ---- small helpers ---------------------------------------------------------------------

def article_html(article, viewer):
	"""The article body for this viewer, from the cache (re-rendered if the cache is stale)."""
	if article.rendered_html is None or article.renderer_version < renderer.RENDERER_VERSION:
		return renderer.render(article.body_markdown, viewer=viewer).html
	return renderer.finalize(article.rendered_html, viewer)


def embed_providers(article):
	"""Embed provider keys used in the article's cached HTML ('youtube', 'vimeo'...)."""
	return sorted(set(_EMBED_RE.findall(article.rendered_html or '')))


def site_root():
	"""Origin for canonical and feed URLs: LEARN_CANONICAL_ROOT, else production's."""
	return (current_app.config.get('LEARN_CANONICAL_ROOT') or PRODUCTION_ROOT).rstrip('/')


def absolute(path):
	return site_root() + path


def optional_url(endpoint, **values):
	"""url_for, or None when the endpoint doesn't exist (yet): the editor's routes are
	built in parallel, so reader links to them appear once they do."""
	if endpoint not in current_app.view_functions:
		return None
	try:
		return url_for(endpoint, **values)
	except BuildError:
		return None


def edit_url(article):
	return optional_url('learn.edit', id=article.id) or optional_url('learn.edit', article_id=article.id)


def _icon_names():
	names = current_app.extensions.get('learn_icon_names')
	if names is None:
		try:
			with current_app.open_resource('templates/v2/icons.html') as f:
				names = set(_ICON_RE.findall(f.read().decode('utf-8')))
		except OSError:
			names = set()
		current_app.extensions['learn_icon_names'] = names
	return names


def topic_icon(category):
	icon = getattr(category, 'icon', None)
	return icon if icon and icon in _icon_names() else 'book'


def topic_hue(category):
	"""1..6: the data-viz colour behind a topic's icon tile (always paired with icon and name)."""
	if category is None:
		return TOPIC_HUES
	return (category.position or category.id or 0) % TOPIC_HUES + 1


def short_date(when):
	return f'{when.day} {when:%b %Y}' if when else ''


def short_day(when):
	"""'28 Nov' this year, '28 Nov 2025' before."""
	if not when:
		return ''
	return f'{when.day} {when:%b}' if when.year == datetime.utcnow().year else short_date(when)


def iso_date(when):
	return when.strftime('%Y-%m-%d') if when else ''


def minutes_label(minutes):
	minutes = int(minutes or 0)
	if minutes < 60:
		return f'{minutes} min'
	hours, rest = divmod(minutes, 60)
	return f'{hours} h' + (f' {rest} min' if rest else '')


def plural(n, word, many=None):
	return f'{n} {word if n == 1 else (many or word + "s")}'


def meta_description(text, limit=155):
	text = re.sub(r'\s+', ' ', text or '').strip()
	if len(text) <= limit:
		return text
	return text[:limit].rsplit(' ', 1)[0].rstrip(',;:.') + '…'


def seo_of(article):
	"""The editor's search overrides (learn_article_seo), or None."""
	return getattr(article, 'seo', None)


def is_htmx():
	return bool(request.headers.get('HX-Request')) and not request.headers.get('HX-History-Restore-Request')


def _set_noindex(response):
	response.headers['X-Robots-Tag'] = 'noindex, follow'
	return response


def short_names(article):
	"""'A. Moreau, K. Osei' for list rows."""
	out = []
	for a in article.authors:
		parts = a.display_name.split()
		out.append(f'{parts[0][0]}. {" ".join(parts[1:])}' if len(parts) > 1 else a.display_name)
	return ', '.join(out)


# ---- authors ---------------------------------------------------------------------------

def _ns_names(user_ids):
	from SIMS_Portal.models import NationalSociety, User
	if not user_ids:
		return {}
	rows = (db.session.query(User.id, NationalSociety.ns_name)
		.join(NationalSociety, NationalSociety.ns_go_id == User.ns_id).filter(User.id.in_(user_ids)).all())
	return dict(rows)


def author_people(article, viewer):
	"""Byline entries: name, profile link and photo when the viewer may see the profile,
	and a second line (job title, national society). Imported authors are names only."""
	from SIMS_Portal.users.directory import avatar_url
	visible = {a.user_id for a in article.authors
		if a.user is not None and a.user.status != 'Removed' and perm.can_view_profile(viewer, a.user)}
	ns = _ns_names(visible)
	people = []
	for a in article.authors:
		person = {'name': a.display_name, 'href': None, 'src': None, 'sub': None, 'role': a.role}
		if a.user_id in visible:
			person['href'] = url_for('users.view_profile', id=a.user_id)
			person['src'] = avatar_url(a.user.image_file)
			person['sub'] = ', '.join(x for x in (a.user.job_title, ns.get(a.user_id)) if x) or None
		people.append(person)
	return people


# ---- lists -----------------------------------------------------------------------------

def readable(viewer=None):
	return service.readable_articles_query(current_user if viewer is None else viewer)


def published_paths(viewer):
	"""Published learning paths with the items this viewer may read, in order."""
	paths = db.session.query(LearnPath).filter(LearnPath.status == 'published').order_by(
		LearnPath.position, LearnPath.title).all()
	out = []
	for path in paths:
		items = [i for i in path.items if i.article is not None and i.article.status == 'published'
			and perm.can_read_article(viewer, i.article)]
		if items:
			out.append(path_view(path, items))
	return out


def path_view(path, items):
	minutes = sum(i.article.reading_minutes or 0 for i in items)
	categories = Counter(i.article.category_id for i in items if i.article.category_id)
	main_category = None
	if categories:
		main_category = db.session.get(LearnCategory, categories.most_common(1)[0][0])
	return {'path': path, 'items': items, 'count': len(items), 'minutes': minutes, 'category': main_category,
		'href': url_for('learn.path', slug=path.slug)}


def paths_with_article(article, viewer):
	rows = (db.session.query(LearnPath).join(LearnPathItem, LearnPathItem.path_id == LearnPath.id)
		.filter(LearnPath.status == 'published', LearnPathItem.article_id == article.id)
		.order_by(LearnPath.position, LearnPath.id).all())
	out = []
	for path in rows:
		items = [i for i in path.items if i.article is not None and i.article.status == 'published'
			and perm.can_read_article(viewer, i.article)]
		if any(i.article_id == article.id for i in items):
			out.append(path_view(path, items))
	return out


def article_path_context(article, viewer, wanted_slug=None):
	"""The path to show on an article: the one the reader came from (?path=), else the first."""
	paths = paths_with_article(article, viewer)
	if not paths:
		return None
	chosen = next((p for p in paths if p['path'].slug == wanted_slug), paths[0])
	items = chosen['items']
	index = next(i for i, item in enumerate(items) if item.article_id == article.id)
	return dict(chosen, index=index, position=index + 1,
		previous=items[index - 1].article if index > 0 else None,
		next=items[index + 1].article if index + 1 < len(items) else None)


def article_link(article, path=None):
	if path is not None:
		return url_for('learn.article', slug=article.slug, path=path.slug)
	return url_for('learn.article', slug=article.slug)


def topic_cards(articles):
	"""Topics with readable articles: count and the two most recently updated."""
	by_topic = defaultdict(list)
	for a in articles:
		if a.category_id:
			by_topic[a.category_id].append(a)
	categories = db.session.query(LearnCategory).order_by(LearnCategory.position, LearnCategory.name).all()
	return [{'category': c, 'count': len(by_topic[c.id]), 'top': by_topic[c.id][:2]} for c in categories if by_topic[c.id]]


def home_stats(articles, paths):
	year = datetime.utcnow().year
	authors = {a.user_id for art in articles for a in art.authors if a.user_id}
	return [
		(len(articles), 'guide'), (len({a.category_id for a in articles if a.category_id}), 'topic'),
		(len(paths), 'learning path'),
		(sum(1 for a in articles if a.last_published_at and a.last_published_at.year == year), 'updated this year', ''),
		(len(authors), 'member author'),
	]


def is_new(article, now=None):
	now = now or datetime.utcnow()
	return bool(article.published_at and article.last_published_at
		and article.last_published_at - article.published_at < timedelta(days=1)
		and now - article.published_at < timedelta(days=NEW_DAYS))


def change_notes(articles):
	"""The published revision's change note per article id (shown in "Recently updated")."""
	ids = [a.published_revision_id for a in articles if a.published_revision_id]
	if not ids:
		return {}
	rows = db.session.query(LearnRevision.article_id, LearnRevision.note, LearnRevision.kind).filter(
		LearnRevision.id.in_(ids)).all()
	return {aid: note for aid, note, kind in rows if note and kind not in ('create', 'import')}


# ---- Portal links: products made with a guide ------------------------------------------

def _url_key(url):
	"""Compare addresses loosely: no scheme, no www, no query, no trailing slash."""
	try:
		parts = urlsplit((url or '').strip())
	except ValueError:
		return ''
	host = (parts.netloc or '').lower().removeprefix('www.')
	path = parts.path.rstrip('/')
	if not host and not path.startswith('/'):
		return ''
	return (host + path).lower()


def article_url_keys(articles):
	"""Every address a product's walkthrough link might use for each article: /learn/<slug>
	on any host, its WordPress URL, and its old addresses."""
	keys = {}
	ids = [a.id for a in articles]
	for a in articles:
		keys[f'/learn/{a.slug}'] = a
		if a.legacy_url:
			keys[_url_key(a.legacy_url)] = a
	if ids:
		by_id = {a.id: a for a in articles}
		for r in db.session.query(LearnRedirect).filter(LearnRedirect.article_id.in_(ids)):
			path = r.from_path.rstrip('/').lower()
			keys[path] = by_id[r.article_id]
			if r.source == 'wordpress':
				keys['learn-sims.org' + path] = by_id[r.article_id]
	return keys


def _match_article(url, keys):
	key = _url_key(url)
	if not key:
		return None
	if key in keys:
		return keys[key]
	m = re.search(r'(/learn/[^/]+)$', key)
	return keys.get(m.group(1)) if m else None


def products_with_guides(articles, viewer, limit=None):
	"""[(product, article)] for products whose walkthrough link (learning_site_url) points
	at one of these articles, newest first, visible to the viewer."""
	from SIMS_Portal.models import Portfolio
	if not articles:
		return []
	keys = article_url_keys(articles)
	q = (db.session.query(Portfolio).filter(Portfolio.learning_site_url.isnot(None), Portfolio.learning_site_url != '')
		.order_by(Portfolio.created_at.desc().nullslast(), Portfolio.id.desc()))
	out = []
	for product in q.limit(2000):
		article = _match_article(product.learning_site_url, keys)
		if article is not None and perm.can_view_product(viewer, product):
			out.append((product, article))
			if limit and len(out) >= limit:
				break
	return out


def product_card_info(product, viewer):
	from SIMS_Portal.main.home import product_thumb
	emergency = None
	if product.emergency_id and perm.is_signed_in(viewer):
		from SIMS_Portal.models import Emergency
		e = db.session.get(Emergency, product.emergency_id)
		if e is not None and perm.can_view_emergency(viewer, e):
			emergency = e
	return {'product': product, 'href': url_for('portfolios.view_portfolio', id=product.id),
		'thumb': product_thumb(product), 'emergency': emergency}


# ---- related guides --------------------------------------------------------------------

def related_articles(article, viewer, exclude_ids=(), limit=3):
	"""[(article, reason)]: shared tags (rarer tags count more), then the same topic."""
	tag_ids = [t.id for t in article.tags]
	scores, reasons = Counter(), {}
	candidates = readable(viewer).filter(LearnArticle.id != article.id)
	if exclude_ids:
		candidates = candidates.filter(LearnArticle.id.notin_(list(exclude_ids)))
	if tag_ids:
		sizes = dict(db.session.query(learn_article_tag.c.tag_id, func.count()).filter(
			learn_article_tag.c.tag_id.in_(tag_ids)).group_by(learn_article_tag.c.tag_id).all())
		names = {t.id: t.name for t in article.tags}
		rows = (candidates.join(learn_article_tag, learn_article_tag.c.article_id == LearnArticle.id)
			.filter(learn_article_tag.c.tag_id.in_(tag_ids)).with_entities(LearnArticle.id, learn_article_tag.c.tag_id).all())
		for aid, tid in rows:
			weight = 1 / math.log(1 + sizes.get(tid, 1)) if sizes.get(tid, 1) > 1 else 2.0
			scores[aid] += weight
			if aid not in reasons or weight > reasons[aid][1]:
				reasons[aid] = (f'Also about {names[tid]}', weight)
	if article.category_id:
		for (aid,) in candidates.filter(LearnArticle.category_id == article.category_id).with_entities(LearnArticle.id):
			scores[aid] += 0.5
			reasons.setdefault(aid, ('Same topic', 0))
	ranked = [aid for aid, _ in sorted(scores.items(), key=lambda kv: (-kv[1], -kv[0]))[:limit]]
	if not ranked:
		return []
	by_id = {a.id: a for a in db.session.query(LearnArticle).filter(LearnArticle.id.in_(ranked))}
	return [(by_id[aid], reasons[aid][0]) for aid in ranked if aid in by_id]


def history(article, viewer):
	"""Published versions, newest first: date, change note and who (if their profile is visible)."""
	events = (db.session.query(LearnReviewEvent).filter(LearnReviewEvent.article_id == article.id,
		LearnReviewEvent.action == 'published').order_by(LearnReviewEvent.created_at.desc(), LearnReviewEvent.id.desc())
		.limit(20).all())
	revisions = {r.id: r for r in db.session.query(LearnRevision).filter(
		LearnRevision.id.in_([e.revision_id for e in events if e.revision_id]))} if events else {}
	out = []
	for i, e in enumerate(events):
		rev = revisions.get(e.revision_id)
		first = i == len(events) - 1
		note = (rev.note if rev and rev.kind not in ('create',) else None) or e.note
		who = None
		if rev is not None and rev.author is not None and rev.author.status != 'Removed' \
				and perm.can_view_profile(viewer, rev.author):
			who = f'{rev.author.firstname} {rev.author.lastname}'.strip()
		if not note:
			note = 'First published.' if first else 'Updated.'
		out.append({'when': e.created_at, 'note': note, 'who': who})
	return out


# ---- search ----------------------------------------------------------------------------

_MARK_START, _MARK_STOP = '\x02', '\x03'
_HEADLINE_OPTIONS = (f'StartSel={_MARK_START}, StopSel={_MARK_STOP}, MaxWords=28, MinWords=12, '
	'MaxFragments=2, FragmentDelimiter=" … "')


def _marked(text):
	"""ts_headline output (with sentinel marks) -> safe HTML with <mark>."""
	safe = str(escape(text or ''))
	return Markup(safe.replace(_MARK_START, '<mark>').replace(_MARK_STOP, '</mark>'))


def search_articles(q, viewer, topic=None, article_type=None, limit=SEARCH_LIMIT):
	"""Ranked results with highlighted title and snippet, plus topic counts (all topics)."""
	q = (q or '').strip()
	if not q:
		return {'rows': [], 'total': 0, 'topics': []}
	tsquery = func.websearch_to_tsquery('english', q)
	base = service.search_query(q, viewer)
	if article_type in ARTICLE_TYPES:
		base = base.filter(LearnArticle.article_type == article_type)
	counts = dict(base.order_by(None).with_entities(LearnArticle.category_id, func.count()).group_by(
		LearnArticle.category_id).all())
	topics = []
	if counts:
		for c in db.session.query(LearnCategory).filter(LearnCategory.id.in_([k for k in counts if k])).order_by(
				LearnCategory.position, LearnCategory.name):
			topics.append((c, counts[c.id]))
	filtered = base
	topic_obj = None
	if topic:
		topic_obj = next((c for c, _ in topics if c.slug == topic), None)
		filtered = base.filter(LearnArticle.category_id == (topic_obj.id if topic_obj else -1))
	text = func.coalesce(LearnArticle.summary, '') + ' ' + func.coalesce(LearnArticle.body_text, '')
	rows = filtered.with_entities(
		LearnArticle,
		func.ts_headline('english', LearnArticle.title, tsquery, f'{_HEADLINE_OPTIONS}, HighlightAll=true'),
		func.ts_headline('english', text, tsquery, _HEADLINE_OPTIONS),
	).limit(limit).all()
	total = sum(counts.values()) if not topic else sum(n for c, n in topics if c is topic_obj)
	return {'rows': [{'article': a, 'title': _marked(t), 'snippet': _marked(s)} for a, t, s in rows],
		'total': total, 'topics': topics, 'topic': topic_obj}


def _search_context(q, topic, article_type):
	results = search_articles(q, current_user, topic=topic, article_type=article_type)
	return dict(q=q, topic_slug=topic or '', article_type=article_type or '', results=results)


def _search_args():
	q = (request.args.get('q') or '').strip()[:200]
	topic = (request.args.get('topic') or '').strip()[:80] or None
	article_type = request.args.get('type') if request.args.get('type') in ARTICLE_TYPES else None
	return q, topic, article_type


# ---- pages -----------------------------------------------------------------------------

def _common():
	return dict(topic_icon=topic_icon, topic_hue=topic_hue, short_date=short_date, short_day=short_day,
		iso_date=iso_date, minutes_label=minutes_label, plural=plural, short_names=short_names, is_new=is_new,
		article_link=article_link, type_labels=ARTICLE_TYPE_LABELS, site_name=SITE_NAME, absolute=absolute)


@learn.route('')
def index():
	q, topic, article_type = _search_args()
	if is_htmx():
		return render_template('learn/public/_results.html', popular=POPULAR_SEARCHES,
			**_search_context(q, topic, article_type), **_common())
	articles = readable().all()
	paths = published_paths(current_user)
	recent = articles[:6]
	made_with = [dict(product_card_info(p, current_user), article=a)
		for p, a in products_with_guides(articles, current_user, limit=4)]
	response = make_response(render_template('learn/public/index.html', title='Learn', articles=articles,
		paths=paths[:4], all_paths=len(paths), topics=topic_cards(articles), recent=recent,
		notes=change_notes(recent), stats=home_stats(articles, paths), made_with=made_with,
		role_profiles=ROLE_PROFILES, popular=POPULAR_SEARCHES, new_url=optional_url('learn.new'),
		canonical=absolute(url_for('learn.index')), **_search_context(q, topic, article_type), **_common()))
	return _set_noindex(response) if q else response


@learn.route('/search')
def search():
	q, topic, article_type = _search_args()
	template = 'learn/public/_results.html' if is_htmx() else 'learn/public/search.html'
	response = make_response(render_template(template, title=f'Search: {q}' if q else 'Search Learn',
		popular=POPULAR_SEARCHES, **_search_context(q, topic, article_type), **_common()))
	return _set_noindex(response)


def _list_filters(query):
	sort = request.args.get('sort') if request.args.get('sort') in SORTS else 'updated'
	article_type = request.args.get('type') if request.args.get('type') in ARTICLE_TYPES else None
	types = Counter(t for (t,) in query.with_entities(LearnArticle.article_type).order_by(None))
	if article_type:
		query = query.filter(LearnArticle.article_type == article_type)
	if sort == 'az':
		query = query.order_by(None).order_by(func.lower(LearnArticle.title), LearnArticle.id)
	return query.all(), sort, article_type, types


@learn.route('/category/<slug>')
def topic(slug):
	category = db.session.query(LearnCategory).filter(LearnCategory.slug == slug).first()
	if category is None:
		abort(404)
	articles, sort, article_type, types = _list_filters(readable().filter(LearnArticle.category_id == category.id))
	paths = [p for p in published_paths(current_user) if p['category'] is not None and p['category'].id == category.id]
	return render_template('learn/public/topic.html', title=category.name, category=category, articles=articles,
		sort=sort, sorts=SORTS, article_type=article_type, types=types, paths=paths, total=sum(types.values()),
		notes=change_notes(articles), canonical=absolute(url_for('learn.topic', slug=category.slug)), **_common())


@learn.route('/tag/<slug>')
def tag(slug):
	tag_obj = db.session.query(LearnTag).filter(LearnTag.slug == slug).first()
	if tag_obj is None:
		abort(404)
	query = readable().filter(LearnArticle.tags.any(LearnTag.id == tag_obj.id))
	articles, sort, article_type, types = _list_filters(query)
	total = sum(types.values())
	response = make_response(render_template('learn/public/tag.html', title=tag_obj.name, tag=tag_obj,
		articles=articles, sort=sort, sorts=SORTS, article_type=article_type, types=types, total=total,
		notes=change_notes(articles), thin=total < THIN_TAG,
		canonical=absolute(url_for('learn.tag', slug=tag_obj.slug)), **_common()))
	return _set_noindex(response) if total < THIN_TAG else response


@learn.route('/paths')
def paths():
	return render_template('learn/public/paths.html', title='Learning paths', paths=published_paths(current_user),
		canonical=absolute(url_for('learn.paths')), **_common())


@learn.route('/paths/<slug>')
def path(slug):
	path_obj = db.session.query(LearnPath).filter(LearnPath.slug == slug).first()
	if path_obj is None or (path_obj.status != 'published' and not perm.can_manage_learn(current_user)):
		abort(404)
	items = [i for i in path_obj.items if i.article is not None and i.article.status == 'published'
		and perm.can_read_article(current_user, i.article)]
	view = path_view(path_obj, items)
	sections = []
	for item in items:
		label = item.section_label or ''
		if not sections or sections[-1][0] != label:
			sections.append((label, []))
		sections[-1][1].append(item)
	response = make_response(render_template('learn/public/path.html', title=path_obj.title, p=view,
		sections=sections, canonical=absolute(url_for('learn.path', slug=path_obj.slug)), **_common()))
	return _set_noindex(response) if path_obj.status != 'published' else response


@learn.route('/<slug>')
def article(slug):
	item = db.session.query(LearnArticle).filter(LearnArticle.slug == slug).first()
	if item is None:
		old = service.lookup_redirect(service.article_path(slug))
		if old is not None:
			target = old.article
			if target is not None and perm.can_read_article(current_user, target):
				db.session.commit()
				return redirect(url_for('learn.article', slug=target.slug, **_keep_path_arg()), code=old.status_code or 301)
			if target is None and old.to_url:
				db.session.commit()
				return redirect(old.to_url, code=old.status_code or 301)
			db.session.rollback()
		abort(404)
	if not perm.can_read_article(current_user, item):
		abort(404)
	viewer = current_user
	providers = embed_providers(item)
	origins = [EMBED_ORIGINS[p] for p in providers if p in EMBED_ORIGINS]
	if origins:
		allow_frames(*origins)
	path_ctx = article_path_context(item, viewer, request.args.get('path')) if item.is_readable else None
	exclude = {a.id for a in (path_ctx['previous'], path_ctx['next']) if a is not None} if path_ctx else set()
	related = related_articles(item, viewer, exclude_ids=exclude) if item.is_readable else []
	made_with = products_with_guides([item], viewer) if item.is_readable else []
	responses = sorted({p.emergency_id for p, _ in made_with if p.emergency_id})
	seo = seo_of(item)
	indexable = item.status == 'published' and item.visibility == 'public' and not (seo and seo.noindex)
	feedback = None
	if perm.can_edit_article(viewer, item):
		feedback = dict(db.session.query(LearnFeedback.helpful, func.count()).filter(
			LearnFeedback.article_id == item.id).group_by(LearnFeedback.helpful).all())
	response = make_response(render_template('learn/public/article.html', title=item.title, article=item,
		body=article_html(item, viewer), can_edit=perm.can_edit_article(viewer, item), edit_url=edit_url(item),
		people=author_people(item, viewer), path_ctx=path_ctx, related=related,
		made_with=[product_card_info(p, viewer) for p, _ in made_with[:3]], made_with_total=len(made_with),
		response_count=len(responses), history=history(item, viewer) if item.is_readable else [],
		show_toc=len(item.toc or []) >= TOC_MIN_ITEMS, indexable=indexable, providers=providers,
		canonical=absolute(url_for('learn.article', slug=item.slug)),
		seo_title=(seo.seo_title if seo and seo.seo_title else item.title),
		description=meta_description((seo.seo_description if seo else None) or item.summary or item.body_text),
		licence=LICENCE, slack_url=SLACK_URL, feedback_counts=feedback, json_ld=article_json_ld(item), **_common()))
	if not indexable:
		_set_noindex(response)
	return response


def _keep_path_arg():
	wanted = request.args.get('path')
	return {'path': wanted} if wanted and service.slugify(wanted) == wanted else {}


def article_json_ld(item):
	"""TechArticle + BreadcrumbList (03 §9). Authors link to profiles only when public."""
	if item.status != 'published' or item.visibility != 'public':
		return None
	authors = []
	for a in item.authors:
		person = {'@type': 'Person', 'name': a.display_name}
		if a.user is not None and a.user.status == 'Active' and not a.user.private_profile:
			person['url'] = absolute(url_for('users.view_profile', id=a.user_id))
		authors.append(person)
	crumbs = [{'@type': 'ListItem', 'position': 1, 'name': 'Learn', 'item': absolute(url_for('learn.index'))}]
	if item.category:
		crumbs.append({'@type': 'ListItem', 'position': 2, 'name': item.category.name,
			'item': absolute(url_for('learn.topic', slug=item.category.slug))})
	data = {'@context': 'https://schema.org', '@graph': [{
		'@type': 'TechArticle', 'headline': item.title, 'description': meta_description(item.summary or item.body_text),
		'inLanguage': item.language, 'datePublished': iso_date(item.published_at),
		'dateModified': iso_date(item.last_published_at), 'author': authors,
		'publisher': {'@type': 'Organization', 'name': 'Surge Information Management Support (SIMS)', 'url': site_root()},
		'license': LICENCE[1], 'timeRequired': f'PT{item.reading_minutes}M',
		'mainEntityOfPage': absolute(url_for('learn.article', slug=item.slug)),
		'keywords': ', '.join(t.name for t in item.tags) or None,
	}, {'@type': 'BreadcrumbList', 'itemListElement': crumbs}]}
	data['@graph'][0] = {k: v for k, v in data['@graph'][0].items() if v not in (None, '', [])}
	return data


# ---- feedback --------------------------------------------------------------------------

def _feedback_article(slug):
	item = db.session.query(LearnArticle).filter(LearnArticle.slug == slug).first()
	if item is None or item.status != 'published' or not perm.can_read_article(current_user, item):
		abort(404)
	return item


@learn.route('/<slug>/feedback')
def feedback_form(slug):
	item = _feedback_article(slug)
	response = make_response(render_template('learn/public/_feedback.html', article=item, state='ask'))
	return _set_noindex(response)


@learn.route('/<slug>/feedback', methods=['POST'])
@limiter.limit('20 per hour')
def feedback(slug):
	item = _feedback_article(slug)
	answer = request.form.get('helpful')
	if answer not in ('yes', 'no'):
		abort(400)
	# a field people can't see: anything in it is a bot, which gets the same thanks
	if not (request.form.get('website') or '').strip():
		comment = (request.form.get('comment') or '').strip()[:2000] or None
		db.session.add(LearnFeedback(article_id=item.id, revision_id=item.published_revision_id, helpful=answer == 'yes',
			comment=comment, user_id=current_user.id if perm.is_signed_in(current_user) else None))
		db.session.commit()
	return _set_noindex(make_response(render_template('learn/public/_feedback.html', article=item, state='thanks',
		helpful=answer == 'yes')))


# ---- media -----------------------------------------------------------------------------

def _media_pattern(media_id):
	return f'learn-media:{int(media_id)}([^0-9]|$)'


def can_view_media(viewer, media):
	"""As the articles that use it: anyone, if a public published article shows it; members,
	if a members-only one does; otherwise whoever may edit an article whose text (any
	revision) uses it, its uploader, and Learn editors."""
	pattern = _media_pattern(media.id)
	users = db.session.query(LearnArticle).filter(LearnArticle.status.in_(('published', 'archived')),
		LearnArticle.published_revision_id.isnot(None), LearnArticle.body_markdown.op('~')(pattern))
	for a in users:
		if perm.can_read_article(viewer, a):
			return True
	if not perm.is_signed_in(viewer):
		return False
	if media.uploaded_by_id == viewer.id or perm.is_learn_editor(viewer):
		return True
	drafts = (db.session.query(LearnArticle).join(LearnRevision, LearnRevision.article_id == LearnArticle.id)
		.filter(LearnRevision.body_markdown.op('~')(pattern)).distinct())
	return any(perm.can_edit_article(viewer, a) for a in drafts)


@learn.route('/media/<int:media_id>')
@learn.route('/media/<int:media_id>/<variant>')
def media(media_id, variant=None):
	from SIMS_Portal.storage import NotFound, get_storage, guess_type
	item = db.session.get(LearnMedia, media_id)
	if item is None or not can_view_media(current_user, item):
		abort(404)
	key = item.storage_key
	if variant is not None:
		if not _VARIANT_RE.match(variant):
			abort(404)
		key = (item.variants or {}).get(variant) or item.storage_key
	content_type = (item.content_type if key == item.storage_key else None) or guess_type(key)
	inline = content_type in MEDIA_INLINE_TYPES
	try:
		response = get_storage().download_response(key, filename=item.filename, inline=inline,
			content_type=content_type if inline else None)
	except NotFound:
		abort(404)
	response.headers['X-Robots-Tag'] = 'noindex'
	return response


# ---- sitemap and feed ------------------------------------------------------------------

def _public_published():
	return (db.session.query(LearnArticle).filter(LearnArticle.status == 'published',
		LearnArticle.visibility == 'public', LearnArticle.published_revision_id.isnot(None))
		.order_by(LearnArticle.last_published_at.desc().nullslast(), LearnArticle.id.desc()))


@learn.route('/sitemap.xml')
def sitemap():
	from flask_login import AnonymousUserMixin
	articles = [a for a in _public_published() if not (seo_of(a) and seo_of(a).noindex)]
	tag_counts = dict(db.session.query(learn_article_tag.c.tag_id, func.count()).join(
		LearnArticle, LearnArticle.id == learn_article_tag.c.article_id).filter(LearnArticle.id.in_(
			[a.id for a in articles] or [-1])).group_by(learn_article_tag.c.tag_id).all())
	urls = [(absolute(url_for('learn.index')), articles[0].last_published_at if articles else None)]
	urls += [(absolute(url_for('learn.article', slug=a.slug)), a.last_published_at) for a in articles]
	topics = {a.category_id for a in articles if a.category_id}
	for c in db.session.query(LearnCategory).filter(LearnCategory.id.in_(topics or [-1])):
		urls.append((absolute(url_for('learn.topic', slug=c.slug)), None))
	for t in db.session.query(LearnTag).filter(LearnTag.id.in_([k for k, n in tag_counts.items() if n >= THIN_TAG] or [-1])):
		urls.append((absolute(url_for('learn.tag', slug=t.slug)), None))
	paths_ = published_paths(AnonymousUserMixin())
	if paths_:
		urls.append((absolute(url_for('learn.paths')), None))
		urls += [(absolute(p['href']), None) for p in paths_]
	body = render_template('learn/public/sitemap.xml', urls=urls, iso_date=iso_date)
	response = make_response(body)
	response.mimetype = 'application/xml'
	return response


@learn.route('/feed.xml')
def feed():
	articles = [a for a in _public_published().limit(FEED_SIZE * 2) if not (seo_of(a) and seo_of(a).noindex)][:FEED_SIZE]
	body = render_template('learn/public/feed.xml', articles=articles, absolute=absolute, site_name=SITE_NAME,
		updated=articles[0].last_published_at if articles else datetime.utcnow(), meta_description=meta_description)
	response = make_response(body)
	response.mimetype = 'application/atom+xml'
	return response


# ---- Portal: guides for an emergency (its Learning tab) --------------------------------

def guides_for_emergency(emergency, viewer):
	"""[(article, [products])]: articles this response's products were made with."""
	from SIMS_Portal.models import Portfolio
	products = (db.session.query(Portfolio).filter(Portfolio.emergency_id == emergency.id,
		Portfolio.learning_site_url.isnot(None), Portfolio.learning_site_url != '').all())
	if not products:
		return []
	articles = readable(viewer).all()
	keys = article_url_keys(articles)
	found = defaultdict(list)
	for p in products:
		a = _match_article(p.learning_site_url, keys)
		if a is not None and perm.can_view_product(viewer, p):
			found[a].append(p)
	return sorted(found.items(), key=lambda kv: (-len(kv[1]), kv[0].title.lower()))


@learn.route('/emergency/<int:emergency_id>/guides')
def emergency_guides(emergency_id):
	from SIMS_Portal.models import Emergency
	emergency = db.session.get(Emergency, emergency_id)
	if emergency is None or not perm.can_view_emergency(current_user, emergency):
		abort(404)
	return render_template('learn/public/_emergency_guides.html', guides=guides_for_emergency(emergency, current_user),
		emergency=emergency, **_common())


# ---- old learn-sims.org links ----------------------------------------------------------

OLD_SITE_HOSTS = frozenset({'learn-sims.org', 'www.learn-sims.org'})


@learn.app_template_global('learn_href')
def learn_href(url):
	"""The /learn address for a learn-sims.org link (an article through the import's
	redirect map, a /category/<slug>/ page as its topic, the home page as /learn), keeping
	any #fragment. Anything else, or an old page with no published counterpart, comes back
	unchanged."""
	url = (url or '').strip()
	try:
		parts = urlsplit(url if '://' in url else 'https://' + url)
	except ValueError:
		return url
	if (parts.hostname or '').lower() not in OLD_SITE_HOSTS:
		return url
	fragment = '#' + parts.fragment if parts.fragment else ''
	path = '/' + parts.path.strip('/') + '/' if parts.path.strip('/') else '/'
	if path == '/':
		return url_for('learn.index') + fragment
	m = re.match(r'^/category/([a-z0-9-]+)/$', path)
	if m:
		if db.session.query(LearnCategory.id).filter(LearnCategory.slug == m.group(1)).first():
			return url_for('learn.topic', slug=m.group(1)) + fragment
		return url
	row = (db.session.query(LearnArticle.slug)
	       .join(LearnRedirect, LearnRedirect.article_id == LearnArticle.id)
	       .filter(func.lower(LearnRedirect.from_path) == path.lower(), LearnArticle.status == 'published')
	       .first())
	if row is None:
		# WordPress post slugs are unique site-wide, so /<any category>/<slug>/ still names the
		# post after a category rename the import never saw (e.g. standard-operating-procedures)
		segments = path.strip('/').split('/')
		if len(segments) >= 2:
			row = (db.session.query(LearnArticle.slug)
			       .filter(LearnArticle.slug == segments[-1].lower(), LearnArticle.status == 'published').first())
	return url_for('learn.article', slug=row.slug) + fragment if row else url
