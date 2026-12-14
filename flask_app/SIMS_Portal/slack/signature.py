"""
Checking that a request really comes from Slack (https://docs.slack.dev/authentication/verifying-requests-from-slack).

Slack signs every request it sends with the app's signing secret:

    X-Slack-Request-Timestamp: 1531420618
    X-Slack-Signature: v0=<hex HMAC-SHA256 of "v0:<timestamp>:<raw body>">

A request is accepted only when the timestamp is within five minutes of now (so a captured
request can't be replayed later) and the signature matches, compared in constant time. The
body must be the raw bytes as received, before any form parsing.
"""
import hashlib
import hmac
import time

MAX_AGE_SECONDS = 300  # Slack's recommendation


class InvalidSignature(Exception):
	pass


def sign(secret, timestamp, body):
	"""The X-Slack-Signature value for this timestamp and body (also used by the tests)."""
	if isinstance(body, str):
		body = body.encode('utf-8')
	base = b'v0:' + str(timestamp).encode('ascii') + b':' + body
	return 'v0=' + hmac.new(secret.encode('utf-8'), base, hashlib.sha256).hexdigest()


def verify(secret, timestamp, signature, body, now=None, max_age=MAX_AGE_SECONDS):
	"""Raise InvalidSignature unless `signature` is Slack's for this body, signed recently."""
	if not secret:
		raise InvalidSignature('no signing secret configured')
	if not timestamp or not signature:
		raise InvalidSignature('missing signature headers')
	timestamp = str(timestamp)
	if not (timestamp.isascii() and timestamp.isdigit()):
		raise InvalidSignature('timestamp is not a number')
	ts = int(timestamp)
	now = time.time() if now is None else now
	if abs(now - ts) > max_age:
		raise InvalidSignature('timestamp outside the allowed window (replay?)')
	expected = sign(secret, timestamp, body)  # the header as sent, not re-formatted
	if not hmac.compare_digest(expected.encode('utf-8'), str(signature).encode('utf-8', 'replace')):
		raise InvalidSignature('signature does not match')
