import os

from flask import (
	request, render_template, url_for, flash, redirect,
	jsonify, Blueprint, current_app, send_from_directory, abort
)
from flask_login import (
	current_user, login_required
)
from sqlalchemy import desc, func, or_, and_, not_, extract

from SIMS_Portal import db
from SIMS_Portal.models import (
	User, Assignment, Emergency, NationalSociety, Portfolio,
	EmergencyType, Documentation, Log, ProductAsset
)
from SIMS_Portal.portfolios.forms import PortfolioUploadForm, NewDocumentationForm
from SIMS_Portal.main.utils import send_error_message
from SIMS_Portal.permissions import (
	active_coordinators, can_add_documentation, can_connect_documentation, can_edit_product, can_review_products,
	can_set_documentation_author, can_upload_archive_product, can_upload_to_assignment, can_view_emergency, deny, is_admin
)
from SIMS_Portal.portfolios.utils import (
	get_full_portfolio, store_product_file, save_cover_image,
	can_view_product, deny_product_access, emergency_products_query,
	read_upload, product_cover_url, product_file_size,
	original_asset, legacy_file_path, COVER_PREFIX,
)
from SIMS_Portal.portfolios.covers import render_cover, encode_cover
from SIMS_Portal.portfolios.tasks import after_product_upload
from SIMS_Portal.portfolios.reviews import (
	REJECT_REASONS, ReviewConflict, ReviewError, ReviewNotAllowed, can_resubmit, decide_product_review,
	is_review_overdue, last_decision, resubmit_product_review, review_history, review_waiting_since, wait_seconds_in_words,
)
from SIMS_Portal.notifications import notify
from SIMS_Portal.storage import get_storage, NotFound
from SIMS_Portal.portal_admin.inbox import wait_in_words
from SIMS_Portal.library.lineage import add_sources, parse_ids, template_of

portfolios = Blueprint('portfolios', __name__)

# templates tell covers from type tiles with these (see utils.product_cover_url)
portfolios.add_app_template_global(product_cover_url)
portfolios.add_app_template_global(product_file_size)
# review waiting times and reasons (see reviews.py)
portfolios.add_app_template_global(review_waiting_since)
portfolios.add_app_template_global(is_review_overdue)
portfolios.add_app_template_global(wait_in_words, 'review_wait_in_words')
portfolios.add_app_template_global(wait_seconds_in_words, 'review_wait_seconds')



@portfolios.app_template_filter('groupby_month')
def groupby_month(rows):
	"""Gallery rows grouped by upload month, in their current order: [('December 2026', [rows])]."""
	groups = []
	for row in rows:
		created = row.Portfolio.created_at
		label = created.strftime('%B %Y') if created else 'Undated'
		if groups and groups[-1][0] == label:
			groups[-1][1].append(row)
		else:
			groups.append((label, [row]))
	return groups


GALLERY_PER_PAGE = 24
GALLERY_SORTS = {
	'new': ('Newest', lambda: (Portfolio.created_at.desc().nullslast(), Portfolio.id.desc())),
	'old': ('Oldest', lambda: (Portfolio.created_at.asc().nullsfirst(), Portfolio.id.asc())),
	'title': ('Title A to Z', lambda: (func.lower(Portfolio.title).asc(), Portfolio.id.asc())),
}
GALLERY_VISIBILITY = {'public': 'Public', 'pending': 'Awaiting review', 'members': 'Members only'}


def _gallery_base(public):
	"""Every product the viewer may see in the gallery, joined to its author and emergency."""
	query = db.session.query(Portfolio, User, Emergency).outerjoin(User, User.id == Portfolio.creator_id).join(Emergency, Emergency.id == Portfolio.emergency_id)
	if public:
		query = query.filter(Portfolio.external == True, Portfolio.product_status == 'Approved')  # noqa: E712
	else:
		query = query.filter(Portfolio.product_status != 'Removed')
	if not is_admin(current_user):
		# removed emergencies stay hidden from everyone but admins
		query = query.filter(or_(Emergency.emergency_status.is_(None), Emergency.emergency_status != 'Removed'))
	return query


def _gallery_filters(public):
	"""The filters in the URL, cleaned: unknown values are dropped rather than erroring."""
	args = request.args
	types = current_app.config['PORTFOLIO_TYPES']
	filters = {
		'q': (args.get('q') or '').strip()[:100],
		'type': args.get('type') if args.get('type') in types else '',
		'emergency': args.get('emergency', type=int),
		'year': args.get('year', type=int),
		'visibility': '' if public else (args.get('visibility') if args.get('visibility') in GALLERY_VISIBILITY else ''),
		'sort': args.get('sort') if args.get('sort') in GALLERY_SORTS else 'new',
		'view': 'list' if args.get('view') == 'list' else 'grid',
	}
	return filters


def _apply_gallery_filters(query, filters, public, skip=()):
	if filters['q'] and 'q' not in skip:
		like = f"%{filters['q']}%"
		fields = [Portfolio.title, Portfolio.description, Emergency.emergency_name]
		if not public:
			fields += [User.firstname, User.lastname, func.concat(User.firstname, ' ', User.lastname)]
		query = query.filter(or_(*[f.ilike(like) for f in fields]))
	if filters['type'] and 'type' not in skip:
		query = query.filter(Portfolio.type == filters['type'])
	if filters['emergency'] and 'emergency' not in skip:
		query = query.filter(Portfolio.emergency_id == filters['emergency'])
	if filters['year'] and 'year' not in skip:
		query = query.filter(extract('year', Portfolio.created_at) == filters['year'])
	if filters['visibility'] and 'visibility' not in skip:
		is_public = and_(Portfolio.product_status == 'Approved', Portfolio.external == True)  # noqa: E712
		if filters['visibility'] == 'public':
			query = query.filter(is_public)
		elif filters['visibility'] == 'pending':
			query = query.filter(Portfolio.product_status == 'Pending Approval')
		else:
			query = query.filter(not_(is_public), Portfolio.product_status != 'Pending Approval')
	return query


def _render_gallery(template, public, title):
	filters = _gallery_filters(public)
	base = _gallery_base(public)
	query = _apply_gallery_filters(base, filters, public).order_by(*GALLERY_SORTS[filters['sort']][1]())
	page = request.args.get('page', 1, type=int)
	results = query.paginate(page=page, per_page=GALLERY_PER_PAGE, error_out=False)

	# chip counts honour every other filter, so they say what a click would show
	type_counts = dict(
		_apply_gallery_filters(base, filters, public, skip=('type',))
		.with_entities(Portfolio.type, func.count(Portfolio.id)).group_by(Portfolio.type).all()
	)
	emergencies = (
		base.with_entities(Emergency.id, Emergency.emergency_name).distinct()
		.order_by(Emergency.emergency_name).all()
	)
	endpoint = 'portfolios.portfolio' if public else 'portfolios.all_products'

	def gallery_url(**overrides):
		"""This gallery's URL with the current filters, changed by overrides (None drops one)."""
		params = {**filters, **overrides}
		defaults = {'sort': 'new', 'view': 'grid', 'page': 1}
		return url_for(endpoint, **{k: v for k, v in params.items() if v and defaults.get(k) != v})

	years = sorted({int(y) for (y,) in base.with_entities(extract('year', Portfolio.created_at)).distinct() if y}, reverse=True)
	context = dict(
		title=title, public=public, results=results, filters=filters,
		type_list=current_app.config['PORTFOLIO_TYPES'], type_counts=type_counts,
		emergencies=emergencies, years=years, sorts=GALLERY_SORTS, visibilities=GALLERY_VISIBILITY,
		total=base.count(), active_filters=any(filters[k] for k in ('q', 'type', 'emergency', 'year', 'visibility')),
		gallery_endpoint=endpoint, gallery_url=gallery_url,
		prev_month=request.args.get('after', ''),
	)
	if request.headers.get('HX-Request') and not request.headers.get('HX-History-Restore-Request'):
		if request.args.get('more'):
			return render_template('portfolio/_grid.html', **context)
		response = current_app.make_response(render_template('portfolio/_results.html', **context))
		response.headers['HX-Push-Url'] = gallery_url(page=None)  # the clean URL, not every empty field
		return response
	if not public and current_user.is_authenticated:
		context['upload_assignments'] = (
			db.session.query(Assignment, Emergency).join(Emergency, Emergency.id == Assignment.emergency_id)
			.filter(Assignment.user_id == current_user.id, Assignment.assignment_status != 'Removed')
			.order_by(Assignment.start_date.desc().nullslast()).limit(6).all()
		)
	return render_template(template, **context)


@portfolios.route('/portfolio')
def portfolio():
	return _render_gallery('portfolio_public.html', public=True, title='SIMS Products')

@portfolios.route('/portfolio/filter/<type>', methods=['GET', 'POST'])
def filter_portfolio(type):
	# old type links: the gallery takes its filters from the query string now
	return redirect(url_for('portfolios.portfolio', type=type), code=301)

@portfolios.route('/all_products')
@login_required
def all_products():
	return _render_gallery('portfolio_all.html', public=False, title='SIMS Products')

@portfolios.route('/portfolio_private/filter/<type>', methods=['GET', 'POST'])
@login_required
def filter_portfolio_private(type):
	return redirect(url_for('portfolios.all_products', type=type), code=301)

@portfolios.route('/portfolio/preview/<int:id>')
def preview_portfolio(id):
	"""The gallery's preview drawer: a product's cover, details and download, as a fragment."""
	record = db.session.get(Portfolio, id)
	if record is None or not can_view_product(record, current_user):
		abort(404)
	product = db.session.query(Portfolio, User, Emergency).outerjoin(User, User.id == Portfolio.creator_id).join(Emergency, Emergency.id == Portfolio.emergency_id).filter(Portfolio.id == id).first()
	if product is None:
		abort(404)
	return render_template('portfolio/_preview.html', product=product, collaborators=_collaborators(product.Portfolio))

@portfolios.route('/portfolio/cover_preview', methods=['POST'])
@login_required
def cover_preview():
	"""
	The cover the Portal would make for a file, for the upload form's live preview. Nothing is
	stored. The form posts PDFs here; images preview in the browser and other files get a
	type tile drawn in the page.
	"""
	upload = request.files.get('file')
	if not upload or not upload.filename:
		abort(400)
	img, kind = render_cover(read_upload(upload), upload.filename, request.form.get('title', ''), request.form.get('type') or None, request.form.get('format') or None)
	payload, ext, content_type = encode_cover(img, kind)
	response = current_app.response_class(payload, mimetype=content_type)
	response.headers['X-Cover-Kind'] = kind
	response.headers['Cache-Control'] = 'no-store'
	return response


def _collaborators(portfolio):
	"""Users listed in a product's collaborator_ids (a CSV of ids; may be '0' or '')."""
	ids = [int(i) for i in str(portfolio.collaborator_ids or '').split(',') if i.strip().isdigit() and int(i) > 0]
	if not ids:
		return []
	users = {u.id: u for u in db.session.query(User).filter(User.id.in_(ids)).all()}
	return [users[i] for i in ids if i in users]


def save_product(form, owner_tag, **fields):
	"""
	Store an upload and create its product. The file goes to storage now; if the member
	didn't add a cover, the product starts with the old '<FORMAT>.png' placeholder (pages
	draw a type tile) and a generate_cover job makes the real one from the file. Returns
	the committed product, or None if storing the file failed (nothing is saved then).
	"""
	try:
		stored = store_product_file(form.file.data, owner_tag, form.type.data)
	except Exception as e:
		current_app.logger.error(f'Storing an uploaded product file failed: {e}')
		send_error_message(f'[ERROR] Storing an uploaded product file failed: {e}')
		return None
	cover = save_cover_image(form.image_file.data, owner_tag, form.type.data) if form.image_file.data else None

	product = Portfolio(local_file=stored['file_filename'], dropbox_file=None,
	                    image_file=cover or (form.format.data + '.png'), **fields)
	db.session.add(product)
	db.session.flush()
	db.session.add(ProductAsset(product_id=product.id, kind='original', storage_key=stored['storage_key'],
	                            filename=stored['filename'], content_type=stored['content_type'], size_bytes=stored['size_bytes']))
	# "made from": templates or earlier products the uploader picked (library/lineage.py)
	add_sources(product, parse_ids(request.form.getlist('derived_from')), current_user)
	if cover:
		db.session.add(ProductAsset(product_id=product.id, kind='cover', storage_key=cover, source='uploaded'))
	db.session.commit()
	after_product_upload(product, needs_cover=not cover)
	return product


@portfolios.route('/portfolio/new_from_assignment/<int:assignment_id>/<int:user_id>/<int:emergency_id>', methods=['GET', 'POST'])
@login_required
def new_portfolio_from_assignment(assignment_id, user_id, emergency_id):
	# The URL's user and emergency must match the assignment: the product is credited
	# to the assignment's member, so they can't come from the address bar.
	assignment = db.session.get(Assignment, assignment_id)
	if assignment is None or assignment.user_id != user_id or assignment.emergency_id != emergency_id:
		abort(404)
	# only the member on the assignment, that emergency's SIMS Remote Coordinators and admins
	if not can_upload_to_assignment(current_user, assignment):
		return deny()

	emergency_info = db.session.get(Emergency, assignment.emergency_id)
	latest_emergency_simsco = None
	try:
		# of this emergency's SIMS Cos whose rights are still in force, the one whose
		# coordinator assignment ends last
		active_ids = [u.id for u in active_coordinators(emergency_info)] if emergency_info else []
		latest_emergency_simsco = db.session.query(Assignment, Emergency, User).join(Emergency, Emergency.id == Assignment.emergency_id).join(User, User.id == Assignment.user_id).filter(Emergency.id == emergency_id).filter(Assignment.role == 'SIMS Remote Coordinator').filter(User.id.in_(active_ids)).order_by(desc(Assignment.end_date)).first()
	except Exception as e:
		log_message = f"[ERROR] User {current_user.id} tried to upload a product but got an error: {e}."
		new_log = Log(message=log_message, user_id=current_user.id)
		db.session.add(new_log)
		db.session.commit()
		send_error_message(log_message)

	user_info = db.session.get(User, assignment.user_id)

	reviewer = latest_emergency_simsco.User if latest_emergency_simsco else None
	upload_context = dict(
		title='Upload New SIMS Product', emergency=emergency_info, credited=user_info, assignment=assignment, reviewer=reviewer,
		cancel_url=url_for('assignments.view_assignment', id=assignment.id),
	)

	form = PortfolioUploadForm()
	# a missing file fails validation (FileRequired), so the page re-renders with what was typed
	if form.validate_on_submit():
		public_requested = bool(form.external.data)
		product = save_product(
			form, user_info.id, title=form.title.data, creator_id=assignment.user_id, description=form.description.data,
			type=form.type.data, emergency_id=emergency_id, external=1 if public_requested else 0, assignment_id=assignment_id,
			product_status='Pending Approval' if public_requested else 'Personal', format=form.format.data,
		)
		if product is None:
			flash('Your file could not be saved. Please try again in a few minutes.', 'danger')
			return render_template('create_portfolio_from_assignment.html', form=form, **upload_context)
		
		log_message = f"[INFO] User {current_user.id} uploaded product {product.id} ({product.title}) for user {assignment.user_id}'s assignment {assignment.id}."
		new_log = Log(message=log_message, user_id=current_user.id)
		db.session.add(new_log)
		db.session.commit()
		
		# tell the member (Slack DM, or email if they have no Slack), and ask the latest
		# SIMS Remote Coordinator to review it if it should be public; sent by the job queue
		notify(user_info, 'product_uploaded', title=form.title.data, public_requested=public_requested, product_id=product.id)
		if public_requested:
			# every coordinator whose rights are in force; with Slack buttons, one decision updates every copy
			for coordinator in active_coordinators(emergency_info):
				notify(coordinator, 'product_review_requested', emergency_name=emergency_info.emergency_name,
				       emergency_id=emergency_id, product_id=product.id)
		
		flash('New product successfully uploaded.', 'success')
		redirect_url = '/assignment/{}'.format(assignment_id)
		return redirect(redirect_url)
	return render_template('create_portfolio_from_assignment.html', form=form, **upload_context)

@portfolios.route('/portfolio/new_for_emergency/<int:emergency_id>', methods=['GET', 'POST'])
@login_required
def new_portfolio_for_emergency(emergency_id):
	"""
	Admins upload a product straight to an emergency, open or closed, without an
	assignment or an author: for archive products from past operations whose
	creators aren't known. The admin is the reviewer, so the product is approved
	on upload; "Share Publicly" decides whether external visitors see it too.
	"""
	if not can_upload_archive_product(current_user):
		return deny()
	emergency_info = db.session.get(Emergency, emergency_id)
	if emergency_info is None:
		abort(404)

	form = PortfolioUploadForm()
	# a missing file fails validation (FileRequired), so the page re-renders with what was typed
	if form.validate_on_submit():
		product = save_product(
			form, 'archive', title=form.title.data, description=form.description.data, type=form.type.data, format=form.format.data,
			emergency_id=emergency_id, creator_id=None, assignment_id=None,
			external=bool(form.external.data), product_status='Approved', approver_id=current_user.id,
		)
		if product is None:
			flash('The file could not be saved. Please try again in a few minutes.', 'danger')
			return render_template('create_portfolio_from_assignment.html', title='Upload Archive Product', form=form, archive_emergency=emergency_info,
			                       emergency=emergency_info, cancel_url=url_for('emergencies.view_emergency', id=emergency_id))

		log_message = f"[INFO] User {current_user.id} uploaded archive product {product.id} ({product.title}) to emergency {emergency_id} with no author."
		db.session.add(Log(message=log_message, user_id=current_user.id))
		db.session.commit()

		flash(f'{product.title} has been added to {emergency_info.emergency_name}.', 'success')
		return redirect(url_for('portfolios.view_portfolio', id=product.id))
	return render_template('create_portfolio_from_assignment.html', title='Upload Archive Product', form=form, archive_emergency=emergency_info, emergency=emergency_info,
	                       cancel_url=url_for('emergencies.view_emergency', id=emergency_id))

@portfolios.route('/portfolio/view/<int:id>')
def view_portfolio(id):
	record = db.session.get(Portfolio, id)
	if record is None:
		abort(404)
	if not can_view_product(record, current_user):
		return deny_product_access()
	product = db.session.query(Portfolio, User, Emergency).outerjoin(User, User.id == Portfolio.creator_id).join(Emergency, Emergency.id == Portfolio.emergency_id).filter(Portfolio.id==id).first()
	if product is None:
		if record.emergency_id is None and template_of(record) is not None:
			return redirect(url_for('library.view_template', id=id))  # a template with no emergency lives in the library
		abort(404)
	collaborators = _collaborators(product.Portfolio)
	can_review = product.Portfolio.product_status == 'Pending Approval' and can_review_products(current_user, product.Portfolio.emergency_id)
	# more from the same emergency, limited to what this viewer may see
	related = _gallery_base(public=not current_user.is_authenticated).filter(
		Portfolio.emergency_id == product.Portfolio.emergency_id, Portfolio.id != product.Portfolio.id,
	).order_by(Portfolio.created_at.desc().nullslast()).limit(4).all()
	# the review history is for the uploader, the emergency's reviewers and admins
	p = product.Portfolio
	sees_reviews = can_edit_product(current_user, p) or can_review_products(current_user, p.emergency_id)
	return render_template(
		'portfolio_view.html', title=product.Portfolio.title, product=product,
		list_collaborators_user_info=collaborators or None, collaborators=collaborators,
		is_collaborator=current_user.is_authenticated and any(u.id == current_user.id for u in collaborators),
		can_review=can_review, related=related,
		review_events=review_history(p.id) if sees_reviews else [],
		last_review=last_decision(p.id) if sees_reviews else None,
		may_resubmit=can_resubmit(current_user, p), reject_reasons=REJECT_REASONS,
	)

@portfolios.route('/portfolio/download/<int:id>')
def download_portfolio(id):
	product = db.session.get(Portfolio, id)
	if product is None or not product.local_file:
		abort(404)
	if not can_view_product(product, current_user):
		return deny_product_access()
	asset = original_asset(product)
	if asset is not None:
		# S3: a redirect to a short-lived presigned URL; local disk: the file itself
		name = asset.filename or product.local_file
		_, ext = os.path.splitext(name)
		download_name = f"{product.title}{ext}" if product.title and ext else name
		try:
			return get_storage().download_response(asset.storage_key, filename=download_name, content_type=asset.content_type)
		except NotFound:
			abort(404)
	# uploads from before storage were kept on this server's disk
	# (send_from_directory refuses paths outside the folder and 404s on missing files)
	return send_from_directory(os.path.dirname(legacy_file_path(product)), product.local_file, as_attachment=True)

@portfolios.route('/portfolio/cover/<path:key>')
def stored_cover(key):
	"""A cover from the storage backend (used with local storage; on S3, /uploads/<key> serves them)."""
	if not key.startswith(COVER_PREFIX + '/'):
		abort(404)
	try:
		data, content_type = get_storage().read(key)
	except Exception:
		abort(404)
	return current_app.response_class(data, mimetype=content_type)

@portfolios.route('/portfolio/delete/<int:id>', methods=['POST'])
@login_required
def delete_portfolio(id):
	product = db.session.get(Portfolio, id)
	if product is None:
		abort(404)
	if can_edit_product(current_user, product):
		try:
			db.session.query(Portfolio).filter(Portfolio.id==id).update({'product_status':'Removed'})
			db.session.commit()
			
			product_info = db.session.query(Portfolio).filter(Portfolio.id==id).first()
			log_message = f"[WARNING] User {current_user.id} deleted product {product_info.id} ({product_info.title})."
			new_log = Log(message=log_message, user_id=current_user.id)
			db.session.add(new_log)
			db.session.commit()
			flash("Product deleted.", 'success')
		except Exception as e:
			log_message = f"[ERROR] User {current_user.id} encountered an error when deleting product. They tried to delete product {id}: {e}"
			new_log = Log(message=log_message, user_id=current_user.id)
			db.session.add(new_log)
			db.session.commit()
			send_error_message(log_message)
			
			flash("Error deleting product. Check that the product ID exists.", "danger")
		return redirect(url_for('main.dashboard'))
	else:
		return deny()
		
def _refuse_reviewer(dis_id):
	"""
	The response refusing someone who may not review this emergency's products (its
	coordinators and admins may), or None. The 403 page lists the coordinators to ask.
	"""
	emergency = db.session.get(Emergency, dis_id)
	if emergency is None:
		abort(404)
	if can_review_products(current_user, emergency):
		return None
	return deny(disaster_coordinator_query=active_coordinators(emergency), event_name=emergency)


@portfolios.route('/portfolio/review/<int:dis_id>', methods=['GET', 'POST'])
@login_required
def review_portfolio(dis_id):
	emergency_info = db.session.query(Emergency, EmergencyType, NationalSociety).join(EmergencyType, EmergencyType.emergency_type_go_id == Emergency.emergency_type_id).join(NationalSociety, NationalSociety.ns_go_id == Emergency.emergency_location_id).filter(Emergency.id == dis_id).first()
	refused = _refuse_reviewer(dis_id)
	if refused:
		return refused
	# get pending products for this emergency	
	# longest-waiting first; a resubmitted product waits from when it was resubmitted
	waiting_since = func.coalesce(Portfolio.review_requested_at, Portfolio.created_at)
	pending_list = db.session.query(Portfolio, Emergency, User).join(Emergency, Emergency.id == Portfolio.emergency_id).outerjoin(User, User.id == Portfolio.creator_id).filter(Portfolio.emergency_id == dis_id, Portfolio.product_status == 'Pending Approval').order_by(waiting_since.asc().nullslast(), Portfolio.id).all()
	# what the members said when they resubmitted, and the earlier decision they answer
	histories = {item.Portfolio.id: review_history(item.Portfolio.id) for item in pending_list}

	return render_template('portfolio_approve.html', title='Review products', pending_list=pending_list, emergency_info=emergency_info,
	                       emergency=db.session.get(Emergency, dis_id), reject_reasons=REJECT_REASONS, histories=histories)
	
def _product_for_review(prod_id, dis_id):
	"""The product, if it belongs to that emergency; else flash why and return None."""
	product = db.session.get(Portfolio, prod_id)
	if product is None or product.emergency_id != dis_id:
		db.session.add(Log(message=f"[ERROR] User {current_user.id} tried to review product {prod_id} under emergency {dis_id}, which doesn't match.", user_id=current_user.id))
		db.session.commit()
		flash('That product is not associated with this emergency, or an ID number is wrong. Contact a site administrator.', 'warning')
		return None
	return product


@portfolios.route('/portfolio/approve/<int:prod_id>/<int:dis_id>', methods=['POST'])
@login_required
def approve_portfolio(prod_id, dis_id):
	refused = _refuse_reviewer(dis_id)
	if refused:
		return refused
	product = _product_for_review(prod_id, dis_id)
	if product is not None:
		try:
			decide_product_review(product, current_user, 'approved', note=request.form.get('note'))
			flash(f'{product.title} has been approved for external viewers.', 'success')
		except ReviewError as e:
			flash(str(e), 'warning')
	return redirect(url_for('portfolios.review_portfolio', dis_id=dis_id))


@portfolios.route('/portfolio/reject/<int:prod_id>/<int:dis_id>', methods=['POST'])
@login_required
def reject_portfolio(prod_id, dis_id):
	"""
	Keep a product members only, with a reason the uploader is given. A POST without a
	reason (the classic review page's Reject button) gets the form asking for one.
	"""
	refused = _refuse_reviewer(dis_id)
	if refused:
		return refused
	product = _product_for_review(prod_id, dis_id)
	if product is None:
		return redirect(url_for('portfolios.review_portfolio', dis_id=dis_id))
	reason = request.form.get('reason') or None
	note = request.form.get('note') or ''
	if product.product_status != 'Pending Approval':
		flash(f'{product.title} is not waiting for review any more.', 'warning')
		return redirect(url_for('portfolios.review_portfolio', dis_id=dis_id))
	if reason is None and not note:
		return render_template('portfolio/reject.html', title='Keep members only', product=product, emergency=db.session.get(Emergency, dis_id),
		                       reject_reasons=REJECT_REASONS, form={}, error=None)
	try:
		decide_product_review(product, current_user, 'rejected', reason=reason, note=note)
	except ReviewConflict as e:
		flash(str(e), 'warning')
	except ReviewError as e:
		return render_template('portfolio/reject.html', title='Keep members only', product=product, emergency=db.session.get(Emergency, dis_id),
		                       reject_reasons=REJECT_REASONS, form={'reason': reason, 'note': note}, error=str(e)), 400
	else:
		flash(f'{product.title} stays visible to members only. The reason was recorded.', 'success')
	return redirect(url_for('portfolios.review_portfolio', dis_id=dis_id))


@portfolios.route('/portfolio/resubmit/<int:product_id>', methods=['POST'])
@login_required
def resubmit_portfolio(product_id):
	"""The uploader asks for a members-only product to be shared publicly (again, after changes)."""
	product = db.session.get(Portfolio, product_id)
	if product is None or not can_view_product(product, current_user):
		abort(404)
	if not can_edit_product(current_user, product):
		return deny()
	try:
		resubmit_product_review(product, current_user, note=request.form.get('note'))
	except ReviewNotAllowed:
		return deny()
	except ReviewError as e:
		flash(str(e), 'warning')
	else:
		flash(f"{product.title} is back in the review queue. The emergency's coordinators will review it.", 'success')
	return redirect(url_for('portfolios.view_portfolio', id=product_id))

@portfolios.route('/portfolio/emergency_more/<int:id>')
@login_required
def all_emergency_products(id):
	emergency_info = db.session.get(Emergency, id)
	if emergency_info is None or not can_view_emergency(current_user, emergency_info):
		abort(404)
	emergency_portfolio = emergency_products_query(id).order_by(Portfolio.created_at.desc()).all()
	return render_template('emergency_more.html', emergency_portfolio=emergency_portfolio, emergency_info=emergency_info)

@portfolios.route('/portfolio/profile_more/<int:id>')
@login_required
def all_user_products(id):
	user_info = db.session.get(User, id)
	if user_info is None:
		abort(404)
	user_portfolio = get_full_portfolio(id)
	
	return render_template('profile_more.html', user_info=user_info, user_portfolio=user_portfolio)

@portfolios.route('/portfolio/add_supporter/<int:product_id>', methods=['POST'])
@login_required
def add_supporter_to_product(product_id):
	product = db.session.query(Portfolio).filter(Portfolio.id == product_id).first()
	if product is None or not can_view_product(product, current_user):
		abort(404)
	product_owner = product.creator_id
	user_id = current_user.id
	collaborators = db.session.query(Portfolio).filter(Portfolio.id == product_id).first()
	# prevent product owner from also being collaborator
	if user_id == product_owner:
		flash('You are already listed as the owner of this product and cannot be added as a collaborator.','danger')
		return redirect(url_for('portfolios.view_portfolio', id=product_id))
	# check if collaborator column has data
	if collaborators.collaborator_ids is not None:
		# split the string by comma and convert to list
		split_collaborators = collaborators.collaborator_ids.split(',')
		# convert str to int
		list_collaborators = [int(i) for i in split_collaborators]
		# check if user is already associated
		if user_id in list_collaborators:
			flash('You are already associated with this product.', 'danger')
			return redirect(url_for('portfolios.view_portfolio', id=product_id))
		else:
			# add user to list as collaborator
			list_collaborators.append(user_id)
			# convert list of ints back to single string
			string_of_collaborators = ','.join(str(x) for x in list_collaborators)
			# add new string back into db
			db.session.query(Portfolio).filter(Portfolio.id == product_id).update({'collaborator_ids':string_of_collaborators})
			db.session.commit()
			flash('You are now listed as a collaborator!', 'success')
			return redirect(url_for('portfolios.view_portfolio', id=product_id))
	# collaborator column is empty, so update with user id
	else:
		str(user_id)
		db.session.query(Portfolio).filter(Portfolio.id == product_id).update({'collaborator_ids':user_id})
		db.session.commit()
		flash('You are now listed as a collaborator!', 'success')
		return redirect(url_for('portfolios.view_portfolio', id=product_id))

@portfolios.route('/portfolio/remove_supporter/<int:product_id>', methods=['POST'])
@login_required
def remove_supporter_from_product(product_id):
	product = db.session.query(Portfolio).filter(Portfolio.id == product_id).first()
	if product is None or not can_view_product(product, current_user):
		abort(404)
	product_owner = product.creator_id
	user_id = current_user.id
	collaborators = db.session.query(Portfolio).filter(Portfolio.id == product_id).first()
	if user_id == product_owner:
		flash('You are listed as the owner of this product and cannot untag yourself. You can delete the product if you wish to remove it from your profile.','danger')
		return redirect(url_for('portfolios.view_portfolio', id=product_id))
	if collaborators.collaborator_ids is not None:
		# split the string by comma and convert to list
		split_collaborators = collaborators.collaborator_ids.split(',')
		# convert str to int
		list_collaborators = [int(i) for i in split_collaborators]
		
		if user_id in list_collaborators:
			list_collaborators.remove(user_id)
			string_of_collaborators = ','.join(str(x) for x in list_collaborators)
			db.session.query(Portfolio).filter(Portfolio.id == product_id).update({'collaborator_ids':string_of_collaborators})
			db.session.commit()
			
			# if removing supporter leaves blank column on collaborator_ids, replace text with "NULL"
			new_collaborators = db.session.query(Portfolio).filter(Portfolio.id == product_id).with_entities(Portfolio.collaborator_ids).first()
			if len(new_collaborators.collaborator_ids) < 1:
				db.session.query(Portfolio).filter(Portfolio.id == product_id).update({'collaborator_ids': 0 })
				db.session.commit()
			
			flash('You have removed yourself as a collaborator on this product.', 'success')
			return redirect(url_for('portfolios.view_portfolio', id=product_id))
		else: 
			flash('You are not listed as a collaborator on this product. If you think this error message is not correct, please contact a site administrator.', 'danger')
			return redirect(url_for('portfolios.view_portfolio', id=product_id))
	else:
		flash('This product has no collaborators listed that can be removed.', 'danger')
		return redirect(url_for('portfolios.view_portfolio', id=product_id))

@portfolios.route('/documentation')
def view_documentation():
	documentation = db.session.query(Documentation, User, Portfolio).outerjoin(User, User.id == Documentation.author_id).outerjoin(Portfolio, Portfolio.id == Documentation.portfolio_id).all()

	return render_template('documentation.html', title='Documentation', documentation=documentation)

def _documentation_form():
	"""The documentation form; members can only credit themselves, admins anyone."""
	form = NewDocumentationForm()
	if not is_admin(current_user):
		form.author_id.query = db.session.query(User).filter(User.id == current_user.id).all()
		if request.method == 'GET':
			form.author_id.data = current_user._get_current_object()
	return form


@portfolios.route('/add_documentation', methods=['GET', 'POST'])
@login_required
def add_documentation():
	"""
	Add documentation from WordPress to SIMS Portal. This route is for adding documentation that is not
	connected to a portfolio product. When adding documentation that walks a user through how a certain
	product was created, use the connect_documentation() route.
	"""
	if not can_add_documentation(current_user):
		return deny()
	form = _documentation_form()
	if request.method == 'GET':
		return render_template('add_documentation.html', form=form)
	if form.validate_on_submit():
		if not can_set_documentation_author(current_user, form.author_id.data):
			return deny()
		documentation = Documentation(
			article_name = form.article_name.data,
			summary = form.summary.data,
			url = form.url.data,
			category = form.category.data,
			author_id = form.author_id.data.id,
			featured = form.featured.data
		)
		db.session.add(documentation)
		db.session.commit()
		flash('New documentation added.', 'success')

		log_message = f"[INFO] User {current_user.id} added a new documentation link for {documentation.article_name}."
		new_log = Log(message=log_message, user_id=current_user.id)
		db.session.add(new_log)
		db.session.commit()

		send_error_message(log_message)

		return redirect(url_for('portfolios.view_documentation'))
	flash('Please correct the errors in the documentation form.', 'danger')
	return render_template('add_documentation.html', form=form)


@portfolios.route('/portfolio/connect_documentation/<int:product_id>', methods=['GET', 'POST'])
@login_required
def connect_documentation(product_id):
	"""
	Attach a learn-sims.org article explaining how a product was made. Its creator and
	admins can; the article becomes the product's "Walkthrough" link if it has none.
	"""
	product = db.session.get(Portfolio, product_id)
	if product is None or not can_view_product(product, current_user):
		abort(404)
	if not can_connect_documentation(current_user, product):
		return deny()
	form = _documentation_form()
	if form.validate_on_submit():
		if not can_set_documentation_author(current_user, form.author_id.data):
			return deny()
		documentation = Documentation(
			article_name=form.article_name.data,
			summary=form.summary.data,
			url=form.url.data,
			category=form.category.data,
			author_id=form.author_id.data.id,
			featured=form.featured.data,
			portfolio_id=product.id,
		)
		db.session.add(documentation)
		if not product.learning_site_url:
			product.learning_site_url = form.url.data
		db.session.add(Log(message=f"[INFO] User {current_user.id} connected documentation {documentation.article_name} to product {product.id}.", user_id=current_user.id))
		db.session.commit()
		flash('Documentation connected to the product.', 'success')
		return redirect(url_for('portfolios.view_portfolio', id=product.id))
	if request.method == 'POST':
		flash('Please correct the errors in the documentation form.', 'danger')
	return render_template('portfolio/connect_documentation.html', title='Add a walkthrough', form=form, product=product)


@portfolios.route('/api/portfolio', methods=['GET'])
def api_get_products():
	"""
	Get approved products for a specific disaster
	
	This endpoint retrieves a list of approved products related to a specific
	disaster identified by the 'emergency_id' parameter.
	
	URL: /api/portfolio?emergency_id=<go_emergency_id>
	
	Method: GET
	
	Parameters:
		emergency_id (str): The ID of the emergency or disaster to retrieve products for.
	
	Returns:
		list: A list of dictionaries containing product information.
		Each dictionary contains the following fields:
			- title (str): The title of the product.
			- type (str): The category of the product.
			- description (str): The description provided by the person that posted it.
			- image_file (str): The s3 URL of the image.
	
	Raises:
		KeyError: If the 'emergency_id' parameter is missing in the request.
	"""
	emergency_param = request.args.get('emergency_id')
	
	if emergency_param:
		products = db.session.query(Portfolio, Emergency).join(Emergency, Emergency.id == Portfolio.emergency_id).filter(Portfolio.product_status == "Approved", Portfolio.external == True, Emergency.emergency_status != 'Removed', Emergency.emergency_go_id == emergency_param)  # noqa: E712  (public products only).order_by(Portfolio.created_at).all()
	else:
		error_message = {'error': 'No emergency_id provided'}
		return jsonify(error_message), 400
	
	result = [
		{
			'title': product.Portfolio.title, 
			'type': product.Portfolio.type,
			'description': product.Portfolio.description,
			'image_file': product.Portfolio.image_file
		}
		for product in products
	]
	return jsonify(result)