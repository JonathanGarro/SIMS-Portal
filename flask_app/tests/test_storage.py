"""Storage backends (local disk, S3 through a stubbed boto3 client) and product downloads through them."""
import io
from urllib.parse import parse_qs, urlparse

import boto3
import pytest
from botocore.config import Config
from botocore.stub import ANY, Stubber

from SIMS_Portal import db
from SIMS_Portal.models import Portfolio, ProductAsset
from SIMS_Portal.storage import (
	LocalStorage, NotFound, S3Storage, StorageError, content_disposition, get_storage, make_storage, set_storage,
)
from tests.conftest import _login
from tests.seed import MEMBER_ID

BUCKET = 'sims-test-bucket'


# --- local -----------------------------------------------------------------------------

def test_local_round_trip(tmp_path):
	storage = LocalStorage(tmp_path)
	storage.put('products/originals/a.pdf', b'%PDF-1.4 hello')
	storage.put('portfolio_cover_images/b.png', io.BytesIO(b'png bytes'))
	assert storage.read('products/originals/a.pdf') == (b'%PDF-1.4 hello', 'application/pdf')
	assert storage.read('portfolio_cover_images/b.png') == (b'png bytes', 'image/png')
	assert storage.exists('products/originals/a.pdf') and storage.size('products/originals/a.pdf') == 14
	storage.put('products/originals/a.pdf', b'replaced')
	assert storage.read('products/originals/a.pdf')[0] == b'replaced'
	storage.delete('products/originals/a.pdf')
	storage.delete('products/originals/a.pdf')  # deleting twice is fine
	assert not storage.exists('products/originals/a.pdf')
	with pytest.raises(NotFound):
		storage.read('products/originals/a.pdf')
	assert storage.url('portfolio_cover_images/b.png') is None
	assert not [p for p in tmp_path.rglob('.upload-*')]  # no temp files left behind


@pytest.mark.parametrize('key', ['../etc/passwd', '/abs/path', 'a//b', 'a/../../b', 'a/./b', '', 'a\\b'])
def test_local_refuses_keys_outside_its_folder(tmp_path, key):
	with pytest.raises(StorageError):
		LocalStorage(tmp_path).put(key, b'x')


def test_local_download_streams_the_file_as_an_attachment(app, tmp_path):
	storage = LocalStorage(tmp_path)
	storage.put('products/originals/x.pdf', b'%PDF-1.4')
	with app.test_request_context():
		response = storage.download_response('products/originals/x.pdf', filename='Flood map.pdf')
		response.direct_passthrough = False
		assert response.get_data() == b'%PDF-1.4' and response.mimetype == 'application/pdf'
		assert 'attachment' in response.headers['Content-Disposition'] and 'Flood map.pdf' in response.headers['Content-Disposition']
		with pytest.raises(NotFound):
			storage.download_response('products/originals/missing.pdf')


def test_backend_comes_from_the_config(tmp_path):
	assert make_storage({'STORAGE_BACKEND': 'local', 'STORAGE_LOCAL_ROOT': str(tmp_path)}, '/x').root == str(tmp_path.resolve())
	assert make_storage({'STORAGE_BACKEND': 'local'}, str(tmp_path)).root == str((tmp_path / 'storage').resolve())
	s3 = make_storage({'STORAGE_BACKEND': 's3', 'STORAGE_BUCKET': BUCKET, 'STORAGE_PRESIGN_SECONDS': 60}, '/x')
	assert isinstance(s3, S3Storage) and s3.bucket == BUCKET and s3.presign_seconds == 60
	# the old preview switch still keeps everything local
	assert make_storage({'STORAGE_BACKEND': 's3', 'PORTFOLIO_LOCAL_STORAGE': True}, str(tmp_path)).name == 'local'
	with pytest.raises(StorageError):
		make_storage({'STORAGE_BACKEND': 'ftp'}, '/x')


def test_content_disposition_keeps_non_ascii_names():
	value = content_disposition('Carte des inondations – Port Vela.pdf')
	assert value.startswith('attachment; filename="Carte des inondations  Port Vela.pdf"')
	assert "filename*=UTF-8''Carte%20des%20inondations%20%E2%80%93%20Port%20Vela.pdf" in value
	assert content_disposition('a"b.pdf', inline=True).startswith('inline; filename="ab.pdf"')


# --- S3 (no network: botocore's Stubber answers for AWS) ----------------------------------

@pytest.fixture
def s3_client():
	return boto3.client('s3', region_name='us-east-1', aws_access_key_id='testing', aws_secret_access_key='testing',
	                    config=Config(signature_version='s3v4'))


def test_s3_put_read_exists_delete(s3_client):
	storage = S3Storage(BUCKET, client=s3_client)
	with Stubber(s3_client) as stub:
		stub.add_response('put_object', {}, {'Bucket': BUCKET, 'Key': 'products/originals/a.pdf', 'Body': ANY, 'ContentType': 'application/pdf'})
		stub.add_response('get_object', {'Body': io.BytesIO(b'%PDF'), 'ContentType': 'application/pdf'}, {'Bucket': BUCKET, 'Key': 'products/originals/a.pdf'})
		stub.add_client_error('get_object', 'NoSuchKey', http_status_code=404)
		stub.add_response('head_object', {'ContentLength': 4}, {'Bucket': BUCKET, 'Key': 'products/originals/a.pdf'})
		stub.add_client_error('head_object', '404', http_status_code=404)
		stub.add_client_error('get_object', 'AccessDenied', http_status_code=403)
		stub.add_response('delete_object', {}, {'Bucket': BUCKET, 'Key': 'products/originals/a.pdf'})

		storage.put('products/originals/a.pdf', b'%PDF')
		assert storage.read('products/originals/a.pdf') == (b'%PDF', 'application/pdf')
		with pytest.raises(NotFound):
			storage.read('products/originals/missing.pdf')
		assert storage.size('products/originals/a.pdf') == 4
		assert not storage.exists('products/originals/missing.pdf')
		from botocore.exceptions import ClientError
		with pytest.raises(ClientError):  # anything but "missing" is a real error
			storage.read('products/originals/secret.pdf')
		storage.delete('products/originals/a.pdf')
		stub.assert_no_pending_responses()


def test_s3_presigned_download_url(app, s3_client):
	storage = S3Storage(BUCKET, client=s3_client, presign_seconds=120)
	url = storage.url('products/originals/a.pdf', filename='Flood map.pdf')
	parts = urlparse(url)
	query = parse_qs(parts.query)
	assert BUCKET in parts.netloc + parts.path and parts.path.endswith('/products/originals/a.pdf')
	assert query['X-Amz-Expires'] == ['120'] and 'X-Amz-Signature' in query
	assert query['response-content-disposition'][0].startswith('attachment; filename="Flood map.pdf"')
	with app.test_request_context():
		response = storage.download_response('products/originals/a.pdf', filename='Flood map.pdf')
	assert response.status_code == 302 and response.headers['Location'].startswith('https://')


# --- downloads and covers through the app -----------------------------------------------

@pytest.fixture
def stored_product(app):
	"""A members-only product whose file is in storage."""
	storage = get_storage(app)
	storage.put('products/originals/Map-user2-abc.pdf', b'%PDF-1.4 the map')
	product = Portfolio(title='Stored Map', type='Map', format='PDF', product_status='Personal', local_file='Map-user2-abc.pdf',
	                    image_file='PDF.png', creator_id=MEMBER_ID, emergency_id=1)
	db.session.add(product)
	db.session.flush()
	db.session.add(ProductAsset(product_id=product.id, kind='original', storage_key='products/originals/Map-user2-abc.pdf',
	                            filename='map.pdf', content_type='application/pdf', size_bytes=16))
	db.session.commit()
	return product


def test_members_download_the_stored_file_named_after_the_product(client, stored_product):
	_login(client, MEMBER_ID)
	response = client.get(f'/portfolio/download/{stored_product.id}')
	assert response.status_code == 200 and response.data == b'%PDF-1.4 the map'
	assert 'Stored Map.pdf' in response.headers['Content-Disposition']


def test_visitors_cannot_download_members_only_files(client, stored_product):
	response = client.get(f'/portfolio/download/{stored_product.id}')
	assert response.status_code == 302 and '/login' in response.headers['Location']


def test_with_s3_the_download_redirects_to_a_presigned_url(app, client, stored_product, s3_client, monkeypatch):
	previous = get_storage(app)
	set_storage(app, S3Storage(BUCKET, client=s3_client))
	try:
		_login(client, MEMBER_ID)
		response = client.get(f'/portfolio/download/{stored_product.id}')
		assert response.status_code == 302
		assert 'X-Amz-Signature' in response.headers['Location'] and 'products/originals/Map-user2-abc.pdf' in response.headers['Location']
	finally:
		set_storage(app, previous)


def test_product_page_shows_the_stored_file_size(client, stored_product):
	_login(client, MEMBER_ID)
	assert b'16 B' in client.get(f'/portfolio/view/{stored_product.id}').data


def test_uploads_route_never_serves_product_files(client):
	assert client.get('/uploads/products/originals/Map-user2-abc.pdf').status_code == 404


def test_cover_route_serves_only_covers(app, client):
	get_storage(app).put('portfolio_cover_images/Map-user2-x.png', b'\x89PNG cover')
	response = client.get('/portfolio/cover/portfolio_cover_images/Map-user2-x.png')
	assert response.status_code == 200 and response.data == b'\x89PNG cover' and response.mimetype == 'image/png'
	get_storage(app).put('products/originals/secret.pdf', b'%PDF')
	assert client.get('/portfolio/cover/products/originals/secret.pdf').status_code == 404
	assert client.get('/portfolio/cover/portfolio_cover_images/missing.png').status_code == 404


def test_cover_urls_point_at_local_storage_when_the_cover_is_there(app):
	from SIMS_Portal.portfolios.utils import product_cover_url
	get_storage(app).put('portfolio_cover_images/Map-user2-y.jpg', b'jpg')
	with app.test_request_context():
		assert product_cover_url(Portfolio(image_file='portfolio_cover_images/Map-user2-y.jpg')) == '/portfolio/cover/portfolio_cover_images/Map-user2-y.jpg'
		# covers made before storage (in S3) keep their /uploads address
		assert product_cover_url(Portfolio(image_file='portfolio_cover_images/old.jpg')) == '/uploads/portfolio_cover_images/old.jpg'


# --- upload bucket images: redirects to presigned links the browser may reuse ---------------

@pytest.fixture
def s3_uploads(app, s3_client):
	previous = get_storage(app)
	set_storage(app, S3Storage(BUCKET, client=s3_client))
	yield
	set_storage(app, previous)


def _public_avatar():
	from SIMS_Portal.models import User
	user = db.session.get(User, MEMBER_ID)
	user.image_file = 'pictures/avatar-abc.jpg'
	db.session.commit()
	return user.image_file


def test_upload_images_redirect_to_a_presigned_link_the_browser_may_keep(app, client, s3_uploads):
	from SIMS_Portal.storage import UPLOAD_IMAGE_CACHE_CONTROL, UPLOAD_IMAGE_CACHE_SECONDS, UPLOAD_IMAGE_LINK_SECONDS
	key = _public_avatar()
	response = client.get(f'/uploads/{key}')
	assert response.status_code == 302
	assert response.headers['Cache-Control'] == UPLOAD_IMAGE_CACHE_CONTROL == f'private, max-age={UPLOAD_IMAGE_CACHE_SECONDS}'
	url = urlparse(response.headers['Location'])
	query = parse_qs(url.query)
	assert url.netloc.startswith(app.config['UPLOAD_BUCKET'] + '.') and url.path == f'/{key}'  # the upload bucket
	assert query['X-Amz-Expires'] == [str(UPLOAD_IMAGE_LINK_SECONDS)]
	assert query['response-cache-control'] == [UPLOAD_IMAGE_CACHE_CONTROL]
	assert query['response-content-disposition'][0].startswith('inline')
	assert UPLOAD_IMAGE_CACHE_SECONDS <= 600 < UPLOAD_IMAGE_LINK_SECONDS  # see storage.py on task-role credentials


def test_upload_permission_is_still_checked_before_the_redirect(client, s3_uploads):
	from SIMS_Portal.models import User
	key = _public_avatar()
	db.session.get(User, MEMBER_ID).private_profile = True
	db.session.commit()
	response = client.get(f'/uploads/{key}')
	assert response.status_code == 302 and '/login' in response.headers['Location']
	assert 'no-store' in response.headers['Cache-Control']


def test_non_images_are_not_redirected_or_cached(client, s3_uploads, monkeypatch):
	_login(client, MEMBER_ID)
	monkeypatch.setattr('SIMS_Portal.main.routes.boto3.resource', lambda *_: (_ for _ in ()).throw(RuntimeError('streamed')))
	with pytest.raises(RuntimeError, match='streamed'):  # took the old streaming path
		client.get('/uploads/somewhere/else.pdf')


def test_local_storage_keeps_streaming_images(client):
	key = _public_avatar()
	response = client.get(f'/uploads/{key}')  # local backend: no presigning, the app streams (or 404s)
	assert response.status_code in (200, 404) and 'max-age=600' not in response.headers.get('Cache-Control', '')
