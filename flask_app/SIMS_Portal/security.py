"""
HTTP security headers added to every response.

These are part of a compliance requirement for AmRC hosting on AWS; see
https://learn-sims.org/portal-documentation/adding-and-updating-security-headers/
When adding a new CDN or third-party script, add its origin to the matching
directive below or the browser will block it.
"""

CONTENT_SECURITY_POLICY = '; '.join([
	"default-src 'self'",
	"img-src 'self' data: https://www.google.com https://www.gstatic.com",
	"script-src 'self' 'unsafe-inline' 'unsafe-eval' https://cdn.jsdelivr.net https://www.google.com "
	"https://www.googletagmanager.com https://ajax.googleapis.com https://cdn.datatables.net https://www.gstatic.com",
	"style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com https://cdn.datatables.net",
	"font-src 'self' https://fonts.googleapis.com https://fonts.gstatic.com https://cdn.jsdelivr.net data:",
	"connect-src 'self' https://www.google-analytics.com https://www.gstatic.com",
	# www.google.com: the Google Maps embed on the confirm-location page
	"frame-src 'self' https://www.google.com https://www.gstatic.com",
	"child-src 'self' https://www.google.com https://www.gstatic.com",
	"object-src 'none'",
]) + ';'

SECURITY_HEADERS = {
	'Cache-Control': 'no-store, no-cache, must-revalidate, max-age=0',
	'X-Content-Type-Options': 'nosniff',
	'Strict-Transport-Security': 'max-age=31536000; includeSubDomains',
	'X-Frame-Options': 'DENY',
	'Content-Security-Policy': CONTENT_SECURITY_POLICY,
}


def content_security_policy(image_sources=()):
	"""CONTENT_SECURITY_POLICY with extra img-src origins."""
	if not image_sources:
		return CONTENT_SECURITY_POLICY
	base = "img-src 'self' data: https://www.google.com https://www.gstatic.com"
	return CONTENT_SECURITY_POLICY.replace(base, base + ' ' + ' '.join(image_sources), 1)


def init_security_headers(app):
	from flask import request
	from SIMS_Portal.upload_links import UPLOAD_IMAGE_CACHE_CONTROL, aws_region, bucket_image_sources
	headers = dict(SECURITY_HEADERS)
	# presigned image links (upload_links.py) point at the upload bucket's own S3 hosts
	headers['Content-Security-Policy'] = content_security_policy(bucket_image_sources(app.config['UPLOAD_BUCKET'], aws_region()))

	@app.after_request
	def add_security_headers(response):
		# an upload image redirect may be kept by the viewer's own browser for a few
		# minutes; every other response stays no-store
		keep_cache = (request.endpoint == 'main.download_file' and response.status_code == 302
			and response.headers.get('Cache-Control') == UPLOAD_IMAGE_CACHE_CONTROL)
		response.headers.update(headers)
		if keep_cache:
			response.headers['Cache-Control'] = UPLOAD_IMAGE_CACHE_CONTROL
		return response
