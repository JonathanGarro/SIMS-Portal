"""Images from the upload bucket (avatars, badge art, story headers, product covers) are
handed out as redirects to presigned S3 links, so the browser loads them straight from S3
instead of through the app (which made two S3 calls per image and tied up a worker).

The viewer's own browser may reuse a redirect, and the image it leads to, for
UPLOAD_IMAGE_CACHE_SECONDS (private: CloudFront and other shared caches don't keep them).
The link itself lasts UPLOAD_IMAGE_LINK_SECONDS. Keep the cache time well under ten
minutes: ECS refreshes task-role credentials about ten minutes before they expire, and a
presigned link stops working when the credentials that signed it do."""
import mimetypes
import os
from urllib.parse import quote

from flask import current_app, redirect

UPLOAD_IMAGE_CACHE_SECONDS = 600
UPLOAD_IMAGE_LINK_SECONDS = 3600
UPLOAD_IMAGE_CACHE_CONTROL = f'private, max-age={UPLOAD_IMAGE_CACHE_SECONDS}'

_client = None


def aws_region():
	return os.environ.get('AWS_REGION') or os.environ.get('AWS_DEFAULT_REGION')


def _s3_client():
	global _client
	if _client is None:
		import boto3
		from botocore.config import Config
		_client = boto3.client('s3', region_name=aws_region(), config=Config(signature_version='s3v4'))
	return _client


def is_image(key):
	return (mimetypes.guess_type(key)[0] or '').startswith('image/')


def upload_image_redirect(key, client=None):
	"""A cacheable redirect to a presigned link for an image in the upload bucket, or None
	when redirects are off (UPLOAD_IMAGE_REDIRECTS), the key isn't an image, or the link
	can't be signed (the caller then streams the file as before)."""
	import botocore.exceptions
	if not current_app.config.get('UPLOAD_IMAGE_REDIRECTS') or not is_image(key) or '..' in key.split('/'):
		return None
	name = key.rsplit('/', 1)[-1]
	try:
		url = (client or _s3_client()).generate_presigned_url('get_object', ExpiresIn=UPLOAD_IMAGE_LINK_SECONDS, Params={
			'Bucket': current_app.config['UPLOAD_BUCKET'], 'Key': key,
			'ResponseCacheControl': UPLOAD_IMAGE_CACHE_CONTROL,
			'ResponseContentDisposition': f"inline; filename*=UTF-8''{quote(name)}",
		})
	except (botocore.exceptions.BotoCoreError, botocore.exceptions.ClientError) as e:
		current_app.logger.warning('could not presign %s, streaming it instead: %s', key, e)
		return None
	response = redirect(url, code=302)
	response.headers['Cache-Control'] = UPLOAD_IMAGE_CACHE_CONTROL
	return response


def bucket_image_sources(bucket, region=None):
	"""The S3 hosts a presigned link to `bucket` can use: the global virtual-hosted name
	boto3 signs today, and the regional one."""
	hosts = [f'https://{bucket}.s3.amazonaws.com']
	if region:
		hosts.append(f'https://{bucket}.s3.{region}.amazonaws.com')
	return hosts
