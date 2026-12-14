"""Member-written Markdown (profile bios, response stories) is rendered without scripts,
event handlers or javascript: links, and ordinary formatting survives."""
import pytest

from SIMS_Portal import db
from SIMS_Portal.models import Story, User
from SIMS_Portal.sanitize import clean_html, render_markdown
from tests.seed import MEMBER_ID

ATTACKS = [
	'<script>alert(1)</script>',
	'<img src="x" onerror="alert(1)">',
	'[click](javascript:alert(1))',
	'<a href="javascript:alert(1)">click</a>',
	'<iframe src="https://evil.example"></iframe>',
	'<svg onload="alert(1)"></svg>',
	'<p style="background:url(javascript:alert(1))">x</p>',
	'<form action="https://evil.example"><input name="password"></form>',
]


@pytest.mark.parametrize('attack', ATTACKS)
def test_dangerous_markup_is_removed(attack):
	html = str(render_markdown(attack)).lower()
	for bad in ('<script', 'onerror', 'onload', 'javascript:', '<iframe', '<svg', 'style=', '<form', '<input'):
		assert bad not in html


def test_ordinary_formatting_survives():
	html = str(render_markdown('## Hi\n\n**bold** and *em*, a [link](https://ifrc.org)\n\n- one\n- two'))
	assert '<h2>Hi</h2>' in html and '<strong>bold</strong>' in html and '<em>em</em>' in html
	assert '<a href="https://ifrc.org" rel="noopener noreferrer">link</a>' in html
	assert '<li>one</li>' in html


def test_story_heading_classes_are_kept_and_others_dropped():
	assert clean_html('<h2 class="story_h2">a</h2>') == '<h2 class="story_h2">a</h2>'
	assert 'evil' not in clean_html('<h2 class="evil">a</h2>')


def test_empty_text_renders_nothing():
	assert render_markdown(None) == '' and render_markdown('') == ''


def test_profile_bio_is_sanitised(member_client):
	db.session.get(User, MEMBER_ID).bio = 'Hello **there**<script>alert("bio")</script>'
	db.session.commit()
	html = member_client.get(f'/profile/view/{MEMBER_ID}').get_data(as_text=True)
	assert '<strong>there</strong>' in html
	assert 'alert("bio")' not in html


def test_response_story_is_sanitised(member_client):
	db.session.get(Story, 1).entry = '## Week one\n\nWe mapped it.<img src=x onerror="alert(\'story\')">'
	db.session.commit()
	html = member_client.get('/story/1').get_data(as_text=True)
	assert 'class="story_h2"' in html and 'We mapped it.' in html
	assert "alert('story')" not in html and 'onerror' not in html
