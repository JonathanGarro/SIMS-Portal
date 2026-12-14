"""Diffs between two revisions (docs/v2/learn/02-editor.md section 3.4): the Markdown, line by
line with the changed words marked, plus title, summary and details (topic, tags...).

    d = diff_revisions(old, new)
    d.rows      # [Row('hunk'|'ctx'|'add'|'del', old_no, new_no, html), ...]
    d.added, d.removed, d.fields   # counts and [(label, old, new)] for changed details

Every piece of text is HTML-escaped here; the template prints row.html as is.
"""
import difflib
import re
from dataclasses import dataclass, field

from markupsafe import Markup, escape

CONTEXT_LINES = 3
_WORD_RE = re.compile(r'\s+|\w+|[^\w\s]')


@dataclass
class Row:
	kind: str
	old_no: int = None
	new_no: int = None
	html: Markup = Markup('')


@dataclass
class Diff:
	rows: list = field(default_factory=list)
	added: int = 0
	removed: int = 0
	fields: list = field(default_factory=list)

	@property
	def same(self):
		return not self.rows and not self.fields


def _words(line):
	return _WORD_RE.findall(line)


def _marked(a, b):
	"""(old line, new line) as HTML with the changed words in <del>/<ins>."""
	wa, wb = _words(a), _words(b)
	old, new = [], []
	for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, wa, wb, autojunk=False).get_opcodes():
		x, y = ''.join(wa[i1:i2]), ''.join(wb[j1:j2])
		if tag == 'equal':
			old.append(escape(x))
			new.append(escape(y))
			continue
		if x:
			old.append(Markup('<del>{}</del>').format(x))
		if y:
			new.append(Markup('<ins>{}</ins>').format(y))
	return Markup('').join(old), Markup('').join(new)


def _heading_for(lines, index):
	"""The nearest Markdown heading above a line, for the hunk label."""
	for line in reversed(lines[:index + 1]):
		m = re.match(r'^\s{0,3}#{1,6}\s+(.+?)\s*#*$', line)
		if m:
			return m.group(1)
	return None


def text_diff(old, new, context=CONTEXT_LINES):
	a, b = (old or '').split('\n'), (new or '').split('\n')
	diff = Diff()
	if (old or '') == (new or ''):
		return diff
	matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
	for group in matcher.get_grouped_opcodes(context):
		first = group[0]
		label = _heading_for(b, first[3]) or _heading_for(a, first[1])
		hunk = f'@@ line {first[3] + 1}' + (f': {label}' if label else '') + ' @@'
		diff.rows.append(Row('hunk', html=escape(hunk)))
		for tag, i1, i2, j1, j2 in group:
			if tag == 'equal':
				for k in range(i2 - i1):
					diff.rows.append(Row('ctx', i1 + k + 1, j1 + k + 1, escape(a[i1 + k])))
				continue
			olds, news = a[i1:i2], b[j1:j2]
			pairs = min(len(olds), len(news)) if tag == 'replace' else 0
			marked = [_marked(olds[k], news[k]) for k in range(pairs)]
			for k, line in enumerate(olds):
				diff.rows.append(Row('del', i1 + k + 1, None, marked[k][0] if k < pairs else Markup('<del>{}</del>').format(line)))
			for k, line in enumerate(news):
				diff.rows.append(Row('add', None, j1 + k + 1, marked[k][1] if k < pairs else Markup('<ins>{}</ins>').format(line)))
			diff.removed += len(olds)
			diff.added += len(news)
	return diff


_META_LABELS = (('slug', 'URL'), ('category', 'Topic'), ('visibility', 'Visibility'), ('article_type', 'Type'))


def _meta_fields(old_meta, new_meta, category_names):
	fields = []
	old_meta, new_meta = old_meta or {}, new_meta or {}
	for key, label in _META_LABELS:
		src = 'category_id' if key == 'category' else key
		x, y = old_meta.get(src), new_meta.get(src)
		if x != y:
			if key == 'category':
				x, y = category_names.get(x, x or 'none'), category_names.get(y, y or 'none')
			fields.append((label, x, y))
	old_tags, new_tags = set(old_meta.get('tags') or []), set(new_meta.get('tags') or [])
	if old_tags != new_tags:
		change = ' '.join([f'+{t}' for t in sorted(new_tags - old_tags)] + [f'−{t}' for t in sorted(old_tags - new_tags)])
		fields.append(('Tags', None, change))
	return fields


def diff_revisions(old, new, category_names=None):
	"""Compare two LearnRevisions (old may be None: everything is new)."""
	diff = text_diff(getattr(old, 'body_markdown', ''), new.body_markdown)
	if old is not None:
		if (old.title or '') != (new.title or ''):
			diff.fields.append(('Title', old.title, new.title))
		if (old.summary or '') != (new.summary or ''):
			diff.fields.append(('Summary', old.summary, new.summary))
		diff.fields.extend(_meta_fields(old.meta, new.meta, category_names or {}))
	return diff
