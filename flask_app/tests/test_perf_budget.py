"""tools/perf_budget.py: the 2.0 shell's CSS and JS size budget."""
import importlib.util
import os

import pytest

_PATH = os.path.join(os.path.dirname(__file__), '..', 'tools', 'perf_budget.py')
_spec = importlib.util.spec_from_file_location('perf_budget', _PATH)
perf_budget = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(perf_budget)

LAYOUT = """
{# <link rel="stylesheet" href="{{ url_for('static', filename='css/ignored.css') }}"> #}
<link href="https://cdn.example.org/lib.css" rel="stylesheet">
<link rel="stylesheet" href="{{ url_for('static', filename='css/a.css') }}">
<link rel="shortcut icon" href="{{ url_for('static', filename='favicon.ico') }}">
<script defer src="{{ url_for('static', filename='js/a.js') }}"></script>
<script src="https://cdn.example.org/lib.js"></script>
<script>inline()</script>
"""


@pytest.fixture
def site(tmp_path):
	static = tmp_path / 'static'
	for rel, body in {
		'css/a.css': 'a{color:red}' * 50,
		'js/a.js': 'var a=1;' * 50,
		'css/v2/pages/home.css': 'b{}' * 50,
		'js/v2/pages/home.js': 'b();' * 50,
		'css/v2/pages/auth.css': 'c{}',
	}.items():
		(static / rel).parent.mkdir(parents=True, exist_ok=True)
		(static / rel).write_text(body)
	layout = tmp_path / 'layout.html'
	layout.write_text(LAYOUT)
	return str(layout), str(static)


def test_parses_local_and_cdn_assets_from_the_layout():
	assert perf_budget.shell_assets(LAYOUT) == [
		('css', 'https://cdn.example.org/lib.css', False),
		('css', 'css/a.css', True),
		('js', 'js/a.js', True),
		('js', 'https://cdn.example.org/lib.js', False),
	]


def test_cdn_files_are_listed_but_not_counted(site):
	layout, static = site
	report = perf_budget.measure(layout, static)
	assert [e['file'] for e in report['shell']['css']] == ['css/a.css']
	assert [e['url'] for e in report['cdn']['js']] == ['https://cdn.example.org/lib.js']
	assert report['shell_totals']['css'] == perf_budget.gzip_size(b'a{color:red}' * 50)
	assert report['over'] == []


def test_page_areas_add_to_the_shell(site):
	layout, static = site
	report = perf_budget.measure(layout, static)
	home = report['areas']['home']
	assert home['totals']['js'] == report['shell_totals']['js'] + perf_budget.gzip_size(b'b();' * 50)
	assert report['areas']['auth']['files'] == {'css': 'css/v2/pages/auth.css', 'js': None}


def test_over_budget_is_reported(site):
	layout, static = site
	report = perf_budget.measure(layout, static, css_budget=10, js_budget=10_000)
	assert any(o.startswith('shell css') for o in report['over'])
	assert any(o.startswith('shell + home css') for o in report['over'])
	assert not any('js' in o for o in report['over'])
	assert 'OVER BUDGET' in perf_budget.format_report(report)


def test_the_real_shell_is_within_budget(capsys):
	# the same check CI runs; exits non-zero when over budget
	assert perf_budget.main([]) == 0, capsys.readouterr().out
	assert perf_budget.main(['--css-budget', '1']) == 1
