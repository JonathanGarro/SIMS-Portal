# Learn 05: build notes (phase 1, the foundation)

Status: built 13 Dec 2026 on `v2/ideation`. This is the base that the three phase 2 agents (reader, editor, importer) build on in parallel. Research and decisions are in [01](01-feasibility.md) to [04](04-migration.md); this file says what exists, where it is, and who may touch what.

## What was built

- A `learn` package (`flask_app/SIMS_Portal/learn/`) with the data model, the Markdown renderer, the lifecycle service, the access rules, a `learn` blueprint at `/learn` with two placeholder pages, and a `flask learn` CLI group.
- One migration with the tables (`n1a3c5e7b9d0`), plus three **reserved, empty** migrations chained after it, one per phase 2 agent, so parallel work never produces two Alembic heads.
- `templates/learn/` (base template, shared macros, placeholder index and article pages) and `static/css/v2/pages/learn.css` (the long-form reading styles from the mockups).
- Navigation: "Learn" (`/learn`, icon `book`) replaces "Documentation" in the 2.0 sidebar; it also highlights on the old `/documentation` pages, which still work. Visitors get "Learn" in the public header and footer.
- `tests/learn_fixtures.py` (shared test data) and `tests/test_learn.py` (85 tests).

Owner decisions applied: articles live at `/learn/<slug>` (topic not in the URL; old slugs 301); Markdown with the small extension set, rendered by markdown-it-py with raw HTML off, cleaned by nh3, code by Pygments, embeds as click-to-load facades added after sanitising; members write, Learn editors publish, every save is a revision.

## Module map

| File | What | Owner in phase 2 |
|---|---|---|
| `learn/__init__.py` | `init_learn(app)`: registers the blueprint and CLI (called from `_register_blueprints`) | foundation |
| `learn/models.py` | Tables (below). Phase 2 models go in the marked section at the end for each agent | foundation + marked sections |
| `learn/render.py` | Markdown to safe HTML, TOC, text, word count; `finalize()` per viewer | foundation (editor may add toolbar-driven extensions, see below) |
| `learn/refs.py` | `[[kind:id]]` resolution per viewer | foundation |
| `learn/service.py` | Lifecycle: create, save, restore, slugs and redirects, review, publish, archive, tags, authors, editors, search query, rerender | foundation (add functions; don't change signatures) |
| `learn/blueprint.py` | `learn = Blueprint('learn', __name__, url_prefix='/learn')` | foundation |
| `learn/public.py` | Reader views (`learn.index`, `learn.article` placeholders) | **reader** |
| `learn/manage.py` | Editor views (stub) | **editor** |
| `learn/importer.py` | WXR import + `register_cli(group)` stub | **importer** |
| `learn/cli.py` | `flask learn` group, `rerender` command; calls `importer.register_cli` | foundation |
| `permissions.py` | "Learn articles" section | foundation |
| `sanitize.py` | `clean_learn_html` and the `LEARN_*` allow-lists | foundation |

## Tables

All prefixed `learn_`. Timestamps are naive UTC, like the rest of the Portal.

| Table | Purpose and key columns |
|---|---|
| `learn_category` | Topics ("Topic" in the UI). `slug` unique, `name`, `description`, `icon`, `position`, `review_interval_months`. |
| `learn_article` | `slug` (80, unique), `status` (`draft`, `in_review`, `published`, `archived`), `visibility` (`public`, `members`), `article_type` (`guide`, `tutorial`, `reference`, `checklist`), `category_id`, `language`, `head_revision_id`, `published_revision_id`. Denormalised from the published revision (from the head until the first publish): `title`, `summary`, `body_markdown`, and the render cache `rendered_html`, `toc` (JSONB), `body_text`, `word_count`, `reading_minutes`, `renderer_version`. `search_vector` is a **generated tsvector** (title A, summary B, body_text C, `english` config) with a GIN index. Lifecycle: `published_at` (first), `last_published_at`, `archived_at`, `archived_reason`, `created_by_id`, `created_at`, `updated_at`. Import: `legacy_wp_id` (unique), `legacy_url`. |
| `learn_revision` | Immutable snapshot per save: `article_id`, `number` (unique per article), `title`, `summary`, `body_markdown`, `body_sha256`, `meta` (slug, topic, visibility, type, tags at the time), `kind` (`create`, `save`, `restore`, `import`, `minor`), `note`, `base_revision_id`, `author_id`. |
| `learn_article_author` | Ordered credits: `article_id`, `position`, `user_id` (NULL for imported authors without an account), `display_name` (snapshot), `role` (`author`, `contributor`). |
| `learn_tag`, `learn_article_tag` | Tags (`slug` unique, `name`) and the many-to-many. |
| `learn_editor` | The learn-editor role: `user_id`, `category_id` (NULL = every topic). |
| `learn_review_event` | Workflow log: `action` (`submitted`, `changes_requested`, `published`, `unpublished`, `archived`, `unarchived`, `slug_changed`, `restored`), `actor_id`, `revision_id`, `note`. Add actions to `REVIEW_ACTIONS` and the check constraint in your migration if you need more. |
| `learn_redirect` | `from_path` (unique, e.g. `/learn/old-slug`, or a WordPress permalink), `article_id` or `to_url`, `status_code` (301), `hits`, `last_hit_at`, `source` (`slug_change`, `wordpress`, `manual`). |
| `learn_media` | Uploaded images and files: `storage_key`, `kind`, `filename`, `content_type`, `size_bytes`, `width`, `height`, `variants` (JSONB), `sha256`, `default_alt`, `caption`, `legacy_url`, `uploaded_by_id`. |
| `learn_path`, `learn_path_item` | Learning paths: ordered `article_id`s with optional `section_label` and `optional`. |

Not built yet (02 §13 has the sketches): autosave, preview tokens, feedback, link tables (`learn_link`, `learn_media_use`), external link checks, path progress. They belong to the phase 2 agent who needs them.

## Render API (`SIMS_Portal/learn/render.py`)

```python
from SIMS_Portal.learn.render import render, finalize

result = render(markdown, viewer=current_user)      # resolve=True by default
result.html             # Markup for this viewer
result.stored_html      # sanitised, viewer-independent HTML with placeholders: cache this
result.toc              # [{'level': 2, 'id': 'before-you-start', 'text': 'Before you start'}, ...]  (h2 and h3)
result.text             # plain text (search, summaries)
result.word_count, result.reading_minutes
result.refs             # [('product', '12'), ('article', 'some-slug'), ...]
result.embeds           # [('youtube', 'dQw4w9WgXcQ'), ...]
result.media_ids        # [12, 45]  (learn-media:<id> used)

finalize(article.rendered_html, current_user)       # cached HTML -> Markup for one viewer
```

`public.article_html(article, viewer)` does the cache check (re-renders when `renderer_version` is old). `service.rerender_all()` / `flask learn rerender [--all]` rebuilds caches; bump `RENDERER_VERSION` whenever output changes.

Pipeline: markdown-it-py (CommonMark, `html=False`, tables, strikethrough, footnotes, task lists, our rules) → `sanitize.clean_learn_html` (nh3 allow-list) → `finalize` swaps placeholder elements (`<sims-ref>`, `<sims-embed>`, `<sims-icon>`, `<sims-copy>`) for Portal links, embed facades, icons and copy buttons. Authors can't produce placeholders: raw HTML is escaped, so `<sims-embed>` typed in an article stays text.

Syntax supported:

| Syntax | Output |
|---|---|
| `:::note` / `:::tip` / `:::warning` / `:::caution` `[title]` | `<aside class="learn-callout learn-callout--tip" role="note">` with icon, title (default: the word) and body |
| `:::details Summary` | `<details class="learn-details"><summary>` |
| `:::steps` around a numbered list | `<ol class="learn-steps">` |
| `[[member:2]]`, `[[emergency:1]]`, `[[product:12\|label]]`, `[[badge:3]]`, `[[article:slug]]` | `<a class="portal">` with the current name, or plain text (the label, else "a SIMS product", "an emergency"...) when missing or not visible to the viewer. Article refs follow old slugs. |
| `[[kbd:Ctrl+Shift+P]]` | `<kbd>` keys |
| `::embed[Caption](url)` or an allow-listed URL alone on a line | Facade `<figure class="learn-video learn-embed-frame" data-embed-src=... data-embed-title=... data-embed-provider=...>` containing `<a class="learn-video__facade" href="original URL" data-embed-facade>`. No iframe is ever output. Other URLs become a plain link. Allow-list: YouTube (nocookie), Vimeo (dnt), Google Slides (published), Power BI (publish to web), ArcGIS StoryMaps, Flourish (`EMBED_PROVIDERS`). |
| `::download[Label](learn-media:45 or https://...)` | `.learn-file` download card |
| `::download[product:12]` | Card linking to the product, if the viewer may see it |
| `![Alt](learn-media:12 "Caption")` alone in a paragraph | `<figure class="learn-fig"><img loading="lazy"><figcaption>` |
| ```` ```python title="x.py" ```` | `.learn-code` with a bar (language, file, hidden Copy button), Pygments spans (short classes `k`, `s2`, `c1`...) |
| ```` ```output ```` | `.learn-code--output`, no copy button |
| GFM tables | wrapped in `<div class="learn-table" role="region" tabindex="0">`; column alignment as `align=` |
| Headings | stable unique ids from the text (`before-you-start`, `-2` on repeats; ids that clash with layout ids like `main` or `fn*` get `-section`), plus `<a class="learn-anchor">` |

`learn-media:<id>` becomes `/learn/media/<id>` (`render.media_url`); that route does not exist yet (reader agent). Bare URLs are not auto-linked (linkify-it-py isn't installed); the importer and paste converter should produce explicit links.

## Service API (`SIMS_Portal/learn/service.py`)

Nothing commits; callers commit. Nothing checks permissions; callers do.

- `create_article(user, title, body_markdown='', summary=None, category=None, slug=None, article_type='guide', visibility='public', language='en', note=None, kind='create', authors=None, legacy_wp_id=None, legacy_url=None)`
- `save_revision(article, user, title=None, summary=None, body_markdown=None, note=None, kind='save', base_revision_id=None, force=False)`: returns the new head; returns the old head on a no-op; raises `RevisionConflict(head)` if `base_revision_id` is stale. After the first publish, saves don't change what readers see.
- `restore_revision`, `update_details(category, visibility, article_type)`, `set_authors([User | 'Name' | (user, name, role)])`, `set_tags([...])`, `get_or_create_tag`, `get_or_create_category`
- `slugify`, `unique_slug`, `is_valid_slug`, `RESERVED_SLUGS` (first path segments under `/learn` that pages use; add yours here), `change_slug` (writes a redirect once the article has been published; another article's old address counts as taken)
- `submit_for_review`, `request_changes` (note required), `publish(article, user, revision=None)`, `unpublish`, `archive(reason)`, `unarchive`, `log_event`
- `find_article(slug)` (follows redirects), `lookup_redirect(path)` (counts the hit), `readable_articles_query(viewer)`, `search_query(q, viewer)` (`websearch_to_tsquery` + `ts_rank_cd`), `rerender_all`
- `grant_editor(user, category=None)`, `revoke_editor`
- Errors: `LearnError` (message is for the member), `RevisionConflict`

## Roles and permissions

There is no role table in the Portal; roles are data. The learn-editor role is a `learn_editor` row, like `regional_focal_point`. Admins are always editors. Rules in `permissions.py` (all Jinja globals too):

| Rule | Who |
|---|---|
| `can_write_articles(user)` | any signed-in member (Pending and Removed accounts can't sign in) |
| `is_learn_editor(user, category=None)` | admins; members with a `learn_editor` row for every topic, or this topic; with no category, an editor of any topic |
| `is_article_author(user, article)` | created it or is credited on it |
| `can_edit_article(user, article)` | its authors, editors of its topic, admins |
| `can_publish_article(user, article=None)` | editors of its topic, admins (articles with no topic: editors of every topic) |
| `can_read_article(user, article)` | published or archived: anyone if public, members if members-only; otherwise only `can_edit_article` |
| `can_manage_learn(user)` | admins (topics, paths, redirects, editors) |

Not done yet: the four-eyes rule (an editor can't approve their own revision) and minor-edit self-publishing (02 §3.2). They are review-flow rules: the editor agent adds them as `can_review_article` / service checks.

## Routes now

| Method | Path | Endpoint | Notes |
|---|---|---|---|
| GET | `/learn` | `learn.index` | Placeholder: published articles the viewer may read |
| GET | `/learn/<slug>` | `learn.article` | 404 unless `can_read_article`; old slugs 301 (only if the target is readable); drafts show a "Not published" notice to authors and editors; archived ones a notice |

Templates: `learn/base.html` (extends `layout.html`, loads `learn.css`, `is-v2`; child templates fill `learn_content`), `learn/macros.html` (`prose`, `toc`, `authors`, `article_card`; import **with context**), `learn/public/index.html`, `learn/public/article.html`.

## Hand-off: who touches what

Shared rule for all three: **don't change** `models.py` foundation classes, `render.py`, `refs.py`, `service.py` signatures, `permissions.py`, `sanitize.py`, `blueprint.py`, `learn.css` sections 1 to 12, or `tests/learn_fixtures.py` behaviour without saying so in your report. **Adding** a function to `service.py`, a constant to `RESERVED_SLUGS`, a kind or provider to `render.py`, or a rule to the Learn section of `permissions.py` (plus `TEMPLATE_GLOBALS`) is fine; keep it small and mention it. Each agent has its own migration file (already in the chain; fill in `upgrade`/`downgrade`, keep the ids) and its own section at the end of `learn/models.py`. Tests go in your own file; reuse `tests/learn_fixtures.make_learn_fixtures()`. If you add a route with a new string URL argument, add a default to `STRING_ARGS` in `tests/test_smoke.py`.

### Reader agent

- Owns `learn/public.py`, `templates/learn/public/*`, `static/js/v2/learn.js` (new), reader layout rules in `learn.css` after section 2 (or a new `learn-reader.css` if you prefer), `tests/test_learn_public.py`, migration `n2b4d6f8a0c1_learn_reader.py`, the "reader" section of `learn/models.py`.
- Build from `docs/v2/mockups/learn-index.html` and `learn-article.html` and 03-reader.md: home, search (`service.search_query`), topic, tag, path pages, the article layout (header, byline, TOC rail, related, feedback), `GET /learn/media/<int:id>[/<variant>]` (visibility from the articles that use it), sitemap and feed, print.
- JS to wire: copy buttons (`button[data-copy]` are rendered `hidden`; remove `hidden` when wired), embed facades (`[data-embed-facade]` inside `.learn-embed-frame`: on click, replace with an `<iframe src=data-embed-src title=data-embed-title sandbox="allow-scripts allow-same-origin allow-presentation allow-popups" loading="lazy" referrerpolicy="strict-origin-when-cross-origin">`), heading anchors, scrollspy.
- CSP: `frame-src` must allow the embed origins on `/learn/*` responses only (02 §7.3; `SIMS_Portal/security.py`). Report the change.
- May also touch: `v2_shell.py` palette (an "Articles" group), `templates/v2/icons.html` (new icons).

### Editor agent

- Owns `learn/manage.py`, `templates/learn/manage/*`, `static/js/v2/learn-editor.js`, `static/css/v2/pages/learn-editor.css`, `tests/test_learn_manage.py`, migration `n3c5e7a9b1d2_learn_editor.py`, the "editor" section of `learn/models.py`.
- Build from `docs/v2/mockups/learn-editor.html` and 02-editor.md: manage list, new, editor (textarea + toolbar + htmx preview via `render(...)`), autosave, save with `base_revision_id`, submit, review (four-eyes), publish, unpublish, archive, revisions, diff, restore, media upload (`LearnMedia` + `SIMS_Portal.storage`, keys `learn/media/<yyyy>/<mm>/<uuid>/...`), paste conversion, `/learn/manage/editors` and `/redirects`.
- Use `service.*` for every state change and the permission rules above. A link to `/learn/new` from the reader pages is the reader's call; tell them the endpoint name.
- The paste converter (HTML to Markdown, `markdownify`) should be shared with the importer: put it in `learn/convert.py` and tell the importer agent.

### Importer agent

- Owns `learn/importer.py` (replace the `register_cli` stub to add `flask learn import-wxr`), optionally `learn/convert.py` if the editor agent hasn't created it (coordinate), `tests/test_learn_import.py` with a small invented WXR fixture under `tests/fixtures/learn/`, migration `n4d6f8b0c2e3_learn_importer.py`, the "importer" section of `learn/models.py`.
- Write through `service.create_article(..., kind='import', legacy_wp_id=..., legacy_url=..., authors=[...])`, `set_tags`, `get_or_create_category`, `publish`; media into `LearnMedia` (`legacy_url` set) via `SIMS_Portal.storage`; WordPress permalinks as `LearnRedirect(source='wordpress')`. Idempotent by `legacy_wp_id`.
- The real export (`docs/v2/*.WordPress.*.xml`) contains personal data: it is gitignored; never commit it or copy text from it into tests. No writes to learn-sims.org.

## Notes and known gaps

- Heading ids are not prefixed (`#before-you-start`, matching the mockups). Ids that clash with layout ids or footnotes get `-section`.
- Portal references to hidden objects show the author's label if given. Authors should not put sensitive names in labels of members-only references.
- `learn_editor` uniqueness: Postgres treats NULLs as distinct, so `grant_editor` checks before inserting.
- `GET /learn/<old-slug>` counts a redirect hit (a write on GET, analytics only).
- The classic (v1) UI renders the placeholder pages inside the classic layout; Learn is 2.0-first.
- Foundation files changed (per 07-build-contract §9): `v2_shell.py` (Documentation → Learn), `templates/v2/shell/public_header.html` and `public_footer.html` (Learn links), `templates/v2/icons.html` (added `i-copy`, `i-play`).
