import os
import tempfile

from flask.cli import get_debug_flag


def _days_setting(name, default):
	"""A number of days from the environment; unset = default, empty = None (no limit)."""
	value = os.environ.get(name)
	if value is None:
		return default
	value = value.strip()
	return int(value) if value else None


class Config:
	# Driven by the FLASK_DEBUG env var (Flask's own convention), defaulting to False.
	# This used to be hardcoded True, which meant it had to be hand-edited to False
	# before every production deploy - forget that step and the app still runs fine,
	# but the entire APScheduler block below (surge alerts, badge assignment,
	# inactive-member handling) silently never starts, since it's gated on
	# app.config['DEBUG'] == False. Set FLASK_DEBUG=1 in your local .env for dev.
	DEBUG = get_debug_flag()
	SECRET_KEY = os.environ.get('SECRET_KEY')
	MAX_CONTENT_LENGTH = 75 * 1000 * 1000  # upload size limit
	# Cookies: SameSite=Lax keeps browsers from sending the session on cross-site
	# subresource requests (<img>, iframes, fetch), a second line of defence behind
	# POST-only actions + CSRF tokens. Secure (HTTPS-only) outside local debug runs.
	SESSION_COOKIE_SAMESITE = 'Lax'
	REMEMBER_COOKIE_SAMESITE = 'Lax'
	SESSION_COOKIE_SECURE = not DEBUG
	REMEMBER_COOKIE_SECURE = not DEBUG
	# In debug mode (local dev, e.g. via docker-compose's FLASK_DEBUG=1), prefer
	# DEV_SQLALCHEMY_DATABASE_URI over SQLALCHEMY_DATABASE_URI, so a dev and prod
	# credential can both sit in the same .env without one having to be commented
	# out for the other to take effect - a local run can no longer accidentally
	# point at the production database just because that line was left uncommented.
	# Production itself is unaffected: it doesn't set FLASK_DEBUG, and AWS injects
	# SQLALCHEMY_DATABASE_URI directly rather than through this file.
	if DEBUG:
		SQLALCHEMY_DATABASE_URI = os.environ.get('DEV_SQLALCHEMY_DATABASE_URI') or os.environ.get('SQLALCHEMY_DATABASE_URI')
	else:
		SQLALCHEMY_DATABASE_URI = os.environ.get('SQLALCHEMY_DATABASE_URI')
	SQLALCHEMY_ENGINE_OPTIONS = {
		'pool_pre_ping': True,
		'pool_recycle': 300,
		# TCP keepalives so the OS notices a silently-dropped connection (e.g. a NAT
		# gateway or firewall reaping an idle connection) instead of the app finding
		# out only when a query fails with "SSL SYSCALL error: EOF detected".
		'connect_args': {
			'keepalives': 1,
			'keepalives_idle': 30,
			'keepalives_interval': 10,
			'keepalives_count': 5,
		},
	}
	SQLALCHEMY_TRACK_MODIFICATIONS = False
	# Must stay False: Flask-APScheduler's REST API (/scheduler/...) has no
	# authentication, and POST /scheduler/jobs can schedule any importable function
	# with arbitrary arguments. Nothing in the app uses it.
	SCHEDULER_API_ENABLED = False
	SCHEDULER_TIMEZONE = "America/New_York"
	# only one process per host runs the scheduler; see SIMS_Portal/scheduler.py
	SCHEDULER_LOCK_FILE = os.environ.get('SCHEDULER_LOCK_FILE', os.path.join(tempfile.gettempdir(), 'sims-portal-scheduler.lock'))
	# Better Stack uptime heartbeats pinged after scheduled jobs; skipped when unset
	HEARTBEAT_URL_SURGE_ALERTS = os.environ.get('HEARTBEAT_URL_SURGE_ALERTS')
	HEARTBEAT_URL_BADGES = os.environ.get('HEARTBEAT_URL_BADGES')
	SIMS_PORTAL_SLACK_BOT = os.environ.get('SIMS_PORTAL_SLACK_BOT')
	# base URL for links in Slack messages
	ROOT_URL = os.environ.get('ROOT_URL', 'https://rcrcsims.org')
	DROPBOX_BOT = os.environ.get('DROPBOX_BOT')
	DROPBOX_APP_KEY = os.environ.get('DROPBOX_APP_KEY')
	DROPBOX_APP_SECRET = os.environ.get('DROPBOX_APP_SECRET')
	DROPBOX_REFRESH_TOKEN = os.environ.get('DROPBOX_REFRESH_TOKEN')
	UPLOAD_EXTENSIONS = ['.jpg', '.png', '.gif', '.jpeg', '.shp', '.py', '.doc', '.docx', '.xls', '.csv', '.dif', '.pdf', '.ppt', '.pptx', '.potx', '.zip', '.txt', '.ai', '.indd']
	PORTFOLIO_TYPES = ['Map', 'Infographic', 'Dashboard', 'Mobile Data Collection', 'Assessment', 'Internal Analysis', 'External Report', 'Code Snippet', 'Other']
	POSITION_STACK_TOKEN = os.environ.get('POSITION_STACK_TOKEN')
	GOOGLE_MAPS_TOKEN = os.environ.get('GOOGLE_MAPS_TOKEN')
	# profile photos, story images and legacy uploads; staging points this at its own bucket
	UPLOAD_BUCKET = os.environ.get('UPLOAD_BUCKET', 'sims-portal-uploads')
	CACHE_TYPE = 'simple'
	RECAPTCHA_PUBLIC_KEY = os.environ.get('RECAPTCHA_PUBLIC_KEY')
	RECAPTCHA_PRIVATE_KEY = os.environ.get('RECAPTCHA_PRIVATE_KEY')
	GITHUB_TOKEN = os.environ.get('GITHUB_TOKEN')
	# Rate limits (Flask-Limiter). The default in-memory store is per gunicorn worker,
	# so with -w 3 a limit is effectively up to 3x looser; point this at Redis
	# (redis://host:6379) to share counts across workers and hosts.
	RATELIMIT_STORAGE_URI = os.environ.get('RATELIMIT_STORAGE_URI', 'memory://')
	# Number of reverse proxies (nginx, AWS load balancer) in front of gunicorn whose
	# X-Forwarded-For header should be trusted. 0 = none. If the app is behind a proxy
	# and this stays 0, every request looks like it comes from the proxy's IP and the
	# per-IP rate limits are shared by all users.
	PROXY_FIX_HOPS = int(os.environ.get('PROXY_FIX_HOPS', '0'))
	# Last day (YYYY-MM-DD) members with a pre-16-character password may click
	# "Remind me later" on the change-password page. Unset or past = they must change it.
	PASSWORD_UPGRADE_DEADLINE = os.environ.get('PASSWORD_UPGRADE_DEADLINE')
	# Google Analytics tag in layout.html. Off in tests and the local 2.0 preview so
	# local page views never reach Google.
	ANALYTICS_ENABLED = os.environ.get('ANALYTICS_ENABLED', '1') != '0'
	ANALYTICS_ID = 'G-4YMC00C35S'
	# The UI for anyone who has not picked one with the "Try the new Portal" switch:
	# 'v1' (the classic Portal) or 'v2' (2.0). Set to v2 to make 2.0 the default for everyone.
	UI_DEFAULT_VERSION = os.environ.get('UI_DEFAULT_VERSION', 'v1')
	# SIMS Remote Coordinator rights (see permissions.py) last this many days after the
	# coordinator assignment's end date, and after the emergency is closed out, so the
	# closeout work (story, operational review, badges) can still be done. None (an empty
	# environment variable) turns that limit off. Removed assignments and removed
	# emergencies never give coordinator rights.
	SIMS_CO_DAYS_AFTER_ASSIGNMENT_END = _days_setting('SIMS_CO_DAYS_AFTER_ASSIGNMENT_END', 30)
	SIMS_CO_DAYS_AFTER_CLOSEOUT = _days_setting('SIMS_CO_DAYS_AFTER_CLOSEOUT', 30)

	# --- background jobs (SIMS_Portal/jobs) ---------------------------------------------
	# Eager: enqueue() runs the job at once in the same process, with no worker. Tests and
	# local dev (FLASK_DEBUG=1) use it; production leaves it off and runs `flask worker`
	# as a second ECS service from the same image (docs/v2/09-jobs-storage-deploy.md).
	JOBS_EAGER = os.environ.get('JOBS_EAGER', '1' if DEBUG else '0') == '1'
	# a job still "running" this long after a worker claimed it is taken to have died with
	# its worker and is claimed again (it counts as an attempt)
	JOBS_LOCK_TIMEOUT = int(os.environ.get('JOBS_LOCK_TIMEOUT', '1800'))
	JOBS_POLL_INTERVAL = float(os.environ.get('JOBS_POLL_INTERVAL', '2'))
	# Run the cron schedule (scheduler.JOBS) in `flask worker` instead of APScheduler in the
	# web process. Off until the worker service is deployed; then set it on both services.
	SCHEDULER_IN_WORKER = os.environ.get('SCHEDULER_IN_WORKER', '0') == '1'
	# 'production' (default) or e.g. 'staging': anything else shows a banner on every page and
	# asks search engines not to index the site
	SIMS_ENVIRONMENT = os.environ.get('SIMS_ENVIRONMENT', 'production')
	# Only run these scheduled jobs (comma-separated ids from scheduler.JOBS). Unset: all of
	# them. Staging sets it so jobs that message members or change accounts never run there.
	SCHEDULED_JOBS = [j.strip() for j in os.environ.get('SCHEDULED_JOBS', '').split(',') if j.strip()] or None

	# --- file storage (SIMS_Portal/storage.py) --------------------------------------------
	# 'local' keeps files on disk under STORAGE_LOCAL_ROOT (dev, tests, the 2.0 preview);
	# 's3' keeps them in STORAGE_BUCKET and hands out short-lived presigned download URLs.
	# The old PORTFOLIO_LOCAL_STORAGE / SIMS_PORTFOLIO_LOCAL_STORAGE=1 switch still means 'local'.
	STORAGE_BACKEND = os.environ.get('STORAGE_BACKEND') or (
		'local' if DEBUG or os.environ.get('SIMS_PORTFOLIO_LOCAL_STORAGE') == '1' else 's3')
	STORAGE_LOCAL_ROOT = os.environ.get('STORAGE_LOCAL_ROOT')  # default: <instance folder>/storage
	STORAGE_BUCKET = os.environ.get('STORAGE_BUCKET') or os.environ.get('UPLOAD_BUCKET', 'sims-portal-uploads')
	STORAGE_REGION = os.environ.get('STORAGE_REGION')  # default: the task's AWS_REGION
	STORAGE_PRESIGN_SECONDS = int(os.environ.get('STORAGE_PRESIGN_SECONDS', '300'))
	# Copy each new product file to Dropbox (in a job) and save its shared link, as uploads
	# did before. Only with the S3 backend and Dropbox credentials set.
	PRODUCT_DROPBOX_MIRROR = os.environ.get('PRODUCT_DROPBOX_MIRROR', '1') == '1'

	# --- notifications (SIMS_Portal/notifications) ----------------------------------------
	# Email fallback for members without Slack. Off while MAIL_SERVER is unset (as today):
	# those notifications are then logged as skipped. Amazon SES's SMTP endpoint works here.
	MAIL_SERVER = os.environ.get('MAIL_SERVER')
	MAIL_PORT = int(os.environ.get('MAIL_PORT', '587'))
	MAIL_USE_TLS = os.environ.get('MAIL_USE_TLS', '1') == '1'
	MAIL_USERNAME = os.environ.get('MAIL_USERNAME')
	MAIL_PASSWORD = os.environ.get('MAIL_PASSWORD')
	MAIL_DEFAULT_SENDER = os.environ.get('MAIL_DEFAULT_SENDER', 'SIMS Portal <no-reply@rcrcsims.org>')

	# --- Slack as a front door (SIMS_Portal/slack, docs/v2/10-slack-app.md) ---------------
	# The SIMS Slack workspace (team) id, T...: sign-ins and button clicks from any other
	# workspace are refused. Required for Sign in with Slack.
	SLACK_TEAM_ID = os.environ.get('SLACK_TEAM_ID')
	# "Sign in with Slack" (OpenID Connect) shows on the 2.0 sign-in page only when the app's
	# client id and secret and SLACK_TEAM_ID are all set. The redirect URL defaults to
	# <this site>/login/slack/callback; set it when the app sits behind a proxy that changes it.
	SLACK_CLIENT_ID = os.environ.get('SLACK_CLIENT_ID')
	SLACK_CLIENT_SECRET = os.environ.get('SLACK_CLIENT_SECRET')
	SLACK_OIDC_REDIRECT_URI = os.environ.get('SLACK_OIDC_REDIRECT_URI')
	# Buttons in Slack messages (approve a product, approve a member, report availability).
	# Without the signing secret /slack/interactions answers 404 and messages are sent
	# without buttons, as before.
	SLACK_SIGNING_SECRET = os.environ.get('SLACK_SIGNING_SECRET')
	# The weekly availability DM to members on open emergencies (Fridays, see scheduler.JOBS).
	SLACK_AVAILABILITY_PROMPTS = os.environ.get('SLACK_AVAILABILITY_PROMPTS', '1') == '1'

	# Tell members the outcome of a product review (product_approved / product_rejected, with
	# the reviewer's reason), and ask the emergency's coordinators again when a member
	# resubmits. Off by default: today nobody is told. Set NOTIFY_PRODUCT_DECISIONS=1 to
	# turn it on (portfolios/reviews.py). Members can still turn each kind off themselves.
	NOTIFY_PRODUCT_DECISIONS = os.environ.get('NOTIFY_PRODUCT_DECISIONS', '0') == '1'
	# --- IFRC GO (SIMS_Portal/go) ---------------------------------------------------------
	# The GO API the activation wizard searches and the GO sync job reads. Set GO_API_BASE_URL
	# to an empty string to turn every GO feature off (the wizard then offers the blank form,
	# and the ops room panels say GO is not connected). GO_API_TOKEN is an optional read-only
	# service token (`Authorization: Token ...`); without it only GO's public data is read.
	GO_API_BASE_URL = os.environ.get('GO_API_BASE_URL', 'https://goadmin.ifrc.org/api/v2').rstrip('/')
	GO_API_TOKEN = os.environ.get('GO_API_TOKEN') or None
	GO_API_TIMEOUT = float(os.environ.get('GO_API_TIMEOUT', '15'))
	# how long a GO event search is kept in memory, so typing in the wizard doesn't hammer GO
	GO_SEARCH_CACHE_SECONDS = int(os.environ.get('GO_SEARCH_CACHE_SECONDS', '600'))
	# the sync skips an event checked more recently than this (the hourly cron and an
	# activation can both ask for it)
	GO_SYNC_MIN_INTERVAL_MINUTES = int(os.environ.get('GO_SYNC_MIN_INTERVAL_MINUTES', '30'))

	# --- activation wizard setup steps (SIMS_Portal/activation) ----------------------------
	# GitHub: new response repos go in this organisation, generated from GITHUB_TEMPLATE_REPO
	# ("owner/name") when it is set, otherwise created empty.
	GITHUB_ORGANIZATION = os.environ.get('GITHUB_ORGANIZATION', 'Surge-Information-Management-Support')
	GITHUB_TEMPLATE_REPO = os.environ.get('GITHUB_TEMPLATE_REPO') or None
	# Dropbox: new response folders are made under this path and shared by link
	DROPBOX_EMERGENCY_ROOT = os.environ.get('DROPBOX_EMERGENCY_ROOT', '/SIMS Portal/Emergencies')
