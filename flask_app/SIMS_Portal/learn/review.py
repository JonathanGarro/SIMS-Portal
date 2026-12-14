"""Review rules for publishing (docs/v2/learn/02-editor.md section 3.2): the four-eyes rule,
minor edits and the admin override. Views call ``publish_problem`` before service.publish.

Four eyes: an editor may not publish changes they wrote themselves (any revision since the
published one, or since the start for a new article) while someone else could review them:
another Learn editor of the topic, or an admin. Two exemptions, both logged on the
'published' event:

* minor edit: a published article, the editor ticks "minor", and the change is small (under
  5% of the characters, same title and the same headings);
* admin override, with a reason.
"""
import difflib
import re

from SIMS_Portal import db
from SIMS_Portal.learn.models import LearnEditor, LearnRevision

MINOR_CHANGE_RATIO = 0.05
_HEADING_RE = re.compile(r'^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$', re.M)


def changes_to_publish(article, revision=None):
	"""The revisions that publishing ``revision`` (default: the head) would make live: those
	after the published revision, up to and including it."""
	revision = revision or article.head_revision
	if revision is None:
		return []
	q = db.session.query(LearnRevision).filter(LearnRevision.article_id == article.id,
		LearnRevision.number <= revision.number)
	published = article.published_revision
	if published is not None and published.number < revision.number:
		q = q.filter(LearnRevision.number > published.number)
	elif published is not None:
		# publishing an older revision again (a rollback): only that revision is new
		q = q.filter(LearnRevision.id == revision.id)
	return q.order_by(LearnRevision.number).all()


def change_authors(article, revision=None):
	"""User ids who wrote the changes that would go live."""
	return {r.author_id for r in changes_to_publish(article, revision) if r.author_id is not None}


def other_reviewers(article, user):
	"""Active members other than ``user`` who could review this article: editors of its topic
	(or of every topic) and admins."""
	from SIMS_Portal.models import User
	scope = LearnEditor.category_id.is_(None)
	if article.category_id is not None:
		scope = scope | (LearnEditor.category_id == article.category_id)
	editor_ids = {uid for (uid,) in db.session.query(LearnEditor.user_id).filter(scope)}
	q = db.session.query(User).filter(User.status == 'Active', User.id != getattr(user, 'id', None))
	q = q.filter(User.is_admin.is_(True) | User.id.in_(editor_ids or {-1}))
	return q.all()


def headings(markdown):
	return [h.strip() for h in _HEADING_RE.findall(markdown or '')]


def change_ratio(old, new):
	"""Share of characters changed between two texts (0 = same, 1 = all different)."""
	old, new = old or '', new or ''
	if old == new:
		return 0.0
	matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
	changed = sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag != 'equal')
	return changed / max(len(old), len(new), 1)


def is_minor_change(article, revision=None):
	"""A small fix to a published article: same title and headings, under 5% of characters."""
	revision = revision or article.head_revision
	published = article.published_revision
	if published is None or revision is None:
		return False
	if (published.title or '') != (revision.title or ''):
		return False
	if headings(published.body_markdown) != headings(revision.body_markdown):
		return False
	return change_ratio(published.body_markdown, revision.body_markdown) < MINOR_CHANGE_RATIO


def own_changes(user, article, revision=None):
	return getattr(user, 'id', None) in change_authors(article, revision)


def needs_second_reviewer(user, article, revision=None):
	"""True when the four-eyes rule stops ``user`` publishing this revision without an exemption."""
	return own_changes(user, article, revision) and bool(other_reviewers(article, user))


def publish_problem(user, article, revision=None, minor=False, override_reason=None):
	"""Why ``user`` can't publish this revision now (a message for them), or None.
	Returns (problem, note): note is what to log on the 'published' event."""
	from SIMS_Portal.permissions import can_publish_article, is_admin
	if not can_publish_article(user, article):
		return 'Only Learn editors of this topic can publish it.', None
	revision = revision or article.head_revision
	if revision is None:
		return 'There is nothing to publish yet.', None
	if not own_changes(user, article, revision):
		return None, None
	if not other_reviewers(article, user):
		return None, 'Published without a second reviewer: no other editor for this topic.'
	if minor and is_minor_change(article, revision):
		return None, 'Minor edit (published by its author).'
	reason = (override_reason or '').strip()
	if reason and is_admin(user):
		return None, f'Admin override: {reason}'
	if minor:
		return ('This change is too big to count as a minor edit (it must keep the title and headings and change '
			'under 5% of the text). Ask another editor to review it.'), None
	return 'You wrote some of these changes, so another editor needs to review and publish them.', None
