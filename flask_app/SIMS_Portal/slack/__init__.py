"""
Slack as a front door to the Portal (docs/v2/10-slack-app.md).

- ``signin``: "Sign in with Slack" (OpenID Connect) next to email and password. It only
  links to accounts that already exist (by Slack ID, or by the verified email address);
  anyone else is sent to registration with what Slack told us filled in.
- ``interactions``: the ``/slack/interactions`` endpoint for button clicks and modal
  submissions. Every request is checked against the app's signing secret, the clicking
  Slack user is mapped to a Portal account, and ``permissions.py`` decides what they may do,
  exactly as on the website.
- ``actions``: what each button does (approve or reject a product, approve a member,
  report availability). Each handler is idempotent: a second click says it is already done.
- ``blocks``: the Block Kit layouts. ``notifications.deliver_notification`` asks
  ``blocks.for_notification`` for buttons, so the existing ``notify()`` kinds get them too.
- ``tasks``: queue jobs that update messages in place and send the weekly availability DM.
- ``api``: the few Slack Web API calls used here (chat.update, views.open, response_url).

Everything is switched by configuration: with no signing secret the messages go out as plain
text with links, as before; with no OpenID client the sign-in button is hidden.
"""
from flask import current_app


def _config(name):
	try:
		return current_app.config.get(name)
	except RuntimeError:  # no app context
		return None


def signin_enabled():
	"""Show "Sign in with Slack": the OpenID client and the workspace id are configured."""
	return bool(_config('SLACK_CLIENT_ID') and _config('SLACK_CLIENT_SECRET') and _config('SLACK_TEAM_ID'))


def interactivity_enabled():
	"""Send buttons and accept clicks: the signing secret and the bot token are configured."""
	return bool(_config('SLACK_SIGNING_SECRET') and _config('SIMS_PORTAL_SLACK_BOT'))


def portal_url(endpoint, **values):
	"""An absolute link into the Portal for a Slack message, under ROOT_URL (works in jobs too)."""
	from flask import url_for
	root = (current_app.config.get('ROOT_URL') or 'https://rcrcsims.org').rstrip('/')
	with current_app.test_request_context(base_url=root):
		return url_for(endpoint, _external=True, **values)


def init_app(app):
	from SIMS_Portal.slack.routes import slack_bp
	app.register_blueprint(slack_bp)
	app.add_template_global(signin_enabled, 'slack_signin_enabled')
