"""
HTTP security headers added to every response.

These are part of a compliance requirement for AmRC hosting on AWS; see
https://learn-sims.org/portal-documentation/adding-and-updating-security-headers/
When adding a new CDN or third-party script, add its origin to the matching
directive below or the browser will block it.

Cache-Control is set per response by static_assets.py (private, no-store for
signed-in pages, as this requirement expects).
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
	'X-Content-Type-Options': 'nosniff',
	'Strict-Transport-Security': 'max-age=31536000; includeSubDomains',
	'X-Frame-Options': 'DENY',
	'Content-Security-Policy': CONTENT_SECURITY_POLICY,
}


def bucket_image_sources(bucket, region=None):
	"""The S3 hosts a presigned link to `bucket` can use (storage.upload_image_redirect):
	the global virtual-hosted name boto3 signs today, and the regional one."""
	hosts = [f'https://{bucket}.s3.amazonaws.com']
	if region:
		hosts.append(f'https://{bucket}.s3.{region}.amazonaws.com')
	return hosts


def content_security_policy(image_sources=()):
	"""CONTENT_SECURITY_POLICY with extra img-src origins."""
	if not image_sources:
		return CONTENT_SECURITY_POLICY
	base = "img-src 'self' data: https://www.google.com https://www.gstatic.com"
	return CONTENT_SECURITY_POLICY.replace(base, base + ' ' + ' '.join(image_sources), 1)


def with_frame_sources(policy, sources):
	"""`policy` with extra frame-src (and child-src) origins."""
	extra = ' '.join(sorted(set(sources)))
	if not extra:
		return policy
	for directive in ('frame-src', 'child-src'):
		policy = policy.replace(f"{directive} 'self'", f"{directive} 'self' {extra}", 1)
	return policy


def allow_frames(*origins):
	"""Let this one response frame these origins (added to frame-src for it alone).
	Learn articles call it with the players their video embeds load from, so the rest of
	the site keeps the narrow default (docs/v2/learn/05-build-notes.md, reader)."""
	from flask import g
	g.csp_frame_sources = set(getattr(g, 'csp_frame_sources', ())) | set(origins)


def init_security_headers(app):
	import os

	from flask import g
	region = app.config.get('STORAGE_REGION') or os.environ.get('AWS_REGION') or os.environ.get('AWS_DEFAULT_REGION')
	headers = dict(SECURITY_HEADERS)
	headers['Content-Security-Policy'] = content_security_policy(bucket_image_sources(app.config['UPLOAD_BUCKET'], region))

	@app.after_request
	def add_security_headers(response):
		response.headers.update(headers)
		frames = g.pop('csp_frame_sources', None)
		if frames:
			response.headers['Content-Security-Policy'] = with_frame_sources(headers['Content-Security-Policy'], frames)
		return response
