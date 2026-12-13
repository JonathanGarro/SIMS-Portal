"""The generate_cover, backfill_covers and mirror_product_to_dropbox jobs."""
import io
import os
from types import SimpleNamespace

import pytest
from PIL import Image

from SIMS_Portal import db
from SIMS_Portal.jobs import claim_next, enqueue, run_job
from SIMS_Portal.models import Job, Portfolio, ProductAsset
from SIMS_Portal.portfolios import tasks as portfolio_tasks
from SIMS_Portal.storage import get_storage
from tests.seed import MEMBER_ID
from tests.test_portfolio_covers import _is_red, _pdf_bytes


def _product(**fields):
	values = dict(title='Legacy Map', type='Map', format='PDF', product_status='Approved', local_file='legacy-map.pdf',
	              image_file='PDF.png', creator_id=MEMBER_ID, emergency_id=1)
	values.update(fields)
	product = Portfolio(**values)
	db.session.add(product)
	db.session.commit()
	return product


def _reload(product):
	db.session.expire_all()
	return db.session.get(Portfolio, product if isinstance(product, int) else product.id)


def _cover_of(app, product):
	data, _ = get_storage(app).read(_reload(product).image_file)
	return Image.open(io.BytesIO(data))


@pytest.fixture
def legacy_folder(app, tmp_path, monkeypatch):
	"""Point the pre-storage upload folder (static/assets/portfolio) at a temp dir."""
	monkeypatch.setattr('SIMS_Portal.portfolios.utils.LEGACY_FILE_DIR', str(tmp_path))
	return tmp_path


def test_cover_from_the_stored_original(app):
	product = _product(local_file='stored.pdf')
	get_storage(app).put('products/originals/stored.pdf', _pdf_bytes())
	db.session.add(ProductAsset(product_id=product.id, kind='original', storage_key='products/originals/stored.pdf', filename='stored.pdf'))
	db.session.commit()
	job = enqueue('generate_cover', product_id=product.id)
	assert job.status == 'succeeded' and job.result['outcome'] == 'pdf'
	cover = _cover_of(app, product)
	assert _is_red(cover.getpixel((cover.width // 2, 10)))
	assert _reload(product).image_file.startswith(f'portfolio_cover_images/Map-user{MEMBER_ID}-')


def test_cover_from_a_file_left_in_the_old_upload_folder(app, legacy_folder):
	(legacy_folder / 'legacy-map.pdf').write_bytes(_pdf_bytes())
	product = _product()
	assert enqueue('generate_cover', product_id=product.id).result['outcome'] == 'pdf'


def test_cover_from_the_dropbox_link(app, monkeypatch):
	product = _product(local_file='gone.pdf', dropbox_file='https://www.dropbox.com/s/abc/map.pdf?dl=0')
	fetched = []
	monkeypatch.setattr(portfolio_tasks, 'download_dropbox_link', lambda url: fetched.append(url) or _pdf_bytes())
	assert enqueue('generate_cover', product_id=product.id).result['outcome'] == 'pdf'
	assert fetched == ['https://www.dropbox.com/s/abc/map.pdf?dl=0']


def test_dropbox_links_are_not_fetched_without_credentials(app):
	assert portfolio_tasks.download_dropbox_link('https://www.dropbox.com/s/abc/map.pdf') is None


def test_products_with_a_cover_or_removed_are_left_alone(app):
	covered = _product(image_file='portfolio_cover_images/Map-user2-mine.png')
	removed = _product(product_status='Removed')
	assert enqueue('generate_cover', product_id=covered.id).result['outcome'] == 'has-cover'
	assert enqueue('generate_cover', product_id=removed.id).result['outcome'] == 'removed'
	assert _reload(covered).image_file == 'portfolio_cover_images/Map-user2-mine.png'


def test_missing_product_fails_without_retrying(app):
	job = enqueue('generate_cover', product_id=999999)
	assert job.status == 'failed' and job.attempts == 1


def test_backfill_skips_files_it_cannot_find_or_render(app, legacy_folder):
	(legacy_folder / 'readable.pdf').write_bytes(_pdf_bytes())
	(legacy_folder / 'data.zip').write_bytes(b'PK\x03\x04')
	readable = _product(local_file='readable.pdf')
	unreadable = _product(local_file='data.zip', format='ZIP')
	missing = _product(local_file='nowhere.pdf')
	assert enqueue('generate_cover', product_id=missing.id, placeholder=False).result['outcome'] == 'no-file'
	assert enqueue('generate_cover', product_id=unreadable.id, placeholder=False).result['outcome'] == 'placeholder-skipped'
	assert enqueue('generate_cover', product_id=readable.id, placeholder=False).result['outcome'] == 'pdf'
	# pages already draw a type tile for those two, so no title card is stored for them
	assert _reload(missing).image_file == 'PDF.png' and _reload(unreadable).image_file == 'PDF.png'


def test_backfill_queues_a_cover_job_per_product_without_a_cover(app, legacy_folder, monkeypatch):
	monkeypatch.setitem(app.config, 'JOBS_EAGER', False)
	(legacy_folder / 'legacy-map.pdf').write_bytes(_pdf_bytes())
	todo = [_product().id, _product(title='No file', local_file='nowhere.pdf').id]
	_product(image_file='portfolio_cover_images/Map-user2-has.png')
	_product(product_status='Removed')
	before = set(portfolio_tasks.backfill_candidates())
	assert set(todo) <= before

	result = app.test_cli_runner().invoke(args=['backfill-covers', '--dry-run'])
	assert f'{len(before)} products have no cover' in result.output
	result = app.test_cli_runner().invoke(args=['backfill-covers'])
	assert result.exit_code == 0 and 'Queued backfill job' in result.output

	# the worker runs the backfill job, which queues one cover job per product, then those
	from SIMS_Portal.jobs.worker import work
	work(burst=True, install_signals=False)
	backfill = db.session.query(Job).filter(Job.name == 'backfill_covers').one()
	assert backfill.status == 'succeeded' and backfill.result == {'queued': len(before)}
	cover_jobs = db.session.query(Job).filter(Job.name == 'generate_cover').all()
	assert len(cover_jobs) == len(before) and all(j.status == 'succeeded' for j in cover_jobs)
	assert all(j.payload['placeholder'] is False for j in cover_jobs)
	assert _reload(todo[0]).image_file.startswith('portfolio_cover_images/')
	assert set(portfolio_tasks.backfill_candidates()) == before - {todo[0]}

	# a second backfill run tries the rest again (keys are per run)
	result = app.test_cli_runner().invoke(args=['backfill-covers'])
	work(burst=True, install_signals=False)
	assert db.session.query(Job).filter(Job.name == 'generate_cover').count() == len(before) + len(before) - 1


# --- Dropbox mirror -------------------------------------------------------------------------

class FakeDropbox:
	def __init__(self):
		self.uploads = {}

	def files_upload(self, data, path, mode=None):
		self.uploads[path] = data

	def sharing_create_shared_link(self, path):
		return SimpleNamespace(url=f'https://www.dropbox.com/s/fake{path}')


def test_uploads_are_mirrored_to_dropbox_only_with_s3_and_credentials(app, monkeypatch):
	product = _product()
	assert not portfolio_tasks.dropbox_mirror_enabled()  # local storage in tests
	monkeypatch.setitem(app.config, 'DROPBOX_BOT', 'token')
	monkeypatch.setattr(portfolio_tasks, 'local_storage_enabled', lambda: False)
	assert portfolio_tasks.dropbox_mirror_enabled()
	monkeypatch.setitem(app.config, 'JOBS_EAGER', False)
	portfolio_tasks.after_product_upload(product, needs_cover=True)
	names = sorted(j.name for j in db.session.query(Job).filter(Job.payload['product_id'].as_integer() == product.id))
	assert names == ['generate_cover', 'mirror_product_to_dropbox']


def test_mirror_job_uploads_the_original_and_saves_the_link(app, monkeypatch):
	product = _product(local_file='Map-user2-abc.pdf')
	get_storage(app).put('products/originals/Map-user2-abc.pdf', b'%PDF-1.4')
	db.session.add(ProductAsset(product_id=product.id, kind='original', storage_key='products/originals/Map-user2-abc.pdf'))
	db.session.commit()
	fake = FakeDropbox()
	monkeypatch.setattr(portfolio_tasks, '_dropbox_client', lambda: fake)
	job = enqueue('mirror_product_to_dropbox', product_id=product.id)
	assert job.status == 'succeeded'
	assert fake.uploads == {'/SIMS Portal/Portfolio/Map-user2-abc.pdf': b'%PDF-1.4'}
	assert _reload(product).dropbox_file == 'https://www.dropbox.com/s/fake/SIMS Portal/Portfolio/Map-user2-abc.pdf'
	# already linked: nothing more to do
	assert enqueue('mirror_product_to_dropbox', product_id=product.id).result['outcome'] == 'already-linked'


def test_mirror_job_retries_when_dropbox_fails(app, monkeypatch):
	monkeypatch.setitem(app.config, 'JOBS_EAGER', False)
	product = _product(local_file='Map-user2-def.pdf')
	get_storage(app).put('products/originals/Map-user2-def.pdf', b'%PDF-1.4')
	db.session.add(ProductAsset(product_id=product.id, kind='original', storage_key='products/originals/Map-user2-def.pdf'))
	db.session.commit()

	def down():
		raise ConnectionError('Dropbox is down')
	monkeypatch.setattr(portfolio_tasks, '_dropbox_client', down)
	job = enqueue('mirror_product_to_dropbox', product_id=product.id)
	claim_next()
	run_job(job.id)
	db.session.expire_all()
	job = db.session.get(Job, job.id)
	assert job.status == 'queued' and 'Dropbox is down' in job.last_error and _reload(product).dropbox_file is None


def test_legacy_folder_default_is_the_old_upload_folder(app):
	from SIMS_Portal.portfolios.utils import legacy_file_path
	with app.app_context():
		assert legacy_file_path(Portfolio(local_file='x.pdf')) == os.path.join(app.root_path, 'static/assets/portfolio', 'x.pdf')
