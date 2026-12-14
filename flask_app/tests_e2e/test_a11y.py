"""axe-core on every key 2.0 page, in light and dark, on desktop and phone. Fails on
serious or critical WCAG 2.2 AA violations."""
import re

import pytest

from tests_e2e import seed
from tests_e2e.axe import assert_no_serious_violations

PAGES = [
	(None, '/'),
	(None, '/login'),
	(None, '/portfolio'),
	(None, '/members'),
	('member', '/dashboard'),
	('member', '/emergencies/all'),
	('member', f'/emergency/{seed.EM_CYCLONE}'),
	('member', f'/emergency/{seed.EM_QUAKE}'),
	('member', '/members/all'),
	('member', f'/profile/view/{seed.COORDINATOR["id"]}'),
	('member', '/profile'),
	('member', '/all_products'),
	('member', '/search?q=cyclone'),
	('coordinator', '/dashboard'),
	('admin', '/admin/inbox'),
]


def _id(param):
	role, path = param
	return f'{role or "visitor"}:{path}'


@pytest.mark.parametrize('theme', ['light', 'dark'])
@pytest.mark.parametrize('phone', [False, True], ids=['desktop', 'phone'])
@pytest.mark.parametrize('target', PAGES, ids=[_id(p) for p in PAGES])
def test_page_has_no_serious_axe_violations(new_page, base_url, target, theme, phone):
	role, path = target
	page = new_page(role, theme=theme, phone=phone)
	response = page.goto(base_url + path, wait_until='networkidle')
	assert response.status == 200
	assert page.evaluate('document.documentElement.dataset.theme') == theme
	assert_no_serious_violations(page)


# ---- states that only exist after an interaction (axe only sees what is rendered) ----

@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_open_palette_has_no_serious_axe_violations(new_page, base_url, theme):
	page = new_page('member', theme=theme)
	page.goto(base_url + '/dashboard', wait_until='networkidle')
	page.keyboard.press('Control+k')
	page.get_by_role('combobox').fill('cyclone')
	page.get_by_role('option').first.wait_for()
	assert_no_serious_violations(page, '.app-palette')


@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_open_preview_drawer_has_no_serious_axe_violations(new_page, base_url, theme):
	page = new_page('member', theme=theme)
	page.goto(base_url + '/all_products', wait_until='networkidle')
	page.get_by_role('link', name='Cyclone Ilse situation map').first.click()
	drawer = page.get_by_role('dialog', name='Product preview')
	drawer.get_by_text('Cyclone Ilse situation map').first.wait_for()
	page.wait_for_load_state('networkidle')
	assert_no_serious_violations(page, '#pf-preview')


@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_open_account_menu_has_no_serious_axe_violations(new_page, base_url, theme):
	page = new_page('member', theme=theme)
	page.goto(base_url + '/dashboard', wait_until='networkidle')
	page.get_by_role('button', name='Account menu').click()
	page.locator('.app-topbar .ui-menu__list').wait_for()
	assert_no_serious_violations(page, '.app-topbar')


@pytest.mark.parametrize('theme', ['light', 'dark'])
@pytest.mark.parametrize('tab', ['People', 'Products', 'Availability', 'Requests', 'Learning'])
def test_emergency_tab_panels_have_no_serious_axe_violations(new_page, base_url, tab, theme):
	page = new_page('coordinator', theme=theme)
	page.goto(f'{base_url}/emergency/{seed.EM_CYCLONE}', wait_until='networkidle')
	page.get_by_role('tab', name=re.compile('^' + tab)).click()
	panel = page.locator(f'#panel-{tab.lower()}')
	panel.wait_for()
	assert_no_serious_violations(page, f'#panel-{tab.lower()}')


@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_member_table_view_has_no_serious_axe_violations(new_page, base_url, theme):
	page = new_page('member', theme=theme)
	page.goto(base_url + '/members/all?view=table', wait_until='networkidle')
	assert_no_serious_violations(page)


@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_open_phone_nav_has_no_serious_axe_violations(new_page, base_url, theme):
	page = new_page('member', theme=theme, phone=True)
	page.goto(base_url + '/dashboard', wait_until='networkidle')
	page.get_by_role('button', name='Open menu').click()
	page.wait_for_timeout(300)  # slide-in transition
	assert_no_serious_violations(page, '#app-sidebar')
