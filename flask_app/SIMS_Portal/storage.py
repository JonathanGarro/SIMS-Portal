"""
Where the Portal keeps files it owns (product originals, covers).

    from SIMS_Portal.storage import get_storage
    storage = get_storage()
    storage.put('products/originals/x.pdf', file_or_bytes, content_type='application/pdf')
    data, content_type = storage.read('products/originals/x.pdf')
    return storage.download_response('products/originals/x.pdf', filename='Flood map.pdf')

Two backends, picked by STORAGE_BACKEND:

- 'local': files on disk under STORAGE_LOCAL_ROOT (default <instance folder>/storage).
  For dev, tests and the 2.0 preview. Downloads are streamed by the app.
- 's3': objects in STORAGE_BUCKET, a private bucket. Downloads redirect to a presigned
  GET URL that expires after STORAGE_PRESIGN_SECONDS, issued only after the route has
  checked the viewer may see the file. Credentials come from the ECS task role.

Keys are relative paths with '/' separators, the same in both backends.
"""
import io
import mimetypes
import os
import posixpath
import shutil
import tempfile
from urllib.parse import quote

from flask import current_app, redirect, send_file


class StorageError(Exception):
	pass


class NotFound(StorageError):
	pass


def _check_key(key):
	if not key or key.startswith('/') or '\\' in key or '\x00' in key:
		raise StorageError(f'Bad storage key: {key!r}')
	parts = key.split('/')
	if any(p in ('', '.', '..') for p in parts):
		raise StorageError(f'Bad storage key: {key!r}')
	return key


def guess_type(key):
	return mimetypes.guess_type(key)[0] or 'application/octet-stream'


def content_disposition(filename, inline=False):
	"""attachment; filename="..."; filename*=UTF-8''... (ASCII fallback plus the real name)."""
	kind = 'inline' if inline else 'attachment'
	if not filename:
		return kind
	ascii_name = filename.encode('ascii', 'ignore').decode().replace('"', '').replace('\\', '') or 'download'
	return f"{kind}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


def _as_stream(data):
	return io.BytesIO(data) if isinstance(data, (bytes, bytearray)) else data


class LocalStorage:
	name = 'local'

	def __init__(self, root):
		self.root = os.path.realpath(root)

	def path(self, key):
		_check_key(key)
		full = os.path.realpath(os.path.join(self.root, *key.split('/')))
		if not full.startswith(self.root + os.sep):
			raise StorageError(f'Bad storage key: {key!r}')
		return full

	def put(self, key, data, content_type=None):
		"""Store bytes or a readable file object under key (replacing any file there)."""
		target = self.path(key)
		os.makedirs(os.path.dirname(target), exist_ok=True)
		stream = _as_stream(data)
		fd, tmp = tempfile.mkstemp(dir=os.path.dirname(target), prefix='.upload-')
		try:
			with os.fdopen(fd, 'wb') as out:
				shutil.copyfileobj(stream, out)
			os.replace(tmp, target)
		except BaseException:
			if os.path.exists(tmp):
				os.remove(tmp)
			raise
		return key

	def read(self, key):
		"""(bytes, content type)."""
		try:
			with open(self.path(key), 'rb') as f:
				return f.read(), guess_type(key)
		except FileNotFoundError:
			raise NotFound(key) from None

	def exists(self, key):
		return os.path.isfile(self.path(key))

	def size(self, key):
		try:
			return os.path.getsize(self.path(key))
		except FileNotFoundError:
			raise NotFound(key) from None

	def delete(self, key):
		try:
			os.remove(self.path(key))
		except FileNotFoundError:
			pass

	def url(self, key, filename=None, inline=False, expires=None):
		return None  # nothing to presign: the app streams the file

	def download_response(self, key, filename=None, inline=False, content_type=None):
		path = self.path(key)
		if not os.path.isfile(path):
			raise NotFound(key)
		return send_file(path, mimetype=content_type or guess_type(filename or key), as_attachment=not inline,
		                 download_name=filename or posixpath.basename(key), max_age=0)


class S3Storage:
	name = 's3'

	def __init__(self, bucket, client=None, presign_seconds=300, region=None):
		self.bucket = bucket
		self._client = client
		self.presign_seconds = presign_seconds
		self.region = region

	@property
	def client(self):
		if self._client is None:
			import boto3
			from botocore.config import Config
			# SigV4 presigned URLs (required for SSE-KMS objects); region from STORAGE_REGION or AWS_REGION
			self._client = boto3.client('s3', region_name=self.region, config=Config(signature_version='s3v4'))
		return self._client

	@staticmethod
	def _missing(error):
		code = str(error.response.get('Error', {}).get('Code', ''))
		return code in ('404', 'NoSuchKey', 'NotFound')

	def put(self, key, data, content_type=None):
		_check_key(key)
		self.client.put_object(Bucket=self.bucket, Key=key, Body=_as_stream(data),
		                       ContentType=content_type or guess_type(key))
		return key

	def read(self, key):
		from botocore.exceptions import ClientError
		_check_key(key)
		try:
			obj = self.client.get_object(Bucket=self.bucket, Key=key)
		except ClientError as e:
			if self._missing(e):
				raise NotFound(key) from None
			raise
		return obj['Body'].read(), obj.get('ContentType') or guess_type(key)

	def _head(self, key):
		from botocore.exceptions import ClientError
		_check_key(key)
		try:
			return self.client.head_object(Bucket=self.bucket, Key=key)
		except ClientError as e:
			if self._missing(e):
				return None
			raise

	def exists(self, key):
		return self._head(key) is not None

	def size(self, key):
		head = self._head(key)
		if head is None:
			raise NotFound(key)
		return head['ContentLength']

	def delete(self, key):
		_check_key(key)
		self.client.delete_object(Bucket=self.bucket, Key=key)

	def url(self, key, filename=None, inline=False, expires=None, bucket=None, cache_control=None):
		"""A presigned GET URL, valid for `expires` seconds (default STORAGE_PRESIGN_SECONDS).
		`bucket` overrides STORAGE_BUCKET; `cache_control` becomes the Cache-Control S3 sends."""
		_check_key(key)
		params = {'Bucket': bucket or self.bucket, 'Key': key,
		          'ResponseContentDisposition': content_disposition(filename or posixpath.basename(key), inline)}
		if cache_control:
			params['ResponseCacheControl'] = cache_control
		return self.client.generate_presigned_url('get_object', Params=params, ExpiresIn=expires or self.presign_seconds)

	def download_response(self, key, filename=None, inline=False, content_type=None):
		response = redirect(self.url(key, filename, inline), code=302)
		response.headers['Cache-Control'] = 'no-store'
		return response


# Images from the upload bucket (avatars, badge art, story headers, product covers) are
# handed out as redirects to presigned S3 links, so the browser loads them straight from
# S3 instead of through the app. The browser may reuse a redirect, and the image it leads
# to, for UPLOAD_IMAGE_CACHE_SECONDS; the link itself lasts longer. Keep the cache time
# well under ten minutes: ECS refreshes task-role credentials about ten minutes before
# they expire, and a link stops working when the credentials that signed it do.
UPLOAD_IMAGE_CACHE_SECONDS = 600
UPLOAD_IMAGE_LINK_SECONDS = 3600
UPLOAD_IMAGE_CACHE_CONTROL = f'private, max-age={UPLOAD_IMAGE_CACHE_SECONDS}'


def upload_image_redirect(storage, bucket, key):
	"""A cacheable redirect to a presigned link for an image in the upload bucket, or None
	when the backend can't presign (local storage: the caller streams the file instead) or
	the key isn't an image."""
	if getattr(storage, 'name', None) != 's3' or not guess_type(key).startswith('image/'):
		return None
	url = storage.url(key, inline=True, expires=UPLOAD_IMAGE_LINK_SECONDS, bucket=bucket,
	                  cache_control=UPLOAD_IMAGE_CACHE_CONTROL)
	response = redirect(url, code=302)
	response.headers['Cache-Control'] = UPLOAD_IMAGE_CACHE_CONTROL
	return response


def make_storage(config, instance_path):
	backend = config.get('STORAGE_BACKEND') or 'local'
	if config.get('PORTFOLIO_LOCAL_STORAGE'):  # the old preview switch
		backend = 'local'
	if backend == 'local':
		return LocalStorage(config.get('STORAGE_LOCAL_ROOT') or os.path.join(instance_path, 'storage'))
	if backend == 's3':
		return S3Storage(config.get('STORAGE_BUCKET') or config['UPLOAD_BUCKET'],
		                 presign_seconds=config.get('STORAGE_PRESIGN_SECONDS', 300), region=config.get('STORAGE_REGION'))
	raise StorageError(f'Unknown STORAGE_BACKEND {backend!r} (use "local" or "s3")')


def get_storage(app=None):
	"""The app's storage backend (built once per app from its config)."""
	app = app or current_app._get_current_object()
	storage = app.extensions.get('sims_storage')
	if storage is None:
		storage = app.extensions['sims_storage'] = make_storage(app.config, app.instance_path)
	return storage


def set_storage(app, storage):
	"""Swap the backend (tests)."""
	app.extensions['sims_storage'] = storage
	return storage
