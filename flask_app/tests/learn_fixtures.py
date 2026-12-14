"""Learn test data, shared by the Learn test files (foundation, reader, editor, importer).

    from tests.learn_fixtures import make_learn_fixtures
    data = make_learn_fixtures()          # inside a test (the suite rolls it back afterwards)
    data.published, data.draft, data.category, data.tag, data.editor, data.author

Everything is invented (fictional people, Fictionland). The published article uses every
Markdown extension, so render and page tests can check each one; it refers to the seeded
member (tests.seed.MEMBER_ID), emergency 1, product 1 and badge 1.

* data.editor:  "Lena Demo", a Learn editor for every topic (a learn_editor row, not an admin)
* data.author:  the seeded member (tests.seed.MEMBER_ID), first author of both articles
* data.published: public, published, slug 'joining-p-codes-in-qgis', topic 'Geospatial'
* data.draft:   a draft by the same member, slug 'draft-mapping-checklist', never published
"""
from types import SimpleNamespace

from SIMS_Portal import db
from SIMS_Portal.learn import service
from SIMS_Portal.models import User
from tests.seed import MEMBER_ID

EDITOR_EMAIL = 'lena.demo@example.org'

EVERY_EXTENSION_MARKDOWN = """\
Most assessments record a district for each site. They meet the map through the P-code.
Written with [[member:2]] after [[emergency:1|the test flood]]; see [[product:1]], [[badge:1]]
and [[article:draft-mapping-checklist|the checklist]]. Press [[kbd:Ctrl+Shift+P]].

## Before you start

:::tip Before you start
Install **QGIS** 3.34 or later.
:::

- [ ] QGIS installed
- [x] Practice files downloaded

::download[Practice files](learn-media:1)

::download[product:1]

## Normalise the codes

```python title="clean_pcodes.py"
import pandas as pd  # read every column as text
codes = pd.read_csv("fl_adm2.csv", dtype=str)
```

```output
3 of 214 rows did not match
```

:::note
Don't fix the letter O automatically.
:::

:::warning Data protection
Publish district totals only.
:::

:::caution
Never share site rows outside the team.
:::

| What you see | Example |
|---|---|
| Leading zeros missing | `207` |

### Join in QGIS

:::steps
1. Load both layers.
2. Open **Properties > Joins**.

   ![The Add Vector Join dialog](learn-media:2 "Figure 1. The join dialog.")
:::

:::details Show the full script
```python
print("done")
```
:::

::embed[Joining P-codes in QGIS](https://youtu.be/dQw4w9WgXcQ)

https://vimeo.com/123456789

A footnote reference.[^1]

[^1]: Fictionland is invented for training.
"""


def make_editor():
	editor = db.session.query(User).filter(User.email == EDITOR_EMAIL).first()
	if editor is None:
		editor = User(firstname='Lena', lastname='Demo', email=EDITOR_EMAIL, password='x' * 60, status='Active',
			is_admin=False, password_compliant=True)
		db.session.add(editor)
		db.session.flush()
		service.grant_editor(editor)
	return editor


def make_learn_fixtures():
	author = db.session.get(User, MEMBER_ID)
	editor = make_editor()
	category = service.get_or_create_category('Geospatial', description='Maps, GIS and P-codes.', icon='map', position=1)
	published = service.create_article(author, 'Joining P-codes in QGIS', body_markdown=EVERY_EXTENSION_MARKDOWN,
		summary='Clean the codes in pandas, then join them to admin boundaries in QGIS.', category=category,
		article_type='tutorial')
	service.set_tags(published, ['QGIS', 'P-codes'])
	service.publish(published, editor)
	draft = service.create_article(author, 'Draft mapping checklist', body_markdown='## Checks\n\nStill writing this.',
		summary='Things to check before sharing a map.', category=category, article_type='checklist')
	db.session.flush()
	return SimpleNamespace(author=author, editor=editor, category=category, published=published, draft=draft,
		tag=published.tags[0])
