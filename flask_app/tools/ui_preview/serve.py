"""
Run the Portal locally against a throwaway database full of demo data, for trying out
UI changes. Never touches a real database or sends anything to Slack, GO or AWS.

    docker run -d --rm --name sims-preview-db -e POSTGRES_USER=sims -e POSTGRES_PASSWORD=sims \
        -e POSTGRES_DB=sims_preview -p 5434:5432 postgres:16-alpine
    cd flask_app && python -m tools.ui_preview.serve        # http://localhost:5055

Open http://localhost:5055/__preview to sign in as the demo admin or member with one
click. The database is wiped and re-seeded every time the server starts.
"""
import os
import socket
import sys
from urllib.parse import urlparse

PREVIEW_DATABASE_URL = os.environ.get('PREVIEW_DATABASE_URL', 'postgresql://sims:sims@localhost:5434/sims_preview')
_parsed = urlparse(PREVIEW_DATABASE_URL)
if _parsed.hostname not in ('localhost', '127.0.0.1') or 'preview' not in (_parsed.path or ''):
	sys.exit('PREVIEW_DATABASE_URL must be a localhost database with "preview" in its name (it gets wiped).')

# same safety rails as the test suite: no real .env, no outside network
os.environ['SIMS_SKIP_DOTENV'] = '1'
os.environ.pop('FLASK_DEBUG', None)
os.environ['SQLALCHEMY_DATABASE_URI'] = PREVIEW_DATABASE_URL
os.environ.setdefault('SECRET_KEY', 'preview-secret-key')

_real_connect = socket.socket.connect


def _local_only(self, address):
	host = address[0] if isinstance(address, tuple) else address
	if isinstance(host, str) and host not in ('localhost', '127.0.0.1', '::1'):
		raise OSError(f'UI preview blocks outside connections ({host})')
	return _real_connect(self, address)


socket.socket.connect = _local_only

from pathlib import Path  # noqa: E402

from flask import Response, redirect, render_template_string, send_from_directory, url_for  # noqa: E402
from flask_login import login_user  # noqa: E402

from SIMS_Portal import create_app, db  # noqa: E402
from SIMS_Portal.config import Config  # noqa: E402
from SIMS_Portal.models import User  # noqa: E402
from tests.seed import ADMIN_ID, MEMBER_ID  # noqa: E402
from tools.ui_preview.demo_data import seed_demo_data  # noqa: E402


class PreviewConfig(Config):
	DEBUG = False
	SECRET_KEY = 'preview-secret-key'
	SQLALCHEMY_DATABASE_URI = PREVIEW_DATABASE_URL
	SCHEDULER_ENABLED = False
	CACHE_TYPE = 'NullCache'
	SESSION_COOKIE_SECURE = False
	REMEMBER_COOKIE_SECURE = False
	RATELIMIT_ENABLED = False
	TEMPLATES_AUTO_RELOAD = True


PICKER = """<!doctype html><title>UI preview</title>
<style>body{font-family:system-ui;max-width:40rem;margin:3rem auto;padding:0 1rem}a{display:block;margin:.5rem 0}</style>
<h1>SIMS Portal UI preview</h1>
<p>Demo data only. Sign in as:</p>
<a href="{{ url_for('preview_login', user_id=admin) }}">Ada Admin (admin)</a>
<a href="{{ url_for('preview_login', user_id=member) }}">Max Member (member)</a>
<a href="{{ url_for('main.index') }}">Stay signed out</a>
<p>Any account's password is <code>test-password</code>.</p>"""


def build_app():
	app = create_app(PreviewConfig)

	@app.route('/__preview')
	def preview_picker():
		return render_template_string(PICKER, admin=ADMIN_ID, member=MEMBER_ID)

	# production serves /uploads from S3; here, answer with local placeholder images
	assets = Path(app.root_path).parent / 'assets' / 'img'

	def preview_uploads(name):
		if name.startswith('flags/'):
			code = Path(name).stem[:3].upper()
			svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="60" height="40"><rect width="60" height="40" fill="#ced4da"/>'
			       f'<text x="30" y="26" font-family="sans-serif" font-size="14" text-anchor="middle" fill="#495057">{code}</text></svg>')
			return Response(svg, mimetype='image/svg+xml')
		if 'banner' in name:
			return send_from_directory(assets, 'helicoptor-survey.jpg')
		if name.lower().endswith(('.png', '.jpg', '.jpeg')) and not name.startswith('default'):
			return send_from_directory(assets / 'portfolio_placeholders', 'PDF.png')
		return send_from_directory(assets / 'avatars', 'default.png')

	app.view_functions['main.download_file'] = preview_uploads

	@app.route('/__preview/login/<int:user_id>')
	def preview_login(user_id):
		login_user(db.session.get(User, user_id))
		return redirect(url_for('main.dashboard'))

	return app


def reset_database(app):
	with app.app_context():
		db.drop_all()
		db.create_all()
		seed_demo_data()


if __name__ == '__main__':
	app = build_app()
	reset_database(app)
	port = int(os.environ.get('PREVIEW_PORT', 5055))
	print(f'UI preview: http://localhost:{port}/__preview')
	app.run(host='127.0.0.1', port=port, debug=False, use_reloader=False)
