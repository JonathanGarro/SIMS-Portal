"""Plain-text email over SMTP (Amazon SES's SMTP endpoint, or any relay). Off until MAIL_SERVER is set."""
import smtplib
from email.message import EmailMessage
from email.utils import make_msgid

from flask import current_app


class EmailNotConfigured(Exception):
	pass


def send_email(to, subject, text):
	config = current_app.config
	if not config.get('MAIL_SERVER'):
		raise EmailNotConfigured()
	msg = EmailMessage()
	msg['From'] = config['MAIL_DEFAULT_SENDER']
	msg['To'] = to
	msg['Subject'] = subject
	msg['Message-ID'] = make_msgid(domain='rcrcsims.org')
	msg.set_content(text + '\n\n--\nSIMS Portal. You get this because you have no Slack ID on your profile '
	                '(or chose email for these messages).\n')
	with smtplib.SMTP(config['MAIL_SERVER'], config.get('MAIL_PORT', 587), timeout=20) as smtp:
		if config.get('MAIL_USE_TLS', True):
			smtp.starttls()
		if config.get('MAIL_USERNAME'):
			smtp.login(config['MAIL_USERNAME'], config.get('MAIL_PASSWORD') or '')
		smtp.send_message(msg)
