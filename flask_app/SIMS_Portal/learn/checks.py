"""Publishing checks (docs/v2/learn/02-editor.md section 3.6): the meta-guide's checklist made
automatic. Shown live in the editor (refreshed with the preview) and again before publishing.

    result = run_checks(markdown, title=..., summary=..., article=article, viewer=current_user)
    result.items      # [Check(key, level, ok, title, detail, line), ...]
    result.blockers   # failed checks that stop publishing
    result.warnings   # failed warnings

Levels: 'blocker' (publishing is refused until fixed), 'warning' (worth fixing), 'info'.
"""
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

from SIMS_Portal.learn import render as renderer

SUMMARY_MIN, SUMMARY_MAX = 50, 300
TITLE_MAX = 90
_PRIVATE_SHARE_HOSTS = ('drive.google.com', 'docs.google.com', 'dropbox.com', 'www.dropbox.com', 'onedrive.live.com',
	'1drv.ms', 'sharepoint.com')
_EMBED_LINE_RE = re.compile(r'^\s{0,3}::embed\[[^\]\n]*\]\(([^()\s]+)\)\s*$', re.M)


@dataclass
class Check:
	key: str
	level: str  # blocker | warning | info
	ok: bool
	title: str
	detail: str = ''
	line: int = None  # 1-based line in the Markdown, when it points at one


@dataclass
class CheckResult:
	items: list = field(default_factory=list)

	@property
	def blockers(self):
		return [c for c in self.items if c.level == 'blocker' and not c.ok]

	@property
	def warnings(self):
		return [c for c in self.items if c.level == 'warning' and not c.ok]

	@property
	def to_fix(self):
		return len(self.blockers) + len(self.warnings)

	def add(self, *args, **kwargs):
		self.items.append(Check(*args, **kwargs))


def _walk(tokens):
	"""Every token, children included, with the source line of its block (1-based)."""
	line = None
	for token in tokens:
		if token.map:
			line = token.map[0] + 1
		yield token, line
		for child in token.children or ():
			yield child, line


def _plural(n, one, many=None):
	return f'{n} {one if n == 1 else (many or one + "s")}'


def _summary_check(result, summary):
	n = len((summary or '').strip())
	if n == 0:
		result.add('summary', 'blocker', False, 'No summary', 'One or two sentences, shown in search, lists and link previews.')
	elif n < SUMMARY_MIN:
		result.add('summary', 'blocker', False, 'Summary is too short', f'{n} characters; aim for {SUMMARY_MIN} to {SUMMARY_MAX}.')
	elif n > SUMMARY_MAX:
		result.add('summary', 'blocker', False, 'Summary is too long', f'{n} characters; keep it under {SUMMARY_MAX}.')
	else:
		result.add('summary', 'blocker', True, 'Summary present', f'{n} characters')


def _title_check(result, title, slug, article):
	from SIMS_Portal.learn import service
	title = (title or '').strip()
	if not title:
		result.add('title', 'blocker', False, 'No title')
	elif len(title) > TITLE_MAX:
		result.add('title', 'blocker', False, 'Title is too long', f'{len(title)} characters; keep it under {TITLE_MAX}.')
	else:
		result.add('title', 'blocker', True, 'Title set', f'{len(title)} characters')
	if slug is not None:
		taken = service._slug_taken(slug, exclude_id=getattr(article, 'id', None))
		if not service.is_valid_slug(slug) or taken:
			result.add('slug', 'blocker', False, 'The URL is not available', f'/learn/{slug}')


def _heading_check(result, tokens, word_count):
	levels, problems = [], []
	for token, line in _walk(tokens):
		if token.type == 'heading_open':
			level = int(token.tag[1])
			if level == 1:
				problems.append((line, 'An H1 heading in the body (the title is the H1): use ## instead'))
			elif levels and level > levels[-1] + 1:
				problems.append((line, f'Heading level skipped (H{levels[-1]} to H{level})'))
			elif not levels and level > 2:
				problems.append((line, f'The first heading is H{level}: start sections with ##'))
			levels.append(level)
	h2 = sum(1 for level in levels if level == 2)
	if problems:
		line, text = problems[0]
		more = f' (and {_plural(len(problems) - 1, "more")})' if len(problems) > 1 else ''
		result.add('headings', 'warning', False, 'Headings out of order', f'Line {line}: {text}{more}', line=line)
	elif word_count > 400 and h2 == 0:
		result.add('headings', 'warning', False, 'No sections', 'Over 400 words: split it with ## headings (they make the table of contents).')
	else:
		detail = f'{_plural(h2, "section")}, no skipped levels' if levels else 'No headings'
		result.add('headings', 'warning', True, 'Headings in order', detail)


def _image_checks(result, tokens):
	missing, hotlinked = [], []
	for token, line in _walk(tokens):
		if token.type != 'image':
			continue
		alt = ''.join(c.content for c in token.children or () if c.type in ('text', 'code_inline')).strip()
		src = (token.attrGet('src') or '').strip()
		if not alt:
			missing.append((line, token.attrGet('title') or src))
		if src.lower().startswith(('http://', 'https://')):
			hotlinked.append((line, urlparse(src).hostname or src))
	if missing:
		line, what = missing[0]
		result.add('alt', 'blocker', False, f'{_plural(len(missing), "image")} without alt text',
			f'Line {line}: {what}. Describe each image for someone who can\'t see it.', line=line)
	else:
		result.add('alt', 'blocker', True, 'Every image has alt text')
	if hotlinked:
		line, host = hotlinked[0]
		result.add('hotlink', 'warning', False, f'{_plural(len(hotlinked), "image")} from another site',
			f'Line {line}: {host}. Upload it instead, so it doesn\'t break or track readers.', line=line)


def _embed_check(result, markdown, embeds):
	bad = [url for url in _EMBED_LINE_RE.findall(markdown or '') if not renderer.match_embed(url)]
	if bad:
		host = urlparse(bad[0]).hostname or bad[0]
		result.add('embeds', 'blocker', False, 'Embed not on the allow-list',
			f'{host} can\'t be embedded (YouTube, Vimeo, Google Slides, Power BI, ArcGIS, Flourish can). Link to it instead.')
	elif embeds:
		result.add('embeds', 'blocker', True, 'Embeds allowed', ', '.join(sorted({renderer.PROVIDERS_BY_KEY[k].name for k, _ in embeds})))


def _ref_checks(result, refs, visibility, viewer):
	"""[[ ]] links that point nowhere, and members-only targets in a public article."""
	from SIMS_Portal.learn import refs as refs_mod
	wanted = [r for r in refs if r[0] != 'kbd']
	if not wanted:
		return
	as_member = refs_mod.resolve(wanted, viewer)
	broken = [r for r in wanted if r not in as_member]
	if broken:
		kind, target = broken[0]
		result.add('refs', 'warning', False, f'{_plural(len(broken), "Portal link")} not found',
			f'[[{kind}:{target}]] doesn\'t exist or you can\'t see it; readers see plain text.')
	else:
		result.add('refs', 'warning', True, 'Portal links resolve', _plural(len(wanted), 'link'))
	if visibility == 'public':
		as_visitor = refs_mod.resolve(wanted, None)
		hidden = [r for r in wanted if r in as_member and r not in as_visitor]
		if hidden:
			kind, target = hidden[0]
			title = as_member[hidden[0]]['title']
			result.add('members_refs', 'warning', False, 'Members-only link in a public article',
				f'Visitors see "{title}" ([[{kind}:{target}]]) as plain text.')


def _external_link_check(result, tokens):
	for token, line in _walk(tokens):
		if token.type == 'link_open':
			host = (urlparse(token.attrGet('href') or '').hostname or '').lower()
			if host and any(host == h or host.endswith('.' + h) for h in _PRIVATE_SHARE_HOSTS):
				result.add('shares', 'warning', False, 'Link to a shared drive',
					f'Line {line}: {host}. Check it is shared with readers, or point to the library instead.', line=line)
				return


def _taxonomy_check(result, article, category_id, tag_count):
	if category_id is None and article is not None:
		category_id = article.category_id
	if not category_id:
		result.add('taxonomy', 'blocker', False, 'No topic', 'Choose a topic in Details.')
	elif not tag_count:
		result.add('taxonomy', 'blocker', False, 'No tags', 'Add at least one tag in Details.')
	else:
		result.add('taxonomy', 'blocker', True, 'Topic and tags set')


def run_checks(markdown, title=None, summary=None, article=None, viewer=None, slug=None, category_id=None,
		tag_count=None, visibility=None):
	"""Check an article's text and details. Values left as None come from ``article``."""
	md = renderer.parser()
	env = {}
	tokens = md.parse(markdown or '', env)
	md.renderer.render(tokens, md.options, env)  # fills env['refs']
	text = renderer._plain_text(tokens)
	words = len(re.findall(r'\w+', text))
	if article is not None:
		title = article.title if title is None else title
		summary = article.summary if summary is None else summary
		visibility = visibility or article.visibility
		tag_count = len(article.tags) if tag_count is None else tag_count
	result = CheckResult()
	_title_check(result, title, slug, article)
	_summary_check(result, summary)
	_heading_check(result, tokens, words)
	_image_checks(result, tokens)
	_embed_check(result, markdown, env.get('embeds', []))
	_ref_checks(result, list(dict.fromkeys(env.get('refs', []))), visibility or 'public', viewer)
	_external_link_check(result, tokens)
	_taxonomy_check(result, article, category_id, tag_count)
	result.add('length', 'info', True, f'{words:,} words', f'About {renderer.reading_minutes(words)} min read')
	return result
