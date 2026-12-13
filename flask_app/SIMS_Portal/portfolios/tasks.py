"""
Background jobs for products (run by `flask worker`, or inline in eager mode):

- generate_cover: make a product's cover from its file and store it.
- mirror_product_to_dropbox: copy a new upload to Dropbox and save its shared link.
- backfill_covers: enqueue generate_cover for older products that only have the
  per-format placeholder (`flask backfill-covers`).
"""
from flask import current_app

from SIMS_Portal import db
from SIMS_Portal.jobs import PermanentError, current_job, enqueue, task, utcnow
from SIMS_Portal.models import Portfolio, ProductAsset
from SIMS_Portal.portfolios.utils import (
	has_cover, legacy_file_path, local_storage_enabled, original_asset, store_generated_cover,
)
from SIMS_Portal.storage import NotFound, get_storage

DROPBOX_FOLDER = '/SIMS Portal/Portfolio'


def after_product_upload(product, needs_cover):
	"""Queue the follow-up work for a product that was just stored and committed."""
	if needs_cover:
		enqueue('generate_cover', idempotency_key=f'cover:{product.id}:upload', product_id=product.id)
	if dropbox_mirror_enabled():
		enqueue('mirror_product_to_dropbox', idempotency_key=f'dropbox:{product.id}', product_id=product.id)


def dropbox_mirror_enabled():
	config = current_app.config
	return bool(config.get('PRODUCT_DROPBOX_MIRROR') and config.get('DROPBOX_BOT') and not local_storage_enabled())


def _dropbox_client():
	import dropbox
	config = current_app.config
	return dropbox.Dropbox(
		config['DROPBOX_BOT'], app_key=config['DROPBOX_APP_KEY'], app_secret=config['DROPBOX_APP_SECRET'],
		oauth2_refresh_token=config['DROPBOX_REFRESH_TOKEN'],
	)


def _max_bytes():
	return current_app.config.get('MAX_CONTENT_LENGTH') or 75 * 1000 * 1000


def download_dropbox_link(url):
	"""A file behind a Dropbox shared link, as bytes, or None if it can't be fetched."""
	if not current_app.config.get('DROPBOX_BOT'):
		return None
	try:
		metadata, response = _dropbox_client().sharing_get_shared_link_file(url=url)
		if getattr(metadata, 'size', 0) and metadata.size > _max_bytes():
			return None
		return response.content
	except Exception as e:
		current_app.logger.warning(f'Could not fetch Dropbox link for a cover: {e}')
		return None


def load_product_file(product):
	"""(bytes, filename) of a product's file from wherever it is, or (None, None)."""
	asset = original_asset(product)
	if asset is not None:
		try:
			data, _ = get_storage().read(asset.storage_key)
			return data, asset.filename or asset.storage_key
		except NotFound:
			pass
	path = legacy_file_path(product)
	if path:
		try:
			with open(path, 'rb') as f:
				return f.read(), product.local_file
		except OSError:
			pass
	if product.dropbox_file:
		data = download_dropbox_link(product.dropbox_file)
		if data is not None:
			return data, product.local_file or ''
	return None, None


@task('generate_cover', max_attempts=3, timeout=120, backoff_base=60)
def generate_cover(product_id, placeholder=True, force=False):
	"""
	Make and store a cover for a product from its file. Skips products that already have
	a cover (unless force). placeholder=False (the backfill) leaves products alone when only
	a title card could be made, because pages already draw a type tile for those.
	"""
	product = db.session.get(Portfolio, product_id)
	if product is None:
		raise PermanentError(f'No product {product_id}')
	if product.product_status == 'Removed':
		return {'product_id': product_id, 'outcome': 'removed'}
	if has_cover(product.image_file) and not force:
		return {'product_id': product_id, 'outcome': 'has-cover'}

	data, filename = load_product_file(product)
	if data is None and not placeholder:
		return {'product_id': product_id, 'outcome': 'no-file'}
	stored = store_generated_cover(data, filename, product.creator_id or 'archive', product.type, product.title,
	                               product.format, placeholder=placeholder)
	if stored is None:
		return {'product_id': product_id, 'outcome': 'placeholder-skipped'}
	key, kind, img, size, content_type = stored
	db.session.add(ProductAsset(product_id=product.id, kind='cover', storage_key=key, content_type=content_type,
	                            size_bytes=size, width=img.width, height=img.height, source='generated'))
	product.image_file = key
	db.session.commit()
	return {'product_id': product_id, 'outcome': kind, 'key': key}


@task('mirror_product_to_dropbox', max_attempts=5, timeout=300, backoff_base=120)
def mirror_product_to_dropbox(product_id):
	"""Copy a product's original to the SIMS Dropbox folder and save its shared link."""
	import dropbox
	product = db.session.get(Portfolio, product_id)
	if product is None:
		raise PermanentError(f'No product {product_id}')
	if product.dropbox_file:
		return {'product_id': product_id, 'outcome': 'already-linked'}
	asset = original_asset(product)
	if asset is None:
		raise PermanentError(f'Product {product_id} has no stored file to copy')
	data, _ = get_storage().read(asset.storage_key)
	client = _dropbox_client()
	path = f'{DROPBOX_FOLDER}/{product.local_file}'
	# overwrite: a retry after the upload worked but the link failed must not conflict
	client.files_upload(data, path, mode=dropbox.files.WriteMode.overwrite)
	# the same call uploads used before; it returns the existing link if there is one
	link = client.sharing_create_shared_link(path).url
	product.dropbox_file = link
	db.session.commit()
	return {'product_id': product_id, 'outcome': 'linked'}


def backfill_candidates(limit=None):
	"""Products that are not removed and still have no cover (the old '<FORMAT>.png' or nothing)."""
	query = db.session.query(Portfolio.id, Portfolio.image_file).filter(
		Portfolio.product_status != 'Removed').order_by(Portfolio.id.desc())
	ids = [pid for pid, image_file in query if not has_cover(image_file)]
	return ids[:limit] if limit else ids


@task('backfill_covers', max_attempts=1, timeout=600)
def backfill_covers(limit=None):
	"""Enqueue a cover job for each product without a cover. Returns the counts."""
	ids = backfill_candidates(limit)
	job = current_job()
	run = job.id if job else utcnow().strftime('%Y%m%d%H%M%S')
	for product_id in ids:
		# keyed per backfill run: a second run retries products the first couldn't do
		enqueue('generate_cover', idempotency_key=f'cover:{product_id}:backfill:{run}', product_id=product_id, placeholder=False)
	current_app.logger.info(f'Cover backfill queued {len(ids)} products.')
	return {'queued': len(ids)}
