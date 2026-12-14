"""Learn: articles at /learn, replacing the learn-sims.org WordPress site.

Read docs/v2/learn/05-build-notes.md first. Module map (and who owns what in phase 2):

    models.py      tables (foundation; phase 2 agents append in their marked section)
    render.py      Markdown -> safe HTML, TOC, text (foundation)
    refs.py        [[kind:id]] Portal links, resolved per viewer (foundation)
    service.py     lifecycle: revisions, slugs, redirects, review, publishing (foundation)
    blueprint.py   the 'learn' blueprint, mounted at /learn (foundation)
    public.py      reader views: /learn, /learn/<slug>, ... (reader agent)
    manage.py      editor views: /learn/manage, /learn/new, /learn/<id>/edit, ... (editor agent)
    importer.py    WordPress WXR import + `flask learn import-wxr` (importer agent)
    cli.py         the `flask learn` command group (foundation; importer registers into it)
"""


def init_learn(app):
	"""Register the blueprint (with its public and manage views) and the CLI group."""
	from SIMS_Portal.learn import manage, public  # noqa: F401  (they add their views to the blueprint)
	from SIMS_Portal.learn.blueprint import learn
	from SIMS_Portal.learn.cli import learn_cli

	app.register_blueprint(learn)
	app.cli.add_command(learn_cli)
