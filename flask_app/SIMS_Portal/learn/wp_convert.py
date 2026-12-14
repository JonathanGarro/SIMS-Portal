"""WordPress export (WXR) reading and Gutenberg HTML -> Learn Markdown conversion.

Pure functions, no database: the importer (learn/importer.py) supplies a ``LinkResolver``
that knows where WordPress URLs now live. Tests call these directly.

    site = parse_wxr(open('export.xml', 'rb').read())
    result = convert_post(html, resolver, blocks=site.reusable_blocks)
    result.markdown, result.issues, result.headings

What the converter makes of each WordPress block (the Learn dialect is in render.py):

    paragraph, heading, list (nested, start=), quote        plain Markdown (h1 becomes h2)
    image (figure + figcaption)                              ![alt](learn-media:N "caption"), a figure
    code, Highlighting Code Block (hcb_wrap, lang-xxx)       ```lang fences
    table (core and advgb)                                   GFM table (cells flattened to one line)
    Bootstrap alert in an HTML block (<div class="alert">)   :::note / :::tip / :::warning / :::caution
    buttons                                                  ::download[Label](url) for files, else a link
    YouTube (and other allow-listed) embeds                  ::embed[Caption](url)
    details/summary                                          :::details Summary
    columns, group, spacer, separator                        unwrapped, dropped, ---
    reusable block (wp:block ref)                            inlined from the export

Anything else is converted to its text and reported as ``unconverted:<tag>``.
"""
import html as html_lib
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import unquote, urlparse

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from SIMS_Portal.learn.render import match_embed, slugify

NS = {
	'wp': 'http://wordpress.org/export/1.2/',
	'content': 'http://purl.org/rss/1.0/modules/content/',
	'excerpt': 'http://wordpress.org/export/1.2/excerpt/',
	'dc': 'http://purl.org/dc/elements/1.1/',
}
SITE = 'https://learn-sims.org'
WP_HOSTS = frozenset({'learn-sims.org', 'www.learn-sims.org', '52.206.44.88'})
RAW_IP_HOST = '52.206.44.88'
UPLOADS = '/wp-content/uploads/'
# WordPress resized copy: name-1024x574.png -> name.png
DERIVATIVE = re.compile(r'-(\d{2,5})x(\d{2,5})(\.[A-Za-z0-9]{2,5})$')
FILE_EXTENSIONS = ('.pdf', '.xlsx', '.xls', '.xlsm', '.csv', '.pptx', '.ppt', '.docx', '.doc', '.zip', '.txt', '.ai',
	'.gpl', '.json', '.geojson', '.kml', '.kmz', '.qgz', '.qgs', '.shp', '.gpkg', '.xml', '.svg', '.ase', '.otf', '.ttf')
DOWNLOAD_HOSTS = ('dropbox.com', 'www.dropbox.com', 'dl.dropboxusercontent.com', 'drive.google.com', 'docs.google.com')
CALLOUT_WORDS = {
	'note': 'note', 'info': 'note', 'information': 'note', 'reminder': 'note',
	'tip': 'tip', 'hint': 'tip', 'pro tip': 'tip',
	'warning': 'warning', 'important': 'warning', 'attention': 'warning',
	'caution': 'caution', 'danger': 'caution',
}
CALLOUT_CLASSES = {'alert-warning': 'warning', 'alert-danger': 'caution', 'alert-success': 'tip'}
CODE_LANGUAGES = {'plain': 'text', 'plaintext': 'text', 'none': 'text', 'markup': 'html', 'shell': 'bash',
	'sh': 'bash', 'js': 'javascript', 'py': 'python', 'vb': 'vbnet'}
BLOCK_TAGS = frozenset({'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'pre', 'blockquote', 'figure', 'table',
	'div', 'hr', 'details', 'section', 'article', 'header', 'footer', 'aside', 'main', 'nav', 'dl', 'iframe', 'video',
	'audio', 'form', 'script', 'style', 'noscript', 'center', 'address', 'figcaption', 'object', 'embed'})
INLINE_PASSTHROUGH = frozenset({'span', 'u', 'mark', 'small', 'big', 'abbr', 'acronym', 'font', 'cite', 'label',
	'time', 'ins', 'q', 'dfn', 'var', 'samp', 'bdi', 'bdo', 'data', 'wbr', 'tt', 'sup', 'sub', 'center', 'figcaption',
	'summary', 'dt', 'dd', 'li', 'tbody', 'thead', 'tr', 'td', 'th', 'caption', 'section', 'nav', 'header', 'footer'})
DROP_TAGS = frozenset({'script', 'style', 'noscript', 'form', 'input', 'button', 'select', 'textarea', 'svg',
	'object', 'embed', 'audio', 'video', 'canvas', 'map', 'area'})
_WORD = re.compile(r'\w+')
_UUID_SUFFIX = re.compile(r'-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$')


# ---- the export ------------------------------------------------------------------------

@dataclass
class WxrAuthor:
	login: str
	email: str
	display_name: str
	first_name: str
	last_name: str
	nicename: str = ''

	@property
	def name(self):
		full = f'{self.first_name} {self.last_name}'.strip()
		return self.display_name or full or self.login


@dataclass
class WxrItem:
	id: int
	type: str
	status: str
	title: str
	slug: str
	link: str
	creator: str
	content: str
	excerpt: str
	date_gmt: datetime | None
	modified_gmt: datetime | None
	parent: int = 0
	categories: list = field(default_factory=list)  # [(nicename, name)] in export order
	tags: list = field(default_factory=list)
	meta: dict = field(default_factory=dict)  # key -> [values]
	attachment_url: str = ''

	@property
	def path(self):
		return urlparse(self.link).path if self.link else ''

	def meta_one(self, key, default=None):
		values = self.meta.get(key) or []
		return values[0] if values else default


@dataclass
class WxrSite:
	base_url: str
	authors: dict  # login -> WxrAuthor
	categories: dict  # nicename -> {'name', 'description', 'parent'}
	tags: dict  # nicename -> name
	posts: list
	pages: list
	attachments: list
	reusable_blocks: dict  # id -> content
	other: dict  # post type -> count


def _gmt(text):
	text = (text or '').strip()
	if not text or text.startswith('0000'):
		return None
	try:
		return datetime.strptime(text, '%Y-%m-%d %H:%M:%S')
	except ValueError:
		return None


def _int(text, default=0):
	try:
		return int((text or '').strip())
	except ValueError:
		return default


def parse_wxr(data):
	"""Read a WordPress eXtended RSS export (bytes or a path) into a WxrSite."""
	if isinstance(data, bytes) or (isinstance(data, str) and data.lstrip().startswith('<')):
		root = ET.fromstring(data)
	else:
		root = ET.parse(data).getroot()
	channel = root.find('channel')
	base = (channel.findtext('wp:base_site_url', namespaces=NS) or SITE).rstrip('/')
	authors = {}
	for a in channel.findall('wp:author', NS):
		login = a.findtext('wp:author_login', namespaces=NS) or ''
		authors[login] = WxrAuthor(
			login=login, email=(a.findtext('wp:author_email', namespaces=NS) or '').strip(),
			display_name=(a.findtext('wp:author_display_name', namespaces=NS) or '').strip(),
			first_name=(a.findtext('wp:author_first_name', namespaces=NS) or '').strip(),
			last_name=(a.findtext('wp:author_last_name', namespaces=NS) or '').strip())
	categories = {}
	for c in channel.findall('wp:category', NS):
		nicename = unquote(c.findtext('wp:category_nicename', namespaces=NS) or '')
		categories[nicename] = {
			'name': html_lib.unescape(c.findtext('wp:cat_name', namespaces=NS) or nicename).strip(),
			'description': (c.findtext('wp:category_description', namespaces=NS) or '').strip() or None,
			'parent': c.findtext('wp:category_parent', namespaces=NS) or None,
		}
	tags = {}
	for t in channel.findall('wp:tag', NS):
		nicename = unquote(t.findtext('wp:tag_slug', namespaces=NS) or '')
		tags[nicename] = html_lib.unescape(t.findtext('wp:tag_name', namespaces=NS) or nicename).strip()
	posts, pages, attachments, blocks, other = [], [], [], {}, {}
	for el in channel.findall('item'):
		meta = {}
		for m in el.findall('wp:postmeta', NS):
			meta.setdefault(m.findtext('wp:meta_key', namespaces=NS) or '', []).append(
				m.findtext('wp:meta_value', namespaces=NS) or '')
		cats, item_tags = [], []
		for c in el.findall('category'):
			pair = (unquote(c.get('nicename') or ''), html_lib.unescape(c.text or '').strip())
			(cats if c.get('domain') == 'category' else item_tags if c.get('domain') == 'post_tag' else []).append(pair)
		item = WxrItem(
			id=_int(el.findtext('wp:post_id', namespaces=NS)), type=el.findtext('wp:post_type', namespaces=NS) or '',
			status=el.findtext('wp:status', namespaces=NS) or '',
			title=html_lib.unescape(el.findtext('title') or '').strip(),
			slug=unquote(el.findtext('wp:post_name', namespaces=NS) or ''), link=(el.findtext('link') or '').strip(),
			creator=el.findtext('dc:creator', namespaces=NS) or '',
			content=el.findtext('content:encoded', namespaces=NS) or '',
			excerpt=el.findtext('excerpt:encoded', namespaces=NS) or '',
			date_gmt=_gmt(el.findtext('wp:post_date_gmt', namespaces=NS)),
			modified_gmt=_gmt(el.findtext('wp:post_modified_gmt', namespaces=NS)),
			parent=_int(el.findtext('wp:post_parent', namespaces=NS)), categories=cats, tags=item_tags, meta=meta,
			attachment_url=(el.findtext('wp:attachment_url', namespaces=NS) or '').strip())
		if item.type == 'post':
			posts.append(item)
		elif item.type == 'page':
			pages.append(item)
		elif item.type == 'attachment':
			attachments.append(item)
		elif item.type == 'wp_block':
			blocks[item.id] = item.content
		else:
			other[item.type] = other.get(item.type, 0) + 1
	return WxrSite(base_url=base, authors=authors, categories=categories, tags=tags, posts=posts, pages=pages,
		attachments=attachments, reusable_blocks=blocks, other=other)


def attachment_dimensions(item):
	"""(width, height, filesize) from _wp_attachment_metadata (PHP-serialised), best effort."""
	raw = item.meta_one('_wp_attachment_metadata', '') or ''
	head = raw.split('s:5:"sizes"', 1)[0]

	def num(key):
		m = re.search(r's:\d+:"' + key + r'";i:(\d+);', head)
		return int(m.group(1)) if m else None
	return num('width'), num('height'), num('filesize')


# ---- URLs ------------------------------------------------------------------------------

def is_wp_url(url):
	"""A URL on the old site (domain or raw IP), or a site-relative path."""
	url = (url or '').strip()
	if url.startswith('/') and not url.startswith('//'):
		return True
	host = (urlparse(url).hostname or '').lower()
	return host in WP_HOSTS


def canonical_upload_url(url):
	"""https://learn-sims.org/wp-content/uploads/... for any spelling of an upload URL (raw IP,
	http, www, relative), or None when it isn't one."""
	if not url:
		return None
	parsed = urlparse(url.strip())
	host = (parsed.hostname or '').lower()
	if host and host not in WP_HOSTS:
		return None
	path = unquote(parsed.path)
	if UPLOADS not in path:
		return None
	return SITE + path[path.index(UPLOADS):]


def original_upload_url(url):
	"""The original of a resized copy (name-300x169.png -> name.png)."""
	return DERIVATIVE.sub(r'\3', url) if url else url


def is_download_url(url):
	parsed = urlparse(url or '')
	host = (parsed.hostname or '').lower()
	if host in DOWNLOAD_HOSTS:
		return True
	return unquote(parsed.path).lower().endswith(FILE_EXTENSIONS)


def download_host_kind(url):
	host = (urlparse(url or '').hostname or '').lower()
	if 'dropbox' in host:
		return 'Dropbox'
	if host in ('drive.google.com', 'docs.google.com'):
		return 'Google Drive'
	return None


class LinkResolver:
	"""Where old URLs go. The importer subclasses this; the default leaves URLs alone.

	link(url) -> (new_url, problem or None)      a link target
	image(url, attachment_id) -> (src, problem)   an image source
	"""

	def link(self, url):
		return url, None

	def image(self, url, attachment_id=None):
		return url, None


# ---- Markdown escaping -----------------------------------------------------------------

_ESCAPE_RE = re.compile(r'([\\`*\[\]<])')


def escape_text(text, table=False):
	text = _ESCAPE_RE.sub(r'\\\1', text)
	text = re.sub(r'(?<![\w\\])_|_(?!\w)', r'\\_', text)  # intraword underscores are safe
	text = text.replace('~~', r'\~\~')
	text = re.sub(r'&(?=#?\w+;)', r'\\&', text)
	if table:
		text = text.replace('|', r'\|')
	return text


_LINE_START = re.compile(r'^(\s*)(#{1,6}(?=\s|$)|>|[-+*](?=\s|$)|\d{1,9}(?=[.)](?:\s|$))|:{2,}|=+\s*$|-{3,}\s*$|_{3,}\s*$)')


def escape_line_start(line):
	"""Stop a paragraph line from being read as a heading, list, quote, directive or rule."""
	m = _LINE_START.match(line)
	if not m:
		return line
	lead, token = m.group(1), m.group(2)
	if token[0].isdigit():
		return lead + token + '\\' + line[len(lead) + len(token):]
	return lead + '\\' + line[len(lead):]


def _code_span(text):
	text = re.sub(r'\s+', ' ', text)
	if not text.strip():
		return ''
	runs = [len(r) for r in re.findall(r'`+', text)]
	fence = '`' * (max(runs) + 1 if runs else 1)
	pad = ' ' if text.startswith('`') or text.endswith('`') or (text.startswith(' ') and text.endswith(' ')) else ''
	return f'{fence}{pad}{text}{pad}{fence}'


def _link_target(url, title=None):
	url = url.replace(' ', '%20')
	if '(' in url or ')' in url:
		url = url.replace('(', '%28').replace(')', '%29')
	if title:
		return f'{url} "{title.replace(chr(34), chr(39))}"'
	return url


def _label(text):
	"""Text for ::download[...] and ::embed[...] labels (one line, no brackets)."""
	return re.sub(r'\s+', ' ', text.replace('[', '(').replace(']', ')')).strip()


def _wrap(inner, marker):
	if not inner.strip():
		return inner
	lead = inner[:len(inner) - len(inner.lstrip())]
	trail = inner[len(inner.rstrip()):]
	return f'{lead}{marker}{inner.strip()}{marker}{trail}'


# ---- conversion ------------------------------------------------------------------------

@dataclass
class ConvertResult:
	markdown: str
	issues: list  # [(kind, detail)]
	headings: list  # [{'old_id': ... or None, 'text': ...}] in order
	images: int = 0
	missing_alt: int = 0
	downloads: list = field(default_factory=list)  # [(label, url, kind)]


def expand_reusable_blocks(content, blocks, depth=0):
	"""Inline <!-- wp:block {"ref":N} /--> from the export's reusable blocks."""
	if depth > 4:
		return content

	def swap(m):
		inner = blocks.get(int(m.group(1)), '')
		return expand_reusable_blocks(inner, blocks, depth + 1)
	return re.sub(r'<!--\s*wp:block\s+\{"ref":(\d+)\}\s*/-->', swap, content)


class Converter:
	def __init__(self, resolver=None):
		self.resolver = resolver or LinkResolver()
		self.issues = []
		self.headings = []
		self.images = 0
		self.missing_alt = 0
		self.downloads = []

	def issue(self, kind, detail=''):
		self.issues.append((kind, str(detail)[:300]))

	# -- blocks --

	def convert(self, html):
		soup = BeautifulSoup(html or '', 'html.parser')
		for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
			comment.extract()
		blocks = self.blocks(soup)
		markdown = '\n\n'.join(b for b in blocks if b.strip())
		markdown = re.sub(r'\n{3,}', '\n\n', markdown).strip() + '\n'
		return ConvertResult(markdown=markdown, issues=self.issues, headings=self.headings, images=self.images,
			missing_alt=self.missing_alt, downloads=self.downloads)

	def blocks(self, node):
		"""Markdown blocks for the children of node (inline runs become paragraphs)."""
		out, run = [], []
		last_list = {}

		def flush():
			if run:
				para = self.paragraph(run)
				if para:
					out.append(para)
				run.clear()

		for child in list(node.children):
			if isinstance(child, NavigableString):
				run.append(child)
				continue
			if not isinstance(child, Tag):
				continue
			name = child.name.lower()
			if name == 'br' and not ''.join(str(x) for x in run).strip():
				continue
			if name not in BLOCK_TAGS and not self._has_block_child(child):
				run.append(child)
				continue
			flush()
			made = self.block(child)
			if name in ('ul', 'ol') and made:
				# two lists in a row would merge in Markdown: alternate the marker
				previous = last_list.get(name)
				if previous is not None and previous == len(out) - 1:
					made = [self._alternate_marker(made[0], name)]
				last_list[name] = len(out) + len(made) - 1
			out.extend(m for m in made if m and m.strip())
		flush()
		return out

	@staticmethod
	def _has_block_child(tag):
		return any(isinstance(c, Tag) and c.name.lower() in BLOCK_TAGS - {'figcaption'} for c in tag.children) \
			and tag.name.lower() not in ('a', 'strong', 'b', 'em', 'i', 'code')

	@staticmethod
	def _alternate_marker(text, name):
		if name == 'ul':
			return re.sub(r'^(\s*)- ', r'\1* ', text, flags=re.M) if not text.startswith('*') else text
		return re.sub(r'^(\d+)\. ', r'\1) ', text, flags=re.M)

	def block(self, el):
		name = el.name.lower()
		classes = set(el.get('class') or [])
		if name in DROP_TAGS:
			self.issue(f'unconverted:{name}', str(el)[:120])
			return []
		if name == 'p':
			return [self.paragraph(list(el.children))]
		if re.fullmatch(r'h[1-6]', name):
			return self.heading(el)
		if name in ('ul', 'ol'):
			return [self.list_block(el)]
		if name == 'pre':
			return [self.code_block(el)]
		if name == 'blockquote':
			return [self.quote(el)]
		if name == 'table':
			return self.table(el, caption=None)
		if name == 'hr':
			return ['---']
		if name == 'iframe':
			return self.iframe(el)
		if name == 'details':
			return self.details(el)
		if name == 'figure':
			return self.figure(el)
		if name == 'figcaption':
			text = self.inline(el).strip()
			return [f'*{text}*'] if text else []
		if name == 'dl':
			return self.blocks(el)
		if name == 'div' or name in ('section', 'article', 'header', 'footer', 'aside', 'main', 'nav', 'center',
				'address'):
			if 'wp-block-spacer' in classes:
				return []
			if 'alert' in classes or any(c.startswith('alert-') for c in classes):
				return self.callout(el)
			if 'wp-block-buttons' in classes or 'wp-block-button' in classes:
				return self.buttons(el)
			if 'hcb_wrap' in classes:
				pre = el.find('pre')
				return [self.code_block(pre)] if pre else self.blocks(el)
			if 'wp-block-embed__wrapper' in classes:
				return self.embed_url(el.get_text(' ', strip=True), '')
			return self.blocks(el)
		self.issue(f'unconverted:{name}', str(el)[:120])
		return self.blocks(el)

	def paragraph(self, nodes):
		# a paragraph that only holds images (and line breaks): one figure per image
		meaningful = [n for n in nodes if not (isinstance(n, NavigableString) and not n.strip())
			and not (isinstance(n, Tag) and n.name == 'br')]
		if meaningful and all(isinstance(n, Tag) and self._is_image_only(n) for n in meaningful):
			figures = []
			for n in meaningful:
				for img in ([n] if n.name == 'img' else n.find_all('img')):
					link = n.get('href') if n.name == 'a' else None
					figures.append(self.figure_image(img, caption=None, link=link))
			return '\n\n'.join(f for f in figures if f)
		text = ''.join(self.inline(n) for n in nodes)
		return self._finish_paragraph(text)

	@staticmethod
	def _is_image_only(tag):
		if tag.name == 'img':
			return True
		if tag.name in ('a', 'span', 'strong', 'em') and tag.find('img') is not None:
			return not tag.get_text(strip=True)
		return False

	@staticmethod
	def _finish_paragraph(text):
		text = re.sub(r'[ \t]+', ' ', text)
		lines = [ln.strip() for ln in text.split('\n')]
		# drop hard breaks at the start and end, and empty lines (a <br><br>)
		while lines and lines[0] in ('', '\\'):
			lines.pop(0)
		while lines and lines[-1] in ('', '\\'):
			lines.pop()
		lines = [ln for ln in lines if ln not in ('', '\\')]
		if not lines:
			return ''
		if lines[-1].endswith('\\') and not lines[-1].endswith('\\\\'):
			lines[-1] = lines[-1][:-1].rstrip()
		return '\n'.join(escape_line_start(ln) for ln in lines)

	def heading(self, el):
		level = max(2, int(el.name[1]))  # the article title is the h1
		text = ''.join(self.inline(c, heading=True) for c in el.children)
		text = re.sub(r'\s+', ' ', text.replace('\\\n', ' ')).strip()
		plain = re.sub(r'\\(.)', r'\1', text).replace('**', '').strip()
		images = el.find_all('img')
		out = []
		if text:
			self.headings.append({'old_id': el.get('id'), 'text': plain})
			out.append('#' * level + ' ' + text)
		elif el.get('id'):
			self.issue('heading-without-text', el.get('id'))
		for img in images:
			out.append(self.figure_image(img, caption=None))
		return out

	def list_block(self, el, depth=0):
		ordered = el.name.lower() == 'ol'
		number = _int(el.get('start'), 1) if ordered else 0
		items, loose = [], False
		for li in el.find_all('li', recursive=False):
			marker = f'{number}. ' if ordered else '- '
			number += 1
			parts = self.blocks(li)
			if not parts:
				parts = ['']
			paragraphs = [p for p in parts if not re.match(r'^(\s*)([-*]|\d+[.)]) ', p)]
			if len(paragraphs) > 1:
				loose = True
			body = ('\n\n' if len(paragraphs) > 1 else '\n').join(parts)
			pad = ' ' * len(marker)
			lines = body.split('\n')
			text = marker + lines[0] + ''.join('\n' + (pad + ln if ln.strip() else '') for ln in lines[1:])
			items.append(text.rstrip())
		return ('\n\n' if loose else '\n').join(items)

	def code_block(self, pre):
		code = pre.find('code') or pre
		language = ''
		for source in (pre, code):
			for cls in source.get('class') or []:
				m = re.match(r'^(?:lang|language)-([\w+#-]+)$', cls)
				if m:
					language = m.group(1).lower()
			if source.get('data-lang'):
				language = source['data-lang'].strip().lower()
		language = CODE_LANGUAGES.get(language, language)
		content = code.get_text()
		content = content.replace('\r\n', '\n').strip('\n')
		runs = [len(r) for r in re.findall(r'^`{3,}', content, flags=re.M)]
		fence = '`' * max(3, (max(runs) + 1) if runs else 3)
		return f'{fence}{language}\n{content}\n{fence}'

	def quote(self, el):
		cite = el.find('cite')
		if cite is not None:
			cite = cite.extract()
		inner = self.blocks(el)
		if cite is not None and cite.get_text(strip=True):
			inner.append('— ' + self.inline(cite).strip())
		text = '\n\n'.join(inner)
		return '\n'.join(('> ' + ln) if ln.strip() else '>' for ln in text.split('\n'))

	def table(self, table, caption=None):
		rows = []
		for section in ('thead', 'tbody', 'tfoot', None):
			parents = table.find_all(section, recursive=False) if section else [table]
			for parent in parents:
				for tr in parent.find_all('tr', recursive=False):
					rows.append((section == 'thead', tr))
		if not rows:
			return []
		grid, header_flags, aligns = [], [], []
		for in_head, tr in rows:
			cells = []
			for cell in tr.find_all(['td', 'th'], recursive=False):
				span = _int(cell.get('colspan'), 1)
				if span > 1 or _int(cell.get('rowspan'), 1) > 1:
					self.issue('table-merged-cells', 'colspan/rowspan flattened')
				if cell.find(['ul', 'ol', 'pre', 'table']) is not None or len(cell.find_all('p')) > 1:
					self.issue('table-cell-flattened', cell.get_text(' ', strip=True)[:80])
				cells.append(self.cell(cell))
				cells.extend([''] * (span - 1))
			grid.append(cells)
			header_flags.append(in_head or (tr.find('td') is None and tr.find('th') is not None))
		width = max(len(r) for r in grid)
		grid = [r + [''] * (width - len(r)) for r in grid]
		first = rows[0][1]
		for cell in first.find_all(['td', 'th'], recursive=False):
			align = cell.get('data-align') or ''
			for cls in cell.get('class') or []:
				m = re.match(r'has-text-align-(left|center|right)', cls)
				if m:
					align = m.group(1)
			aligns.extend([align] * _int(cell.get('colspan'), 1))
		aligns = (aligns + [''] * width)[:width]
		if header_flags[0]:
			header, body = grid[0], grid[1:]
		else:
			header, body = [''] * width, grid
			self.issue('table-without-header', 'empty header row added')
		rule = [{'left': ':---', 'center': ':---:', 'right': '---:'}.get(a, '---') for a in aligns]
		lines = ['| ' + ' | '.join(header) + ' |', '| ' + ' | '.join(rule) + ' |']
		lines += ['| ' + ' | '.join(r) + ' |' for r in body]
		out = ['\n'.join(lines)]
		if caption:
			out.append(f'*{caption}*')
		return out

	def cell(self, cell):
		parts = []
		for child in cell.children:
			if isinstance(child, Tag) and child.name in ('ul', 'ol'):
				parts.append(' ' + '; '.join(self.inline(li, table=True).strip() for li in child.find_all('li')) + ' ')
			elif isinstance(child, Tag) and child.name in ('p', 'div', 'figure'):
				parts.append(' ' + self.inline(child, table=True).strip() + ' ')
			else:
				parts.append(self.inline(child, table=True))
		return re.sub(r'\s+', ' ', ''.join(parts)).strip()

	def iframe(self, el):
		src = el.get('src') or ''
		if match_embed(src):
			return [f'::embed[{_label(el.get("title") or "")}]({src})']
		self.issue('dropped-iframe', src)
		return [f'[{escape_text(el.get("title") or src)}]({_link_target(src)})'] if src else []

	def details(self, el):
		summary = el.find('summary')
		text = summary.get_text(' ', strip=True) if summary is not None else 'Details'
		if summary is not None:
			summary.extract()
		inner = '\n\n'.join(self.blocks(el))
		return [f':::details {_label(text)}\n{inner}\n:::']

	def figure(self, el):
		classes = set(el.get('class') or [])
		figcaption = el.find('figcaption')
		caption = re.sub(r'\s+', ' ', figcaption.get_text(' ', strip=True)) if figcaption is not None else ''
		if figcaption is not None:
			figcaption.extract()
		if 'wp-block-embed' in classes or el.find(class_='wp-block-embed__wrapper') is not None:
			wrapper = el.find(class_='wp-block-embed__wrapper')
			iframe = el.find('iframe')
			url = (wrapper.get_text(' ', strip=True) if wrapper is not None else '') or (iframe.get('src') if iframe else '')
			return self.embed_url(url, caption)
		table = el.find('table')
		if table is not None:
			return self.table(table, caption=escape_text(caption) if caption else None)
		images = el.find_all('img')
		if images and not el.get_text(strip=True):
			out = []
			for i, img in enumerate(images):
				link = img.parent.get('href') if img.parent is not None and img.parent.name == 'a' else None
				out.append(self.figure_image(img, caption=caption if i == len(images) - 1 else None, link=link))
			return out
		out = self.blocks(el)
		if caption:
			out.append(f'*{escape_text(caption)}*')
		return out

	def embed_url(self, url, caption):
		url = (url or '').strip()
		if not url:
			return []
		if match_embed(url):
			return [f'::embed[{_label(caption)}]({url})']
		self.issue('embed-not-allow-listed', url)
		return [f'[{escape_text(caption or url)}]({_link_target(url)})']

	def callout(self, el):
		classes = set(el.get('class') or [])
		label_el = el.find(class_='fw-bold') or el.find(['strong', 'b'])
		label = ''
		if label_el is not None and not label_el.find_previous_sibling(string=lambda s: s.strip()):
			label = label_el.get_text(' ', strip=True).rstrip(':').strip()
			label_el.extract()
			# the ": " that followed the label
			first = next((c for c in el.children if not (isinstance(c, NavigableString) and not c.strip())), None)
			if isinstance(first, NavigableString):
				first.replace_with(re.sub(r'^\s*[:\-–—]\s*', '', str(first)))
		kind = CALLOUT_WORDS.get(label.lower())
		if kind is None:
			kind = next((CALLOUT_CLASSES[c] for c in classes if c in CALLOUT_CLASSES), 'note')
		title = '' if label.lower() in CALLOUT_WORDS or not label else f' {_label(label)}'
		inner = '\n\n'.join(self.blocks(el)).strip()
		return [f':::{kind}{title}\n{inner}\n:::']

	def buttons(self, el):
		out = []
		for a in el.find_all('a'):
			label = _label(a.get_text(' ', strip=True)) or 'Download'
			href, problem = self.resolver.link(a.get('href') or '')
			if problem:
				self.issue(problem, a.get('href'))
			if not href:
				out.append(escape_text(label))
				continue
			kind = download_host_kind(href)
			if href.startswith('learn-media:') or is_download_url(href) or 'download' in label.lower():
				out.append(f'::download[{label}]({_link_target(href)})')
				self.downloads.append((label, href, kind or ('Portal file' if href.startswith('learn-media:') else 'link')))
			else:
				out.append(f'[{escape_text(label)}]({_link_target(href)})')
		return out

	def figure_image(self, img, caption=None, link=None):
		src = img.get('src') or img.get('data-src') or ''
		attachment_id = None
		for cls in img.get('class') or []:
			m = re.match(r'wp-image-(\d+)$', cls)
			if m:
				attachment_id = int(m.group(1))
		new_src, problem = self.resolver.image(src, attachment_id)
		if problem:
			self.issue(problem, src)
		alt = re.sub(r'\s+', ' ', img.get('alt') or '').strip()
		self.images += 1
		if not alt:
			self.missing_alt += 1
		title = f' "{caption.replace(chr(34), chr(39))}"' if caption else ''
		image = f'![{escape_text(alt)}]({_link_target(new_src)}{title})'
		if link:
			target, link_problem = self.resolver.link(link)
			same = target == new_src or canonical_upload_url(link) is not None
			if not same and target:
				if link_problem:
					self.issue(link_problem, link)
				return f'[{image}]({_link_target(target)})'
		return image

	# -- inline --

	def inline(self, node, heading=False, table=False):
		if isinstance(node, Comment):
			return ''
		if isinstance(node, NavigableString):
			text = re.sub(r'\s+', ' ', str(node))
			return escape_text(text, table=table)
		if not isinstance(node, Tag):
			return ''
		name = node.name.lower()

		def children():
			return ''.join(self.inline(c, heading=heading, table=table) for c in node.children)

		if name == 'br':
			return ' ' if heading or table else '\\\n'
		if name in ('strong', 'b'):
			return _wrap(children(), '**')
		if name in ('em', 'i'):
			return _wrap(children(), '*')
		if name in ('s', 'del', 'strike'):
			return _wrap(children(), '~~')
		if name == 'code':
			return _code_span(node.get_text())
		if name == 'kbd':
			keys = node.get_text().strip()
			if keys and re.fullmatch(r'[^\]|\n]{1,120}', keys):
				return f'[[kbd:{keys}]]'
			return _code_span(keys)
		if name == 'img':
			return '' if heading else self.inline_image(node)
		if name == 'a':
			return self.link(node, children, heading)
		if name in ('ul', 'ol', 'p', 'div', 'figure', 'blockquote', 'pre', 'table'):
			# block content where only inline fits (table cells, headings)
			return ' ' + children() + ' '
		if name in DROP_TAGS:
			self.issue(f'unconverted:{name}', str(node)[:120])
			return ''
		if name not in INLINE_PASSTHROUGH:
			self.issue(f'unconverted:{name}', str(node)[:120])
		return children()

	def inline_image(self, img):
		src = img.get('src') or ''
		attachment_id = None
		for cls in img.get('class') or []:
			m = re.match(r'wp-image-(\d+)$', cls)
			if m:
				attachment_id = int(m.group(1))
		new_src, problem = self.resolver.image(src, attachment_id)
		if problem:
			self.issue(problem, src)
		alt = re.sub(r'\s+', ' ', img.get('alt') or '').strip()
		self.images += 1
		if not alt:
			self.missing_alt += 1
		return f'![{escape_text(alt)}]({_link_target(new_src)})'

	def link(self, a, children, heading):
		href = (a.get('href') or '').strip()
		text = children()
		if heading:
			# links inside headings were anchor icons ("#", "¶") or self-links: keep words only
			return text if re.search(r'\w', text) else ''
		if not href or href.lower().startswith('javascript:'):
			return text
		target, problem = self.resolver.link(href)
		if problem:
			self.issue(problem, href)
		if not text.strip():
			return text
		if not target:
			return text
		kind = download_host_kind(target)
		if kind:
			self.downloads.append((a.get_text(' ', strip=True), target, kind))
		title = a.get('title')
		lead = text[:len(text) - len(text.lstrip())]
		trail = text[len(text.rstrip()):]
		return f'{lead}[{text.strip()}]({_link_target(target, title)}){trail}'


def convert_html(html, resolver=None, blocks=None):
	"""Gutenberg HTML -> ConvertResult (Markdown in the Learn dialect, plus what went wrong)."""
	if blocks:
		html = expand_reusable_blocks(html, blocks)
	return Converter(resolver).convert(html)


# ---- fidelity --------------------------------------------------------------------------

def html_metrics(html):
	"""Counts on WordPress HTML: words (same rule as the renderer), images, links, headings, code, tables."""
	soup = BeautifulSoup(html or '', 'html.parser')
	for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
		comment.extract()
	for tag in soup.find_all(['script', 'style']):
		tag.decompose()
	text = soup.get_text(' ')
	links = [a for a in soup.find_all('a', href=True) if a.get_text(strip=True) or a.find('img') is not None]
	return {
		'words': len(_WORD.findall(text)),
		'images': len(soup.find_all('img')),
		'links': len(links),
		'headings': len(soup.find_all(re.compile(r'^h[1-6]$'))),
		'code': len(soup.find_all('pre')),
		'tables': len(soup.find_all('table')),
	}


def rendered_metrics(stored_html):
	"""The same counts on rendered Learn HTML (words from the visible text, captions included,
	code-bar labels and heading anchors left out)."""
	soup = BeautifulSoup(stored_html or '', 'html.parser')
	visible = BeautifulSoup(stored_html or '', 'html.parser')
	for tag in visible.select('.learn-code__bar, .learn-anchor, sims-icon, sims-copy'):
		tag.decompose()
	word_count = len(_WORD.findall(visible.get_text(' ')))
	links = [a for a in soup.find_all('a', href=True) if 'learn-anchor' not in (a.get('class') or [])
		and not (a.get('href') or '').startswith('#fn')]
	return {
		'words': word_count,
		'images': len(soup.find_all('img')),
		'links': len(links),
		'headings': len(soup.find_all(re.compile(r'^h[1-6]$'))),
		'code': len(soup.find_all('pre')),
		'tables': len(soup.find_all('table')),
	}


def rendered_heading_ids(stored_html):
	"""[(id, text)] of every heading in rendered Learn HTML."""
	soup = BeautifulSoup(stored_html or '', 'html.parser')
	out = []
	for h in soup.find_all(re.compile(r'^h[1-6]$')):
		for a in h.find_all('a', class_='learn-anchor'):
			a.decompose()
		if h.get('id'):
			out.append((h['id'], re.sub(r'\s+', ' ', h.get_text(' ', strip=True)).strip()))
	return out


def anchor_map(old_headings, new_headings):
	"""{old WordPress heading id: new Learn heading id}, matched on heading text in order."""
	mapping, used = {}, set()
	for old in old_headings:
		if not old.get('old_id'):
			continue
		for new_id, text in new_headings:
			if new_id not in used and _norm(text) == _norm(old['text']):
				mapping[old['old_id']] = new_id
				used.add(new_id)
				break
	return mapping


def _norm(text):
	return re.sub(r'\W+', ' ', (text or '').lower()).strip()


def resolve_fragment(fragment, mapping, new_ids):
	"""A Learn heading id for an old #fragment, or None."""
	if not fragment:
		return None
	if fragment in mapping:
		return mapping[fragment]
	if fragment in new_ids:
		return fragment
	base = _UUID_SUFFIX.sub('', fragment)
	if base in new_ids:
		return base
	for old, new in mapping.items():
		if _UUID_SUFFIX.sub('', old) == base:
			return new
	slug = slugify(base, 60)
	for new in new_ids:
		if new == slug or new.startswith(slug + '-'):
			return new
	return None


def plain_excerpt(html_text, limit=300):
	text = BeautifulSoup(html_text or '', 'html.parser').get_text(' ', strip=True)
	text = re.sub(r'\s+', ' ', html_lib.unescape(text)).strip()
	if len(text) > limit:
		text = text[:limit].rsplit(' ', 1)[0].rstrip(',;:') + '…'
	return text or None


def word_count(text):
	return len(_WORD.findall(text or ''))
