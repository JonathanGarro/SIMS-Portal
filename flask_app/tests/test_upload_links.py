"""/uploads/<image> redirects to a presigned S3 link the viewer's browser may keep briefly;
other files, and failures to sign, still stream through the app."""
from urllib.parse import parse_qs, urlparse

import boto3
import pytest
from botocore.config import Config

from SIMS_Portal.upload_links import (
	UPLOAD_IMAGE_CACHE_CONTROL, UPLOAD_IMAGE_CACHE_SECONDS, UPLOAD_IMAGE_LINK_SECONDS,
)


@pytest.fixture
def redirects_on(app, monkeypatch):
	client = boto3.client('s3', region_name='us-east-2', aws_access_key_id='testing', aws_secret_access_key='testing',
	                      config=Config(signature_version='s3v4'))
	monkeypatch.setitem(app.config, 'UPLOAD_IMAGE_REDIRECTS', True)
	monkeypatch.setattr('SIMS_Portal.upload_links._client', client)


def _no_streaming(monkeypatch):
	def boom(*_):
		raise AssertionError('streamed through the app')
	monkeypatch.setattr('SIMS_Portal.main.routes.boto3.resource', boom)


def test_image_redirects_to_a_presigned_link_the_browser_may_keep(app, client, redirects_on, monkeypatch):
	_no_streaming(monkeypatch)
	response = client.get('/uploads/pictures/avatar-abc.jpg')
	assert response.status_code == 302
	assert response.headers['Cache-Control'] == UPLOAD_IMAGE_CACHE_CONTROL == f'private, max-age={UPLOAD_IMAGE_CACHE_SECONDS}'
	url = urlparse(response.headers['Location'])
	query = parse_qs(url.query)
	assert url.netloc == f"{app.config['UPLOAD_BUCKET']}.s3.amazonaws.com" and url.path == '/pictures/avatar-abc.jpg'
	assert query['X-Amz-Expires'] == [str(UPLOAD_IMAGE_LINK_SECONDS)] and 'X-Amz-Signature' in query
	assert query['response-cache-control'] == [UPLOAD_IMAGE_CACHE_CONTROL]
	assert query['response-content-disposition'][0].startswith('inline')
	assert UPLOAD_IMAGE_CACHE_SECONDS <= 600 < UPLOAD_IMAGE_LINK_SECONDS  # see upload_links.py on credentials


@pytest.mark.parametrize('path', ['/uploads/somewhere/report.pdf', '/uploads/../secret.png'])
def test_non_images_and_odd_keys_are_not_redirected(client, redirects_on, path):
	response = client.get(path)
	assert response.status_code != 302 or 's3.amazonaws.com' not in response.headers.get('Location', '')
	assert 'max-age=600' not in response.headers.get('Cache-Control', '')


def test_signing_failure_falls_back_to_streaming(app, client, redirects_on, monkeypatch):
	import botocore.exceptions

	class Broken:
		def generate_presigned_url(self, *a, **k):
			raise botocore.exceptions.NoCredentialsError()
	monkeypatch.setattr('SIMS_Portal.upload_links._client', Broken())
	response = client.get('/uploads/pictures/avatar-abc.jpg')  # streams: 404 here, no S3 behind it
	assert response.status_code != 302 and 'no-store' in response.headers['Cache-Control']


def test_redirects_can_be_turned_off(client):
	response = client.get('/uploads/pictures/avatar-abc.jpg')  # TestConfig turns them off
	assert response.status_code != 302


def test_every_other_response_stays_no_store(client, redirects_on):
	assert 'no-store' in client.get('/health').headers['Cache-Control']


def test_csp_allows_images_from_the_upload_bucket_only(app, client):
	csp = client.get('/health').headers['Content-Security-Policy']
	img = next(d for d in csp.split('; ') if d.startswith('img-src'))
	assert f"https://{app.config['UPLOAD_BUCKET']}.s3.amazonaws.com" in img
	assert '*.s3' not in csp and 's3.amazonaws.com' not in csp.replace(img, '')
