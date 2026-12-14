"""
The Slack Web API calls the interactive features need, in one place so tests can fake them.

Sending a DM stays in ``users.utils.post_slack_dm`` (the notification service's path). This
module covers what comes after: updating a message in place (``chat.update``), opening a
modal (``views.open``) and answering through an interaction's ``response_url``.
"""
import requests
from flask import current_app

from SIMS_Portal.users.utils import SLACK_PERMANENT_ERRORS, SlackSendError

API_ROOT = 'https://slack.com/api/'
TIMEOUT = 10
# Slack answers a slow request URL with an error after 3 seconds, and a modal's trigger_id
# lasts as long, so views.open (made inside the request) gets a shorter timeout
VIEWS_OPEN_TIMEOUT = 2.5


def call(method, timeout=TIMEOUT, **payload):
	"""POST a Web API method as the bot, JSON body. Returns Slack's answer; raises SlackSendError."""
	token = current_app.config.get('SIMS_PORTAL_SLACK_BOT')
	if not token:
		raise SlackSendError('not_configured', permanent=True)
	response = requests.post(
		API_ROOT + method, json=payload, timeout=timeout,
		headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json; charset=utf-8'},
	)
	data = response.json()
	if not data.get('ok'):
		error = data.get('error') or f'HTTP {response.status_code}'
		raise SlackSendError(error, permanent=error in SLACK_PERMANENT_ERRORS or error in UPDATE_PERMANENT_ERRORS)
	return data


# chat.update errors that retrying won't fix (the message was deleted, is too old to edit...)
UPDATE_PERMANENT_ERRORS = {
	'message_not_found', 'cant_update_message', 'edit_window_closed', 'invalid_blocks', 'msg_too_long',
	'expired_trigger_id', 'invalid_trigger_id', 'view_too_large',
}


def update_message(channel, ts, text, blocks):
	return call('chat.update', channel=channel, ts=ts, text=text, blocks=blocks)


def open_view(trigger_id, view):
	return call('views.open', timeout=VIEWS_OPEN_TIMEOUT, trigger_id=trigger_id, view=view)


def respond(response_url, payload):
	"""Answer an interaction through its response_url (replace the message, or reply only to the clicker)."""
	if not response_url or not response_url.startswith('https://hooks.slack.com/'):
		raise SlackSendError('bad_response_url', permanent=True)
	response = requests.post(response_url, json=payload, timeout=TIMEOUT)
	if response.status_code == 404:
		# response_url lasts 30 minutes and 5 uses
		raise SlackSendError('response_url_expired', permanent=True)
	if response.status_code >= 400:
		raise SlackSendError(f'HTTP {response.status_code}')
	return True
