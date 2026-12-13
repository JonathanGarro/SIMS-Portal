import os
import tempfile
import secrets

import boto3
import dropbox
from flask import current_app
from flask_login import current_user
from SIMS_Portal import db
from SIMS_Portal.models import Portfolio
from PIL import Image


def save_portfolio_to_dropbox(form_file, user_id, type):
	"""
	Save a portfolio file to Dropbox and return the file details and shared link.
	
	Generates a unique filename for the uploaded file, saves it locally, uploads it to Dropbox,
	and returns the file name and a shared link to the file.
	
	Parameters:
	form_file (FileStorage): The file object to be uploaded.
	user_id (int): The ID of the user uploading the file.
	type (str): The type of file being uploaded.
	
	Returns:
	dict: A dictionary containing:
		- 'file_filename' (str): The name of the file saved in Dropbox.
		- 'share_link' (str): The shared link to the uploaded file in Dropbox.
	
	Side Effects:
	- Saves the file locally before uploading it to Dropbox.
	- Uploads the file to a specific folder in Dropbox.
	- Creates a shared link for the uploaded file in Dropbox.
	
	Raises:
	None
	"""
	
	# generate unique string to avoid filename conflicts
	random_hex = secrets.token_hex(8)
	
	# use an access token with ONLY individual scopes (don't select any team scopes)
	dropbox_access_token = current_app.config['DROPBOX_BOT']
	
	filename, file_ext = os.path.splitext(form_file.filename)
	file_filename = type + '-user'+ str(user_id) + '-' + random_hex + file_ext
	local_file_path = os.path.join(current_app.root_path, 'static/assets/portfolio', file_filename)
	dropbox_path = '/SIMS Portal/Portfolio/{}'.format(file_filename)
	form_file.save(local_file_path)

	if local_storage_enabled():
		# local preview: keep the file on disk only, nothing is sent to Dropbox
		return {'file_filename': file_filename, 'share_link': None}

	client = dropbox.Dropbox(
		dropbox_access_token,
		app_key = current_app.config['DROPBOX_APP_KEY'],
		app_secret = current_app.config['DROPBOX_APP_SECRET'],
		oauth2_refresh_token = current_app.config['DROPBOX_REFRESH_TOKEN']
	)
	
	client.files_upload(open(local_file_path, "rb").read(), dropbox_path)
	shared_link = client.sharing_create_shared_link(dropbox_path)
	
	share_link = shared_link.url
	
	output = {
		'file_filename': file_filename, 
		'share_link': share_link
	}
	
	return output

def save_cover_image(form_file, user_id, type):
	"""
	Save a cover image to an S3 bucket after resizing it.
	
	Generates a unique filename for the uploaded cover image, downscales the image to a maximum width of 850 pixels,
	saves it to a temporary file, uploads it to an S3 bucket, and returns the file path.
	
	Parameters:
	form_file (FileStorage): The image file to be uploaded.
	user_id (int): The ID of the user uploading the image.
	type (str): The type of image being uploaded.
	
	Returns:
	str: The file path where the image is saved in the S3 bucket.
	
	Side Effects:
	- Saves the resized image to a temporary file before uploading it to S3.
	- Uploads the image file to a specified S3 bucket.
	- Logs an error if resizing the image fails.
	
	Raises:
	None
	"""
	
	random_hex = secrets.token_hex(8)
	filename, file_ext = os.path.splitext(form_file.filename)
	file_filename = type + '-user'+ str(user_id) + '-' + random_hex + file_ext
	file_path = f"{COVER_PREFIX}/{file_filename}"

	# downscale image to max width of 850px (never upscale small ones)
	try:
		with tempfile.NamedTemporaryFile(suffix=file_ext) as resized_image_file:
			basewidth = 850
			img = Image.open(form_file)
			if img.size[0] > basewidth:
				wpercent = (basewidth/float(img.size[0]))
				hsize = int((float(img.size[1])*float(wpercent)))
				img = img.resize((basewidth,hsize), Image.Resampling.LANCZOS)
			img.save(resized_image_file.name)
			_store_cover_file(resized_image_file.name, file_path)
	except Exception as e:
		current_app.logger.error('Resize image on save_cover_image function failed: {}'.format(e))
		# used to return the path anyway, leaving the card pointing at a file that doesn't exist
		return None

	return file_path

# --- automatic covers -----------------------------------------------------------
# Covers live in the upload bucket under portfolio_cover_images/, named
# <type>-user<id>-<hex>.<ext> like uploaded ones, so every template that tells covers
# from the old '<FORMAT>.png' placeholders (by looking for 'user') keeps working.

COVER_PREFIX = 'portfolio_cover_images'
LOCAL_COVER_DIR = 'static/assets/portfolio/covers'  # local preview only (gitignored)


def local_storage_enabled():
	"""
	Local preview switch, off by default: keep product files and covers on local disk
	instead of Dropbox and S3. Set PORTFOLIO_LOCAL_STORAGE in the config, or
	SIMS_PORTFOLIO_LOCAL_STORAGE=1 in the environment of the preview runner.
	"""
	if current_app.config.get('PORTFOLIO_LOCAL_STORAGE'):
		return True
	return os.environ.get('SIMS_PORTFOLIO_LOCAL_STORAGE') == '1'


def _local_cover_path(key):
	return os.path.join(current_app.root_path, LOCAL_COVER_DIR, os.path.basename(key))


def _upload_to_s3(local_path, key, content_type=None):
	s3 = boto3.client("s3")
	extra = {'ExtraArgs': {'ContentType': content_type}} if content_type else {}
	s3.upload_file(local_path, current_app.config["UPLOAD_BUCKET"], key, **extra)


def _store_cover_file(local_path, key, content_type=None):
	"""Put a cover where /uploads/<key> serves it from (S3), or on local disk in the preview."""
	if local_storage_enabled():
		import shutil
		os.makedirs(os.path.dirname(_local_cover_path(key)), exist_ok=True)
		shutil.copyfile(local_path, _local_cover_path(key))
		return
	_upload_to_s3(local_path, key, content_type)


def read_upload(form_file):
	"""The uploaded file's bytes, leaving the stream at the start so it can still be saved."""
	stream = form_file.stream
	stream.seek(0)
	data = stream.read()
	stream.seek(0)
	return data


def make_cover_image(data, filename, user_id, type, title, file_format):
	"""
	Generate a cover for a product uploaded without one (see covers.py) and store it.
	Returns the stored key (for Portfolio.image_file), or None if storing failed, in which
	case the caller falls back to the old per-format placeholder.
	"""
	from SIMS_Portal.portfolios.covers import render_cover, encode_cover
	try:
		img, kind = render_cover(data, filename, title, type, file_format)
		payload, ext, content_type = encode_cover(img, kind)
		key = f"{COVER_PREFIX}/{type}-user{user_id}-{secrets.token_hex(8)}{ext}"
		with tempfile.NamedTemporaryFile(suffix=ext) as tmp:
			tmp.write(payload)
			tmp.flush()
			_store_cover_file(tmp.name, key, content_type)
	except Exception as e:
		current_app.logger.error('Automatic cover for "{}" failed: {}'.format(title, e))
		return None
	return key


def has_cover(image_file):
	"""True for a stored cover (uploaded or generated), False for the old per-format icons."""
	return bool(image_file) and ('/' in image_file or 'user' in image_file)


def product_cover_url(product):
	"""URL of a product's cover image, or None when it has none (the page draws a type tile)."""
	image_file = getattr(product, 'image_file', None)
	if not has_cover(image_file):
		return None
	from flask import url_for
	if local_storage_enabled() and os.path.exists(_local_cover_path(image_file)):
		return url_for('static', filename=f"{LOCAL_COVER_DIR.removeprefix('static/')}/{os.path.basename(image_file)}")
	return url_for('main.download_file', name=image_file)


def product_file_size(product):
	"""Human size of the product file if it is on this server's disk ('2.1 MB'), else None."""
	if not getattr(product, 'local_file', None):
		return None
	path = os.path.join(current_app.root_path, 'static/assets/portfolio', os.path.basename(product.local_file))
	try:
		size = os.path.getsize(path)
	except OSError:
		return None
	for unit in ('B', 'KB', 'MB', 'GB'):
		if size < 1024 or unit == 'GB':
			return f"{size:.0f} {unit}" if unit == 'B' else f"{size:.1f} {unit}"
		size /= 1024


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
	from SIMS_Portal.permissions import is_public_product as rule
	return rule(product)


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
	"""Kept for existing callers (note the argument order); the rule is permissions.can_view_product."""
	from SIMS_Portal.permissions import can_view_product as rule
	return rule(user, product)


def deny_product_access():
	"""Anonymous visitors are sent to log in; members get a 404 so existence isn't revealed."""
	from flask import abort
	from SIMS_Portal import login_manager
	if not current_user.is_authenticated:
		return login_manager.unauthorized()
	abort(404)
