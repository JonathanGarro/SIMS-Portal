"""
Product versions: a new file for a product keeps its id and URL, and the old files stay
downloadable with their changelog notes.

Products start with no ProductVersion rows: their stored files (product_asset rows with
no version) are version 1. The first new version records version 1 from those files, then
adds version 2. Downloads already serve the newest 'original' asset (portfolios.utils.
original_asset), so the product page, the gallery and the API pick up a new version with
no change.

A template's source files (the .qgz, .aprx, .ai, .indd... behind a PDF) are 'source' assets
on the same versions.
"""
from dataclasses import dataclass, field
from datetime import datetime

from flask import current_app

from SIMS_Portal import db
from SIMS_Portal.jobs import enqueue
from SIMS_Portal.library.vocab import FORMATS_BY_EXTENSION, format_for
from SIMS_Portal.models import ProductAsset, ProductVersion, User
from SIMS_Portal.permissions import can_review_products, is_admin, is_public_product
from SIMS_Portal.portfolios.utils import save_cover_image, store_product_file

FILE_KINDS = ('original', 'source')


@dataclass
class Version:
	number: int
	note: str = None
	created_at: datetime = None
	created_by: object = None  # User or None
	files: list = field(default_factory=list)  # ProductAsset rows: the original first, then source files
	current: bool = False
	id: int = None

	@property
	def original(self):
		return next((f for f in self.files if f.kind == 'original'), None)

	@property
	def sources(self):
		return [f for f in self.files if f.kind == 'source']


def _assets(product_id):
	return db.session.query(ProductAsset).filter(
		ProductAsset.product_id == product_id, ProductAsset.kind.in_(FILE_KINDS),
	).order_by(ProductAsset.kind, ProductAsset.id).all()  # 'original' sorts before 'source'


def versions_of(product):
	"""Every version of a product's files, newest first. A product with stored files but no
	version rows has one: version 1. A product with no stored files (an old upload) has none."""
	if product is None or not getattr(product, 'id', None):
		return []
	rows = db.session.query(ProductVersion).filter(ProductVersion.product_id == product.id).order_by(ProductVersion.number.desc()).all()
	assets = _assets(product.id)
	people = {}
	creator_ids = {r.created_by_id for r in rows if r.created_by_id}
	if not rows and product.creator_id:
		creator_ids.add(product.creator_id)
	if creator_ids:
		people = {u.id: u for u in db.session.query(User).filter(User.id.in_(creator_ids))}
	if not rows:
		if not assets:
			return []
		return [Version(number=1, created_at=product.created_at, created_by=people.get(product.creator_id),
		                files=assets, current=True)]
	versions = []
	for i, row in enumerate(rows):
		files = [a for a in assets if a.version_id == row.id]
		if row.number == 1:
			files += [a for a in assets if a.version_id is None]  # recorded before versions existed
		versions.append(Version(number=row.number, note=row.note, created_at=row.created_at, created_by=people.get(row.created_by_id),
		                        files=files, current=i == 0, id=row.id))
	return versions


def current_version_number(product):
	number = db.session.query(db.func.max(ProductVersion.number)).filter(ProductVersion.product_id == product.id).scalar()
	return number or 1


def ensure_versions(product, user=None):
	"""Record version 1 for a product that has none yet, and return the newest version row."""
	latest = db.session.query(ProductVersion).filter(ProductVersion.product_id == product.id) \
		.order_by(ProductVersion.number.desc()).first()
	if latest is not None:
		return latest
	first = ProductVersion(product_id=product.id, number=1, created_by_id=product.creator_id,
	                       created_at=product.created_at or datetime.utcnow())
	db.session.add(first)
	db.session.flush()
	db.session.query(ProductAsset).filter(
		ProductAsset.product_id == product.id, ProductAsset.kind.in_(FILE_KINDS), ProductAsset.version_id.is_(None),
	).update({'version_id': first.id}, synchronize_session=False)
	return first


def store_file(product, upload, kind, version, owner_tag):
	"""Store one uploaded file as a product asset on a version. Raises if storage fails."""
	stored = store_product_file(upload, owner_tag, product.type)
	asset = ProductAsset(product_id=product.id, kind=kind, storage_key=stored['storage_key'], filename=stored['filename'],
	                     content_type=stored['content_type'], size_bytes=stored['size_bytes'],
	                     version_id=version.id if version is not None else None)
	db.session.add(asset)
	return asset, stored


def add_source_files(product, uploads, user, version=None):
	"""Attach source files to a product's newest version (recording version 1 if needed)."""
	uploads = [u for u in uploads or () if u and getattr(u, 'filename', '')]
	if not uploads:
		return []
	version = version or ensure_versions(product, user)
	owner = product.creator_id or 'archive'
	return [store_file(product, upload, 'source', version, owner)[0] for upload in uploads]


def _cover_was_uploaded(product):
	cover = db.session.query(ProductAsset).filter(ProductAsset.product_id == product.id, ProductAsset.kind == 'cover') \
		.order_by(ProductAsset.id.desc()).first()
	if cover is not None:
		return cover.source == 'uploaded'
	# a cover from before product_asset (members uploaded those by hand)
	from SIMS_Portal.portfolios.utils import has_cover
	return has_cover(product.image_file)


def add_version(product, upload, user, note=None, source_uploads=(), cover_upload=None):
	"""
	Store a new version of a product's file and commit. Returns (version, notices), where
	notices are sentences for the member about what else changed. Raises if storage fails
	(nothing is committed then).

	- The product keeps its id and URL; its file, format and Dropbox link follow the new file.
	- The cover is remade from the new file unless the member uploaded one (or uploads one now).
	- A product that is public goes back to review when someone who can't approve it adds a
	  version, so an unreviewed file is never public. A public template goes back to members only
	  unless an admin adds the version.
	"""
	from SIMS_Portal.models import ProductTemplate
	from SIMS_Portal.portfolios.tasks import dropbox_mirror_enabled

	notices = []
	ensure_versions(product, user)
	number = current_version_number(product) + 1
	version = ProductVersion(product_id=product.id, number=number, note=(note or '').strip() or None, created_by_id=user.id)
	db.session.add(version)
	db.session.flush()

	owner = product.creator_id or 'archive'
	_, stored = store_file(product, upload, 'original', version, owner)
	for extra in source_uploads or ():
		if extra and getattr(extra, 'filename', ''):
			store_file(product, extra, 'source', version, owner)

	product.local_file = stored['file_filename']
	new_format = format_for(upload.filename, default=None)
	if new_format and (product.format or '').upper() != new_format and new_format in FORMATS_BY_EXTENSION.values():
		product.format = new_format
	product.dropbox_file = None
	product.updated_at = datetime.utcnow()

	needs_cover = False
	if cover_upload is not None and getattr(cover_upload, 'filename', ''):
		key = save_cover_image(cover_upload, owner, product.type)
		if key:
			product.image_file = key
			db.session.add(ProductAsset(product_id=product.id, kind='cover', storage_key=key, source='uploaded'))
		else:
			needs_cover = not _cover_was_uploaded(product)
	else:
		needs_cover = not _cover_was_uploaded(product)

	if is_public_product(product) and not can_review_products(user, product.emergency_id):
		product.product_status = 'Pending Approval'
		# the review starts again: the wait counts from now, and the review history shows why
		from SIMS_Portal.models import ProductReviewEvent
		product.review_requested_at = datetime.utcnow()
		db.session.add(ProductReviewEvent(product_id=product.id, action='requested', actor_id=user.id,
		                                  note=f'New version {number} uploaded.', created_at=product.review_requested_at))
		notices.append('It is members-only again until a SIMS Remote Coordinator approves the new version.')
	template = db.session.query(ProductTemplate).filter(ProductTemplate.product_id == product.id).first()
	if template is not None and template.public and not is_admin(user):
		template.public = False
		notices.append('The template is members-only again until an admin shares it publicly.')
	db.session.commit()

	if needs_cover:
		enqueue('generate_cover', idempotency_key=f'cover:{product.id}:v{number}', product_id=product.id, force=True)
	if dropbox_mirror_enabled():
		enqueue('mirror_product_to_dropbox', idempotency_key=f'dropbox:{product.id}:v{number}', product_id=product.id)
	current_app.logger.info(f'User {user.id} added version {number} of product {product.id}.')
	return version, notices
