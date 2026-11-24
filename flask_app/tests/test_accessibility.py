"""Accessibility guards: things the axe checks in tools/ui_preview/snapshots.py found
and that are easy to reintroduce."""
import re
from html.parser import HTMLParser
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parent.parent / 'SIMS_Portal' / 'templates'
IMG = re.compile(r'<img\b[^>]*>', re.S)


def _templates():
	return [p for p in TEMPLATES.rglob('*.html') if p.parent.name != 'admin']


def test_every_image_in_the_main_templates_has_alt_text():
	# alt="" is fine for decorative images; a missing alt is not
	checked = ['index.html', 'about.html', 'members.html', 'members_all.html', 'dashboard.html', 'profile.html',
	           'profile_member.html', 'profile_edit.html', 'badges.html', 'emergency.html', 'portfolio_public.html',
	           'portfolio_all.html', 'portfolio_approve.html', 'layout.html']
	missing = []
	for name in checked:
		for tag in IMG.findall((TEMPLATES / name).read_text()):
			if 'alt=' not in tag:
				missing.append(f'{name}: {tag[:90]}')
	assert missing == []


def test_layout_has_a_skip_link_and_named_navigation(client):
	html = client.get('/about').get_data(as_text=True)
	assert '<a class="skip-link visually-hidden-focusable" href="#main-content">' in html
	assert 'id="main-content"' in html
	assert 'aria-label="Site"' in html


def test_no_bootstrap_4_data_attributes_remain():
	# Bootstrap 5 only reads data-bs-*; data-slide/data-toggle silently do nothing
	stale = []
	for path in _templates():
		for attr in re.findall(r'\sdata-(?:slide|toggle|target|dismiss|parent)\s*=', path.read_text()):
			stale.append(f'{path.relative_to(TEMPLATES)}: {attr.strip()}')
	assert stale == []


class _LinkNesting(HTMLParser):
	"""Flags a </a> that arrives while an element opened inside the link is still open."""
	VOID = {'img', 'br', 'hr', 'input', 'meta', 'link', 'source', 'wbr', 'col', 'area', 'base', 'embed', 'track'}

	def __init__(self):
		super().__init__()
		self.stack, self.problems = [], []

	def handle_starttag(self, tag, attrs):
		if tag not in self.VOID:
			self.stack.append((tag, self.getpos()[0]))

	def handle_endtag(self, tag):
		if tag == 'a' and self.stack and self.stack[-1][0] != 'a' and any(t == 'a' for t, _ in self.stack):
			self.problems.append(self.getpos()[0])
		for i in range(len(self.stack) - 1, -1, -1):
			if self.stack[i][0] == tag:
				del self.stack[i:]
				break


def test_links_close_after_everything_inside_them():
	# e.g. a card link that closes before the card's divs: the browser splits it into
	# an empty link plus an unlinked card, and screen readers announce a nameless link
	bad = []
	for path in _templates():
		text = re.sub(r'\{%.*?%\}|\{\{.*?\}\}|\{#.*?#\}', '', path.read_text(), flags=re.S)
		parser = _LinkNesting()
		parser.feed(text)
		bad += [f'{path.relative_to(TEMPLATES)}:{line}' for line in parser.problems]
	assert bad == []


def test_each_main_page_has_one_h1(client, member_client, app):
	anonymous = app.test_client()
	for c, path in [(anonymous, '/about'), (anonymous, '/login'), (member_client, '/members'), (member_client, '/acronyms')]:
		html = c.get(path).get_data(as_text=True)
		assert len(re.findall(r'<h1\b', html)) == 1, path
