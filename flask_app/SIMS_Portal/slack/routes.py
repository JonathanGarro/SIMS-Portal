"""
Slack's two ways into the Portal:

- ``POST /slack/interactions``: the app's Interactivity request URL (button clicks, modal
  submissions). Signed by Slack; anything unsigned, forged, from another workspace or older
  than five minutes is refused before the payload is even parsed.
- ``GET /login/slack`` and ``/login/slack/callback``: Sign in with Slack (OpenID Connect).
"""
import json

from flask import Blueprint, abort, current_app, jsonify, redirect, request, url_for
from flask_login import current_user

from SIMS_Portal import csrf, db, limiter
from SIMS_Portal.jobs import enqueue
from SIMS_Portal.slack import interactivity_enabled, signin, signin_enabled
from SIMS_Portal.slack import blocks as B
from SIMS_Portal.slack.actions import ACTIONS, Reply, reject_product, slack_member
from SIMS_Portal.slack.signature import InvalidSignature, verify
from SIMS_Portal.slack.tasks import mark_resolved, record_sent

slack_bp = Blueprint('slack', __name__)

NOT_LINKED = ("Your Slack account isn't linked to an active SIMS Portal account, so the Portal can't act for you. "
              'Sign in to the Portal with Slack once, or ask an administrator to add your Slack ID to your profile.')


# ---- interactivity ----------------------------------------------------------------------

@slack_bp.route('/slack/interactions', methods=['POST'])
@csrf.exempt  # Slack signs its requests instead (checked below)
@limiter.limit('300 per minute')
def interactions():
	if not interactivity_enabled():
		abort(404)
	body = request.get_data(cache=True)  # the raw bytes, before the form is parsed
	try:
		verify(current_app.config['SLACK_SIGNING_SECRET'], request.headers.get('X-Slack-Request-Timestamp'),
		       request.headers.get('X-Slack-Signature'), body)
	except InvalidSignature as e:
		current_app.logger.warning(f'Slack interaction refused from {request.remote_addr}: {e}')
		return 'invalid signature', 401
	try:
		payload = json.loads(request.form.get('payload') or '')
	except ValueError:
		return 'bad payload', 400
	if not isinstance(payload, dict):
		return 'bad payload', 400

	team = (payload.get('team') or {}).get('id') or (payload.get('user') or {}).get('team_id')
	expected_team = current_app.config.get('SLACK_TEAM_ID')
	if expected_team and team != expected_team:
		current_app.logger.warning(f'Slack interaction from another workspace ({team}) refused')
		return 'wrong workspace', 403

	actor = slack_member((payload.get('user') or {}).get('id'))
	kind = payload.get('type')
	try:
		if kind == 'block_actions':
			return _block_actions(actor, payload)
		if kind == 'view_submission':
			return _view_submission(actor, payload)
	except Exception:
		db.session.rollback()
		current_app.logger.exception(f'Slack interaction failed ({kind})')
		_deliver(Reply(ephemeral='Sorry, something went wrong on the Portal. Nothing was changed; try again on the website.'), payload, actor)
	return '', 200  # anything else (view_closed, shortcuts) needs only an acknowledgement


def _block_actions(actor, payload):
	for item in payload.get('actions') or []:
		handler = ACTIONS.get(item.get('action_id'))
		if handler is None:
			continue  # link buttons ("Open in Portal") report clicks too; nothing to do
		if actor is None:
			reply = Reply(ephemeral=NOT_LINKED)
		else:
			reply = handler(actor, item.get('value'), payload)
		_deliver(reply, payload, actor)
		break  # one action per click
	return '', 200


def _view_submission(actor, payload):
	view = payload.get('view') or {}
	if view.get('callback_id') != B.PRODUCT_REJECT_MODAL:
		return '', 200
	response, reply = reject_product(actor, payload)
	if response is not None:
		return jsonify(response), 200
	try:
		meta = json.loads(view.get('private_metadata') or '{}')
	except ValueError:
		meta = {}
	_deliver(reply, {'response_url': meta.get('response_url'),
	                 'container': {'channel_id': meta.get('channel'), 'message_ts': meta.get('ts')}}, actor)
	return '', 200  # closes the modal


def _deliver(reply, payload, actor):
	"""Turn a Reply into Slack calls, made by queue jobs so Slack gets its answer at once."""
	response_url = payload.get('response_url')
	container = payload.get('container') or {}
	clicked = [container.get('channel_id'), container.get('message_ts')]
	clicked = clicked if all(clicked) else None
	replaced = False
	if reply.resolve_ref:
		if clicked:  # a copy sent before it was recorded (or by another path): remember it, with its outcome
			record_sent(reply.resolve_ref, actor.id if actor else None, {'channel': clicked[0], 'ts': clicked[1]})
		mark_resolved(reply.resolve_ref, actor, reply.resolved_text)
	if reply.blocks and response_url:
		enqueue('slack_respond', response_url=response_url,
		        payload={'replace_original': True, 'text': reply.text, 'blocks': reply.blocks})
		replaced = True
	if reply.ephemeral and response_url:
		enqueue('slack_respond', response_url=response_url,
		        payload={'response_type': 'ephemeral', 'replace_original': False, 'text': reply.ephemeral})
	if reply.resolve_ref:
		enqueue('slack_update_copies', ref=reply.resolve_ref,
		        skip=clicked if replaced else None, also=[clicked] if clicked and not replaced else None)


# ---- Sign in with Slack ------------------------------------------------------------------

@slack_bp.route('/login/slack')
@limiter.limit('20 per minute')
def signin_start():
	if not signin_enabled():
		abort(404)
	if current_user.is_authenticated:
		return redirect(url_for('main.dashboard'))
	return redirect(signin.authorize_url(request.args.get('next')))


@slack_bp.route('/login/slack/callback')
@limiter.limit('20 per minute')
def signin_callback():
	if not signin_enabled():
		abort(404)
	return signin.finish(request.args)

