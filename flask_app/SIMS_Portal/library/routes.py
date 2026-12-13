"""
The template library (/library), template pages, new versions of any product, stored-file
downloads and "derived from" links. Who may do what is in SIMS_Portal/permissions.py.
"""
import os

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import cast, func, or_
from sqlalchemy.types import Text

from SIMS_Portal import db
from SIMS_Portal.library import lineage as lin
from SIMS_Portal.library.forms import TemplateForm, VersionForm
from SIMS_Portal.library.versions import add_source_files, add_version, versions_of
from SIMS_Portal.library.vocab import (
	HAZARDS, LANGUAGES, OPEN_LICENSES, REGIONS, SOFTWARE, clean_tags, format_for, keep_known,
)
from SIMS_Portal.main.utils import send_error_message
from SIMS_Portal.models import (
	Assignment, Emergency, Log, Portfolio, ProductAsset, ProductTemplate, ProductVersion, User,
)
from SIMS_Portal.permissions import (
	can_add_template, can_download_product_file, can_edit_lineage, can_edit_template, can_publish_template,
	can_upload_product_version, can_view_template, deny,
)
from SIMS_Portal.portfolios.tasks import after_product_upload
from SIMS_Portal.portfolios.utils import deny_product_access, store_product_file
from SIMS_Portal.storage import NotFound, get_storage

library = Blueprint('library', __name__)

for _fn in (lin.lineage_of, lin.template_of, versions_of, lin.picker_selected, lin.search_sources_for_picker):
	library.add_app_template_global(_fn)
library.add_app_template_global(lin.page_url, 'library_page_url')

PER_PAGE = 24
SORTS = {'used': 'Most used', 'recent': 'Most recent', 'title': 'Title A to Z'}


def _log(message):
	db.session.add(Log(message=message, user_id=current_user.id))


# ---- the library --------------------------------------------------------------

def _filters():
	args = request.args
	types = current_app.config['PORTFOLIO_TYPES']
	return {
		'q': (args.get('q') or '').strip()[:100],
		'software': args.get('software') if args.get('software') in SOFTWARE else '',
		'type': args.get('type') if args.get('type') in types else '',
		'hazard': args.get('hazard') if args.get('hazard') in HAZARDS else '',
		'region': args.get('region') if args.get('region') in REGIONS else '',
		'language': args.get('language') if args.get('language') in LANGUAGES else '',
		'sort': args.get('sort') if args.get('sort') in SORTS else 'used',
	}


def _latest_version_subquery():
	return db.session.query(ProductVersion.product_id.label('product_id'), func.max(ProductVersion.created_at).label('at')) \
		.group_by(ProductVersion.product_id).subquery()


def library_query(user, filters):
	"""(Portfolio, Emergency, ProductTemplate, User, used, updated) for each template the user may see."""
	used = lin.used_count_subquery(user)
	latest = _latest_version_subquery()
	used_n = func.coalesce(used.c.n, 0)
	updated = func.coalesce(latest.c.at, Portfolio.created_at)
	query = db.session.query(Portfolio, Emergency, ProductTemplate, User, used_n.label('used'), updated.label('updated')) \
		.join(ProductTemplate, ProductTemplate.product_id == Portfolio.id) \
		.outerjoin(Emergency, Emergency.id == Portfolio.emergency_id) \
		.outerjoin(User, User.id == Portfolio.creator_id) \
		.outerjoin(used, used.c.source_id == Portfolio.id) \
		.outerjoin(latest, latest.c.product_id == Portfolio.id) \
		.filter(lin.listable_condition(user))
	if filters.get('q'):
		like = f"%{filters['q']}%"
		query = query.filter(or_(Portfolio.title.ilike(like), Portfolio.description.ilike(like),
		                         cast(ProductTemplate.tags, Text).ilike(like), ProductTemplate.usage_notes.ilike(like)))
	if filters.get('software'):
		query = query.filter(ProductTemplate.software.contains([filters['software']]))
	if filters.get('type'):
		query = query.filter(Portfolio.type == filters['type'])
	if filters.get('hazard'):
		query = query.filter(or_(ProductTemplate.hazards.contains([filters['hazard']]), ProductTemplate.hazards.contains(['Any hazard'])))
	if filters.get('region'):
		query = query.filter(or_(ProductTemplate.regions.contains([filters['region']]), ProductTemplate.regions.contains(['Global'])))
	if filters.get('language'):
		query = query.filter(ProductTemplate.languages.contains([filters['language']]))
	sort = filters.get('sort', 'used')
	if sort == 'title':
		order = (func.lower(Portfolio.title).asc(), Portfolio.id.asc())
	elif sort == 'recent':
		order = (updated.desc().nullslast(), Portfolio.id.desc())
	else:
		order = (used_n.desc(), updated.desc().nullslast(), Portfolio.id.desc())
	return query.order_by(*order)


def _upload_assignments():
	if not current_user.is_authenticated:
		return []
	return db.session.query(Assignment, Emergency).join(Emergency, Emergency.id == Assignment.emergency_id) \
		.filter(Assignment.user_id == current_user.id, Assignment.assignment_status != 'Removed',
		        Emergency.emergency_status != 'Removed') \
		.order_by(Assignment.start_date.desc().nullslast()).limit(6).all()


@library.route('/library')
def library_index():
	filters = _filters()
	page = request.args.get('page', 1, type=int)
	results = library_query(current_user, filters).paginate(page=page, per_page=PER_PAGE, error_out=False)
	total = library_query(current_user, {}).count()

	def library_url(**overrides):
		params = {**filters, **overrides}
		defaults = {'sort': 'used', 'page': 1}
		return url_for('library.library_index', **{k: v for k, v in params.items() if v and defaults.get(k) != v})

	context = dict(
		title='Template library', results=results, filters=filters, total=total, sorts=SORTS,
		active_filters=any(filters[k] for k in ('q', 'software', 'type', 'hazard', 'region', 'language')),
		software_list=SOFTWARE, type_list=current_app.config['PORTFOLIO_TYPES'], hazards=HAZARDS, regions=REGIONS,
		languages=LANGUAGES, library_url=library_url,
	)
	if request.headers.get('HX-Request') and not request.headers.get('HX-History-Restore-Request'):
		response = current_app.make_response(render_template('library/_results.html', **context))
		response.headers['HX-Push-Url'] = library_url(page=None)
		return response
	return render_template('library/index.html', **context)


# ---- one template ---------------------------------------------------------------

def _template_or_404(id):
	product = db.session.get(Portfolio, id)
	template = lin.template_of(product)
	if product is None or template is None:
		abort(404)
	return product, template


@library.route('/library/<int:id>')
def view_template(id):
	product = db.session.get(Portfolio, id)
	if product is None:
		abort(404)
	template = lin.template_of(product)
	if template is None:
		# not (or no longer) a template: its product page says so, or refuses
		return redirect(url_for('portfolios.view_portfolio', id=id))
	if not can_view_template(current_user, template, product):
		return deny_product_access()
	emergency = db.session.get(Emergency, product.emergency_id) if product.emergency_id else None
	creator = db.session.get(User, product.creator_id) if product.creator_id else None
	made_from_this = lin.derived_from_product(product, current_user, limit=48)
	return render_template(
		'library/template.html', title=product.title, product=product, template=template, emergency=emergency,
		creator=creator, versions=versions_of(product), sources=lin.sources_of(product, current_user),
		made_from_this=made_from_this, used_count=lin.derived_query(product, current_user).count(),
		upload_assignments=_upload_assignments(), open_licenses=OPEN_LICENSES,
	)


def _apply_template_form(form, template):
	template.software = keep_known(form.software.data, SOFTWARE)
	template.hazards = keep_known(form.hazards.data, HAZARDS)
	template.regions = keep_known(form.regions.data, REGIONS)
	template.languages = keep_known(form.languages.data, LANGUAGES)
	template.tags = clean_tags(form.tags.data)
	template.license = form.license.data or None
	template.usage_notes = (form.usage_notes.data or '').strip() or None


@library.route('/library/new', methods=['GET', 'POST'])
@login_required
def new_template():
	"""Add a template: upload a new one, or (?product=<id>) offer one of your products."""
	product = None
	product_id = request.args.get('product', type=int)
	if product_id:
		product = db.session.get(Portfolio, product_id)
		if product is None:
			abort(404)
		if not can_add_template(current_user, product):
			return deny()
		if lin.template_of(product) is not None:
			return redirect(url_for('library.edit_template', id=product.id))
	elif not can_add_template(current_user):
		return deny()

	form = TemplateForm(require_file=product is None)
	if request.method == 'GET' and product is not None:
		form.title.data, form.type.data, form.description.data = product.title, product.type, product.description
	context = dict(title='Add to the template library', form=form, product=product,
	               cancel_url=url_for('portfolios.view_portfolio', id=product.id) if product else url_for('library.library_index'))

	if form.validate_on_submit():
		try:
			if product is None:
				upload = form.file.data
				stored = store_product_file(upload, current_user.id, form.type.data)
				product = Portfolio(
					title=form.title.data.strip(), type=form.type.data, description=form.description.data,
					format=format_for(upload.filename), local_file=stored['file_filename'], image_file=format_for(upload.filename) + '.png',
					product_status='Personal', external=False, creator_id=current_user.id, emergency_id=None,
				)
				db.session.add(product)
				db.session.flush()
				db.session.add(ProductAsset(product_id=product.id, kind='original', storage_key=stored['storage_key'], filename=stored['filename'],
				                            content_type=stored['content_type'], size_bytes=stored['size_bytes']))
				needs_cover = True
			else:
				product.title, product.type, product.description = form.title.data.strip(), form.type.data, form.description.data
				needs_cover = False
			template = ProductTemplate(product_id=product.id, created_by_id=current_user.id)
			_apply_template_form(form, template)
			db.session.add(template)
			add_source_files(product, form.source_files.data, current_user)
			lin.add_sources(product, lin.parse_ids(request.form.getlist('derived_from')), current_user)
			_log(f'[INFO] User {current_user.id} added product {product.id} ({product.title}) to the template library.')
			db.session.commit()
		except Exception as e:
			db.session.rollback()
			current_app.logger.error(f'Adding a template failed: {e}')
			send_error_message(f'[ERROR] Adding a template failed: {e}')
			flash('The template could not be saved. Please try again in a few minutes.', 'danger')
			if product_id:
				context['product'] = db.session.get(Portfolio, product_id)
			return render_template('library/form.html', **context)
		if needs_cover:
			after_product_upload(product, needs_cover=True)
		flash(f'{product.title} is in the template library.', 'success')
		return redirect(url_for('library.view_template', id=product.id))
	return render_template('library/form.html', **context)


@library.route('/library/<int:id>/edit', methods=['GET', 'POST'])
@login_required
def edit_template(id):
	product, template = _template_or_404(id)
	if not can_edit_template(current_user, template, product):
		return deny()
	form = TemplateForm(require_file=False)
	if request.method == 'GET':
		form.title.data, form.type.data, form.description.data = product.title, product.type, product.description
		form.software.data, form.hazards.data, form.regions.data = template.software, template.hazards, template.regions
		form.languages.data, form.tags.data = template.languages, ', '.join(template.tags or [])
		form.license.data, form.usage_notes.data = template.license or '', template.usage_notes
	if form.validate_on_submit():
		product.title, product.type, product.description = form.title.data.strip(), form.type.data, form.description.data
		_apply_template_form(form, template)
		if template.public and template.license not in OPEN_LICENSES:
			template.public = False
			flash('The template is members-only again: only openly licensed templates can be public.', 'warning')
		try:
			added = add_source_files(product, form.source_files.data, current_user)
			_log(f'[INFO] User {current_user.id} edited template {product.id} ({product.title}).')
			db.session.commit()
		except Exception as e:
			db.session.rollback()
			current_app.logger.error(f'Saving template source files failed: {e}')
			flash('The source files could not be saved. Please try again in a few minutes.', 'danger')
			return render_template('library/form.html', title='Edit template', form=form, product=product, template=template,
			                       cancel_url=url_for('library.view_template', id=id))
		flash('Template saved.' + (f' {len(added)} source file{"s" if len(added) != 1 else ""} added.' if added else ''), 'success')
		return redirect(url_for('library.view_template', id=id))
	return render_template('library/form.html', title='Edit template', form=form, product=product, template=template,
	                       cancel_url=url_for('library.view_template', id=id))


@library.route('/library/<int:id>/share', methods=['POST'])
@login_required
def share_template(id):
	product, template = _template_or_404(id)
	if not can_publish_template(current_user, template):
		return deny()
	make_public = request.form.get('public') == '1'
	if make_public and template.license not in OPEN_LICENSES:
		flash('Only openly licensed templates can be public. Set an open licence first.', 'warning')
		return redirect(url_for('library.view_template', id=id))
	template.public = make_public
	_log(f'[INFO] User {current_user.id} made template {product.id} {"public" if make_public else "members-only"}.')
	db.session.commit()
	flash('Anyone can now see and download this template.' if make_public else 'Only members can see this template now.', 'success')
	return redirect(url_for('library.view_template', id=id))


@library.route('/library/<int:id>/remove', methods=['POST'])
@login_required
def remove_template(id):
	"""Take a template out of the library. One that only exists in the library (no emergency) is deleted."""
	product, template = _template_or_404(id)
	if not can_edit_template(current_user, template, product):
		return deny()
	db.session.delete(template)
	standalone = product.emergency_id is None
	if standalone:
		product.product_status = 'Removed'
	_log(f'[WARNING] User {current_user.id} took product {product.id} ({product.title}) out of the template library'
	     + (' and deleted it.' if standalone else '.'))
	db.session.commit()
	if standalone:
		flash(f'{product.title} has been deleted.', 'success')
		return redirect(url_for('library.library_index'))
	flash(f'{product.title} is no longer in the template library. The product itself is unchanged.', 'success')
	return redirect(url_for('portfolios.view_portfolio', id=id))


# ---- versions and files (any product) -----------------------------------------

@library.route('/portfolio/<int:id>/versions/new', methods=['GET', 'POST'])
@login_required
def new_version(id):
	product = db.session.get(Portfolio, id)
	if product is None:
		abort(404)
	if not can_upload_product_version(current_user, product):
		return deny()
	template = lin.template_of(product)
	back = lin.page_url(product, template)
	form = VersionForm()
	context = dict(title='Upload a new version', form=form, product=product, template=template, cancel_url=back,
	               versions=versions_of(product))
	if form.validate_on_submit():
		try:
			version, notices = add_version(product, form.file.data, current_user, note=form.note.data,
			                               source_uploads=form.source_files.data, cover_upload=form.image_file.data)
		except Exception as e:
			db.session.rollback()
			current_app.logger.error(f'Storing a new product version failed: {e}')
			send_error_message(f'[ERROR] Storing a new product version failed: {e}')
			flash('The new version could not be saved. Please try again in a few minutes.', 'danger')
			return render_template('library/version_form.html', **context)
		_log(f'[INFO] User {current_user.id} uploaded version {version.number} of product {product.id} ({product.title}).')
		db.session.commit()
		flash(' '.join([f'Version {version.number} uploaded. The link stays the same.'] + notices), 'success')
		return redirect(back)
	return render_template('library/version_form.html', **context)


@library.route('/portfolio/<int:id>/files/<int:asset_id>')
def download_file(id, asset_id):
	"""One stored file of a product: any version of its file, or a template's source file."""
	product = db.session.get(Portfolio, id)
	asset = db.session.get(ProductAsset, asset_id)
	if product is None or asset is None or asset.product_id != product.id or asset.kind not in ('original', 'source'):
		abort(404)
	if not can_download_product_file(current_user, product, asset, lin.template_of(product)):
		return deny_product_access()
	name = asset.filename or os.path.basename(asset.storage_key)
	if asset.kind == 'original' and product.title:
		_, ext = os.path.splitext(name)
		number = db.session.query(ProductVersion.number).filter(ProductVersion.id == asset.version_id).scalar() if asset.version_id else None
		name = f'{product.title}{" v" + str(number) if number else ""}{ext}'
	try:
		return get_storage().download_response(asset.storage_key, filename=name, content_type=asset.content_type)
	except NotFound:
		abort(404)


# ---- lineage ----------------------------------------------------------------------

@library.route('/portfolio/<int:id>/lineage', methods=['POST'])
@login_required
def add_lineage(id):
	product = db.session.get(Portfolio, id)
	if product is None:
		abort(404)
	if not can_edit_lineage(current_user, product):
		return deny()
	added = lin.add_sources(product, lin.parse_ids(request.form.getlist('derived_from')), current_user)
	if added:
		_log(f'[INFO] User {current_user.id} linked product {product.id} to {added} source(s).')
	db.session.commit()
	flash(f'Added {added} source{"s" if added != 1 else ""}.' if added else 'Nothing new to add.', 'success' if added else 'info')
	return redirect(lin.page_url(product, lin.template_of(product)) + '#lineage')


@library.route('/portfolio/<int:id>/lineage/<int:source_id>/remove', methods=['POST'])
@login_required
def remove_lineage(id, source_id):
	product = db.session.get(Portfolio, id)
	if product is None:
		abort(404)
	if not can_edit_lineage(current_user, product):
		return deny()
	if lin.remove_source(product, source_id):
		_log(f'[INFO] User {current_user.id} unlinked product {product.id} from source {source_id}.')
	db.session.commit()
	flash('Source removed.', 'success')
	return redirect(lin.page_url(product, lin.template_of(product)) + '#lineage')


@library.route('/library/sources')
@login_required
def source_options():
	"""The "made from" picker's results (an htmx fragment): templates and products to link."""
	exclude = lin.parse_ids(request.args.getlist('derived_from') + request.args.getlist('exclude'))
	results = lin.search_sources(current_user, request.args.get('derived_q', ''), exclude=exclude)
	return render_template('library/_source_results.html', results=results, q=request.args.get('derived_q', ''))
