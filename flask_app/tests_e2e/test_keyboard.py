"""Keyboard-only checks for the shell overlays: the command palette, drawers and menus
must trap focus while open, close on Escape and hand focus back to what opened them."""
import re

from playwright.sync_api import expect

from tests_e2e import seed

FOCUS_INSIDE = 'sel => { const el = document.querySelector(sel); return !!el && el.contains(document.activeElement); }'


def _tab_stays_inside(page, selector, presses=12, key='Tab'):
	for _ in range(presses):
		page.keyboard.press(key)
		assert page.evaluate(FOCUS_INSIDE, selector), f'{key} moved focus out of {selector} to {page.evaluate("document.activeElement.outerHTML.slice(0, 120)")}'


def test_skip_link_is_first_and_moves_focus_to_main(new_page, base_url):
	page = new_page('member')
	page.goto(base_url + '/dashboard', wait_until='networkidle')
	page.keyboard.press('Tab')
	skip = page.get_by_role('link', name='Skip to content')
	expect(skip).to_be_focused()
	expect(skip).to_be_visible()
	page.keyboard.press('Enter')
	expect(page.locator('main#main')).to_be_focused()


def test_palette_traps_focus_closes_on_escape_and_returns_focus(new_page, base_url):
	page = new_page('member')
	page.goto(base_url + '/dashboard', wait_until='networkidle')
	trigger = page.get_by_role('button', name=re.compile('Search or jump to'))
	trigger.focus()
	page.keyboard.press('Enter')
	dialog = page.get_by_role('dialog', name='Command palette')
	expect(dialog).to_be_visible()
	expect(page.get_by_role('combobox')).to_be_focused()
	_tab_stays_inside(page, '.app-palette__dialog')
	_tab_stays_inside(page, '.app-palette__dialog', key='Shift+Tab')
	page.keyboard.press('Escape')
	expect(dialog).to_be_hidden()
	expect(trigger).to_be_focused()


def test_palette_arrow_keys_move_the_active_option(new_page, base_url):
	page = new_page('member')
	page.goto(base_url + '/dashboard', wait_until='networkidle')
	page.keyboard.press('Control+k')
	box = page.get_by_role('combobox')
	box.fill('cyclone')
	expect(page.get_by_role('option', name=re.compile('Cyclone Ilse 2026'))).to_be_visible()
	first = box.get_attribute('aria-activedescendant')
	page.keyboard.press('ArrowDown')
	second = box.get_attribute('aria-activedescendant')
	assert first and second and first != second
	expect(page.locator(f'#{second}')).to_have_attribute('aria-selected', 'true')
	page.keyboard.press('ArrowUp')
	assert box.get_attribute('aria-activedescendant') == first


def test_slash_does_not_open_the_palette_while_typing(new_page, base_url):
	page = new_page('member')
	page.goto(base_url + '/emergencies/all', wait_until='networkidle')
	search = page.get_by_role('searchbox', name='Search emergencies')
	search.click()
	page.keyboard.type('a/b')
	expect(search).to_have_value('a/b')
	expect(page.get_by_role('dialog', name='Command palette')).to_be_hidden()


def test_preview_drawer_by_keyboard(new_page, base_url):
	page = new_page('member')
	page.goto(base_url + '/all_products', wait_until='networkidle')
	link = page.get_by_role('link', name='Cyclone Ilse situation map').first
	link.focus()
	page.keyboard.press('Enter')
	drawer = page.get_by_role('dialog', name='Product preview')
	expect(drawer).to_be_visible()
	expect(drawer).to_contain_text('Cyclone Ilse situation map')
	assert page.evaluate(FOCUS_INSIDE, '#pf-preview .ui-drawer__panel'), 'focus did not move into the drawer'
	_tab_stays_inside(page, '#pf-preview .ui-drawer__panel')
	page.keyboard.press('Escape')
	expect(drawer).to_be_hidden()
	expect(link).to_be_focused()


def test_account_menu_by_keyboard(new_page, base_url):
	page = new_page('member')
	page.goto(base_url + '/dashboard', wait_until='networkidle')
	button = page.get_by_role('button', name='Account menu')
	menu = page.locator('.app-topbar .ui-menu__list')
	button.focus()
	page.keyboard.press('Enter')
	expect(button).to_have_attribute('aria-expanded', 'true')
	expect(menu.get_by_role('link', name='Your profile')).to_be_focused()
	page.keyboard.press('ArrowDown')
	expect(menu.get_by_role('link', name='Edit profile')).to_be_focused()
	page.keyboard.press('ArrowUp')
	page.keyboard.press('ArrowUp')
	expect(menu.get_by_role('link', name='Sign out')).to_be_focused()
	page.keyboard.press('Escape')
	expect(button).to_have_attribute('aria-expanded', 'false')
	expect(menu).to_be_hidden()
	expect(button).to_be_focused()


def test_menu_closes_when_focus_leaves_it(new_page, base_url):
	page = new_page('member')
	page.goto(base_url + '/dashboard', wait_until='networkidle')
	button = page.get_by_role('button', name='Account menu')
	menu = page.locator('.app-topbar .ui-menu__list')
	button.focus()
	page.keyboard.press('Enter')
	expect(menu.get_by_role('link', name='Your profile')).to_be_focused()
	for _ in range(12):
		page.keyboard.press('Tab')
	assert not page.evaluate(FOCUS_INSIDE, '.app-topbar .ui-menu__list')
	expect(menu).to_be_hidden()
	expect(button).to_have_attribute('aria-expanded', 'false')


def test_emergency_tabs_work_from_the_keyboard(new_page, base_url):
	page = new_page('member')
	page.goto(f'{base_url}/emergency/{seed.EM_CYCLONE}', wait_until='networkidle')
	tab = page.get_by_role('tab', name=re.compile('People'))
	tab.focus()
	page.keyboard.press('Enter')
	expect(tab).to_have_attribute('aria-selected', 'true')
	expect(page.locator('#panel-people')).to_be_visible()
	expect(page.locator('#panel-overview')).to_be_hidden()
	page.keyboard.press('ArrowRight')
	products = page.get_by_role('tab', name=re.compile('Products'))
	expect(products).to_be_focused()
	expect(products).to_have_attribute('aria-selected', 'true')
	expect(page.locator('#panel-products')).to_be_visible()
	# only the selected tab is in the Tab order
	expect(products).to_have_attribute('tabindex', '0')
	expect(tab).to_have_attribute('tabindex', '-1')
	page.keyboard.press('Home')
	expect(page.get_by_role('tab', name=re.compile('Overview'))).to_be_focused()
	expect(page.locator('#panel-overview')).to_be_visible()


def test_focus_ring_is_visible_on_keyboard_focus(new_page, base_url):
	page = new_page('member')
	page.goto(base_url + '/emergencies/all', wait_until='networkidle')
	page.keyboard.press('Tab')   # skip link
	page.keyboard.press('Tab')   # first sidebar link
	style = page.evaluate("""() => { const s = getComputedStyle(document.activeElement);
		return {outline: s.outlineStyle, width: parseFloat(s.outlineWidth), shadow: s.boxShadow}; }""")
	assert (style['outline'] != 'none' and style['width'] >= 2) or style['shadow'] != 'none', style
