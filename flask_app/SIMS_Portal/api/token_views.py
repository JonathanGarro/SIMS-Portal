"""The member's "API tokens" page: create and revoke personal API tokens.

A new token is shown once, in the response to the form that created it (never
stored, flashed or put in a URL). Responses carry `Cache-Control: no-store` from
security.py, so the browser doesn't keep that page either.
"""
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from SIMS_Portal import db, limiter
from SIMS_Portal.api import tokens as t
from SIMS_Portal.models import ApiToken, Log

api_tokens = Blueprint('api_tokens', __name__)


def _page(status=200, new_token=None, new_raw=None, errors=None, form=None):
	return render_template(
		'api/tokens.html', title='API tokens',
		tokens=t.recent_tokens_for(current_user), active_count=len(t.active_tokens_for(current_user)),
		max_active=t.MAX_ACTIVE_TOKENS, scopes=t.SCOPES, expiry_choices=t.EXPIRY_CHOICES_DAYS,
		default_expiry=t.DEFAULT_EXPIRY_DAYS, default_scopes=t.DEFAULT_SCOPES,
		new_token=new_token, new_raw=new_raw, errors=errors or {}, form=form or {}, now=t.utcnow(),
		is_active=t.is_active,
	), status


@api_tokens.route('/profile/api-tokens')
@login_required
def manage():
	return _page()


@api_tokens.route('/profile/api-tokens', methods=['POST'])
@login_required
@limiter.limit('10 per hour', key_func=lambda: f'api-token-create:{current_user.get_id()}')
def create():
	name = (request.form.get('name') or '').strip()
	scopes = t.clean_scopes(request.form.getlist('scopes'))
	expiry = request.form.get('expires_in_days', type=int)
	form = {'name': name, 'scopes': scopes, 'expires_in_days': expiry}
	errors = {}
	if not name:
		errors['name'] = 'Give the token a name, such as the script or tool that will use it.'
	elif len(name) > t.NAME_MAX_LENGTH:
		errors['name'] = f'Use at most {t.NAME_MAX_LENGTH} characters.'
	if not scopes:
		errors['scopes'] = 'Choose at least one permission.'
	if expiry not in t.EXPIRY_CHOICES_DAYS:
		errors['expires_in_days'] = 'Choose when the token expires.'
	if len(t.active_tokens_for(current_user)) >= t.MAX_ACTIVE_TOKENS:
		errors['form'] = f'You already have {t.MAX_ACTIVE_TOKENS} active tokens. Revoke one you no longer use first.'
	if errors:
		return _page(400, errors=errors, form=form)

	token, raw = t.create_token(current_user, name, scopes, expiry)
	db.session.add(Log(message=f'[INFO] User {current_user.id} created API token {token.id} ({token.token_prefix}…, scopes: {token.scopes}).', user_id=current_user.id))
	db.session.commit()
	return _page(201, new_token=token, new_raw=raw)


@api_tokens.route('/profile/api-tokens/<int:token_id>/revoke', methods=['POST'])
@login_required
def revoke(token_id):
	token = db.session.get(ApiToken, token_id)
	# someone else's token is a 404, so ids can't be probed
	if token is None or token.user_id != current_user.id:
		abort(404)
	if token.revoked_at is None:
		t.revoke_token(token)
		db.session.add(Log(message=f'[INFO] User {current_user.id} revoked API token {token.id} ({token.token_prefix}…).', user_id=current_user.id))
		db.session.commit()
		flash(f'Revoked "{token.name}". Anything using it can no longer reach the API.', 'success')
	return redirect(url_for('api_tokens.manage'))
