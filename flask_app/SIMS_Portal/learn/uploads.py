"""Uploading images and files for articles (docs/v2/learn/02-editor.md section 6).

    media = save_upload(file_storage, user)     # LearnMedia (flushed), or raises UploadError
    snippet = markdown_for(media)               # '![](learn-media:12)' or '::download[name](learn-media:12)'

Images (PNG, JPEG, WebP, GIF; never SVG) up to 10 MB must decode with Pillow; they are
re-encoded, which drops EXIF and GPS data (screenshots of field maps can carry locations),
turned the right way up, and get WebP copies 800 and 1600 px wide when larger. Files (PDF,
Office, CSV, ZIP and GIS formats) up to 50 MB are stored as they are and always served as
downloads. The same bytes uploaded twice reuse the first upload (by SHA-256).

Storage keys: learn/media/<yyyy>/<mm>/<uuid>/<name>.<ext>, plus .../w800.webp and
.../w1600.webp, through SIMS_Portal.storage (local disk in dev, the upload bucket in prod).
"""
import hashlib
import io
import os
import uuid
from datetime import datetime

from PIL import Image, ImageOps, UnidentifiedImageError

from SIMS_Portal import db
from SIMS_Portal.learn.models import LearnMedia
from SIMS_Portal.learn.render import slugify
from SIMS_Portal.storage import get_storage

IMAGE_MAX_BYTES = 10 * 1000 * 1000
FILE_MAX_BYTES = 50 * 1000 * 1000
IMAGE_FORMATS = {'PNG': ('png', 'image/png'), 'JPEG': ('jpg', 'image/jpeg'), 'WEBP': ('webp', 'image/webp'),
	'GIF': ('gif', 'image/gif')}
IMAGE_EXTENSIONS = {'png', 'jpg', 'jpeg', 'webp', 'gif'}
FILE_TYPES = {
	'pdf': 'application/pdf',
	'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
	'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
	'pptx': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
	'doc': 'application/msword', 'xls': 'application/vnd.ms-excel', 'ppt': 'application/vnd.ms-powerpoint',
	'odt': 'application/vnd.oasis.opendocument.text', 'ods': 'application/vnd.oasis.opendocument.spreadsheet',
	'csv': 'text/csv', 'txt': 'text/plain', 'json': 'application/json', 'geojson': 'application/geo+json',
	'zip': 'application/zip', 'ai': 'application/postscript', 'eps': 'application/postscript',
	'qgz': 'application/octet-stream', 'qgs': 'application/xml', 'qml': 'application/xml', 'sld': 'application/xml',
	'kml': 'application/vnd.google-earth.kml+xml', 'kmz': 'application/vnd.google-earth.kmz',
	'gpkg': 'application/geopackage+sqlite3', 'xlsform': 'application/octet-stream', 'ase': 'application/octet-stream',
	'ttf': 'font/ttf', 'otf': 'font/otf',
}
VARIANT_WIDTHS = (800, 1600)
# refuse images bigger than this many pixels (decompression bombs; Pillow has its own limit too)
MAX_PIXELS = 60_000_000


class UploadError(ValueError):
	"""The upload can't be accepted; the message is for the member."""


def _extension(filename):
	return os.path.splitext(filename or '')[1].lower().lstrip('.')


def _key_base(now=None):
	now = now or datetime.utcnow()
	return f'learn/media/{now:%Y}/{now:%m}/{uuid.uuid4().hex}'


def _clean_name(filename, ext):
	stem = slugify(os.path.splitext(os.path.basename(filename or ''))[0], 60) or 'file'
	return f'{stem}.{ext}'


def _encode(img, fmt, **kwargs):
	out = io.BytesIO()
	img.save(out, format=fmt, **kwargs)
	return out.getvalue()


def _process_image(data):
	"""(clean bytes, Pillow format, width, height, {width: webp bytes}). Raises UploadError."""
	try:
		with Image.open(io.BytesIO(data)) as probe:
			probe.verify()
		img = Image.open(io.BytesIO(data))
		fmt = img.format
		if fmt not in IMAGE_FORMATS:
			raise UploadError('Images must be PNG, JPEG, WebP or GIF.')
		if img.width * img.height > MAX_PIXELS:
			raise UploadError('That image is too large (over 60 megapixels).')
		if fmt == 'GIF' and getattr(img, 'is_animated', False):
			frames = []
			for frame in range(img.n_frames):
				img.seek(frame)
				frames.append(img.copy())
			clean = _encode(frames[0], 'GIF', save_all=True, append_images=frames[1:], loop=img.info.get('loop', 0),
				duration=img.info.get('duration', 100))
			first = frames[0]
		else:
			img.load()
			first = ImageOps.exif_transpose(img) or img
			if fmt == 'JPEG' and first.mode not in ('RGB', 'L'):
				first = first.convert('RGB')
			# re-encoding without exif= / pnginfo= drops EXIF, GPS and text chunks
			clean = _encode(first, fmt, **({'quality': 90, 'optimize': True} if fmt == 'JPEG' else {}))
	except UploadError:
		raise
	except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError):
		raise UploadError('That file is not an image we can read.') from None
	width, height = first.size
	variants = {}
	for target in VARIANT_WIDTHS:
		if width > target:
			copy = first.convert('RGBA' if first.mode in ('RGBA', 'LA', 'P') else 'RGB')
			copy.thumbnail((target, round(height * target / width) or 1), Image.LANCZOS)
			variants[target] = _encode(copy, 'WEBP', quality=82, method=4)
	return clean, fmt, width, height, variants


def _read(file_storage, limit):
	data = file_storage.read(limit + 1)
	if len(data) > limit:
		raise UploadError(f'That file is too big (the limit is {limit // 1_000_000} MB).')
	if not data:
		raise UploadError('That file is empty.')
	return data


def save_upload(file_storage, user, default_alt=None):
	"""Validate and store an uploaded werkzeug FileStorage. Returns a LearnMedia (flushed)."""
	if file_storage is None or not file_storage.filename:
		raise UploadError('Choose a file to upload.')
	filename = os.path.basename(file_storage.filename.replace('\\', '/'))[:255]
	ext = _extension(filename)
	if ext in IMAGE_EXTENSIONS:
		kind, data = 'image', _read(file_storage, IMAGE_MAX_BYTES)
	elif ext in FILE_TYPES:
		kind, data = 'file', _read(file_storage, FILE_MAX_BYTES)
	elif ext == 'svg':
		raise UploadError('SVG images can\'t be uploaded (they can carry scripts). Export a PNG instead.')
	else:
		raise UploadError(f'Files of type .{ext or "?"} can\'t be uploaded here.')
	sha = hashlib.sha256(data).hexdigest()
	existing = db.session.query(LearnMedia).filter(LearnMedia.sha256 == sha, LearnMedia.kind == kind).first()
	if existing is not None:
		return existing
	storage, base = get_storage(), _key_base()
	width = height = None
	variants = {}
	if kind == 'image':
		data, fmt, width, height, sized = _process_image(data)
		ext, content_type = IMAGE_FORMATS[fmt]
		for w, blob in sized.items():
			variants[f'w{w}'] = storage.put(f'{base}/w{w}.webp', blob, content_type='image/webp')
	else:
		content_type = FILE_TYPES[ext]
	key = storage.put(f'{base}/{_clean_name(filename, ext)}', data, content_type=content_type)
	media = LearnMedia(storage_key=key, kind=kind, filename=filename, content_type=content_type, size_bytes=len(data),
		width=width, height=height, variants=variants, sha256=sha, default_alt=(default_alt or None),
		uploaded_by_id=getattr(user, 'id', None))
	db.session.add(media)
	db.session.flush()
	return media


def _label(text):
	return (text or '').replace('[', '(').replace(']', ')').replace('\n', ' ').strip()


def markdown_for(media):
	"""The Markdown to insert for an upload (alt text left empty: the editor asks for it)."""
	if media.kind == 'image':
		return f'![{_label(media.default_alt)}](learn-media:{media.id})'
	return f'::download[{_label(media.filename)}](learn-media:{media.id})'


def human_size(n):
	n = n or 0
	for unit in ('bytes', 'KB', 'MB', 'GB'):
		if n < 1000 or unit == 'GB':
			return f'{n:.0f} {unit}' if unit == 'bytes' else f'{n:.1f} {unit}'
		n /= 1000
