"""`flask learn ...` commands. The importer agent adds `import-wxr` from learn/importer.py
(see importer.register_cli); other commands live here."""
import click
from flask.cli import AppGroup

learn_cli = AppGroup('learn', help='Learn articles (docs/v2/learn/).')


@learn_cli.command('rerender')
@click.option('--all', 'everything', is_flag=True, help='Every article, not only those rendered by an older renderer.')
def rerender(everything):
	"""Rebuild the cached HTML, TOC and search text of articles."""
	from SIMS_Portal import db
	from SIMS_Portal.learn import service
	n = service.rerender_all(only_stale=not everything)
	db.session.commit()
	click.echo(f'Re-rendered {n} article(s).')


def _register_importer():
	from SIMS_Portal.learn import importer
	importer.register_cli(learn_cli)


_register_importer()
