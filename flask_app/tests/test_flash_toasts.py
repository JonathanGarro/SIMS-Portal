"""Flash messages render once, from layout.html, as toasts; errors don't auto-hide."""
from pathlib import Path

from flask import flash, render_template

TEMPLATES = Path(__file__).resolve().parent.parent / 'SIMS_Portal' / 'templates'


def test_only_the_shared_partial_renders_flash_messages():
	users = [p.relative_to(TEMPLATES).as_posix() for p in TEMPLATES.rglob('*.html') if 'get_flashed_messages' in p.read_text()]
	assert users == ['partials/flash_toasts.html']


def _toast(html, text):
	start = html.rindex('<div class="toast show', 0, html.index(text))
	return html[start:html.index(text)]


def test_success_toast_fades_and_error_toast_stays(app):
	with app.test_request_context('/'):
		flash('Saved it.', 'success')
		flash('Could not save.', 'danger')
		flash('Uncategorised note.')
		html = render_template('partials/flash_toasts.html')
	success, error, note = _toast(html, 'Saved it.'), _toast(html, 'Could not save.'), _toast(html, 'Uncategorised note.')
	assert 'text-bg-success' in success and 'data-bs-autohide="true"' in success and 'role="status"' in success
	assert 'text-bg-danger' in error and 'data-bs-autohide="false"' in error and 'role="alert"' in error
	assert 'text-bg-info' in note


def test_flash_messages_reach_every_page_through_the_layout(member_client):
	with member_client.session_transaction() as session:
		session['_flashes'] = [('warning', 'Check your availability.')]
	html = member_client.get('/dashboard').get_data(as_text=True)
	assert 'Check your availability.' in html and 'flash-toasts' in html
