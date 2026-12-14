"""Turn member-written Markdown (bios, response stories) into HTML that is safe to show.

Python-Markdown passes raw HTML through untouched, so a bio containing <script> or an
onclick attribute would run in every visitor's browser. Everything rendered from Markdown
goes through clean_html, which keeps ordinary formatting and drops the rest."""
import markdown
import nh3
from markupsafe import Markup

ALLOWED_TAGS = {
	'a', 'abbr', 'b', 'blockquote', 'br', 'code', 'del', 'em', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6',
	'hr', 'i', 'img', 'li', 'ol', 'p', 'pre', 's', 'strong', 'sub', 'sup', 'table', 'tbody', 'td',
	'th', 'thead', 'tr', 'u', 'ul',
}
ALLOWED_ATTRIBUTES = {
	'a': {'href', 'title'},
	'abbr': {'title'},
	'img': {'src', 'alt', 'title', 'width', 'height'},
	'td': {'align'}, 'th': {'align'},
}
# the story page styles its headings by these classes (stories.routes.HeadingClassExtension)
ALLOWED_CLASSES = {'h2': {'story_h2'}, 'h3': {'story_h3'}}
URL_SCHEMES = {'http', 'https', 'mailto'}


def clean_html(html):
	"""Keep safe formatting tags and attributes; drop scripts, styles, event handlers and
	javascript: or data: links. Links get rel="noopener noreferrer"."""
	return nh3.clean(html or '', tags=ALLOWED_TAGS, attributes=ALLOWED_ATTRIBUTES,
		allowed_classes=ALLOWED_CLASSES, url_schemes=URL_SCHEMES, link_rel='noopener noreferrer')


def render_markdown(text, extensions=()):
	"""Markdown to sanitised HTML, marked safe for templates. Empty text gives ''."""
	if not text:
		return Markup('')
	return Markup(clean_html(markdown.markdown(text, extensions=list(extensions))))


# ---- Learn articles (SIMS_Portal/learn/render.py) --------------------------------
# A wider allow-list for long-form articles. The Markdown renderer never passes raw HTML
# through (markdown-it with html=False), so everything here comes from our own render
# rules; nh3 is the second wall. The sims-* elements are placeholders the renderer emits
# and render.finalize() swaps for Portal links, embed facades, icons and copy buttons
# AFTER sanitising, so article text can never produce an iframe, svg or button itself.

def _pygments_classes():
	from pygments.token import STANDARD_TYPES
	return {c for c in STANDARD_TYPES.values() if c}


LEARN_PLACEHOLDER_TAGS = {'sims-ref', 'sims-embed', 'sims-icon', 'sims-copy'}
LEARN_TAGS = ALLOWED_TAGS | LEARN_PLACEHOLDER_TAGS | {
	'aside', 'caption', 'dd', 'details', 'div', 'dl', 'dt', 'figcaption', 'figure', 'input', 'kbd', 'label',
	'mark', 'section', 'span', 'summary',
}
LEARN_ATTRIBUTES = {
	'a': {'href', 'title', 'id', 'aria-label', 'download'},
	'abbr': {'title'},
	'img': {'src', 'alt', 'width', 'height', 'loading'},
	'h1': {'id'}, 'h2': {'id'}, 'h3': {'id'}, 'h4': {'id'}, 'h5': {'id'}, 'h6': {'id'},
	'li': {'id'},
	'ol': {'start'},
	'pre': {'aria-label'},
	'span': {'aria-hidden'},
	'td': {'align'}, 'th': {'align', 'scope'},
	'input': {'checked', 'disabled'},
	'sims-ref': {'data-kind', 'data-target', 'data-display'},
	'sims-embed': {'data-provider', 'data-ref'},
	'sims-icon': {'data-name'},
}
# attributes limited to fixed values (kept out of LEARN_ATTRIBUTES, as nh3 requires)
LEARN_ATTRIBUTE_VALUES = {
	'pre': {'tabindex': {'0'}},
	'div': {'role': {'region'}, 'tabindex': {'0'}},
	'aside': {'role': {'note'}},
	'input': {'type': {'checkbox'}},
}
_LEARN_LAYOUT_CLASSES = {
	'learn-callout', 'learn-callout--note', 'learn-callout--tip', 'learn-callout--warning', 'learn-callout--caution',
	'learn-callout__title', 'learn-callout__body', 'learn-details', 'learn-steps', 'learn-code', 'learn-code--output',
	'learn-code__bar', 'learn-code__lang', 'learn-code__file', 'learn-table', 'learn-fig', 'learn-fig__img',
	'learn-file', 'learn-file__ic', 'learn-file__name', 'learn-file__meta', 'learn-anchor', 'learn-link-card',
	'learn-checklist', 'learn-kbd', 'ui-btn', 'ui-btn--secondary', 'ui-btn--sm', 'sr-only',
	'contains-task-list', 'task-list-item', 'task-list-item-checkbox',
	'footnote-ref', 'footnotes', 'footnotes-list', 'footnote-item', 'footnote-backref', 'footnotes-sep',
}
LEARN_CLASSES = {
	tag: _LEARN_LAYOUT_CLASSES
	for tag in ('a', 'aside', 'details', 'div', 'figcaption', 'figure', 'hr', 'img', 'input', 'kbd', 'li', 'ol', 'p',
		'section', 'span', 'sup', 'ul')
}
LEARN_CLASSES['span'] = _LEARN_LAYOUT_CLASSES | _pygments_classes()


def clean_learn_html(html):
	"""Sanitise HTML rendered from a Learn article (see learn/render.py)."""
	return nh3.clean(html or '', tags=LEARN_TAGS, attributes=LEARN_ATTRIBUTES,
		tag_attribute_values=LEARN_ATTRIBUTE_VALUES, allowed_classes=LEARN_CLASSES, url_schemes=URL_SCHEMES,
		link_rel='noopener noreferrer', strip_comments=True)
