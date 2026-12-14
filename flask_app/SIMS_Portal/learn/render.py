"""Markdown -> safe HTML for Learn articles. One renderer for the public page, the editor
preview, diffs, the importer's fidelity check and the search index.

    from SIMS_Portal.learn.render import render, finalize

    result = render(markdown, viewer=current_user)
    result.html          # Markup, ready for the page (Portal links resolved for this viewer)
    result.toc           # [{'level': 2, 'id': 'before-you-start', 'text': 'Before you start'}, ...]
    result.text          # plain text (search index, summaries)
    result.word_count, result.reading_minutes
    result.stored_html   # sanitised HTML with placeholders: cache this (LearnArticle.rendered_html)
    result.refs          # [('product', '12'), ('member', '3'), ...] Portal references found

    finalize(article.rendered_html, current_user)  # cached HTML -> Markup for one viewer

Pipeline (docs/v2/learn/02-editor.md section 5):

1. markdown-it-py, CommonMark with raw HTML OFF (anything that looks like HTML is shown as
   text), plus GFM tables and strikethrough, footnotes, task lists, and our extensions.
2. nh3 sanitises the result against SIMS_Portal.sanitize.LEARN_* allow-lists.
3. finalize() swaps the placeholder elements the renderer emitted for what nh3 must never
   accept from content: Portal links (resolved per viewer, plain text when the target is
   missing or hidden), click-to-load embed facades, icons and copy buttons.

Extensions (all inserted by the editor toolbar; see the Help drawer):

    :::note | :::tip | :::warning | :::caution [optional title]   callout
    :::details Summary text                                        collapsible
    :::steps  (wrapping a numbered list)                           big numbered steps
    [[member:12]] [[emergency:4]] [[product:99|the 3W template]]   Portal links
    [[badge:3]] [[article:some-slug]] [[kbd:Ctrl+Shift+P]]
    ::embed[Caption](https://youtu.be/...)  or an allow-listed URL alone on a line
    ::download[Label](learn-media:45)  ::download[Label](https://...)  ::download[product:12]
    ![Alt](learn-media:12 "Caption")   an image alone in a paragraph becomes a figure
    ```python title="clean.py"         Pygments-highlighted code (``output`` for program output)
"""
import hashlib
import html as html_lib
import math
import re
import unicodedata
from dataclasses import dataclass, field
from urllib.parse import urlparse

from markdown_it import MarkdownIt
from markdown_it.common.utils import escapeHtml
from markdown_it.token import Token
from markupsafe import Markup, escape
from mdit_py_plugins.container import container_plugin
from mdit_py_plugins.footnote import footnote_plugin
from mdit_py_plugins.tasklists import tasklists_plugin

from SIMS_Portal.sanitize import clean_learn_html

# bump when the output changes, so cached HTML is rebuilt (`flask learn rerender`)
RENDERER_VERSION = 1
WORDS_PER_MINUTE = 200

CALLOUTS = {'note': ('Note', 'info'), 'tip': ('Tip', 'checkc'), 'warning': ('Warning', 'alert'),
	'caution': ('Caution', 'alert')}
REF_KINDS = ('member', 'emergency', 'product', 'badge', 'article', 'kbd')
_NUMERIC_KINDS = ('member', 'emergency', 'product', 'badge')
_REF_RE = re.compile(r'\[\[([a-z]+):([^\]|\n]{1,120})(?:\|([^\]\n]{1,200}))?\]\]')
_DIRECTIVE_RE = re.compile(r'^::(embed|download)\[([^\]\n]*)\](?:\(([^()\s]+)\))?\s*$')
_MEDIA_RE = re.compile(r'^learn-media:(\d{1,9})$')
_SLUG_RE = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')
# ids the page layout already uses (or that would shadow footnotes): never give them to a heading
_RESERVED_IDS = {'main', 'content', 'top', 'feedback', 'toc', 'search'}
_RESERVED_ID_PREFIXES = ('app-', 'site-', 'ui-', 'fn', 'learn-')
ICONS = {'link', 'info', 'checkc', 'alert', 'file', 'download', 'copy', 'play', 'external', 'lock'}
CODE_LABELS = {'output': 'Output', 'console': 'Terminal', 'shell': 'Terminal', 'bash': 'Terminal', 'sh': 'Terminal',
	'zsh': 'Terminal', 'powershell': 'PowerShell', 'text': 'Text', 'plain': 'Text', '': 'Code'}


# ---- embeds: an allow-list of providers, each with a strict URL pattern ------------------

@dataclass(frozen=True)
class Provider:
	key: str
	name: str
	pattern: re.Pattern
	embed: str  # format string with {id}
	link: str
	kind: str = 'video'


EMBED_PROVIDERS = (
	Provider('youtube', 'YouTube', re.compile(
		r'^https?://(?:www\.|m\.)?(?:youtube\.com/(?:watch\?(?:[^#\s]*&)?v=|embed/|shorts/)|youtu\.be/)([\w-]{11})(?:[?&#][^\s]*)?$'),
		'https://www.youtube-nocookie.com/embed/{id}', 'https://www.youtube.com/watch?v={id}'),
	Provider('vimeo', 'Vimeo', re.compile(r'^https?://(?:www\.)?vimeo\.com/(\d{4,12})(?:[?#/][^\s]*)?$'),
		'https://player.vimeo.com/video/{id}?dnt=1', 'https://vimeo.com/{id}'),
	Provider('slides', 'Google Slides', re.compile(
		r'^https://docs\.google\.com/presentation/d/e/([\w-]{20,200})/(?:pub|embed)(?:[?#][^\s]*)?$'),
		'https://docs.google.com/presentation/d/e/{id}/embed', 'https://docs.google.com/presentation/d/e/{id}/pub',
		'slides'),
	Provider('powerbi', 'Power BI', re.compile(r'^https://app\.powerbi\.com/view\?r=([\w%=-]{10,600})$'),
		'https://app.powerbi.com/view?r={id}', 'https://app.powerbi.com/view?r={id}', 'dashboard'),
	Provider('storymaps', 'ArcGIS StoryMaps', re.compile(r'^https://storymaps\.arcgis\.com/stories/([0-9a-f]{32})/?$'),
		'https://storymaps.arcgis.com/stories/{id}', 'https://storymaps.arcgis.com/stories/{id}', 'story'),
	Provider('flourish', 'Flourish', re.compile(r'^https://public\.flourish\.studio/visualisation/(\d{3,12})/?$'),
		'https://flo.uri.sh/visualisation/{id}/embed', 'https://public.flourish.studio/visualisation/{id}/', 'chart'),
)
PROVIDERS_BY_KEY = {p.key: p for p in EMBED_PROVIDERS}
_EMBED_REF_RE = re.compile(r'^[\w%=-]{1,600}$')


def match_embed(url):
	"""(provider, id) for an allow-listed embed URL, else None."""
	url = (url or '').strip()
	for provider in EMBED_PROVIDERS:
		m = provider.pattern.match(url)
		if m:
			return provider, m.group(1)
	return None


# ---- helpers ---------------------------------------------------------------------------

def slugify(text, max_length=80):
	"""ASCII, lower case, hyphens: 'Créer une carte (QGIS)' -> 'creer-une-carte-qgis'."""
	text = unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode('ascii').lower()
	text = re.sub(r'[^a-z0-9]+', '-', text).strip('-')
	if len(text) > max_length:
		text = text[:max_length].rsplit('-', 1)[0] if '-' in text[:max_length] else text[:max_length]
	return text.strip('-')


def media_url(media_id, variant=None):
	"""Where a learn-media:<id> reference is served (the reader agent owns the route)."""
	return f'/learn/media/{int(media_id)}' + (f'/{variant}' if variant else '')


def _safe_href(url):
	"""A link target we accept from article text, normalised; None if it isn't one."""
	url = (url or '').strip()
	m = _MEDIA_RE.match(url)
	if m:
		return media_url(m.group(1))
	if url.startswith('#') or (url.startswith('/') and not url.startswith('//')):
		return url
	scheme = urlparse(url).scheme.lower()
	if scheme in ('http', 'https', 'mailto'):
		return url
	return None


def _attr(value):
	return escapeHtml(str(value))


def _icon(name):
	return f'<sims-icon data-name="{name}"></sims-icon>'


def _inline_text(token):
	"""Plain text of an inline token (headings, alt text)."""
	parts = []
	for child in token.children or ():
		if child.type in ('text', 'code_inline'):
			parts.append(child.content)
		elif child.type == 'sims_ref':
			parts.append(child.meta.get('label') or child.meta.get('target', ''))
		elif child.type in ('softbreak', 'hardbreak'):
			parts.append(' ')
		elif child.children:
			parts.append(_inline_text(child))
	return ''.join(parts)


# ---- markdown-it rules -----------------------------------------------------------------

def _ref_rule(state, silent):
	"""[[kind:target]] and [[kind:target|label]]."""
	if not state.src.startswith('[[', state.pos):
		return False
	m = _REF_RE.match(state.src, state.pos)
	if not m:
		return False
	kind, target, label = m.group(1), m.group(2).strip(), (m.group(3) or '').strip()
	if kind not in REF_KINDS:
		return False
	if kind in _NUMERIC_KINDS and not target.isdigit():
		return False
	if kind == 'article' and not _SLUG_RE.match(target):
		return False
	if not silent:
		token = state.push('sims_ref', '', 0)
		token.meta = {'kind': kind, 'target': target, 'label': label}
	state.pos = m.end()
	return True


def _directive_rule(state, start_line, end_line, silent):
	"""::embed[Caption](url) and ::download[Label](url) / ::download[product:12], one line each."""
	if state.sCount[start_line] - state.blkIndent >= 4:
		return False
	pos = state.bMarks[start_line] + state.tShift[start_line]
	line = state.src[pos:state.eMarks[start_line]]
	if not line.startswith('::') or line.startswith(':::'):
		return False
	m = _DIRECTIVE_RE.match(line)
	if not m:
		return False
	if silent:
		return True
	token = state.push('sims_' + m.group(1), '', 0)
	token.meta = {'label': m.group(2).strip(), 'url': (m.group(3) or '').strip()}
	token.map = [start_line, start_line + 1]
	state.line = start_line + 1
	return True


def _bare_embed_rule(state):
	"""An allow-listed embed URL alone in a paragraph becomes an embed."""
	tokens = state.tokens
	i = 0
	while i < len(tokens) - 2:
		if (tokens[i].type == 'paragraph_open' and tokens[i + 1].type == 'inline' and tokens[i + 2].type == 'paragraph_close'
				and not tokens[i].hidden and match_embed(tokens[i + 1].content)):
			token = Token('sims_embed', '', 0)
			token.meta = {'label': '', 'url': tokens[i + 1].content.strip()}
			token.level, token.map = tokens[i].level, tokens[i].map
			tokens[i:i + 3] = [token]
		i += 1


def _steps_rule(state):
	"""The numbered list directly inside :::steps gets the big-number style."""
	depth = []
	for token in state.tokens:
		if token.type == 'container_steps_open':
			depth.append(token.level)
		elif token.type == 'container_steps_close' and depth:
			depth.pop()
		elif token.type == 'ordered_list_open' and depth and token.level == depth[-1] + 1:
			token.attrJoin('class', 'learn-steps')


def _figure_and_heading_rule(state):
	"""Give headings stable, unique ids (and collect the TOC); turn lone images into figures."""
	env = state.env
	used = env.setdefault('ids', set())
	toc = env.setdefault('toc', [])
	tokens = state.tokens
	for i, token in enumerate(tokens):
		if token.type == 'heading_open':
			inline, close = tokens[i + 1], tokens[i + 2]
			text = _inline_text(inline).strip()
			base = slugify(text, 60) or 'section'
			if base in _RESERVED_IDS or base.startswith(_RESERVED_ID_PREFIXES):
				base = f'{base}-section'
			slug, n = base, 2
			while slug in used:
				slug, n = f'{base}-{n}', n + 1
			used.add(slug)
			token.attrSet('id', slug)
			close.meta = {'id': slug, 'text': text}
			level = int(token.tag[1])
			if level in (2, 3):
				toc.append({'level': level, 'id': slug, 'text': text})
		elif (token.type == 'paragraph_open' and not token.hidden and i + 2 < len(tokens)
				and tokens[i + 1].type == 'inline' and tokens[i + 2].type == 'paragraph_close'):
			children = [c for c in tokens[i + 1].children or () if not (c.type == 'text' and not c.content.strip())]
			if len(children) == 1 and children[0].type == 'image':
				caption = children[0].attrGet('title') or ''
				token.meta = {'figure': True}
				tokens[i + 2].meta = {'figure': True, 'caption': caption}
				children[0].meta = {'in_figure': True}


# ---- render rules (self is the renderer; they return HTML strings) ----------------------

def _render_heading_close(self, tokens, idx, options, env):
	token = tokens[idx]
	meta = token.meta or {}
	if token.tag in ('h2', 'h3', 'h4') and meta.get('id'):
		label = _attr('Link to section: ' + meta['text'])
		return (f'<a class="learn-anchor" href="#{_attr(meta["id"])}" aria-label="{label}">{_icon("link")}</a>'
			f'</{token.tag}>\n')
	return f'</{token.tag}>\n'


def _render_paragraph_open(self, tokens, idx, options, env):
	if (tokens[idx].meta or {}).get('figure'):
		return '<figure class="learn-fig">'
	return self.renderToken(tokens, idx, options, env)


def _render_paragraph_close(self, tokens, idx, options, env):
	meta = tokens[idx].meta or {}
	if meta.get('figure'):
		caption = f'<figcaption>{escapeHtml(meta["caption"])}</figcaption>' if meta.get('caption') else ''
		return f'{caption}</figure>\n'
	return self.renderToken(tokens, idx, options, env)


def _render_image(self, tokens, idx, options, env):
	token = tokens[idx]
	src = _safe_href(token.attrGet('src'))
	alt = escapeHtml(self.renderInlineAsText(token.children or [], options, env))
	if not src or src.startswith(('#', 'mailto:')):
		return alt
	title = token.attrGet('title')
	title_attr = '' if (token.meta or {}).get('in_figure') or not title else f' title="{_attr(title)}"'
	env.setdefault('media', []).extend(int(m) for m in re.findall(r'^/learn/media/(\d+)', src))
	return f'<img src="{_attr(src)}" alt="{alt}" loading="lazy"{title_attr}>'


def _render_link_open(self, tokens, idx, options, env):
	token = tokens[idx]
	href = _safe_href(token.attrGet('href'))
	if href is None:
		token.attrs.pop('href', None)
	else:
		token.attrSet('href', href)
	return self.renderToken(tokens, idx, options, env)


def _code_block(content, info):
	from pygments import highlight
	from pygments.formatters import HtmlFormatter
	from pygments.lexers import get_lexer_by_name
	from pygments.util import ClassNotFound

	parts = (info or '').strip().split(None, 1)
	lang = parts[0].lower() if parts else ''
	title = ''
	if len(parts) > 1:
		m = re.search(r'(?:title|file)=(?:"([^"]*)"|(\S+))', parts[1])
		title = (m.group(1) or m.group(2)) if m else ''
	output = lang == 'output'
	try:
		lexer = get_lexer_by_name(lang) if lang and not output else None
	except ClassNotFound:
		lexer = None
	label = CODE_LABELS.get(lang) or (lexer.name if lexer else lang.capitalize())
	if lexer is not None and lang not in ('text', 'plain'):
		body = highlight(content, lexer, HtmlFormatter(nowrap=True, classprefix=''))
	else:
		body = escapeHtml(content)
	file_html = f'<span class="learn-code__file">{escapeHtml(title)}</span>' if title else ''
	copy = '' if output else '<sims-copy></sims-copy>'
	aria = _attr(f'{label} code' + (f', {title}' if title else '')) if not output else 'Output'
	return (f'<div class="learn-code{" learn-code--output" if output else ""}">'
		f'<div class="learn-code__bar"><span class="learn-code__lang">{escapeHtml(label)}</span>{file_html}{copy}</div>'
		f'<pre tabindex="0" aria-label="{aria}"><code>{body.rstrip(chr(10))}</code></pre></div>\n')


def _render_fence(self, tokens, idx, options, env):
	token = tokens[idx]
	return _code_block(token.content, token.info)


def _render_code_block(self, tokens, idx, options, env):
	return _code_block(tokens[idx].content, '')


def _render_table_open(self, tokens, idx, options, env):
	return '<div class="learn-table" role="region" tabindex="0"><table>\n'


def _render_table_close(self, tokens, idx, options, env):
	return '</table></div>\n'


def _render_cell_open(self, tokens, idx, options, env):
	"""GFM column alignment as align= (the sanitiser drops style attributes)."""
	token = tokens[idx]
	style = token.attrGet('style') or ''
	token.attrs.pop('style', None)
	m = re.search(r'text-align:\s*(left|center|right)', style)
	if m:
		token.attrSet('align', m.group(1))
	return self.renderToken(tokens, idx, options, env)


def _render_ref(self, tokens, idx, options, env):
	meta = tokens[idx].meta
	kind, target, label = meta['kind'], meta['target'], meta['label']
	if kind == 'kbd':
		keys = [k.strip() for k in target.split('+') if k.strip()]
		return '+'.join(f'<kbd>{escapeHtml(k)}</kbd>' for k in keys)
	env.setdefault('refs', []).append((kind, target))
	return f'<sims-ref data-kind="{kind}" data-target="{_attr(target)}">{escapeHtml(label)}</sims-ref>'


def _render_embed(self, tokens, idx, options, env):
	meta = tokens[idx].meta
	label, url = meta['label'], meta['url']
	found = match_embed(url)
	if found:
		provider, ref = found
		env.setdefault('embeds', []).append((provider.key, ref))
		return f'<sims-embed data-provider="{provider.key}" data-ref="{_attr(ref)}">{escapeHtml(label)}</sims-embed>\n'
	href = _safe_href(url)
	if not href:
		return f'<p>{escapeHtml(label or url)}</p>\n'
	return f'<p class="learn-link-card"><a href="{_attr(href)}">{escapeHtml(label or url)}</a></p>\n'


def _render_download(self, tokens, idx, options, env):
	meta = tokens[idx].meta
	label, url = meta['label'], meta['url']
	m = re.match(r'^product:(\d{1,9})$', label)
	if m and not url:
		env.setdefault('refs', []).append(('product', m.group(1)))
		return f'<sims-ref data-kind="product" data-target="{m.group(1)}" data-display="download"></sims-ref>\n'
	href = _safe_href(url)
	if not href or href.startswith(('#', 'mailto:')):
		return f'<p>{escapeHtml(label or url)}</p>\n'
	media = _MEDIA_RE.match(url)
	if media:
		env.setdefault('media', []).append(int(media.group(1)))
	name = label or href.rsplit('/', 1)[-1]
	where = 'File' if media or href.startswith('/') else (urlparse(href).hostname or '')
	return (f'<div class="learn-file"><span class="learn-file__ic" aria-hidden="true">{_icon("file")}</span>'
		f'<span><span class="learn-file__name">{escapeHtml(name)}</span><br><span class="learn-file__meta">'
		f'{escapeHtml(where)}</span></span><a class="ui-btn ui-btn--secondary ui-btn--sm" href="{_attr(href)}"'
		f'{" download" if media else ""}>{_icon("download")}Download<span class="sr-only"> {escapeHtml(name)}</span></a></div>\n')


def _callout_renderer(kind):
	word, icon = CALLOUTS[kind]

	def render(self, tokens, idx, options, env):
		token = tokens[idx]
		if token.nesting == -1:
			return '</div></aside>\n'
		title = token.info.strip()[len(kind):].strip() or word
		return (f'<aside class="learn-callout learn-callout--{kind}" role="note">{_icon(icon)}'
			f'<div class="learn-callout__body"><p class="learn-callout__title">{escapeHtml(title)}</p>\n')
	return render


def _render_details(self, tokens, idx, options, env):
	token = tokens[idx]
	if token.nesting == -1:
		return '</details>\n'
	summary = token.info.strip()[len('details'):].strip() or 'Details'
	return f'<details class="learn-details"><summary>{escapeHtml(summary)}</summary>\n'


def _render_steps(self, tokens, idx, options, env):
	return ''


def _build_parser():
	md = (MarkdownIt('commonmark', {'html': False, 'typographer': False})
		.enable(['table', 'strikethrough'])
		.use(footnote_plugin)
		.use(tasklists_plugin, label=True))
	for kind in CALLOUTS:
		md.use(container_plugin, kind, render=_callout_renderer(kind))
	md.use(container_plugin, 'details', render=_render_details)
	md.use(container_plugin, 'steps', render=_render_steps)
	md.inline.ruler.before('link', 'sims_ref', _ref_rule)
	md.block.ruler.before('paragraph', 'sims_directive', _directive_rule, {'alt': ['paragraph']})
	md.core.ruler.after('block', 'sims_bare_embed', _bare_embed_rule)
	md.core.ruler.after('sims_bare_embed', 'sims_steps', _steps_rule)
	md.core.ruler.after('inline', 'sims_figures_headings', _figure_and_heading_rule)
	for name, fn in (('heading_close', _render_heading_close), ('paragraph_open', _render_paragraph_open),
			('paragraph_close', _render_paragraph_close), ('image', _render_image), ('link_open', _render_link_open),
			('fence', _render_fence), ('code_block', _render_code_block), ('table_open', _render_table_open),
			('table_close', _render_table_close), ('th_open', _render_cell_open), ('td_open', _render_cell_open),
			('sims_ref', _render_ref), ('sims_embed', _render_embed),
			('sims_download', _render_download)):
		md.add_render_rule(name, fn)
	return md


_PARSER = None


def parser():
	global _PARSER
	if _PARSER is None:
		_PARSER = _build_parser()
	return _PARSER


# ---- plain text ------------------------------------------------------------------------

def _plain_text(tokens):
	parts = []
	for token in tokens:
		if token.type == 'inline':
			parts.append(_inline_text(token))
		elif token.type in ('fence', 'code_block'):
			parts.append(token.content)
		elif token.type in ('sims_embed', 'sims_download'):
			parts.append(token.meta.get('label', ''))
	return re.sub(r'\s+', ' ', ' '.join(p for p in parts if p)).strip()


def reading_minutes(word_count):
	return max(1, math.ceil((word_count or 0) / WORDS_PER_MINUTE))


# ---- the API ---------------------------------------------------------------------------

@dataclass
class RenderResult:
	stored_html: str
	toc: list
	text: str
	word_count: int
	reading_minutes: int
	refs: list = field(default_factory=list)
	embeds: list = field(default_factory=list)
	media_ids: list = field(default_factory=list)
	html: Markup = Markup('')


def render(markdown, viewer=None, resolve=True):
	"""Render article Markdown. With resolve (the default), ``html`` is finalised for
	``viewer`` (None = a visitor); ``stored_html`` is always the viewer-independent cache."""
	env = {}
	md = parser()
	tokens = md.parse(markdown or '', env)
	raw = md.renderer.render(tokens, md.options, env)
	stored = clean_learn_html(raw)
	text = _plain_text(tokens)
	words = len(re.findall(r'\w+', text))
	result = RenderResult(
		stored_html=stored, toc=env.get('toc', []), text=text, word_count=words, reading_minutes=reading_minutes(words),
		refs=list(dict.fromkeys(env.get('refs', []))), embeds=list(dict.fromkeys(env.get('embeds', []))),
		media_ids=list(dict.fromkeys(env.get('media', []))),
	)
	result.html = finalize(stored, viewer) if resolve else Markup(stored)
	return result


def body_sha256(markdown):
	return hashlib.sha256((markdown or '').encode('utf-8')).hexdigest()


# ---- finalize: placeholders -> markup, per viewer --------------------------------------

_PLACEHOLDER_RE = re.compile(r'<(sims-ref|sims-embed)\b([^>]*)>(.*?)</\1>|<sims-icon\b([^>]*)></sims-icon>|<sims-copy></sims-copy>', re.S)
_ATTR_RE = re.compile(r'([\w-]+)="([^"]*)"')


def _attrs(text):
	return {k: html_lib.unescape(v) for k, v in _ATTR_RE.findall(text or '')}


def icon_svg(name):
	if name not in ICONS:
		return ''
	return f'<svg class="ui-icon" aria-hidden="true" focusable="false"><use href="#i-{name}"/></svg>'


def _copy_button():
	# hidden until the reader's script wires it up (a dead button helps nobody without JS)
	return (f'<button class="ui-btn ui-btn--ghost ui-btn--sm learn-code__copy" type="button" data-copy hidden>'
		f'{icon_svg("copy")}<span>Copy</span></button>')


def _embed_html(attrs, inner):
	provider = PROVIDERS_BY_KEY.get(attrs.get('data-provider'))
	ref = attrs.get('data-ref', '')
	if provider is None or not _EMBED_REF_RE.match(ref):
		return inner
	embed_src, link = provider.embed.format(id=ref), provider.link.format(id=ref)
	caption_text = html_lib.unescape(re.sub(r'<[^>]+>', '', inner)).strip()
	title = caption_text or f'{provider.name} {provider.kind}'
	action = 'Play video' if provider.kind == 'video' else 'Load'
	caption = f'<span><b>{inner}</b></span> ' if inner.strip() else ''
	return (f'<figure class="learn-video learn-embed-frame" data-embed-src="{escape(embed_src)}" '
		f'data-embed-title="{escape(title)}" data-embed-provider="{provider.key}">'
		f'<a class="learn-video__facade" href="{escape(link)}" data-embed-facade>'
		f'<span class="learn-video__play" aria-hidden="true">{icon_svg("play")}</span>'
		f'<span class="sr-only">{escape(action)}: {escape(title)} (loads from {escape(provider.name)})</span></a>'
		f'<figcaption>{caption}<span class="u-subtle">Loads from {escape(provider.name)} only when you press play.'
		f'</span></figcaption></figure>')


def finalize(stored_html, viewer=None):
	"""Swap the placeholders in sanitised, cached HTML for this viewer's markup."""
	if not stored_html:
		return Markup('')
	from SIMS_Portal.learn import refs as refs_mod

	matches = list(_PLACEHOLDER_RE.finditer(stored_html))
	wanted = [(a.get('data-kind'), a.get('data-target')) for m in matches if m.group(1) == 'sims-ref'
		for a in [_attrs(m.group(2))]]
	resolved = refs_mod.resolve(wanted, viewer) if wanted else {}

	def swap(m):
		if m.group(0) == '<sims-copy></sims-copy>':
			return _copy_button()
		if m.group(4) is not None:
			return icon_svg(_attrs(m.group(4)).get('data-name'))
		attrs, inner = _attrs(m.group(2)), m.group(3)
		if m.group(1) == 'sims-embed':
			return _embed_html(attrs, inner)
		key = (attrs.get('data-kind'), attrs.get('data-target'))
		return refs_mod.ref_html(resolved.get(key), key[0], inner, attrs.get('data-display'))

	return Markup(_PLACEHOLDER_RE.sub(swap, stored_html))
