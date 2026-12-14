"""Screenshot pages of a running preview (see run.py) with headless Chrome.

    ../venv/bin/python tools/v2_preview/shoot.py --port 5071 --as 1 --out /path/to/dir /emergency/88 /dashboard

--as USER_ID signs in through the preview route first (omit for a logged-out visitor).
Writes <name>--desktop--light.png, --desktop--dark.png, --phone--light.png and --phone--dark.png.
Dark mode is requested through prefers-color-scheme and by setting data-bs-theme / data-theme
on <html>, so either convention is captured. Also prints console errors from each page.
"""
import argparse
import os
import re

from playwright.sync_api import sync_playwright

SIZES = {'desktop': {'width': 1440, 'height': 900}, 'phone': {'width': 390, 'height': 844}}

parser = argparse.ArgumentParser()
parser.add_argument('paths', nargs='+')
parser.add_argument('--port', type=int, required=True)
parser.add_argument('--as', dest='user', type=int)
parser.add_argument('--out', required=True)
parser.add_argument('--full', action='store_true', help='full-page screenshots')
parser.add_argument('--only', choices=['desktop-light', 'desktop-dark', 'phone-light', 'phone-dark'], action='append')
args = parser.parse_args()
os.makedirs(args.out, exist_ok=True)
base = f'http://127.0.0.1:{args.port}'

with sync_playwright() as p:
	browser = p.chromium.launch(channel='chrome')
	for size, viewport in SIZES.items():
		for scheme in ('light', 'dark'):
			if args.only and f'{size}-{scheme}' not in args.only:
				continue
			ctx = browser.new_context(viewport=viewport, color_scheme=scheme, device_scale_factor=1)
			page = ctx.new_page()
			errors = []
			page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
			if args.user:
				page.goto(f'{base}/__preview/login/{args.user}')
			for path in args.paths:
				errors.clear()
				page.goto(base + path, wait_until='networkidle')
				if scheme == 'dark':
					page.evaluate("for (const a of ['data-bs-theme','data-theme']) document.documentElement.setAttribute(a,'dark')")
					page.wait_for_timeout(150)
				name = re.sub(r'[^a-z0-9]+', '-', path.lower()).strip('-') or 'home'
				f = os.path.join(args.out, f'{name}--{size}--{scheme}.png')
				page.screenshot(path=f, full_page=args.full)
				print(f, '| console errors:', len(errors), *errors[:3], sep=' ')
			ctx.close()
	browser.close()
