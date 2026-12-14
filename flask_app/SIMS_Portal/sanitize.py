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
