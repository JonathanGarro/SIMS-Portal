"""
Sign in with Slack (OpenID Connect, https://docs.slack.dev/authentication/sign-in-with-slack/).

1. ``/login/slack`` stores a random ``state`` and ``nonce`` in the session and sends the
   browser to Slack's authorize page, pinned to the SIMS workspace (``SLACK_TEAM_ID``).
2. Slack sends the browser back to ``/login/slack/callback`` with a one-time code. The state
   must match (so nobody can log a victim into their own account), the code is exchanged
   for an ID token directly with Slack over TLS, and the token's issuer, audience, expiry,
   nonce and workspace are checked.
3. The Slack user is matched to an existing account: first by Slack ID, then by email
   address if Slack says it is verified (the Slack ID is then saved on the account). Nobody is
   created here: an unknown person goes to the registration form, with their name, email
   and Slack ID filled in, and an admin approves them as before.

Pending and removed accounts can't sign in this way either, and the password policy still
applies to the account afterwards (password_policy.py), as with a password login.
"""
import base64
import hmac
import json
import secrets
import time
from urllib.parse import urlencode

import requests
from flask import current_app, flash, redirect, session, url_for
from flask_login import login_user
from sqlalchemy import func

from SIMS_Portal import db
from SIMS_Portal.models import Log, User
from SIMS_Portal.password_policy import safe_next_url

AUTHORIZE_URL = 'https://slack.com/openid/connect/authorize'
TOKEN_URL = 'https://slack.com/api/openid.connect.token'
ISSUER = 'https://slack.com'
TEAM_CLAIM = 'https://slack.com/team_id'
USER_CLAIM = 'https://slack.com/user_id'
SESSION_KEY = 'slack_oidc'
SIGNUP_SESSION_KEY = 'slack_signup'  # what registration pre-fills for someone Slack knows but the Portal doesn't
MAX_FLOW_SECONDS = 600  # a sign-in started more than 10 minutes ago has to start again
CLOCK_SKEW = 120


class SignInError(Exception):
	"""Slack's answer can't be trusted or used. The message is for the log, not the member."""


def redirect_uri():
	return current_app.config.get('SLACK_OIDC_REDIRECT_URI') or url_for('slack.signin_callback', _external=True)


def authorize_url(next_url=None):
	state, nonce = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
	session[SESSION_KEY] = {'state': state, 'nonce': nonce, 'next': safe_next_url(next_url), 'started': int(time.time())}
	params = {
		'response_type': 'code',
		'scope': 'openid email profile',
		'client_id': current_app.config['SLACK_CLIENT_ID'],
		'redirect_uri': redirect_uri(),
		'state': state,
		'nonce': nonce,
		'team': current_app.config['SLACK_TEAM_ID'],
	}
	return f'{AUTHORIZE_URL}?{urlencode(params)}'


def exchange_code(code):
	"""Swap the code for tokens, server to server. Returns Slack's JSON answer."""
	response = requests.post(TOKEN_URL, data={
		'client_id': current_app.config['SLACK_CLIENT_ID'],
		'client_secret': current_app.config['SLACK_CLIENT_SECRET'],
		'code': code,
		'grant_type': 'authorization_code',
		'redirect_uri': redirect_uri(),
	}, timeout=10)
	data = response.json()
	if not data.get('ok'):
		raise SignInError(f'token exchange failed: {data.get("error") or response.status_code}')
	return data


def _jwt_claims(token):
	try:
		payload = token.split('.')[1]
		payload += '=' * (-len(payload) % 4)
		claims = json.loads(base64.urlsafe_b64decode(payload.encode('ascii')))
	except (AttributeError, IndexError, ValueError, UnicodeError):
		raise SignInError('the ID token is not a JWT') from None
	if not isinstance(claims, dict):
		raise SignInError('the ID token has no claims')
	return claims


def check_claims(id_token, nonce, now=None):
	"""
	The ID token's claims, once checked. It came straight from Slack's token endpoint over TLS,
	which OpenID Connect Core (3.1.3.7) accepts in place of checking its signature.
	"""
	claims = _jwt_claims(id_token)
	now = time.time() if now is None else now
	if claims.get('iss') != ISSUER:
		raise SignInError(f'wrong issuer {claims.get("iss")!r}')
	aud = claims.get('aud')
	client_id = current_app.config['SLACK_CLIENT_ID']
	if aud != client_id and not (isinstance(aud, list) and client_id in aud):
		raise SignInError('the token is for another app')
	try:
		if float(claims.get('exp')) < now - CLOCK_SKEW:
			raise SignInError('the token has expired')
	except (TypeError, ValueError):
		raise SignInError('the token has no expiry') from None
	if not nonce or not hmac.compare_digest(str(claims.get('nonce') or ''), nonce):
		raise SignInError('nonce mismatch')
	if claims.get(TEAM_CLAIM) != current_app.config['SLACK_TEAM_ID']:
		raise SignInError(f'another workspace ({claims.get(TEAM_CLAIM)})')
	if not (claims.get(USER_CLAIM) or claims.get('sub')):
		raise SignInError('no Slack user id')
	return claims


def find_member(claims):
	"""
	(user, problem): the existing account for this Slack user, or None and why not. problem is
	None when there is simply no account (send them to register).
	"""
	slack_id = claims.get(USER_CLAIM) or claims.get('sub')
	by_slack = db.session.query(User).filter(User.slack_id == slack_id).limit(2).all()
	if len(by_slack) > 1:
		return None, 'More than one Portal account has your Slack ID. Please ask an administrator to fix it.'
	if by_slack:
		return by_slack[0], None
	email = (claims.get('email') or '').strip()
	if not email or claims.get('email_verified') is not True:
		return None, None
	user = db.session.query(User).filter(func.lower(User.email) == email.lower()).first()
	if user is None:
		return None, None
	if user.slack_id and user.slack_id != slack_id:
		return None, ('The Portal account with your email address is linked to a different Slack account. '
		              'Log in with your password, or ask an administrator to update the Slack ID.')
	return user, None


def _back_to_login(message, category='danger'):
	flash(message, category)
	return redirect(url_for('users.login'))


def finish(args):
	"""The callback: check what Slack sent back and sign the member in (or send them on)."""
	flow = session.pop(SESSION_KEY, None) or {}
	if args.get('error'):
		return _back_to_login('Sign in with Slack was cancelled.', 'warning')
	state = args.get('state') or ''
	if not flow.get('state') or not hmac.compare_digest(state, flow['state']) \
			or time.time() - flow.get('started', 0) > MAX_FLOW_SECONDS or not args.get('code'):
		return _back_to_login('That Slack sign-in link has expired. Please try again.')
	try:
		tokens = exchange_code(args['code'])
		claims = check_claims(tokens.get('id_token'), flow.get('nonce'))
	except SignInError as e:
		current_app.logger.warning(f'Sign in with Slack refused: {e}')
		return _back_to_login('Slack sign-in did not work. Please try again, or log in with your email and password.')
	except (requests.RequestException, ValueError) as e:
		current_app.logger.warning(f'Sign in with Slack: could not reach Slack: {e}')
		return _back_to_login('Slack could not be reached. Please try again, or log in with your email and password.')

	user, problem = find_member(claims)
	if problem:
		return _back_to_login(problem)
	slack_id = claims.get(USER_CLAIM) or claims.get('sub')
	if user is None:
		session[SIGNUP_SESSION_KEY] = {
			'firstname': (claims.get('given_name') or '')[:40], 'lastname': (claims.get('family_name') or '')[:40],
			'email': (claims.get('email') if claims.get('email_verified') is True else '') or '', 'slack_id': slack_id,
		}
		flash("There's no SIMS Portal account for your Slack account yet. Register below: we've filled in what Slack "
		      'told us. An administrator approves new accounts.', 'info')
		return redirect(url_for('users.register'))
	if user.status == 'Pending':
		return _back_to_login('Your account is waiting for an administrator to approve it. You can log in once it has been approved.', 'warning')
	if user.status == 'Removed':
		return _back_to_login('There is no active SIMS Portal account for your Slack account.')

	if not user.slack_id:
		user.slack_id = slack_id
		db.session.add(Log(message=f'[INFO] User {user.id} linked their Slack account by signing in with Slack.', user_id=user.id))
	if user.status == 'Inactive':
		from SIMS_Portal.users.utils import set_user_active
		set_user_active(user.id)
		flash('Your account has been converted back to active!', 'success')
	login_user(user, remember=False)
	db.session.add(Log(message=f'[INFO] User {user.id} logged in with Slack.', user_id=user.id))
	db.session.commit()
	next_page = flow.get('next')
	if not user.password_compliant:
		return redirect(url_for('users.change_password', next=next_page))
	return redirect(next_page or url_for('main.dashboard'))


def prefill_registration(form):
	"""Fill the registration form from a Slack sign-in that found no account (GET only)."""
	data = session.get(SIGNUP_SESSION_KEY)
	if not data:
		return False
	for field in ('firstname', 'lastname', 'email', 'slack_id'):
		if data.get(field) and getattr(form, field, None) is not None and not getattr(form, field).data:
			getattr(form, field).data = data[field]
	return True
