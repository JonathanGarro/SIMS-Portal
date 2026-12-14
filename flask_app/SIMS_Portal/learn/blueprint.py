"""The 'learn' blueprint, mounted at /learn. Views live in public.py (readers) and manage.py
(authors and editors), so the two can grow without touching the same file.

Endpoint names are 'learn.<function name>'. Static paths win over <slug> in Werkzeug's
routing, so /learn/manage and friends never reach the article view; service.RESERVED_SLUGS
keeps articles from taking those names."""
from flask import Blueprint

learn = Blueprint('learn', __name__, url_prefix='/learn')
