"""Learn reader views. OWNED BY THE READER AGENT (phase 2); the foundation left two
working placeholders to build on:

    GET /learn          learn.index    published articles the viewer may read
    GET /learn/<slug>   learn.article  one article; old slugs 301 to the current one;
                                       drafts and articles in review 404 unless the viewer
                                       may edit them

Still to build here (docs/v2/learn/03-reader.md): the home page layout, search
(service.search_query), /learn/category/<slug>, /learn/tag/<slug>, /learn/paths,
GET /learn/media/<int:id>[/<variant>] (render.media_url points there), feedback, sitemap
and feed, the TOC rail, copy buttons, embed facades (data-embed-src on .learn-embed-frame)
and the per-route CSP for embeds. Templates in templates/learn/public/.
"""
from flask import abort, redirect, render_template, url_for
from flask_login import current_user

from SIMS_Portal import db
from SIMS_Portal import permissions as perm
from SIMS_Portal.learn import render as renderer
from SIMS_Portal.learn import service
from SIMS_Portal.learn.blueprint import learn
from SIMS_Portal.learn.models import LearnArticle, LearnCategory


def article_html(article, viewer):
	"""The article body for this viewer, from the cache (re-rendered if the cache is stale)."""
	if article.rendered_html is None or article.renderer_version < renderer.RENDERER_VERSION:
		return renderer.render(article.body_markdown, viewer=viewer).html
	return renderer.finalize(article.rendered_html, viewer)


@learn.route('')
def index():
	articles = service.readable_articles_query(current_user).limit(60).all()
	categories = db.session.query(LearnCategory).order_by(LearnCategory.position, LearnCategory.name).all()
	return render_template('learn/public/index.html', title='Learn', articles=articles, categories=categories)


@learn.route('/<slug>')
def article(slug):
	item = db.session.query(LearnArticle).filter(LearnArticle.slug == slug).first()
	if item is None:
		old = service.lookup_redirect(service.article_path(slug))
		if old is not None:
			target = old.article
			if target is not None and perm.can_read_article(current_user, target):
				db.session.commit()
				return redirect(url_for('learn.article', slug=target.slug), code=old.status_code or 301)
			if target is None and old.to_url:
				db.session.commit()
				return redirect(old.to_url, code=old.status_code or 301)
			db.session.rollback()
		abort(404)
	if not perm.can_read_article(current_user, item):
		abort(404)
	return render_template('learn/public/article.html', title=item.title, article=item,
		body=article_html(item, current_user), can_edit=perm.can_edit_article(current_user, item))
