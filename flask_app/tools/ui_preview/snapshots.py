"""
Screenshot key pages (desktop and phone width, light and dark theme) and run an axe
accessibility check on each, against a running UI preview server.

    cd flask_app
    python -m tools.ui_preview.serve &                       # in another terminal
    python -m tools.ui_preview.snapshots                     # writes ui-snapshots/<timestamp>/
    python -m tools.ui_preview.snapshots --compare ui-snapshots/<earlier run>

Uses your installed Google Chrome through Playwright (pip install -r requirements-dev.txt),
so no browser download is needed. --compare reports the share of pixels that changed
on each page and writes a diff image next to each screenshot that changed.
"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = 'http://127.0.0.1:5055'
AXE = 'https://cdn.jsdelivr.net/npm/axe-core@4.10.2/axe.min.js'

# (name, path, who): who is 'anon', 'member' or 'admin'
PAGES = [
	('home', '/', 'anon'),
	('login', '/login', 'anon'),
	('about', '/about', 'anon'),
	('portfolio-public', '/portfolio', 'anon'),
	('dashboard', '/dashboard', 'member'),
	('emergencies', '/emergencies/all', 'member'),
	('emergency', '/emergency/100', 'member'),
	('members', '/members', 'member'),
	('members-table', '/members/all', 'member'),
	('profile', '/profile', 'member'),
	('profile-edit', '/profile_edit', 'member'),
	('member-view', '/profile/view/100', 'member'),
	('portfolio', '/all_products', 'member'),
	('acronyms', '/acronyms', 'member'),
	('documentation', '/documentation', 'member'),
	('badges', '/badges', 'member'),
	('change-password', '/change_password', 'member'),
	('manual-refresh', '/manual_refresh', 'admin'),
	('admin-profiles', '/admin/manage_profiles', 'admin'),
]
USERS = {'member': 2, 'admin': 1}
VIEWPORTS = {'desktop': (1400, 900), 'phone': (390, 844)}
THEMES = ('light', 'dark')


def take(out, only=None):
	report = {}
	with sync_playwright() as p:
		browser = p.chromium.launch(channel='chrome')
		for who in ('anon', 'member', 'admin'):
			pages = [pg for pg in PAGES if pg[2] == who and (not only or pg[0] in only)]
			if not pages:
				continue
			for theme in THEMES:
				context = browser.new_context(color_scheme=theme)
				# the theme toggle stores its choice here; set it so both themes are captured
				context.add_init_script(f"try {{ localStorage.setItem('sims-theme', '{theme}') }} catch (e) {{}}")
				page = context.new_page()
				if who != 'anon':
					page.goto(f'{BASE}/__preview/login/{USERS[who]}')
				for name, path, _ in pages:
					for vp, (w, h) in VIEWPORTS.items():
						page.set_viewport_size({'width': w, 'height': h})
						response = page.goto(BASE + path, wait_until='networkidle')
						page.wait_for_timeout(400)
						page.screenshot(path=str(out / f'{name}--{vp}--{theme}.png'), full_page=True)
						if vp == 'desktop':
							page.add_script_tag(url=AXE)
							result = page.evaluate("axe.run(document, {resultTypes: ['violations']})")
							report[f'{name}--{theme}'] = {
								'status': response.status if response else None,
								'violations': [
									{'id': v['id'], 'impact': v['impact'], 'count': len(v['nodes']), 'help': v['help']}
									for v in result['violations']
								],
							}
				context.close()
		browser.close()
	(out / 'axe-report.json').write_text(json.dumps(report, indent=2))
	print(f'\n{"page":<32}{"status":>7}{"axe issues":>12}')
	for key, value in report.items():
		issues = sum(v['count'] for v in value['violations'])
		print(f'{key:<32}{value["status"]:>7}{issues:>12}')
	print(f'\nScreenshots and axe-report.json in {out}')


def compare(new, old):
	from PIL import Image, ImageChops
	print(f'\n{"screenshot":<44}{"changed":>9}')
	for path in sorted(new.glob('*.png')):
		if path.name.endswith('.diff.png'):
			continue
		before = old / path.name
		if not before.exists():
			print(f'{path.name:<44}{"new":>9}')
			continue
		a, b = Image.open(before).convert('RGB'), Image.open(path).convert('RGB')
		size = (max(a.width, b.width), max(a.height, b.height))
		canvas_a, canvas_b = Image.new('RGB', size, 'white'), Image.new('RGB', size, 'white')
		canvas_a.paste(a)
		canvas_b.paste(b)
		diff = ImageChops.difference(canvas_a, canvas_b).convert('L').point(lambda v: 255 if v > 24 else 0)
		changed = sum(diff.histogram()[255:]) / (size[0] * size[1])
		if changed > 0.001:
			diff.save(path.with_suffix('.diff.png'))
		print(f'{path.name:<44}{changed:>8.1%}')


if __name__ == '__main__':
	parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	parser.add_argument('--out', default=None, help='output folder (default ui-snapshots/<timestamp>)')
	parser.add_argument('--compare', default=None, help='an earlier output folder to diff against')
	parser.add_argument('--only', nargs='*', help='page names to capture (default: all)')
	args = parser.parse_args()
	out = Path(args.out or f'ui-snapshots/{datetime.now():%Y%m%d-%H%M%S}')
	out.mkdir(parents=True, exist_ok=True)
	take(out, args.only)
	if args.compare:
		compare(out, Path(args.compare))
	sys.exit(0)
