"""Run the app locally against the 2.0 copy of the data (sims-v2-db on port 5434).

Local only. It never reads .env, so it has no Slack, Dropbox, GitHub or AWS tokens and the
scheduler is off: nothing it does can reach production or message anyone.

    ../venv/bin/python tools/v2_preview/run.py --port 5071

Sign in without a password through a preview-only route that this script adds to the app:
    /__preview/login/<user_id>   e.g. an admin, a coordinator, a plain member
    /__preview/logout
    /__preview/users              lists a few user ids per role to pick from
    /__preview/styleguide         the 2.0 design system: tokens and every component macro
"""
import argparse
import os
import sys

DB = os.environ.get('V2_DATABASE_URL', 'postgresql://sims:sims@localhost:5434/sims_v2')
os.environ['SIMS_SKIP_DOTENV'] = '1'
os.environ.pop('FLASK_DEBUG', None)
os.environ['SQLALCHEMY_DATABASE_URI'] = DB
os.environ['SECRET_KEY'] = 'v2-preview-secret'
# No AWS: blank out the shared config/credentials so /uploads/<file> (profile photos,
# product files) fails fast with a 404 instead of reaching S3 with a developer's keys.
for _var in ('AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'AWS_SESSION_TOKEN', 'AWS_PROFILE'):
	os.environ.pop(_var, None)
os.environ['AWS_CONFIG_FILE'] = os.devnull
os.environ['AWS_SHARED_CREDENTIALS_FILE'] = os.devnull
os.environ['AWS_EC2_METADATA_DISABLED'] = 'true'
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from flask import jsonify, redirect, render_template  # noqa: E402
from flask_login import login_user, logout_user  # noqa: E402

from SIMS_Portal import create_app, db  # noqa: E402
from SIMS_Portal.config import Config  # noqa: E402
from SIMS_Portal.models import User  # noqa: E402


class PreviewConfig(Config):
	DEBUG = False
	SECRET_KEY = 'v2-preview-secret'
	SQLALCHEMY_DATABASE_URI = DB
	SCHEDULER_ENABLED = False
	CACHE_TYPE = 'NullCache'
	RECAPTCHA_PUBLIC_KEY = 'test'
	RECAPTCHA_PRIVATE_KEY = 'test'
	SESSION_COOKIE_SECURE = False
	REMEMBER_COOKIE_SECURE = False
	SEND_FILE_MAX_AGE_DEFAULT = 0
	TEMPLATES_AUTO_RELOAD = True
	RATELIMIT_ENABLED = False
	ANALYTICS_ENABLED = False  # local page views never reach Google Analytics
	# the preview opens on 2.0; the switch in either UI still flips to the classic Portal
	UI_DEFAULT_VERSION = os.environ.get('UI_DEFAULT_VERSION', 'v2')
	# uploads and covers stay on disk (instance/storage), jobs run inline, no Dropbox
	STORAGE_BACKEND = 'local'
	JOBS_EAGER = True


assert 'localhost' in DB or '127.0.0.1' in DB, 'The preview only runs against a local database.'
app = create_app(PreviewConfig)
app.jinja_env.auto_reload = True


@app.route('/__preview/login/<int:user_id>')
def _preview_login(user_id):
	user = db.session.get(User, user_id)
	if user is None:
		return f'No user {user_id}', 404
	login_user(user)
	return redirect('/dashboard')


@app.route('/__preview/logout')
def _preview_logout():
	logout_user()
	return redirect('/')


@app.route('/__preview/styleguide')
def _preview_styleguide():
	return render_template('v2/styleguide.html', title='Design system')


@app.route('/__preview/users')
def _preview_users():
	def pick(q):
		return [u.id for u in q.order_by(User.id.desc()).limit(5)]
	base = db.session.query(User).filter(User.status == 'Active')
	return jsonify({
		'admins': pick(base.filter(User.is_admin.is_(True))),
		'members': pick(base.filter(User.is_admin.isnot(True))),
	})


if __name__ == '__main__':
	parser = argparse.ArgumentParser()
	parser.add_argument('--port', type=int, default=5070)
	args = parser.parse_args()
	app.run(host='127.0.0.1', port=args.port, debug=False, use_reloader=False)
