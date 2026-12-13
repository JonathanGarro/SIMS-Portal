"""Run axe-core (vendored in vendor/axe.min.js, v4.10.3, MPL-2.0) on a Playwright page.

The script is injected from disk, so a test run never fetches it from a CDN.
"""
import os

AXE_PATH = os.path.join(os.path.dirname(__file__), 'vendor', 'axe.min.js')

# WCAG 2.2 AA, which is what docs/v2/02-design-language.md commits to
WCAG_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']
BLOCKING = {'serious', 'critical'}
SETTLED = '''() => document.getAnimations().every(a =>
	a.playState !== 'running' || a.effect.getComputedTiming().iterations === Infinity)'''


def run_axe(page, context=None, exclude=()):
	"""Return axe's violations for the page (or a CSS selector within it)."""
	# let fades and slides finish, or axe measures half-transparent colours
	page.wait_for_function(SETTLED, timeout=5000)
	if not page.evaluate('() => typeof window.axe !== "undefined"'):
		page.add_script_tag(path=AXE_PATH)
	include = context or 'document'
	return page.evaluate(
		"""async ([include, exclude, tags]) => {
			const ctx = include === 'document' ? {exclude: exclude.map(s => [s])} : {include: [[include]], exclude: exclude.map(s => [s])};
			const result = await axe.run(ctx, {runOnly: {type: 'tag', values: tags}, resultTypes: ['violations']});
			return result.violations.map(v => ({
				id: v.id, impact: v.impact, help: v.help,
				nodes: v.nodes.map(n => ({target: n.target.join(' '), summary: n.failureSummary})),
			}));
		}""",
		[include, list(exclude), WCAG_TAGS],
	)


def format_violations(violations):
	lines = []
	for v in violations:
		lines.append(f"[{v['impact']}] {v['id']}: {v['help']} ({len(v['nodes'])} nodes)")
		for n in v['nodes'][:5]:
			lines.append(f"    {n['target']}\n      {(n['summary'] or '').replace(chr(10), chr(10) + '      ')}")
	return '\n'.join(lines)


def assert_no_serious_violations(page, context=None, exclude=()):
	violations = [v for v in run_axe(page, context, exclude) if v['impact'] in BLOCKING]
	assert not violations, 'axe found serious/critical WCAG 2.2 AA problems:\n' + format_violations(violations)
