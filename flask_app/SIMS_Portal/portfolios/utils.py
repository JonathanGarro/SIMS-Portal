"""
Portfolio helpers: storing product files and covers, and who may see a product.

Files go through the storage backend (SIMS_Portal/storage.py): S3 in production, local
disk in dev and tests. An upload stores the original at once and enqueues jobs for the
rest (portfolios/tasks.py): `generate_cover` makes the cover when the member didn't
upload one, and `mirror_product_to_dropbox` copies the file to Dropbox for its shared link.
"""
import io
import os
import secrets

from flask import current_app, url_for
from flask_login import current_user
from PIL import Image

from SIMS_Portal import db
from SIMS_Portal.models import Portfolio, ProductAsset
from SIMS_Portal.storage import get_storage

# Covers live under portfolio_cover_images/, named <type>-user<id>-<hex>.<ext>, so every
# template that tells covers from the old '<FORMAT>.png' placeholders (by looking for
# 'user') keeps working. Originals live under products/originals/ and are only ever
# handed out by download_portfolio, after its permission check.
COVER_PREFIX = 'portfolio_cover_images'
ORIGINALS_PREFIX = 'products/originals'
LEGACY_FILE_DIR = 'static/assets/portfolio'  # where uploads went before storage (not kept on ECS)


def local_storage_enabled():
	"""True when files stay on this machine (dev, tests, the 2.0 preview): no S3, no Dropbox."""
	return get_storage().name == 'local'


def _random_name(type, user_id, ext):
	return f"{type}-user{user_id}-{secrets.token_hex(8)}{ext}"


def store_product_file(form_file, user_id, type):
	"""
	Store an uploaded product file and return what the product and its asset row need:
	{'file_filename', 'storage_key', 'filename', 'content_type', 'size_bytes'}.
	The name is <type>-user<id>-<hex><ext>, as before, so it never clashes.
	"""
	_, file_ext = os.path.splitext(form_file.filename or '')
	file_filename = _random_name(type, user_id, file_ext.lower())
	key = f'{ORIGINALS_PREFIX}/{file_filename}'
	stream = form_file.stream
	stream.seek(0, os.SEEK_END)
	size = stream.tell()
	stream.seek(0)
	content_type = form_file.mimetype or None
	get_storage().put(key, stream, content_type=content_type)
	stream.seek(0)
	return {'file_filename': file_filename, 'storage_key': key, 'filename': form_file.filename,
	        'content_type': content_type, 'size_bytes': size}


def save_cover_image(form_file, user_id, type):
	"""
	Store a cover image the member uploaded, downscaled to 850 px wide (never upscaled).
	Returns its key, or None if the image can't be read or stored (the caller then makes
	one from the product file instead).
	"""
	_, file_ext = os.path.splitext(form_file.filename or '')
	file_ext = file_ext.lower() or '.png'
	key = f"{COVER_PREFIX}/{_random_name(type, user_id, file_ext)}"
	try:
		img = Image.open(form_file)
		img.load()
		fmt = img.format or 'PNG'
		basewidth = 850
		if img.size[0] > basewidth:
			hsize = int(img.size[1] * basewidth / img.size[0])
			img = img.resize((basewidth, hsize), Image.Resampling.LANCZOS)
		out = io.BytesIO()
		img.save(out, format=fmt)
		get_storage().put(key, out.getvalue(), content_type=Image.MIME.get(fmt))
	except Exception as e:
		current_app.logger.error('Saving an uploaded cover image failed: {}'.format(e))
		return None
	return key


def read_upload(form_file):
	"""The uploaded file's bytes, leaving the stream at the start so it can still be saved."""
	stream = form_file.stream
	stream.seek(0)
	data = stream.read()
	stream.seek(0)
	return data


def store_generated_cover(data, filename, user_id, type, title, file_format, placeholder=True):
	"""
	Draw a cover for a product file (see covers.py) and store it. Returns
	(key, kind, image, size in bytes, content type), or None when `placeholder` is False and
	only a title card could be made. Storage errors are raised, so the job retries.
	"""
	from SIMS_Portal.portfolios.covers import encode_cover, render_cover
	img, kind = render_cover(data or b'', filename or '', title, type, file_format)
	if kind == 'placeholder' and not placeholder:
		return None
	payload, ext, content_type = encode_cover(img, kind)
	key = f"{COVER_PREFIX}/{_random_name(type, user_id, ext)}"
	get_storage().put(key, payload, content_type=content_type)
	return key, kind, img, len(payload), content_type


def product_assets(product_id, kind):
	return db.session.query(ProductAsset).filter(ProductAsset.product_id == product_id, ProductAsset.kind == kind) \
		.order_by(ProductAsset.id.desc())


def original_asset(product):
	if not getattr(product, 'id', None):
		return None
	return product_assets(product.id, 'original').first()


def legacy_file_path(product):
	"""Where an upload from before storage would be on this server's disk (may not exist)."""
	if not getattr(product, 'local_file', None):
		return None
	return os.path.join(current_app.root_path, LEGACY_FILE_DIR, os.path.basename(product.local_file))


def has_cover(image_file):
	"""True for a stored cover (uploaded or generated), False for the old per-format icons."""
	return bool(image_file) and ('/' in image_file or 'user' in image_file)


def product_cover_url(product):
	"""URL of a product's cover image, or None when it has none (the page draws a type tile)."""
	image_file = getattr(product, 'image_file', None)
	if not has_cover(image_file):
		return None
	storage = get_storage()
	if storage.name == 'local':
		try:
			if storage.exists(image_file):
				return url_for('portfolios.stored_cover', key=image_file)
		except Exception:
			pass
	return url_for('main.download_file', name=image_file)


def _human_size(size):
	for unit in ('B', 'KB', 'MB', 'GB'):
		if size < 1024 or unit == 'GB':
			return f"{size:.0f} {unit}" if unit == 'B' else f"{size:.1f} {unit}"
		size /= 1024


def product_file_size(product):
	"""Human size of the product file if the Portal holds it ('2.1 MB'), else None."""
	asset = original_asset(product)
	if asset is not None and asset.size_bytes is not None:
		return _human_size(asset.size_bytes)
	path = legacy_file_path(product)
	if not path:
		return None
	try:
		return _human_size(os.path.getsize(path))
	except OSError:
		return None


def product_has_file(product):
	"""Whether download_portfolio can serve this product's file."""
	if original_asset(product) is not None:
		return True
	path = legacy_file_path(product)
	return bool(path and os.path.isfile(path))


def get_full_portfolio(id):
	"""
	Retrieve the full portfolio of a user by their ID.
	
	Queries the database to get all portfolio items associated with a specific user, either as a creator
	or as a collaborator. It returns a list of portfolio items that are not marked as 'Removed'.
	
	Parameters:
	id (int): The ID of the user for whom to retrieve the portfolio.
	
	Returns:
	list: A list of Portfolio objects associated with the user.
	
	Side Effects:
	None
	
	Raises:
	None
	"""
	
	all_collaborators_plus_creators = db.session.query(Portfolio.id, Portfolio.collaborator_ids, Portfolio.creator_id, Portfolio.product_status).filter(Portfolio.product_status != 'Removed').all()
	
	temp_list = []
	for item in all_collaborators_plus_creators:
		temp_dict = {}
		if item[1] is not None:
			temp_dict['product_id'] = item[0]
			temp_dict['user_ids'] = [int(item) for item in item[1].split(',') if item.isdigit()]
			temp_dict['user_ids'].append(item[2])
			temp_list.append(temp_dict)
		else:
			temp_dict['product_id'] = item[0]
			temp_dict['user_ids'] = [item[2]]
			temp_list.append(temp_dict)
	
	list_of_product_ids = []
	for item in temp_list:
		if id in item['user_ids']:
			list_of_product_ids.append(item['product_id'])
	
	temp_user_portfolio = []
	for this_product_id in list_of_product_ids:
		temp_user_portfolio.append(db.session.query(Portfolio).filter(Portfolio.id == this_product_id).all())

	user_portfolio = []
	for product in temp_user_portfolio:
		user_portfolio.append(product[0])

	return user_portfolio


# --- who may see a portfolio product -------------------------------------------
# Products start as 'Personal' (visible to logged-in members on the creator's
# profile) or 'Pending Approval' (same, while a SIMS coordinator reviews them).
# Only approved, external products are public. 'Removed' is a soft delete.

def emergency_products_query(emergency_id):
	"""
	Products listed on an emergency's pages, which only logged-in members see:
	every one that hasn't been removed, so members-only uploads ('Personal'
	or awaiting review) appear there too, not just approved ones.
	"""
	return db.session.query(Portfolio).filter(Portfolio.emergency_id == emergency_id, Portfolio.product_status != 'Removed')


def is_public_product(product):
	"""Approved for external visitors: shown on the public portfolio and to anyone."""
	return product.product_status == 'Approved' and bool(product.external)


# label shown on a product card: (text, Bootstrap badge classes, tooltip)
PRODUCT_VISIBILITY_LABELS = {
	'public': ('Public', 'text-bg-success', 'Shared publicly: anyone can see this product.'),
	'pending': ('Awaiting review', 'text-bg-warning', 'Public sharing requested: members only until a SIMS Remote Coordinator approves it.'),
	'members': ('Members only', 'text-bg-light border', 'Only logged-in SIMS members can see this product.'),
}


def product_visibility(product):
	"""Who can see a product, for its card: 'public', 'pending' (asked to be public) or 'members'."""
	if is_public_product(product):
		return 'public'
	if product.product_status == 'Pending Approval':
		return 'pending'
	return 'members'


def product_visibility_label(product):
	return PRODUCT_VISIBILITY_LABELS[product_visibility(product)]


def can_view_product(product, user):
	if product.product_status == 'Removed':
		return bool(user.is_authenticated and user.is_admin == 1)
	if is_public_product(product):
		return True
	return bool(user.is_authenticated)


def deny_product_access():
	"""Anonymous visitors are sent to log in; members get a 404 so existence isn't revealed."""
	from flask import abort
	from SIMS_Portal import login_manager
	if not current_user.is_authenticated:
		return login_manager.unauthorized()
	abort(404)
