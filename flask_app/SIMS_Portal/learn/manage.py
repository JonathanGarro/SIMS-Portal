"""Learn authoring and editing views. OWNED BY THE EDITOR AGENT (phase 2).

Routes to build here (docs/v2/learn/02-editor.md section 14): /learn/manage, /learn/new,
/learn/<int:id>/edit, /save, /autosave, /learn/render (htmx preview), /learn/paste,
/submit, /review, /publish, /unpublish, /archive, /revisions, /diff, /restore,
POST /learn/media (upload), /learn/manage/editors, /learn/manage/redirects ...

Rules: register views on the shared blueprint (``from SIMS_Portal.learn.blueprint import
learn``); templates in templates/learn/manage/; JS in static/js/v2/learn-editor.js; use
SIMS_Portal.learn.service for every state change and SIMS_Portal.permissions
(can_write_articles, can_edit_article, can_publish_article, can_manage_learn) for access.
"""
from SIMS_Portal.learn.blueprint import learn  # noqa: F401
