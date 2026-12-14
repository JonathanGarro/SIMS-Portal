"""WordPress (WXR) import into Learn. OWNED BY THE IMPORTER AGENT (phase 2).

Plan: docs/v2/learn/04-migration.md and the sketch in docs/v2/learn/import_sketch.py.
Write articles through SIMS_Portal.learn.service (create_article(kind='import',
legacy_wp_id=..., legacy_url=..., authors=[...]), set_tags, publish), media through
SIMS_Portal.storage into LearnMedia rows (keys under learn/media/...), and old permalinks as
LearnRedirect(source='wordpress'). Idempotent by legacy_wp_id.

The real WXR export (docs/v2/*.WordPress.*.xml) holds personal data: it is gitignored and
must never be committed, nor copied into tests (use a small invented fixture).
"""


def register_cli(group):
	"""Add `flask learn import-wxr` (and friends) to the `flask learn` group. Called once by
	learn/cli.py. Replace this stub."""
	return group
