"""Personal API tokens: creating, looking up and revoking them.

A token looks like `sims_pat_<43 random URL-safe characters>` (256 bits). Only its
SHA-256 hash is stored, so a database leak does not leak usable tokens; the
`sims_pat_` prefix lets secret scanners recognise one pasted somewhere public.
A plain hash (not bcrypt) is enough because the token is random, not a password,
and it lets a request find its token with one indexed lookup.
"""
import hashlib
import secrets
from datetime import datetime, timedelta

from SIMS_Portal import db
from SIMS_Portal.models import BLOCKED_ACCOUNT_STATUSES, ApiToken, User

TOKEN_PREFIX = 'sims_pat_'
DISPLAY_PREFIX_LENGTH = len(TOKEN_PREFIX) + 6

# scope -> what it allows, shown on the token page and in the API docs
SCOPES = {
	'read': 'Read what you can see on the site: emergencies, products, members, assignments, availability.',
	'contacts': "Include members' email addresses and Slack IDs in member data (needs read).",
	'write': 'Make changes as you, such as reporting your availability.',
}
DEFAULT_SCOPES = ('read',)
EXPIRY_CHOICES_DAYS = (30, 90, 180, 365)
DEFAULT_EXPIRY_DAYS = 90
MAX_ACTIVE_TOKENS = 10
NAME_MAX_LENGTH = 100
# last_used_at is written at most this often per token, not on every request
LAST_USED_RESOLUTION = timedelta(minutes=1)


def utcnow():
	return datetime.utcnow()


def hash_token(raw):
	return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def looks_like_token(raw):
	return bool(raw) and raw.startswith(TOKEN_PREFIX) and len(raw) <= 200


def is_active(token, now=None):
	now = now or utcnow()
	return token.revoked_at is None and token.expires_at > now


def active_tokens_for(user):
	now = utcnow()
	return db.session.query(ApiToken).filter(
		ApiToken.user_id == user.id, ApiToken.revoked_at.is_(None), ApiToken.expires_at > now,
	).order_by(ApiToken.created_at.desc(), ApiToken.id.desc()).all()


def recent_tokens_for(user, limit=30):
	return db.session.query(ApiToken).filter(ApiToken.user_id == user.id) \
		.order_by(ApiToken.created_at.desc(), ApiToken.id.desc()).limit(limit).all()


def clean_scopes(scopes):
	"""Known scopes only, in a fixed order; 'contacts' is useless without 'read'."""
	chosen = [s for s in SCOPES if s in set(scopes or ())]
	if 'contacts' in chosen and 'read' not in chosen:
		chosen.remove('contacts')
	return chosen


def create_token(user, name, scopes, expires_in_days=DEFAULT_EXPIRY_DAYS):
	"""Create a token for `user`. Returns (ApiToken, raw token); the raw token is never stored."""
	raw = TOKEN_PREFIX + secrets.token_urlsafe(32)
	token = ApiToken(
		user_id=user.id,
		name=name.strip()[:NAME_MAX_LENGTH],
		token_prefix=raw[:DISPLAY_PREFIX_LENGTH],
		token_hash=hash_token(raw),
		scopes=' '.join(clean_scopes(scopes)),
		created_at=utcnow(),
		expires_at=utcnow() + timedelta(days=int(expires_in_days)),
	)
	db.session.add(token)
	db.session.flush()
	return token, raw


def revoke_token(token):
	if token.revoked_at is None:
		token.revoked_at = utcnow()


def find_usable_token(raw):
	"""The token for a raw bearer value, if it is unrevoked, unexpired and its owner may sign in."""
	if not looks_like_token(raw):
		return None
	token = db.session.query(ApiToken).filter(ApiToken.token_hash == hash_token(raw)).first()
	if token is None or not is_active(token):
		return None
	owner = db.session.get(User, token.user_id)
	if owner is None or owner.status in BLOCKED_ACCOUNT_STATUSES:
		return None
	return token


def touch_token(token):
	"""Record that the token was used (at most once per LAST_USED_RESOLUTION)."""
	now = utcnow()
	if token.last_used_at is None or now - token.last_used_at >= LAST_USED_RESOLUTION:
		token.last_used_at = now
		db.session.commit()
