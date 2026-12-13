#!/usr/bin/env python
"""
Performance budget for the 2.0 shell: gzip size of the CSS and JS every page ships.

Reads the <link rel="stylesheet"> and <script src> tags in templates/layout.html.
Files served from our own static folder count towards the budget (docs/v2/03 §6.3
and 02: 40 KB CSS, 60 KB JS, gzip). CDN libraries (Bootstrap, jQuery, DataTables,
htmx, Alpine...) are listed separately and do not count, as they are due to be
vendored or dropped; pass --fetch-cdn to download and size them too (network).

Each page area adds css/v2/pages/<area>.css and js/v2/pages/<area>.js, so every
"shell + area" total is checked against the same budget.

    python tools/perf_budget.py            # report, exit 1 when over budget
    python tools/perf_budget.py --json     # machine-readable

No database or app import is needed.
"""
import argparse
import gzip
import json
import os
import re
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, 'SIMS_Portal')
STATIC = os.path.join(APP, 'static')
LAYOUT = os.path.join(APP, 'templates', 'layout.html')

CSS_BUDGET = 40 * 1024
JS_BUDGET = 60 * 1024

_TAG = re.compile(r'<(link|script)\b([^>]*)>', re.I)
_ATTR = re.compile(r'''\b(href|src|rel)\s*=\s*(?:"([^"]*)"|'([^']*)')''', re.I)
_STATIC_URL = re.compile(r'''url_for\(\s*['"]static['"]\s*,\s*filename\s*=\s*['"]([^'"]+)['"]\s*\)''')


def gzip_size(data):
	return len(gzip.compress(data, compresslevel=6, mtime=0))


def shell_assets(layout_text):
	"""(kind, ref, is_local) for each stylesheet and script tag in the layout."""
	# drop Jinja comments so documented examples are not counted
	text = re.sub(r'\{#.*?#\}', '', layout_text, flags=re.S)
	text = re.sub(r'<!--.*?-->', '', text, flags=re.S)
	found = []
	for tag, attrs in _TAG.findall(text):
		values = {m[0].lower(): m[1] or m[2] for m in _ATTR.findall(attrs)}
		if tag.lower() == 'link':
			if 'stylesheet' not in values.get('rel', '').lower() or 'href' not in values:
				continue
			kind, ref = 'css', values['href']
		else:
			if 'src' not in values:
				continue
			kind, ref = 'js', values['src']
		local = _STATIC_URL.search(ref)
		if local:
			found.append((kind, local.group(1), True))
		elif ref.startswith(('http://', 'https://', '//')):
			found.append((kind, ref, False))
	return found


def page_areas(static=STATIC):
	"""{area: {'css': rel path or None, 'js': rel path or None}}"""
	areas = {}
	for kind, sub in (('css', 'css/v2/pages'), ('js', 'js/v2/pages')):
		folder = os.path.join(static, sub)
		if not os.path.isdir(folder):
			continue
		for name in sorted(os.listdir(folder)):
			if name.endswith('.' + kind):
				areas.setdefault(name[:-len(kind) - 1], {'css': None, 'js': None})[kind] = f'{sub}/{name}'
	return areas


def _local_size(rel, static):
	with open(os.path.join(static, rel), 'rb') as f:
		data = f.read()
	return len(data), gzip_size(data)


def _remote_size(url):
	if url.startswith('//'):
		url = 'https:' + url
	req = urllib.request.Request(url, headers={'User-Agent': 'perf-budget-check'})
	with urllib.request.urlopen(req, timeout=20) as r:
		data = r.read()
	return len(data), gzip_size(data)


def measure(layout=LAYOUT, static=STATIC, fetch_cdn=False, css_budget=CSS_BUDGET, js_budget=JS_BUDGET):
	with open(layout, encoding='utf-8') as f:
		assets = shell_assets(f.read())
	budgets = {'css': css_budget, 'js': js_budget}
	report = {'budgets': budgets, 'shell': {'css': [], 'js': []}, 'cdn': {'css': [], 'js': []}, 'areas': {}, 'over': []}
	totals = {'css': 0, 'js': 0}
	for kind, ref, local in assets:
		if local:
			raw, gz = _local_size(ref, static)
			report['shell'][kind].append({'file': ref, 'raw': raw, 'gzip': gz})
			totals[kind] += gz
		else:
			entry = {'url': ref}
			if fetch_cdn and '{{' not in ref:
				try:
					entry['raw'], entry['gzip'] = _remote_size(ref)
				except OSError as e:
					entry['error'] = str(e)
			report['cdn'][kind].append(entry)
	report['shell_totals'] = totals
	for kind in ('css', 'js'):
		if totals[kind] > budgets[kind]:
			report['over'].append(f'shell {kind}: {totals[kind]} > {budgets[kind]} bytes gzip')
	for area, files in page_areas(static).items():
		area_totals = dict(totals)
		for kind in ('css', 'js'):
			if files[kind]:
				area_totals[kind] += _local_size(files[kind], static)[1]
				if area_totals[kind] > budgets[kind]:
					report['over'].append(f'shell + {area} {kind}: {area_totals[kind]} > {budgets[kind]} bytes gzip')
		report['areas'][area] = {'files': files, 'totals': area_totals}
	if fetch_cdn:
		report['cdn_totals'] = {k: sum(e.get('gzip', 0) for e in report['cdn'][k]) for k in ('css', 'js')}
	return report


def _kb(n):
	return f'{n / 1024:6.1f} KB'


def format_report(report):
	lines = []
	for kind in ('css', 'js'):
		lines.append(f'{kind.upper()} in the shell (gzip):')
		for e in report['shell'][kind]:
			lines.append(f'  {_kb(e["gzip"])}  {e["file"]}  ({_kb(e["raw"]).strip()} raw)')
		lines.append(f'  {_kb(report["shell_totals"][kind])}  total, budget {_kb(report["budgets"][kind]).strip()}')
	lines.append('Shell + page area (gzip):')
	for area, info in report['areas'].items():
		t = info['totals']
		lines.append(f'  {area:<14} css {_kb(t["css"])}   js {_kb(t["js"])}')
	lines.append('CDN libraries (not counted):')
	for kind in ('css', 'js'):
		for e in report['cdn'][kind]:
			size = _kb(e['gzip']) if 'gzip' in e else ('  error' if 'error' in e else '      ? ')
			lines.append(f'  {size}  {kind}  {e["url"]}')
	if 'cdn_totals' in report:
		lines.append(f'  CDN total: css {_kb(report["cdn_totals"]["css"]).strip()}, js {_kb(report["cdn_totals"]["js"]).strip()}')
	if report['over']:
		lines.append('OVER BUDGET:')
		lines.extend(f'  {o}' for o in report['over'])
	else:
		lines.append('Within budget.')
	return '\n'.join(lines)


def main(argv=None):
	parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
	parser.add_argument('--json', action='store_true', help='print the report as JSON')
	parser.add_argument('--fetch-cdn', action='store_true', help='download CDN files to size them (network)')
	parser.add_argument('--css-budget', type=int, default=CSS_BUDGET, help='bytes gzip (default %(default)s)')
	parser.add_argument('--js-budget', type=int, default=JS_BUDGET, help='bytes gzip (default %(default)s)')
	args = parser.parse_args(argv)
	report = measure(fetch_cdn=args.fetch_cdn, css_budget=args.css_budget, js_budget=args.js_budget)
	print(json.dumps(report, indent=2) if args.json else format_report(report))
	return 1 if report['over'] else 0


if __name__ == '__main__':
	sys.exit(main())
