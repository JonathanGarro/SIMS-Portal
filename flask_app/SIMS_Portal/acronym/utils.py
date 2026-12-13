import re


_WEB_SCHEME = re.compile(r'^https?://', re.IGNORECASE)
_ANY_SCHEME = re.compile(r'^[a-z][a-z0-9+.-]*:', re.IGNORECASE)


def safe_web_url(value):
	"""A link that is safe to put in an href, or None.

	Keeps http(s) links, turns a bare address such as www.who.int into https://www.who.int, and
	drops anything else: other schemes (javascript:, data:) and plain text that isn't an address.
	"""
	if not value:
		return None
	link = value.strip()
	if not link or any(ch.isspace() for ch in link):
		return None
	if _WEB_SCHEME.match(link):
		return link
	if _ANY_SCHEME.match(link):
		return None
	return 'https://' + link
