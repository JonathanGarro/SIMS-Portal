"""Run the app locally against the 2.0 copy of the data (sims-v2-db on port 5434).

Local only. It never reads .env, so it has no Slack, Dropbox, GitHub or AWS tokens and the
scheduler is off: nothing it does can reach production or message anyone.

    ../venv/bin/python tools/v2_preview/run.py --port 5071

Sign in without a password through a preview-only route that this script adds to the app:
    /__preview/login/<user_id>   e.g. an admin, a coordinator, a plain member
    /__preview/logout
    /__preview/users              lists a few user ids per role to pick from
"""
import argparse
import os
import sys

DB = os.environ.get('V2_DATABASE_URL', 'postgresql://sims:sims@localhost:5434/sims_v2')
os.environ['SIMS_SKIP_DOTENV'] = '1'
os.environ.pop('FLASK_DEBUG', None)
os.environ['SQLALCHEMY_DATABASE_URI'] = DB
os.environ['SECRET_KEY'] = 'v2-preview-secret'
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))

from flask import jsonify, redirect  # noqa: E402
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
