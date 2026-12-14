"""The 2.0 component macros (templates/v2/components.html) and design-system files."""
import pathlib
import re

import pytest
from flask import render_template

STATIC = pathlib.Path(__file__).parent.parent / 'SIMS_Portal' / 'static'


@pytest.fixture
def c(app):
	with app.test_request_context('/'):
		yield app.jinja_env.get_template('v2/components.html').make_module({})


@pytest.mark.parametrize('status,cls,word', [
	('Active', 'ui-badge--active', 'Active'), ('Closed', 'ui-badge--closed', 'Closed'),
	('Removed', 'ui-badge--removed', 'Removed'), ('Alert', 'ui-badge--alert', 'Alert'),
])
def test_status_pill_pairs_colour_with_a_word(c, status, cls, word):
	html = str(c.status_pill(status))
	assert cls in html and f'>{word}<' in html


def test_active_pulse_and_suffix(c):
	html = str(c.status_pill('Active', suffix='day 12'))
	assert 'ui-badge__dot--pulse' in html and 'Active · day 12' in html


@pytest.mark.parametrize('key,word,icon', [('public', 'Public', 'globe'), ('pending', 'Awaiting review', 'clock'), ('members', 'Members only', 'lock')])
def test_visibility_pill(c, key, word, icon):
	html = str(c.visibility_pill(key))
	assert word in html and f'#i-{icon}' in html


def test_visibility_keys_match_product_visibility():
	from SIMS_Portal.portfolios.utils import PRODUCT_VISIBILITY_LABELS
	assert set(PRODUCT_VISIBILITY_LABELS) == {'public', 'pending', 'members'}


@pytest.mark.parametrize('name,initials', [('Ana María Ruiz', 'AR'), ('Kofi', 'KO'), ('', '?')])
def test_avatar_initials(c, name, initials):
	assert f'>{initials}<' in str(c.avatar(name)) or f'>{initials}</span>' in str(c.avatar(name))


def test_avatar_photo_falls_back_to_initials(c):
	html = str(c.avatar('Kofi Example', src='/uploads/x.png', size=56))
	assert 'ui-avatar--56' in html and 'KE<img' in html and 'onerror="this.remove()"' in html and 'alt=""' in html


def test_icon_only_button_has_an_accessible_name(c):
	html = str(c.button('More actions', icon_name='more', icon_only=True))
	assert 'aria-label="More actions"' in html and '<span>More actions</span>' not in html


def test_button_passes_extra_attributes(c):
	html = str(c.button('Save', variant='primary', attrs={'hx-post': '/x', 'x-on:click': 'open = true'}))
	assert 'ui-btn--primary' in html and 'hx-post="/x"' in html and 'x-on:click="open = true"' in html


def test_link_tabs_mark_current(c):
	html = str(c.tabs([('a', 'Overview', '/a'), ('b', 'Products', '/b', 3)], current='b'))
	assert re.search(r'href="/b" aria-current="page">Products <span class="ui-count">3</span>', html)


def test_breadcrumb_last_item_is_current(c):
	html = str(c.breadcrumb([('Emergencies', '/emergencies/all'), ('Test Flood', None)]))
	assert '<a href="/emergencies/all">Emergencies</a>' in html and '<span aria-current="page">Test Flood</span>' in html


def test_product_card_is_one_link(c):
	html = str(c.product_card('Shelter map', '/portfolio/view/1', type='Map', visibility='public'))
	assert html.count('<a ') == 1 and 'ui-stretched' in html and 'Public' in html


def test_styleguide_renders(app):
	with app.test_request_context('/__preview/styleguide'):
		html = render_template('v2/styleguide.html', title='Design system')
	assert 'Design system' in html and 'ui-product-card' in html and 'id="sg-drawer"' in html


def test_v2_css_uses_logical_properties():
	"""RTL: component CSS uses margin-inline/inset-inline, never left/right (docs/v2/02 section 9)."""
	offenders = []
	for path in (STATIC / 'css' / 'v2').rglob('*.css'):
		for n, line in enumerate(path.read_text().splitlines(), 1):
			if re.search(r'(?<![\w-])(margin|padding|border)-(left|right)\s*:|(?<![\w-])(left|right)\s*:|text-align:\s*(left|right)', line):
				offenders.append(f'{path.name}:{n}: {line.strip()}')
	assert not offenders, offenders


def test_v2_css_has_light_and_dark_tokens():
	tokens = (STATIC / 'css' / 'v2' / 'tokens.css').read_text()
	assert ':root[data-theme="dark"]' in tokens
	for name in ('--color-bg', '--color-surface', '--color-text', '--st-active-fg', '--st-success-bg'):
		assert tokens.count(f'{name}:') >= 2, name  # defined for both themes
