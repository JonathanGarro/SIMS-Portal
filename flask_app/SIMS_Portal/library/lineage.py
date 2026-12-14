"""
"Derived from" links between products, and the queries the library and product pages
share: which products a viewer may list, which templates exist, how often each is reused.

A link says product P was made from source S (a template or an earlier product). Lists
only ever show what the viewer may see: visitors get public products and public
templates, members everything that isn't removed, and removed emergencies stay hidden
from everyone but admins (as in the portfolio gallery).
"""
from flask import request, url_for
from flask_login import current_user
from sqlalchemy import and_, func, or_

from SIMS_Portal import db
from SIMS_Portal.models import Emergency, Portfolio, ProductLineage, ProductTemplate, User
from SIMS_Portal.permissions import is_admin, is_signed_in

MAX_SOURCES = 10


def is_public_condition():
	return and_(Portfolio.product_status == 'Approved', Portfolio.external.is_(True))


def listable_condition(user, template=ProductTemplate):
	"""SQL: products `user` may see in a list. Needs Emergency and `template` outer-joined."""
	conditions = [Portfolio.product_status != 'Removed']
	if not is_admin(user):
		conditions.append(or_(Emergency.id.is_(None), Emergency.emergency_status.is_(None), Emergency.emergency_status != 'Removed'))
	if not is_signed_in(user):
		conditions.append(or_(is_public_condition(), template.public.is_(True)))
	return and_(*conditions)


def listable_products(user):
	"""(Portfolio, Emergency, ProductTemplate) rows the user may see, templates or not."""
	return db.session.query(Portfolio, Emergency, ProductTemplate) \
		.outerjoin(Emergency, Emergency.id == Portfolio.emergency_id) \
		.outerjoin(ProductTemplate, ProductTemplate.product_id == Portfolio.id) \
		.filter(listable_condition(user))


def used_count_subquery(user):
	"""(source_id, n): how many products the user may see were made from each source."""
	derived = db.aliased(Portfolio)
	derived_template = db.aliased(ProductTemplate)
	conditions = [derived.product_status != 'Removed']
	if not is_admin(user):
		conditions.append(or_(Emergency.id.is_(None), Emergency.emergency_status != 'Removed'))
	if not is_signed_in(user):
		conditions.append(or_(and_(derived.product_status == 'Approved', derived.external.is_(True)), derived_template.public.is_(True)))
	return db.session.query(ProductLineage.source_id.label('source_id'), func.count(ProductLineage.id).label('n')) \
		.join(derived, derived.id == ProductLineage.product_id) \
		.outerjoin(Emergency, Emergency.id == derived.emergency_id) \
		.outerjoin(derived_template, derived_template.product_id == derived.id) \
		.filter(*conditions).group_by(ProductLineage.source_id).subquery()


def page_url(product, template=None):
	"""Where a product links to: the library page for a template, else the product page."""
	if template is not None:
		return url_for('library.view_template', id=product.id)
	return url_for('portfolios.view_portfolio', id=product.id)


def _ref(row):
	product, emergency, template = row
	return {
		'id': product.id, 'title': product.title, 'type': product.type, 'product': product,
		'emergency': emergency, 'is_template': template is not None, 'template': template,
		'url': page_url(product, template),
	}


def sources_of(product, user):
	"""What a product was made from, that the user may see, templates first."""
	rows = listable_products(user).join(ProductLineage, ProductLineage.source_id == Portfolio.id) \
		.filter(ProductLineage.product_id == product.id) \
		.order_by(ProductTemplate.id.is_(None), Portfolio.title).all()
	return [_ref(r) for r in rows]


def derived_query(product, user):
	return listable_products(user).join(ProductLineage, ProductLineage.product_id == Portfolio.id) \
		.filter(ProductLineage.source_id == product.id)


def derived_from_product(product, user, limit=None):
	"""Products made from this one that the user may see, newest first."""
	query = derived_query(product, user).order_by(Portfolio.created_at.desc().nullslast(), Portfolio.id.desc())
	if limit:
		query = query.limit(limit)
	return [_ref(r) for r in query.all()]


def lineage_of(product, user=None):
	"""For templates: {'sources': [...], 'used_in': [... up to 6], 'used_count': n}."""
	user = current_user if user is None else user
	if product is None or not getattr(product, 'id', None):
		return {'sources': [], 'used_in': [], 'used_count': 0}
	return {
		'sources': sources_of(product, user),
		'used_in': derived_from_product(product, user, limit=6),
		'used_count': derived_query(product, user).count(),
	}


def template_of(product):
	if product is None or not getattr(product, 'id', None):
		return None
	return db.session.query(ProductTemplate).filter(ProductTemplate.product_id == product.id).first()


# ---- choosing sources ------------------------------------------------------------

def parse_ids(values):
	ids = []
	for value in values or ():
		value = str(value).strip()
		if value.isdigit() and int(value) not in ids:
			ids.append(int(value))
	return ids[:MAX_SOURCES]


def pickable_sources(user, ids):
	"""Of these product ids, the ones `user` may name as sources, in the order given."""
	if not ids or not is_signed_in(user):
		return []
	rows = {r[0].id: r for r in listable_products(user).filter(Portfolio.id.in_(ids)).all()}
	return [_ref(rows[i]) for i in ids if i in rows]


def add_sources(product, ids, user):
	"""Record that `product` was made from these (checked) sources. Returns how many were new.
	Doesn't commit. Skips the product itself, unknown or hidden ids, and products made from
	this one (a two-way link would be a loop)."""
	existing = {s for (s,) in db.session.query(ProductLineage.source_id).filter(ProductLineage.product_id == product.id)}
	made_from_this = {p for (p,) in db.session.query(ProductLineage.product_id).filter(ProductLineage.source_id == product.id)}
	room = MAX_SOURCES - len(existing)
	added = 0
	for ref in pickable_sources(user, [i for i in ids if i != product.id]):
		if added >= room:
			break
		if ref['id'] in existing or ref['id'] in made_from_this:
			continue
		db.session.add(ProductLineage(product_id=product.id, source_id=ref['id'], created_by_id=user.id))
		existing.add(ref['id'])
		added += 1
	return added


def remove_source(product, source_id):
	return db.session.query(ProductLineage).filter(
		ProductLineage.product_id == product.id, ProductLineage.source_id == source_id,
	).delete(synchronize_session=False)


def search_sources(user, q='', exclude=(), limit=12):
	"""Templates and products to offer in the "made from" picker: templates first, then the
	most reused, then the newest. Members only."""
	if not is_signed_in(user):
		return []
	used = used_count_subquery(user)
	query = listable_products(user).outerjoin(used, used.c.source_id == Portfolio.id) \
		.outerjoin(User, User.id == Portfolio.creator_id)
	if exclude:
		query = query.filter(Portfolio.id.notin_(list(exclude)))
	q = (q or '').strip()[:100]
	if q:
		like = f'%{q}%'
		query = query.filter(or_(Portfolio.title.ilike(like), Emergency.emergency_name.ilike(like), Portfolio.type.ilike(like)))
	else:
		# with nothing typed, offer templates only: they are what people start from
		query = query.filter(ProductTemplate.id.isnot(None))
	rows = query.order_by(ProductTemplate.id.is_(None), func.coalesce(used.c.n, 0).desc(),
	                      Portfolio.created_at.desc().nullslast(), Portfolio.id.desc()).limit(limit).all()
	return [_ref(r) for r in rows]


def picker_selected():
	"""Sources already chosen on this request (form re-shown after an error, or ?derived_from=)."""
	values = request.form.getlist('derived_from') if request.method == 'POST' else request.args.getlist('derived_from')
	return pickable_sources(current_user, parse_ids(values))


def search_sources_for_picker(exclude=()):
	"""The picker's first results, before anything is typed: the most reused templates."""
	return search_sources(current_user, '', exclude=exclude)
