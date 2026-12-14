"""HTML -> Learn Markdown, for pasting from Google Docs or Word into the editor (POST
/learn/paste) and for importing WordPress posts (docs/v2/learn/02-editor.md section 4).

    from SIMS_Portal.learn.convert import html_to_markdown
    md = html_to_markdown(clipboard_html)
    md = html_to_markdown(post_html, image=lambda src, alt, caption: f'![{alt}](learn-media:12)')

Only BeautifulSoup (no markdownify). The output is ordinary article Markdown: it goes
through the same renderer and sanitiser as anything typed, so nothing here is a security
boundary; it only has to produce tidy Markdown. Scripts, styles, comments, Word's
conditional junk and Google's wrapper elements are dropped; links keep only http(s),
mailto and site-relative targets; pasted images that aren't web addresses (data: or
file: URIs from the clipboard) become a note asking for a re-upload.

``image(src, alt, caption)`` lets a caller (the importer) map an image to Markdown (return
a string) or fall back to the default (return None).
"""
import re

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

_BLOCK_TAGS = {'p', 'div', 'section', 'article', 'header', 'footer', 'main', 'aside', 'figure', 'blockquote', 'pre',
	'ul', 'ol', 'table', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'hr', 'li', 'dl', 'dt', 'dd', 'details'}
_DROP_TAGS = {'script', 'style', 'meta', 'link', 'head', 'title', 'noscript', 'template', 'iframe', 'object', 'embed',
	'svg', 'math', 'form', 'input', 'button', 'select', 'textarea', 'o:p', 'xml'}
_ESCAPE_RE = re.compile(r'([\\`*_\[\]])')
_LINE_START_RE = re.compile(r'^(\s*)([#>+-]|\d+[.)])(?=\s)', re.M)
_SAFE_LINK_RE = re.compile(r'^(https?://|mailto:|/(?!/)|#)', re.I)
_CALLOUT_CLASSES = {'alert-warning': 'warning', 'alert-danger': 'caution', 'alert-success': 'tip', 'alert-info': 'note',
	'alert-primary': 'note', 'alert': 'note'}
REUPLOAD_NOTE = '*[Image not pasted: upload it with the Image button.]*'


def _style(tag):
	return (tag.get('style') or '').replace(' ', '').lower()


def _classes(tag):
	return [c.lower() for c in (tag.get('class') or [])]


def _language(tag):
	for el in (tag, tag.find('code')):
		if isinstance(el, Tag):
			for cls in _classes(el):
				m = re.match(r'^(?:language|lang)-([\w+#-]{1,20})$', cls)
				if m:
					return m.group(1)
	return ''


def _escape(text):
	return _ESCAPE_RE.sub(r'\\\1', text)


class _Converter:
	def __init__(self, image=None):
		self.image = image

	# ---- inline ----------------------------------------------------------------------

	def inline(self, node):
		out = []
		for child in node.children:
			out.append(self.inline_node(child))
		return ''.join(out)

	def inline_node(self, node):
		if isinstance(node, Comment):
			return ''
		if isinstance(node, NavigableString):
			return _escape(re.sub(r'\s+', ' ', str(node)))
		if not isinstance(node, Tag):
			return ''
		name = node.name.lower()
		if name in _DROP_TAGS:
			return ''
		if name == 'br':
			return '\\\n'
		if name == 'img':
			return self.img(node)
		if name in ('code', 'kbd', 'samp', 'tt'):
			text = node.get_text()
			if not text.strip():
				return text
			fence = '``' if '`' in text else '`'
			return f'{fence}{text}{fence}'
		if name == 'a':
			return self.link(node)
		text = self.inline(node)
		style = _style(node)
		bold = name in ('b', 'strong') and 'font-weight:normal' not in style and 'font-weight:400' not in style
		bold = bold or re.search(r'font-weight:(bold|[6-9]00)', style) is not None
		italic = name in ('i', 'em', 'cite') or 'font-style:italic' in style
		strike = name in ('s', 'del', 'strike') or 'line-through' in style
		for flag, mark in ((strike, '~~'), (italic, '_'), (bold, '**')):
			if flag:
				text = self.wrap(text, mark)
		return text

	@staticmethod
	def wrap(text, mark):
		"""**bold** around the words, keeping the spaces outside (Markdown needs that)."""
		m = re.match(r'^(\s*)(.*?)(\s*)$', text, re.S)
		lead, core, trail = m.groups()
		return f'{lead}{mark}{core}{mark}{trail}' if core else text

	def link(self, node):
		text = self.inline(node).strip()
		href = (node.get('href') or '').strip()
		if not href or not _SAFE_LINK_RE.match(href):
			return text
		if not text:
			text = _escape(href)
		href = href.replace(' ', '%20').replace('(', '%28').replace(')', '%29')
		return f'[{text}]({href})'

	def img(self, node, caption=None):
		src = (node.get('src') or '').strip()
		alt = re.sub(r'\s+', ' ', node.get('alt') or '').strip()
		if self.image is not None:
			mapped = self.image(src, alt, caption)
			if mapped is not None:
				return mapped
		if not re.match(r'^https?://', src, re.I):
			return REUPLOAD_NOTE
		src = src.replace(' ', '%20').replace('(', '%28').replace(')', '%29')
		title = ' "{}"'.format(caption.replace('"', "'")) if caption else ''
		return f'![{_escape(alt)}]({src}{title})'

	# ---- blocks ----------------------------------------------------------------------

	def blocks(self, node, depth=0):
		"""Markdown blocks (a list of strings) for a node's children."""
		out, run = [], []

		def flush():
			text = ''.join(run).strip()
			if text:
				out.append(_LINE_START_RE.sub(lambda m: m.group(1) + '\\' + m.group(2), text))
			run.clear()

		for child in node.children:
			if isinstance(child, Tag) and child.name.lower() in _BLOCK_TAGS:
				flush()
				out.extend(b for b in self.block(child, depth) if b and b.strip())
			else:
				run.append(self.inline_node(child))
		flush()
		return out

	def block(self, node, depth=0):
		name = node.name.lower()
		if name in ('h1', 'h2', 'h3', 'h4', 'h5', 'h6'):
			level = max(2, min(4, int(name[1]) + (1 if name == 'h1' else 0)))
			text = self.inline(node).strip().replace('\n', ' ')
			return [f'{"#" * level} {text}'] if text else []
		if name == 'hr':
			return ['---']
		if name == 'pre':
			code = node.get_text().strip('\n')
			fence = '````' if '```' in code else '```'
			return [f'{fence}{_language(node)}\n{code}\n{fence}']
		if name in ('ul', 'ol'):
			return [self.list(node, ordered=name == 'ol', depth=depth)]
		if name == 'blockquote':
			inner = '\n\n'.join(self.blocks(node, depth))
			return ['\n'.join(('> ' + line).rstrip() for line in inner.split('\n'))] if inner else []
		if name == 'table':
			return [self.table(node)]
		if name == 'figure':
			return self.figure(node, depth)
		if name == 'details':
			summary = node.find('summary')
			title = self.inline(summary).strip() if summary else 'Details'
			if summary:
				summary.extract()
			return [f':::details {title}\n' + '\n\n'.join(self.blocks(node, depth)) + '\n:::']
		if name == 'div':
			kind = next((_CALLOUT_CLASSES[c] for c in _classes(node) if c in _CALLOUT_CLASSES), None)
			if kind:
				return [f':::{kind}\n' + '\n\n'.join(self.blocks(node, depth)) + '\n:::']
		if name in ('dt',):
			return [f'**{self.inline(node).strip()}**']
		return self.blocks(node, depth)

	def figure(self, node, depth):
		caption_tag = node.find('figcaption')
		caption = re.sub(r'\s+', ' ', caption_tag.get_text()).strip() if caption_tag else None
		img = node.find('img')
		if img is not None:
			return [self.img(img, caption=caption)]
		if caption_tag:
			caption_tag.extract()
		return self.blocks(node, depth) + ([f'_{_escape(caption)}_'] if caption else [])

	def list(self, node, ordered, depth):
		lines, n = [], 1
		start = node.get('start')
		if ordered and start and str(start).isdigit():
			n = int(start)
		for li in node.find_all('li', recursive=False):
			marker = f'{n}.' if ordered else '-'
			n += 1
			checkbox = li.find('input', attrs={'type': 'checkbox'})
			prefix = ''
			if checkbox is not None:
				prefix = '[x] ' if checkbox.has_attr('checked') else '[ ] '
			parts = self.blocks(li, depth + 1)
			pad = ' ' * (len(marker) + 1)
			first, rest = (parts[0] if parts else ''), parts[1:]
			item = f'{marker} {prefix}{first}'.rstrip()
			item = item.replace('\n', '\n' + pad)
			for part in rest:
				joiner = '\n' if part.lstrip().startswith(('-', '1.')) or re.match(r'^\d+\.', part) else '\n\n'
				item += joiner + '\n'.join((pad + line) if line else '' for line in part.split('\n'))
			lines.append(item)
		return '\n'.join(lines)

	def table(self, node):
		rows = []
		for tr in node.find_all('tr'):
			if tr.find_parent('table') is not node:
				continue
			cells = [self.inline(td).strip().replace('|', '\\|').replace('\\\n', ' ').replace('\n', ' ')
				for td in tr.find_all(['td', 'th'], recursive=False)]
			if cells:
				rows.append(cells)
		if not rows:
			return ''
		width = max(len(r) for r in rows)
		rows = [r + [''] * (width - len(r)) for r in rows]
		lines = ['| ' + ' | '.join(rows[0]) + ' |', '|' + '---|' * width]
		lines += ['| ' + ' | '.join(r) + ' |' for r in rows[1:]]
		return '\n'.join(lines)


def _clean(soup):
	for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
		comment.extract()
	for tag in soup.find_all(True):
		if not tag.decomposed and (tag.name.lower() in _DROP_TAGS or ':' in tag.name):
			tag.decompose()
	# Google Docs wraps everything in <b style="font-weight:normal" id="docs-internal-guid-...">
	for tag in soup.find_all(id=re.compile(r'^docs-internal-guid')):
		tag.unwrap()
	# Word list paragraphs and empty spans
	for tag in soup.find_all('span'):
		if not tag.decomposed and not tag.get_text() and not tag.find('img'):
			tag.decompose()


def html_to_markdown(html, image=None):
	"""Clipboard or post HTML -> Markdown. Empty string for nothing useful."""
	if not html or not html.strip():
		return ''
	soup = BeautifulSoup(html, 'html.parser')
	body = soup.find('body') or soup
	_clean(body)
	markdown = '\n\n'.join(_Converter(image=image).blocks(body))
	markdown = re.sub(r'[ \t]+\n', '\n', markdown)
	markdown = re.sub(r'\n{3,}', '\n\n', markdown)
	return markdown.strip()
