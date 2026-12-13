"""Phone viewport (390 x 844): the sidebar becomes a drawer, nothing scrolls sideways and
drawers become bottom sheets."""
import pytest
from playwright.sync_api import expect

from tests_e2e import seed

PHONE_PAGES = [
	(None, '/'),
	(None, '/login'),
	(None, '/portfolio'),
	('member', '/dashboard'),
	('member', '/emergencies/all'),
	('member', f'/emergency/{seed.EM_CYCLONE}'),
	('member', '/members/all'),
	('member', f'/profile/view/{seed.COORDINATOR["id"]}'),
	('member', '/all_products'),
	('admin', '/admin/inbox'),
]


@pytest.mark.parametrize('role,path', PHONE_PAGES, ids=[f'{r or "visitor"}:{p}' for r, p in PHONE_PAGES])
def test_page_does_not_scroll_sideways_on_a_phone(new_page, base_url, role, path):
	page = new_page(role, phone=True)
	page.goto(base_url + path, wait_until='networkidle')
	overflow = page.evaluate('document.documentElement.scrollWidth - document.documentElement.clientWidth')
	assert overflow <= 1, f'{path} is {overflow}px wider than the phone screen'


def test_phone_nav_drawer_opens_traps_focus_and_closes(new_page, base_url):
	page = new_page('member', phone=True)
	page.goto(base_url + '/dashboard', wait_until='networkidle')
	sidebar = page.locator('#app-sidebar')
	menu_button = page.get_by_role('button', name='Open menu')
	expect(menu_button).to_be_visible()
	expect(sidebar).not_to_be_in_viewport()
	menu_button.click()
	expect(menu_button).to_have_attribute('aria-expanded', 'true')
	expect(sidebar).to_be_in_viewport()
	expect(sidebar.get_by_role('link', name='Emergencies').first).to_be_visible()
	for _ in range(6):
		page.keyboard.press('Tab')
		assert page.evaluate("document.getElementById('app-sidebar').contains(document.activeElement)")
	page.keyboard.press('Escape')
	expect(menu_button).to_have_attribute('aria-expanded', 'false')
	expect(sidebar).not_to_be_in_viewport()
	expect(menu_button).to_be_focused()


def test_phone_nav_link_navigates(new_page, base_url):
	page = new_page('member', phone=True)
	page.goto(base_url + '/dashboard', wait_until='networkidle')
	page.get_by_role('button', name='Open menu').click()
	page.locator('#app-sidebar').get_by_role('link', name='Members').first.click()
	page.wait_for_url('**/members/all')
	expect(page.get_by_role('heading', level=1, name='Members')).to_be_visible()


def test_phone_palette_has_a_cancel_button(new_page, base_url):
	page = new_page('member', phone=True)
	page.goto(base_url + '/dashboard', wait_until='networkidle')
	page.evaluate('SIMS.openPalette()')
	dialog = page.get_by_role('dialog', name='Command palette')
	expect(dialog).to_be_visible()
	dialog.get_by_role('button', name='Cancel').click()
	expect(dialog).to_be_hidden()


def test_phone_tap_targets_in_the_top_bar_are_44px(new_page, base_url):
	page = new_page('member', phone=True)
	page.goto(base_url + '/dashboard', wait_until='networkidle')
	small = page.evaluate("""() => [...document.querySelectorAll('.app-topbar button, .app-topbar a')]
		.filter(el => el.offsetParent !== null)
		.map(el => ({label: el.getAttribute('aria-label') || el.textContent.trim(), w: el.getBoundingClientRect().width, h: el.getBoundingClientRect().height}))
		.filter(r => r.w < 44 || r.h < 44)""")
	assert not small, f'top-bar tap targets under 44px: {small}'
