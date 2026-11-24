"""Searchable selects: the profile's skills and languages are tag pickers that post
the same field names, and the National Society dropdowns are searchable."""


def test_profile_edit_renders_skill_and_language_pickers(member_client):
	html = member_client.get('/profile_edit').get_data(as_text=True)
	assert 'tom-select.complete.min.js' in html and 'js/selects.js' in html
	assert '<select class="form-select" id="skills" name="skills" aria-label="Skills" multiple data-enhance' in html
	assert '<select class="form-select" id="languages" name="languages" aria-label="Languages" multiple data-enhance' in html
	assert '<option value="QGIS" selected>QGIS</option>' in html      # the member's current skill
	assert '<option value="English" selected>English</option>' in html


def test_national_society_dropdowns_are_searchable(app, member_client):
	anonymous = app.test_client()  # member_client shares the default client's session
	for html in (member_client.get('/profile_edit').get_data(as_text=True), anonymous.get('/register').get_data(as_text=True)):
		start = html.index('id="ns_id"')
		tag = html[html.rindex('<select', 0, start):html.index('>', start)]
		assert 'data-enhance' in tag and 'form-select' in tag
