"""Automatic product covers: made from the file when the uploader doesn't add one."""
import io

import pytest
from PIL import Image, ImageDraw

from SIMS_Portal import db
from SIMS_Portal.models import Portfolio
from SIMS_Portal.portfolios import covers
from SIMS_Portal.portfolios import routes as portfolio_routes
from SIMS_Portal.portfolios import utils as portfolio_utils
from tests.seed import MEMBER_ID

# assignment 1 in the seed data is MEMBER_ID's, on emergency 1
UPLOAD_URL = f'/portfolio/new_from_assignment/1/{MEMBER_ID}/1'
RED = (200, 16, 46)


def _pdf_bytes(pages=1):
	"""A small A4 landscape PDF whose first page has a red band across the top."""
	images = []
	for i in range(pages):
		page = Image.new('RGB', (842, 595), 'white')
		draw = ImageDraw.Draw(page)
		draw.rectangle([0, 0, 842, 120], fill=RED if i == 0 else (0, 0, 255))
		images.append(page)
	out = io.BytesIO()
	images[0].save(out, format='PDF', save_all=True, append_images=images[1:])
	return out.getvalue()


def _image_bytes(size=(2000, 1000), fmt='PNG', mode='RGB', colour=(61, 111, 224)):
	out = io.BytesIO()
	Image.new(mode, size, colour).save(out, format=fmt)
	return out.getvalue()


def _is_red(pixel):
	r, g, b = pixel[:3]
	return r > 150 and g < 80 and b < 90


# --- drawing covers ------------------------------------------------------------

def test_pdf_cover_is_the_first_page():
	img, kind = covers.render_cover(_pdf_bytes(pages=2), 'map.pdf', 'Flood map', 'Map', 'PDF')
	assert kind == 'pdf'
	assert img.width == covers.COVER_WIDTH and img.mode == 'RGB'
	assert round(img.height / img.width, 2) == round(595 / 842, 2)  # page proportions kept
	assert _is_red(img.getpixel((img.width // 2, 10)))  # page 1's red band, not page 2's blue
	assert img.getpixel((img.width // 2, img.height - 10))[:3] == (255, 255, 255)


def test_image_cover_is_the_image_downscaled():
	img, kind = covers.render_cover(_image_bytes((2000, 1000)), 'chart.png', 'Chart', 'Infographic', 'PNG')
	assert kind == 'image' and img.size == (covers.COVER_WIDTH, 425)


@pytest.mark.parametrize('fmt,ext', [('JPEG', 'jpg'), ('GIF', 'gif'), ('WEBP', 'webp')])
def test_other_image_formats(fmt, ext):
	_, kind = covers.render_cover(_image_bytes((900, 600), fmt=fmt), f'x.{ext}', 'x', 'Map', ext.upper())
	assert kind == 'image'


def test_small_images_are_not_upscaled_and_transparency_is_flattened():
	img, kind = covers.render_cover(_image_bytes((400, 300), mode='RGBA', colour=(0, 0, 0, 0)), 'logo.png', 'x', 'Other', 'PNG')
	assert kind == 'image' and img.size == (400, 300) and img.mode == 'RGB'
	assert img.getpixel((10, 10)) == (255, 255, 255)  # transparent becomes white, not black


def test_very_tall_images_are_cropped_from_the_top():
	img, _ = covers.render_cover(_image_bytes((850, 5000)), 'long.png', 'x', 'Infographic', 'PNG')
	assert img.size == (850, covers.MAX_COVER_HEIGHT)


@pytest.mark.parametrize('data,name,file_format', [
	(b'PK\x03\x04 not really a zip', 'assets.zip', 'ZIP'),
	(b'%PDF-1.4 truncated', 'broken.pdf', 'PDF'),     # unreadable PDF
	(b'\x89PNG\r\n\x1a\n broken', 'broken.png', 'PNG'),  # unreadable image
	(b'', 'empty.xlsx', 'XLSX'),
])
def test_anything_else_gets_a_typographic_placeholder(data, name, file_format):
	img, kind = covers.render_cover(data, name, 'Rapid needs assessment, Port Vela district', 'Assessment', file_format)
	assert kind == 'placeholder'
	assert img.size == covers.PLACEHOLDER_SIZE and img.mode == 'RGB'
	# the type's tint behind a white panel, with dark title text on it
	assert img.getpixel((5, 5)) == Image.new('RGB', (1, 1), covers.TYPE_COLOURS['Assessment'][1]).getpixel((0, 0))
	assert img.getpixel((img.width // 2, img.height // 2)) == (255, 255, 255)
	assert min(px[0] for px in img.crop((80, 600, 1100, 820)).getdata()) < 60


def test_placeholder_copes_with_long_titles_and_unknown_types():
	img = covers.placeholder_cover('A' * 400 + ' ' + 'word ' * 80, None, None)
	assert img.size == covers.PLACEHOLDER_SIZE


def test_kind_comes_from_the_bytes_before_the_name():
	assert covers.sniff_kind(_pdf_bytes(), 'misnamed.png') == 'pdf'
	assert covers.sniff_kind(_image_bytes(fmt='JPEG'), 'photo.pdf') == 'image'
	assert covers.sniff_kind(b'hello', 'notes.txt', 'TXT') == 'other'


def test_encoding_uses_jpeg_for_pages_and_png_for_placeholders():
	page, _ = covers.render_cover(_pdf_bytes(), 'm.pdf')
	data, ext, content_type = covers.encode_cover(page, 'pdf')
	assert (ext, content_type) == ('.jpg', 'image/jpeg') and data[:3] == b'\xff\xd8\xff'
	data, ext, content_type = covers.encode_cover(covers.placeholder_cover('t'), 'placeholder')
	assert (ext, content_type) == ('.png', 'image/png') and data[:4] == b'\x89PNG'


# --- uploads -------------------------------------------------------------------

@pytest.fixture
def s3(monkeypatch):
	"""Fake Dropbox and Slack, and record what would have gone to S3: {key: (bytes, content type)}."""
	stored = {}

	def fake_upload(local_path, key, content_type=None):
		with open(local_path, 'rb') as f:
			stored[key] = (f.read(), content_type)

	def fake_dropbox(form_file, user_id, type):
		form_file.stream.read()  # the real one consumes the stream; covers must not depend on it
		return {'file_filename': f'{type}-user{user_id}-abc.pdf', 'share_link': 'https://dropbox.example/abc'}

	monkeypatch.setattr(portfolio_utils, '_upload_to_s3', fake_upload)
	monkeypatch.setattr(portfolio_routes, 'save_portfolio_to_dropbox', fake_dropbox)
	monkeypatch.setattr(portfolio_routes, 'send_slack_dm', lambda message, user: None)
	return stored


def _upload(client, file_bytes, filename, file_format, cover=None):
	data = {
		'title': 'Covered map', 'description': 'Day 3', 'type': 'Map', 'format': file_format,
		'file': (io.BytesIO(file_bytes), filename),
	}
	if cover is not None:
		data['image_file'] = cover
	response = client.post(UPLOAD_URL, data=data, content_type='multipart/form-data')
	assert response.status_code == 302, response.get_data(as_text=True)[:500]
	db.session.expire_all()
	return db.session.query(Portfolio).filter(Portfolio.title == 'Covered map').one()


def test_pdf_upload_without_a_cover_gets_its_first_page(member_client, s3):
	product = _upload(member_client, _pdf_bytes(), 'flood.pdf', 'PDF')
	assert product.image_file.startswith(f'portfolio_cover_images/Map-user{MEMBER_ID}-') and product.image_file.endswith('.jpg')
	data, content_type = s3[product.image_file]
	assert content_type == 'image/jpeg'
	cover = Image.open(io.BytesIO(data))
	assert cover.width == covers.COVER_WIDTH and _is_red(cover.getpixel((cover.width // 2, 10)))


def test_image_upload_without_a_cover_uses_the_image(member_client, s3):
	product = _upload(member_client, _image_bytes((1700, 1200)), 'chart.png', 'PNG')
	data, _ = s3[product.image_file]
	assert Image.open(io.BytesIO(data)).size == (850, 600)


def test_other_upload_without_a_cover_gets_a_title_card(member_client, s3):
	product = _upload(member_client, b'PK\x03\x04', 'assets.zip', 'ZIP')
	data, content_type = s3[product.image_file]
	assert product.image_file.endswith('.png') and content_type == 'image/png'
	assert Image.open(io.BytesIO(data)).size == covers.PLACEHOLDER_SIZE


def test_an_uploaded_cover_wins(member_client, s3, monkeypatch):
	def no_auto_cover(*args, **kwargs):
		raise AssertionError('should not generate a cover when one was uploaded')
	monkeypatch.setattr(portfolio_routes, 'make_cover_image', no_auto_cover)

	product = _upload(member_client, _pdf_bytes(), 'flood.pdf', 'PDF', cover=(io.BytesIO(_image_bytes((1000, 500), colour=(0, 200, 0))), 'my-cover.png'))
	assert product.image_file.startswith(f'portfolio_cover_images/Map-user{MEMBER_ID}-') and product.image_file.endswith('.png')
	data, _ = s3[product.image_file]
	mine = Image.open(io.BytesIO(data)).convert('RGB')
	assert mine.size == (850, 425) and mine.getpixel((10, 10)) == (0, 200, 0)
	assert list(s3) == [product.image_file]  # only the member's cover was stored


def test_an_unreadable_uploaded_cover_falls_back_to_an_automatic_one(member_client, s3):
	product = _upload(member_client, _pdf_bytes(), 'flood.pdf', 'PDF', cover=(io.BytesIO(b'not an image'), 'cover.png'))
	assert product.image_file.endswith('.jpg')  # the PDF's first page, not a path to nothing


def test_storage_failure_falls_back_to_the_format_placeholder(member_client, s3, monkeypatch):
	def broken(*args, **kwargs):
		raise OSError('S3 is down')
	monkeypatch.setattr(portfolio_utils, '_upload_to_s3', broken)
	product = _upload(member_client, _pdf_bytes(), 'flood.pdf', 'PDF')
	assert product.image_file == 'PDF.png'


def test_local_storage_switch_keeps_covers_on_disk(app, tmp_path, monkeypatch):
	monkeypatch.setitem(app.config, 'PORTFOLIO_LOCAL_STORAGE', True)
	monkeypatch.setattr(portfolio_utils, 'LOCAL_COVER_DIR', str(tmp_path))
	monkeypatch.setattr(portfolio_utils, '_upload_to_s3', lambda *a, **k: pytest.fail('S3 used in local mode'))
	with app.test_request_context():
		key = portfolio_utils.make_cover_image(_pdf_bytes(), 'map.pdf', 7, 'Map', 'Map', 'PDF')
		assert key and (tmp_path / key.split('/')[-1]).exists()


# --- cover helpers in templates -----------------------------------------------

@pytest.mark.parametrize('image_file,has', [
	('portfolio_cover_images/Map-user4-ab.jpg', True), ('Map-userarchive-ab.png', True),
	('PDF.png', False), ('', False), (None, False),
])
def test_old_format_placeholders_are_not_covers(app, image_file, has):
	with app.test_request_context():
		url = portfolio_utils.product_cover_url(Portfolio(image_file=image_file))
	assert bool(url) is has
	if has:
		assert url == f'/uploads/{image_file}'


def test_cards_draw_a_type_tile_instead_of_the_old_placeholder(member_client):
	page = member_client.get('/all_products').get_data(as_text=True)
	assert 'portfolio_placeholders' not in page
	assert 'pf-cover__tile' in page and 'Test Map' in page


# --- live preview on the upload form -------------------------------------------

def test_cover_preview_needs_a_login(client):
	response = client.post('/portfolio/cover_preview', data={'file': (io.BytesIO(_pdf_bytes()), 'm.pdf')}, content_type='multipart/form-data')
	assert response.status_code == 302 and '/login' in response.headers['Location']


def test_cover_preview_renders_without_storing(member_client, s3):
	response = member_client.post('/portfolio/cover_preview', data={'file': (io.BytesIO(_pdf_bytes()), 'm.pdf'), 'title': 'Map'}, content_type='multipart/form-data')
	assert response.status_code == 200 and response.mimetype == 'image/jpeg'
	assert response.headers['X-Cover-Kind'] == 'pdf' and s3 == {}
	response = member_client.post('/portfolio/cover_preview', data={'file': (io.BytesIO(b'zip'), 'a.zip'), 'title': 'Map'}, content_type='multipart/form-data')
	assert response.headers['X-Cover-Kind'] == 'placeholder' and response.mimetype == 'image/png'


def test_cover_preview_without_a_file_is_400(member_client):
	assert member_client.post('/portfolio/cover_preview', data={}, content_type='multipart/form-data').status_code == 400
