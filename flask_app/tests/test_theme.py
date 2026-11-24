"""Dark mode: the theme is applied before paint, the switcher is on every page, and
templates use Bootstrap's theme-aware classes instead of fixed light ones."""
import re
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parent.parent / 'SIMS_Portal' / 'templates'


def test_theme_is_applied_before_the_stylesheets(client):
	html = client.get('/login').get_data(as_text=True)
	early = html.index("document.documentElement.setAttribute('data-bs-theme'")
	assert early < html.index('bootstrap.min.css')
	assert 'css/dark.css' in html and 'js/theme.js' in html


def test_switcher_is_offered_signed_in_and_signed_out(client, member_client):
	for html in (client.get('/about').get_data(as_text=True), member_client.get('/dashboard').get_data(as_text=True)):
		for choice in ('light', 'dark', 'auto'):
			assert f'data-theme-value="{choice}"' in html


def test_theme_assets_are_served(client):
	for path in ('/static/js/theme.js', '/static/css/dark.css', '/static/css/tokens.css'):
		response = client.get(path)
		assert response.status_code == 200
		response.close()


def test_templates_use_theme_aware_background_and_text_classes():
	# bg-light / bg-white / text-dark stay light-theme colours in dark mode; badges
	# (light pills) are the deliberate exception
	offenders = []
	for path in TEMPLATES.rglob('*.html'):
		if path.parent.name == 'admin':
			continue
		for classes in re.findall(r'''class\s*=\s*["']([^"']*)["']''', path.read_text()):
			names = classes.split()
			if 'badge' in names:
				continue
			if {'bg-light', 'bg-white', 'text-dark'} & set(names):
				offenders.append(f'{path.relative_to(TEMPLATES)}: {classes}')
	assert offenders == [], 'use bg-body-tertiary / bg-body / text-body-emphasis instead:\n' + '\n'.join(offenders)


def test_list_tables_stack_on_phones(member_client):
	html = member_client.get('/emergencies/all').get_data(as_text=True)
	assert 'table-stack' in html and 'js/stack-tables.js' in html
