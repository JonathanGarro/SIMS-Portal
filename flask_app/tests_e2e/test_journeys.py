"""Key journeys through the 2.0 UI, as a member, a coordinator and an admin."""
import re

import pytest
from playwright.sync_api import expect

from tests_e2e import seed


def test_sign_in_with_the_form_lands_on_your_week(new_page, base_url):
	page = new_page()
	page.goto(base_url + '/login')
	expect(page.get_by_role('heading', level=1, name='Log in')).to_be_visible()
	page.get_by_label('Email').fill(seed.MEMBER['email'])
	page.get_by_label('Password').fill(seed.PASSWORD)
	page.get_by_role('button', name='Log in').click()
	page.wait_for_url('**/dashboard')
	expect(page.get_by_role('heading', level=1)).to_contain_text('Lee')
	expect(page.get_by_role('heading', name='Action Items')).to_be_visible()


def test_sign_in_with_a_wrong_password_stays_on_the_form(new_page, base_url):
	page = new_page()
	page.goto(base_url + '/login')
	page.get_by_label('Email').fill(seed.MEMBER['email'])
	page.get_by_label('Password').fill('not-the-password')
	page.get_by_role('button', name='Log in').click()
	expect(page.get_by_role('alert')).to_contain_text('Login failed')
	assert page.url.endswith('/login')


def test_signing_out_from_the_account_menu(new_page, base_url):
	page = new_page('member')
	page.goto(base_url + '/dashboard')
	page.get_by_role('button', name='Account menu').click()
	page.get_by_role('link', name='Sign out').click()
	page.wait_for_url('**/login')
	page.goto(base_url + '/dashboard')
	assert '/login' in page.url


def test_your_week_lists_your_assignment_and_active_responses(new_page, base_url):
	page = new_page('member')
	page.goto(base_url + '/dashboard')
	main = page.locator('main')
	expect(main.get_by_role('heading', name='Your assignments')).to_be_visible()
	expect(main.get_by_role('link', name='Cyclone Ilse 2026').first).to_be_visible()
	expect(main.get_by_role('heading', name='Active responses')).to_be_visible()
	expect(main.get_by_text('Examplestan Floods 2026').first).to_be_visible()
	expect(page.get_by_text('Removed Test Emergency')).to_have_count(0)


def test_command_palette_finds_a_member_and_opens_their_profile(new_page, base_url):
	page = new_page('member')
	page.goto(base_url + '/dashboard', wait_until='networkidle')
	page.keyboard.press('Control+k')
	box = page.get_by_role('combobox', name='Search or run a command')
	expect(box).to_be_focused()
	box.fill('placeholder')
	option = page.get_by_role('option', name=re.compile('Mo Placeholder'))
	expect(option).to_be_visible()
	expect(page.locator('.app-palette__count')).not_to_have_text('0 results')
	page.keyboard.press('Enter')
	page.wait_for_url(f'**/profile/view/{seed.COORDINATOR["id"]}')
	expect(page.get_by_role('heading', level=1)).to_contain_text('Mo Placeholder')


def test_command_palette_hides_removed_emergencies_from_members(new_page, base_url):
	page = new_page('member')
	page.goto(base_url + '/dashboard', wait_until='networkidle')
	page.get_by_role('button', name=re.compile('Search or jump to')).click()
	page.get_by_role('combobox').fill('emergency')
	expect(page.get_by_role('option', name=re.compile('See all results'))).to_be_visible()
	expect(page.get_by_role('option', name=re.compile('Removed Test Emergency'))).to_have_count(0)


def test_command_palette_runs_a_theme_action(new_page, base_url):
	page = new_page('member')
	page.goto(base_url + '/dashboard', wait_until='networkidle')
	page.keyboard.press('/')
	page.get_by_role('combobox').fill('dark')
	page.keyboard.press('Enter')
	expect(page.locator('html')).to_have_attribute('data-theme', 'dark')
	page.reload()
	expect(page.locator('html')).to_have_attribute('data-theme', 'dark')


def test_emergency_ops_room_tabs_and_product_filter(new_page, base_url):
	page = new_page('coordinator')
	page.goto(f'{base_url}/emergency/{seed.EM_CYCLONE}', wait_until='networkidle')
	expect(page.get_by_role('heading', level=1, name='Cyclone Ilse 2026')).to_be_visible()

	page.get_by_role('tab', name=re.compile('People')).click()
	people = page.get_by_role('tabpanel')
	expect(people.get_by_role('heading', name=re.compile('SIMS Remote Coordinators'))).to_be_visible()
	expect(people.get_by_text('Mo Placeholder').first).to_be_visible()

	page.get_by_role('tab', name=re.compile('Products')).click()
	panel = page.locator('#panel-products')
	expect(panel).to_be_visible()
	items = panel.locator('.em-products__item')
	expect(items.filter(has_text='Cyclone Ilse situation map')).to_be_visible()
	panel.get_by_role('button', name=re.compile('^Dashboard')).click()
	expect(panel.get_by_role('button', name=re.compile('^Dashboard'))).to_have_attribute('aria-pressed', 'true')
	expect(items.filter(has_text='Cyclone Ilse shelter dashboard')).to_be_visible()
	expect(items.filter(has_text='Cyclone Ilse situation map')).to_be_hidden()
	panel.get_by_role('button', name=re.compile('^All')).click()
	expect(items.filter(has_text='Cyclone Ilse situation map')).to_be_visible()


def test_removed_emergency_is_hidden_from_members_and_flagged_for_admins(new_page, base_url):
	# Lists and the palette hide it (tests above); a direct link is a 404 for members,
	# and admins still see the record with a warning.
	page = new_page('member')
	response = page.goto(f'{base_url}/emergency/{seed.EM_REMOVED}')
	assert response.status == 404
	expect(page.locator('main')).not_to_contain_text('Removed Test Emergency')

	page = new_page('admin')
	page.goto(f'{base_url}/emergency/{seed.EM_REMOVED}')
	expect(page.locator('main')).to_contain_text('This emergency was removed')


def test_emergency_list_filters_by_status_type_and_text(new_page, base_url):
	page = new_page('member')
	page.goto(base_url + '/emergencies/all', wait_until='networkidle')
	results = page.locator('#em-results')
	expect(results).to_contain_text('Cyclone Ilse 2026')
	expect(results).to_contain_text('Placeholdia Earthquake 2025')
	expect(results).not_to_contain_text('Removed Test Emergency')

	page.locator('label.ui-chip', has_text='Closed').click()
	expect(page).to_have_url(re.compile(r'status=Closed'))
	expect(results).not_to_contain_text('Cyclone Ilse 2026')
	expect(results).to_contain_text('Placeholdia Earthquake 2025')

	page.get_by_label('Type').select_option(label='Drought')
	expect(page).to_have_url(re.compile(r'type=4'))
	expect(results).not_to_contain_text('Placeholdia Earthquake 2025')
	expect(results).to_contain_text('Fictionland Drought 2024')

	page.locator('label.ui-chip', has_text='All').click()
	page.get_by_label('Type').select_option(label='All types')
	page.get_by_role('searchbox', name='Search emergencies').fill('examplestan')
	expect(page).to_have_url(re.compile(r'q=examplestan'))
	expect(results).to_contain_text('Examplestan Floods 2026')
	expect(results).not_to_contain_text('Cyclone Ilse 2026')

	# the filters live in the URL, so a reload keeps them
	page.reload()
	expect(page.get_by_role('searchbox', name='Search emergencies')).to_have_value('examplestan')
	expect(results).not_to_contain_text('Cyclone Ilse 2026')


def test_member_directory_search_and_profile(new_page, base_url):
	page = new_page('member')
	page.goto(base_url + '/members/all', wait_until='networkidle')
	results = page.locator('#mem-results')
	expect(results).to_contain_text('Tal Sample')
	expect(results).not_to_contain_text('Sam Stub')       # inactive
	expect(results).not_to_contain_text('Pat Pending')    # not approved

	page.get_by_label('Language').select_option(label='Arabic')
	expect(page).to_have_url(re.compile(r'language='))
	expect(results).to_contain_text('Mo Placeholder')
	expect(results).not_to_contain_text('Tal Sample')

	page.get_by_label('Language').select_option(index=0)
	page.get_by_role('searchbox', name='Search members').fill('fixture')
	expect(results).to_contain_text('Noor Fixture')
	expect(results).not_to_contain_text('Mo Placeholder')

	results.get_by_role('link', name=re.compile('Noor Fixture')).first.click()
	page.wait_for_url('**/profile/view/5')
	expect(page.get_by_role('heading', level=1)).to_contain_text('Noor Fixture')


def test_profile_shows_deployments_and_products(new_page, base_url):
	page = new_page('member')
	page.goto(f'{base_url}/profile/view/{seed.MEMBER["id"]}', wait_until='networkidle')
	expect(page.get_by_role('heading', level=1)).to_contain_text('Lee Demo')
	main = page.locator('main')
	expect(main).to_contain_text('Cyclone Ilse 2026')
	expect(main).to_contain_text('Cyclone Ilse situation map')


def test_portfolio_gallery_preview_drawer(new_page, base_url):
	page = new_page('member')
	page.goto(base_url + '/all_products', wait_until='networkidle')
	expect(page.get_by_role('heading', level=1, name='Portfolio')).to_be_visible()
	link = page.get_by_role('link', name='Cyclone Ilse situation map').first
	link.click()
	drawer = page.get_by_role('dialog', name='Product preview')
	expect(drawer).to_be_visible()
	expect(drawer).to_contain_text('Cyclone Ilse situation map')
	assert page.url.endswith('/all_products')
	drawer.get_by_role('button', name='Close').click()
	expect(drawer).to_be_hidden()
	expect(link).to_be_focused()


def test_public_portfolio_shows_only_public_products(new_page, base_url):
	page = new_page()
	page.goto(base_url + '/portfolio', wait_until='networkidle')
	main = page.locator('main')
	expect(main).to_contain_text('Cyclone Ilse situation map')
	expect(main).not_to_contain_text('Cyclone Ilse shelter dashboard')   # pending review
	expect(main).not_to_contain_text('Cyclone Ilse 3W working draft')    # members only


def test_admin_inbox_lists_each_waiting_queue(new_page, base_url):
	page = new_page('admin')
	page.goto(base_url + '/admin/inbox', wait_until='networkidle')
	expect(page.get_by_role('heading', level=1, name='Admin inbox')).to_be_visible()
	main = page.locator('main')
	expect(main).to_contain_text('Pat Pending')
	expect(main).to_contain_text('Cyclone Ilse 2026')        # its product waiting for review
	expect(main).to_contain_text('Handover notes arrived late')
	expect(main).to_contain_text('FACT')


def test_admin_inbox_is_admin_only(new_page, base_url):
	page = new_page('member')
	response = page.goto(base_url + '/admin/inbox')
	assert response.status in (403, 404) or '/admin/inbox' not in page.url


@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_theme_menu_switches_and_remembers_the_theme(new_page, base_url, theme):
	other = 'dark' if theme == 'light' else 'light'
	page = new_page('member', theme=theme)
	page.goto(base_url + '/dashboard', wait_until='networkidle')
	expect(page.locator('html')).to_have_attribute('data-theme', theme)
	page.get_by_role('button', name='Account menu').click()
	page.get_by_role('button', name='Dark' if other == 'dark' else 'Light', exact=True).click()
	expect(page.locator('html')).to_have_attribute('data-theme', other)
	expect(page.locator('html')).to_have_attribute('data-bs-theme', other)
	bg = page.evaluate("getComputedStyle(document.body).backgroundColor")
	page.goto(base_url + '/emergencies/all')
	expect(page.locator('html')).to_have_attribute('data-theme', other)
	assert page.evaluate("getComputedStyle(document.body).backgroundColor") == bg
