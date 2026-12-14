"""Portal references in articles ([[member:12]], [[product:99|label]] ...), resolved when the
page is viewed, for that viewer (render.finalize calls this).

A reference the viewer may not see, or one whose target is gone, becomes plain text: the
author's label if there is one, otherwise a neutral phrase. A visitor never learns the
name of a members-only product or a hidden profile from an article (07-build-contract §10).

To add a kind: add it to render.REF_KINDS, a loader below, and a phrase in FALLBACK.
"""
from urllib.parse import urlsplit

from flask import url_for
from markupsafe import Markup, escape

from SIMS_Portal import db
from SIMS_Portal import permissions as perm

FALLBACK = {
	'member': 'a SIMS member', 'emergency': 'an emergency', 'product': 'a SIMS product', 'badge': 'a SIMS badge',
	'article': 'another Learn article',
}


def _url(endpoint, fallback, **values):
	"""A site-relative URL (outside a request Flask would build an absolute one)."""
	try:
		parts = urlsplit(url_for(endpoint, **values))
	except Exception:  # no app context (CLI): the known path still works on the page
		return fallback
	return parts.path + (f'?{parts.query}' if parts.query else '')


def _members(ids, viewer):
	from SIMS_Portal.models import User
	out = {}
	for user in db.session.query(User).filter(User.id.in_(ids)):
		if perm.can_view_profile(viewer, user) and user.status != 'Removed':
			out[str(user.id)] = {'title': f'{user.firstname} {user.lastname}'.strip(),
				'href': _url('users.view_profile', f'/profile/view/{user.id}', id=user.id)}
	return out


def _emergencies(ids, viewer):
	from SIMS_Portal.models import Emergency
	out = {}
	for e in db.session.query(Emergency).filter(Emergency.id.in_(ids)):
		if perm.can_view_emergency(viewer, e):
			out[str(e.id)] = {'title': e.emergency_name,
				'href': _url('emergencies.view_emergency', f'/emergency/{e.id}', id=e.id)}
	return out


def _products(ids, viewer):
	from SIMS_Portal.models import Portfolio
	out = {}
	for p in db.session.query(Portfolio).filter(Portfolio.id.in_(ids)):
		if perm.can_view_product(viewer, p):
			out[str(p.id)] = {'title': p.title, 'sub': p.type,
				'href': _url('portfolios.view_portfolio', f'/portfolio/view/{p.id}', id=p.id)}
	return out


def _badges(ids, viewer):
	from SIMS_Portal.models import Badge
	return {str(b.id): {'title': b.name, 'href': _url('badges.badges', '/badges')}
		for b in db.session.query(Badge).filter(Badge.id.in_(ids))}


def _articles(slugs, viewer):
	from SIMS_Portal.learn import service
	out = {}
	for slug in slugs:
		article = service.find_article(slug)
		if article is not None and perm.can_read_article(viewer, article):
			out[slug] = {'title': article.title, 'href': _url('learn.article', f'/learn/{article.slug}', slug=article.slug)}
	return out


_LOADERS = {'member': _members, 'emergency': _emergencies, 'product': _products, 'badge': _badges}


def resolve(wanted, viewer):
	"""{(kind, target): {'title', 'href'[, 'sub']}} for the references this viewer may follow;
	missing keys mean "show as plain text". One query per kind."""
	by_kind = {}
	for kind, target in wanted:
		if kind and target:
			by_kind.setdefault(kind, set()).add(target)
	resolved = {}
	for kind, targets in by_kind.items():
		if kind == 'article':
			found = _articles(sorted(targets), viewer)
		elif kind in _LOADERS:
			ids = [int(t) for t in targets if t.isdigit()]
			found = _LOADERS[kind](ids, viewer) if ids else {}
		else:
			found = {}
		for target, info in found.items():
			resolved[(kind, target)] = info
	return resolved


def ref_html(info, kind, label_html, display=None):
	"""The markup for one reference. label_html is already-sanitised HTML (or '')."""
	label = Markup(label_html) if label_html and label_html.strip() else None
	if display == 'download':
		if info is None:
			return Markup('<p>{}</p>').format(label or FALLBACK.get(kind, ''))
		return Markup(
			'<div class="learn-file"><span class="learn-file__ic" aria-hidden="true">'
			'<svg class="ui-icon" aria-hidden="true" focusable="false"><use href="#i-file"/></svg></span>'
			'<span><span class="learn-file__name">{title}</span><br><span class="learn-file__meta">{sub}</span></span>'
			'<a class="ui-btn ui-btn--secondary ui-btn--sm" href="{href}">Open in the Portal'
			'<span class="sr-only"> {title}</span></a></div>'
		).format(title=info['title'], sub=info.get('sub') or 'Portal library', href=info['href'])
	if info is None:
		return escape(FALLBACK.get(kind, '')) if label is None else label
	return Markup('<a class="portal" href="{}">{}</a>').format(info['href'], label or info['title'])
