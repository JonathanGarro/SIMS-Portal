# Learn: the article editor

Status: ideation draft (13 Dec 2026). Part of the plan to move learn-sims.org (WordPress) into the SIMS Portal as `/learn`. This document covers **writing, reviewing and publishing** articles: who can do what, the workflow, the authoring format and editor, media, embeds, components, internal links, taxonomy, SEO, URLs and search. Migration of the existing content and the public reading experience are covered elsewhere in `docs/v2/learn/`.

Mockup: [`../mockups/learn-editor.html`](../mockups/learn-editor.html) (open it offline in a browser; it has light/dark and LTR/RTL toggles, and switches between the **Manage** list and the **Editor**).

**Short version:** articles are stored as **Markdown** (CommonMark + GFM tables + a few `:::` and `[[ ]]` extensions). It is rendered on the server with **markdown-it-py**, which is already pinned in `requirements.txt`, with raw HTML switched off, then cleaned with **nh3**. The editor is a **plain `<textarea>`** enhanced with **Alpine** (toolbar, shortcuts, drag-and-drop and paste upload, `[[` autocomplete) and **htmx** (debounced live preview rendered by the same server renderer, autosave, the publishing checks panel). When someone pastes from Google Docs or Word, the browser sends the HTML to the server, which converts it to Markdown. The same converter imports the WordPress posts. This needs no build step, no new JavaScript library and no contenteditable. It stays fully accessible to screen readers and works on a slow connection. Members write drafts, **Learn editors** review and publish, and every save is a revision you can diff and restore.

---

## 1. What authors actually write (learn-sims.org today)

From the public WordPress REST API (`/wp-json/wp/v2/posts`, 66 posts, 44 tags, 9 categories, 7 pages; read 13 Dec 2026):

| Feature | Posts using it | Notes |
|---|---|---|
| H2 / H3 / H4 headings | 54 / 37 / 10 | The meta-guide says: H2 = sections (drive the table of contents), H3 = subsections. |
| Bulleted / numbered lists | 47 / 28 | Numbered lists are the "steps" of tutorials. |
| Images (`<figure>`) | 35 posts, ~120 images | Almost all screenshots, hosted on learn-sims.org; 10 hot-linked from a bare IP, 1 from googleusercontent (paste leftovers). |
| Inline code / code blocks | 27 / 19 | Prism classes: python 49, plain 9, js 9, json 8, html 3, sql 1. |
| Callouts (`div.alert.alert-primary`) | 14 | Hand-written Bootstrap HTML: "A note on this script: ...". |
| Button blocks | 22 buttons in 5 posts | Used as **download links** to Dropbox and Google Drive folders (templates, colour files). |
| Linked files | pdf 9, pptx 3, xlsx 3, zip, ai, png | Mostly external (Dropbox, Drive). |
| Tables | 4 | Small reference tables. |
| Footnotes | 4 | |
| Embeds | 1 YouTube | Embeds are rare. |
| Columns, spacers, groups | ≤ 9 | Layout noise, not needed. |

Length: median about 690 words, longest about 4,200. Links point mostly to learn-sims.org itself (108), rcrcsims.org (19), GitHub, Dropbox, GO, Kobo, HDX. There are two article types (from the "meta guide on creating SIMS learning platform content"): **guides**, which collect resources and standards, and **tutorials**, which walk through steps. Before publishing, that guide asks for: review by one other person with write access, clear H2/H3 structure, a one- or two-sentence excerpt, and screenshots.

What this means for the editor: authors need prose, headings, lists, screenshots with captions, code, small tables, a callout and a download link, and almost nothing else. A Markdown editor covers all of it. Layout tools (columns, spacers) are not needed, and leaving them out keeps articles consistent.

---

## 2. Roles and permissions

There is no role table in the Portal (`permissions.py`). Roles are derived from data: admin flag, coordinator assignments, a `regional_focal_point` row. Learn follows the same pattern. One new data-derived role is added: a **`learn_editor`** row, optionally scoped to a category.

| Who | Portal basis | Can |
|---|---|---|
| Visitor | not signed in | Read published **public** articles, paths, search; send feedback ("this is outdated") with a captcha or rate limit. |
| Member | signed in, Active | Read public and **members-only** articles. **Write drafts**, edit their own drafts, upload media to their own drafts, submit for review, propose changes to any published article (as a pending revision, see 3.3). |
| Author / co-author | `learn_article_author` row | Edit that article's drafts, respond to review, see its revisions and feedback. Cannot publish unless also an editor. |
| Learn editor | `learn_editor(user_id, category_id NULL)` | Review, approve, publish, schedule, unpublish, archive articles (all, or one category). Manage tags. Edit any article. Cannot approve their own revision when another editor exists (see 3.2). |
| Admin | `User.is_admin` | Everything, plus categories, paths, redirects, editors, hard delete, admins-only articles. |

Notes:

- Category-scoped editors match how content is owned in practice. The Portal maintainers own "Portal Documentation", the GIS group owns "Geospatial", and so on.
- An admin manages editors from `/learn/manage/editors`. This mirrors regional focal points: no new auth concept.
- Coordinators get no special Learn rights. Learn is network knowledge, not a per-emergency record.
- Pending and Removed accounts can't sign in, so they can't write. A Removed member's articles stay published, credited by name (the `display_name` snapshot on the author row).

New rules in `permissions.py`, following its conventions (user first, record second, Jinja globals):

```python
def is_learn_editor(user, category=None): ...           # admin, or a learn_editor row (global or this category)
def can_view_article(user, article): ...                # status + visibility (public / members / admins); drafts: authors + editors
def can_write_article(user): return is_signed_in(user)  # replaces can_add_documentation
def can_edit_article(user, article): ...                # authors, editors of its category, admins
def can_propose_change(user, article): ...              # any member, on a published article
def can_review_article(user, article, revision=None): ...  # editor of the category; not the revision's own author unless they are the only editor
def can_publish_article(user, article): ...             # editor of the category, admin
def can_manage_learn(user): return is_admin(user)       # categories, paths, redirects, editors
def can_view_learn_media(user, media): ...              # see 6.3
```

---

## 3. Workflow

### 3.1 States

```
             submit              approve + publish now
  ┌───────┐ ───────▶ ┌──────────┐ ────────────────────▶ ┌───────────┐
  │ Draft │          │ In review│                       │ Published │◀──┐
  └───────┘ ◀─────── └──────────┘ ── approve + date ──▶ ┌───────────┐   │ time reached
      ▲   request changes   │                           │ Scheduled │───┘ (job)
      │                     └──────────────────────────▶└───────────┘
      │ unpublish (back to draft, URL 404s → 410 with note)      │
      └───────────────────────────────────────────── Published ──┤
                                                    archive      ▼
                                                           ┌──────────┐
                                                           │ Archived │  stays readable, "outdated" banner,
                                                           └──────────┘  out of search and lists, noindex
```

| State | Who sees it | Meaning |
|---|---|---|
| Draft | authors, editors | Being written. Can be shared for comment with a preview link (3.5). |
| In review | authors, editors | Waiting for an editor. Appears in the editors' queue and on their home "Your week" list. |
| Scheduled | authors, editors | Approved, goes live at `publish_at` (a scheduler job every 5 minutes, see `SIMS_Portal/jobs`). |
| Published | per visibility | Live. |
| Archived | per visibility | Kept for history and links. It shows a banner ("This article is archived and may be out of date. See *newer article*") and is left out of search, lists and the sitemap. |

Unpublishing takes an article back to Draft. Its URL then returns **410 Gone** with a short "this article was withdrawn" page, so search engines drop it. If a replacement is chosen, the URL returns a 301 to it instead.

### 3.2 Review

- An author submits a draft with an optional note. Notifications go to the editors of the article's category, or all editors if none are scoped. Delivery uses the existing notifications module and preferences: email or Slack DM, with an in-app item on the home page.
- The editor opens the review screen: the rendered article, a **diff against the published version** (or against the previous submission when it is resubmitted), the publishing checks (3.6) and the review thread. Decisions are **Approve and publish**, **Approve and schedule**, or **Request changes** (a note is required). This mirrors `ProductReviewEvent`: every step is a `learn_review_event` row.
- **Four-eyes rule** (from the meta-guide: "reviewed by at least one other person with write access"): an editor can't approve their own revision while another editor for that category exists. Two cases are exempt:
  - **Minor edit:** a checkbox for typos and link fixes, where the diff is small (for example under 5% of characters and no heading or structure changes). The editor publishes it directly and it is logged as minor.
  - **Admin override,** logged with a reason.
- A resubmission notifies the reviewer who asked for changes, not all editors. The 2.0 product reviews do the same (owner decision 10).

### 3.3 Editing a published article

Editing a live article must not change it for readers until the edit is reviewed. The model separates **the published revision** from **the head revision**:

- `learn_article.published_revision_id` is what readers see.
- Saving creates new revisions. The article shows "Published, with unpublished changes". Submitting the head revision for review works as above, and publishing moves `published_revision_id` to it.
- Any member can **propose a change** to a published article they don't author ("Suggest an edit"). It opens the editor on a copy of the published revision. Their revisions go to the author and the editors as a review request, much like a pull request. Accepted proposers are credited as contributors.

### 3.4 Revisions and diffs

- Every explicit **Save** writes an immutable `learn_revision` row holding the full Markdown, title, summary and an optional change note. Articles are small, so full snapshots are simpler than deltas: 66 articles at about 10 saves each is a few MB.
- **Autosave** does not create revisions. It upserts one `learn_autosave` row per user per article every few seconds while typing (htmx `hx-trigger="input changed delay:3s"`) and mirrors it to `localStorage` through Alpine for offline safety. On reopening, a newer autosave than the head gives "Restore unsaved changes from 14:32?".
- **Concurrency:** a save sends `base_revision_id`. If the head has moved on since then, the save is refused with a 409 and a three-way view (yours, theirs, base). The author resolves it by hand, with no automatic merge. A light "L. Demo is also editing" notice comes from the autosave rows (another user's autosave in the last 2 minutes). No websockets.
- **Diff view:** server-side `difflib` on Markdown lines, refined to word level within changed lines. It is shown in two modes: **source** (Markdown, unified) and **rendered** (each changed block of the rendered HTML highlighted with `<ins>`/`<del>`, by diffing the block lists). Any two revisions can be compared, and any revision can be restored. A restore creates a new revision whose `kind` is `restore`; history is never rewritten.
- Metadata changes (tags, category, SEO fields, visibility) are stored on the revision too (`meta` JSONB), so the diff shows "Tags: +QGIS −ArcGIS".

### 3.5 Preview

- **Live preview pane** in the editor: htmx posts the textarea to `POST /learn/render` (debounced 600 ms, and only while the pane is visible). It returns the HTML fragment from **the same renderer and the same article CSS** as the public page, so the preview matches the published article. On phones the pane becomes a Write / Preview tab switch.
- **Full-page preview:** `/learn/<id>/preview?rev=<n>` shows the real article template with a "Preview: not published" bar, plus a visitor / member toggle to check members-only references.
- **Share a draft for comment:** a signed, expiring token link (`/learn/p/<token>`, stored hashed, shown once, revocable). This follows the intake-token pattern (owner decision 15). Signed-in members can read it without being authors. It is useful for subject-matter reviewers who aren't editors.

### 3.6 Publishing checks

The meta-guide's checklist becomes automatic checks. They are shown live in the editor's side panel (an htmx fragment refreshed with the preview) and again at review:

| Check | Level |
|---|---|
| Summary present, 50 to 300 characters | blocker |
| Title present, ≤ 90 characters; slug valid and unique | blocker |
| No H1 in the body (the title is the H1); no skipped heading levels; at least one H2 when over 400 words | warning |
| Every image has alt text (or is explicitly marked decorative) | blocker |
| Embeds only from the allow-list | blocker (they won't render otherwise) |
| Internal `[[ ]]` references resolve, and their visibility suits the article (a public article linking a members-only product warns that visitors will see plain text) | warning |
| External links: none to private Drive or Dropbox folders without a "(members)" note; no hot-linked images from other hosts (they are offered for re-upload) | warning |
| Category and at least one tag set | blocker |
| Reviewed by another editor | blocker (see 3.2) |
| Reading time, word count, last verified date | info |

### 3.7 Freshness

The current posts were mostly written in Nov 2023. Some were updated in late 2026 and many were not. The model has `last_verified_at` and `review_interval_months` (default 12, per category). An article past due shows "Last checked Mar 2025" on the public page. Its authors and the category editors get a monthly "Articles to re-check" item, and **Mark as still accurate** is a one-click action that stamps `last_verified_at` without a new revision. Reader feedback ("This is outdated", "Something is wrong") goes to the same queue.

---

## 4. Authoring format and editor: options compared

| | (a) Markdown textarea + Alpine toolbar + htmx server preview | (b) Markdown with CodeMirror 6 (vendored bundle) + server preview | (c) Block / rich-text editor: Tiptap (ProseMirror) | (d) EasyMDE | (e) Toast UI Editor |
|---|---|---|---|---|---|
| Build step | **None** (fits the 07-build-contract rule "no npm, no imports") | Needs a one-off prebuilt bundle (Rollup) vendored as a file | Yes: npm + bundler (Tiptap is ESM-only with many packages) | None (UMD), but CodeMirror 5 inside | None (UMD) |
| JS weight (gzip) | ~3 KB of our own | ~130 to 180 KB | ~120 to 250 KB plus extensions | ~90 KB + CSS | ~250 KB+ |
| Maintenance risk | None (our code) | Low (CM6 active) | Medium (fast-moving, Pro extensions licensed) | High (CM5 legacy, sporadic releases) | High (releases slowed since 2023) |
| Accessibility | **Best**: a native textarea; every screen reader, voice-control and mobile keyboard works | Good (CM6 put real work into it) | contenteditable: OK, but toolbars, node views and custom blocks need care | Mixed | Mixed; WYSIWYG mode weak |
| Storage format | Markdown (portable, diffable, greppable) | Markdown | JSON doc or HTML (diffs are noisy; lock-in to schema) | Markdown | Markdown |
| Diffs and review | Clean line diffs | Clean | Needs JSON-aware diff or HTML diff | Clean | Clean |
| Paste from Google Docs / Word | Server conversion (HTML → Markdown) on paste | Same | **Best native** | Plain text only by default | Decent |
| Non-technical authors | Toolbar + preview + help; Markdown is the hurdle | Same, with syntax colouring | **Easiest** | Easy | Easy |
| Phones / slow links | Best | OK | Heavy | OK | Heavy |
| RTL / Arabic | Native `dir="auto"` | Good | Good | Weak | Weak |
| Safe rendering | Server, one renderer, raw HTML off | Same | Must sanitise stored HTML/JSON on render | Same as (a) | Same as (a) |

**Recommendation: (a) now, with (b) as an optional later upgrade, and not (c).**

Reasons:

1. **It fits the platform.** 2.0 has no build step, loads htmx and Alpine from jsDelivr with SRI, and keeps JS small (50 to 60 KB shell budget). A textarea editor is about 150 lines in `static/js/v2/learn-editor.js`, plus one htmx endpoint. Tiptap would add the first npm toolchain to the project for one screen.
2. **The authors are IM specialists.** The content is code, steps and screenshots. Most current authors already write Python, SQL and XLSForm, and 27 of 66 posts contain code. Markdown is a natural fit, and the toolbar covers the rest.
3. **Markdown gives clean revisions, diffs and reviews.** Line diffs read like a pull request. Stored HTML or ProseMirror JSON produces noisy diffs and ties the content to an editor version.
4. **Accessibility and field conditions.** A native textarea works with every assistive technology, on old Android phones and offline (with `localStorage` autosave). It doesn't depend on 200 KB of editor JS loading over 3G.
5. **Pasting from Google Docs is the main argument for WYSIWYG, and it can be handled on the server.** On `paste` with `text/html` in the clipboard, the editor posts the HTML to `/learn/paste`. The server converts it with the importer used for WordPress (**markdownify** plus clean-up rules: drop Google's `<b style="font-weight:normal">` wrappers and `docs-internal-guid` spans, convert their tables and lists, turn images into "re-upload" placeholders) and returns Markdown to insert at the cursor. One converter covers both import and paste.
6. **The way out stays open.** Because storage is Markdown, swapping the textarea for CodeMirror 6 (syntax colouring, better autocomplete) or adding a WYSIWYG mode later changes nothing in the data model or renderer. Upgrade to (b) only if authors ask for it after launch.

### 4.1 The editor (what the textarea gets)

Alpine component `learnEditor` (registered in `v2_scripts`, under 30 lines per method, as the build contract requires):

- **Toolbar** (`role="toolbar"`, roving tabindex, every button labelled): Heading (H2/H3), Bold, Italic, Link, Inline code, Code block (language picker), Bulleted list, Numbered list, Checklist, Quote, Table (inserts a 3×3 GFM skeleton), Image, File, Callout (menu: Note, Tip, Warning, Caution), Collapsible, Embed, Portal link (`[[`), Help.
- **Shortcuts:** Ctrl/Cmd+B, I, E (inline code), Shift+7 / Shift+8 (lists), Ctrl/Cmd+Shift+K for links. **Not Ctrl/Cmd+K**, which the shell reserves for the palette (07-build-contract §6). Tab and Shift+Tab indent list items only when the caret is in a list; otherwise Tab leaves the field, so keyboard users are not trapped (WCAG 2.1.2). A visible hint, "Press Esc then Tab to leave the editor", covers code blocks.
- **Smart list continuation:** Enter in a list adds the next bullet or number; Enter on an empty item ends the list.
- **Drag and drop, or paste an image:** upload starts at once with a progress row and inserts `![](learn-media:123)` at the caret. The alt-text dialog opens immediately; skipping it leaves a blocker in the checks.
- **`[[` autocomplete:** a listbox popup (`aria-activedescendant`) backed by the existing palette search (`/search/palette.json`), extended with products, badges and articles. See 7.
- **Outline panel:** the H2/H3 tree from the last render, so authors see the table of contents readers will get. Clicking a heading jumps the textarea to that line.
- **Word count, reading time, "Saved 14:32" status** in an `aria-live="polite"` region. Autosave failures show a warning toast and keep retrying; the local copy stays.
- **Layout:** Write | Split | Preview segmented control (`$store.prefs` remembers the choice). Split is the default at ≥ 1280px, tabs below that.
- **Font:** IBM Plex Mono at `--fs-md` in the textarea. `dir="auto"` per article, plus `lang` from the article language, so Arabic articles edit right to left.
- **Without JS** the page is a working form: textarea, fields, Save button. Preview becomes a "Preview" submit button that renders the full page.

---

## 5. Rendering and sanitising

One function, `learn/render.py::render(markdown, *, viewer_class) -> RenderResult(html, toc, refs, media_ids, checks, text)`. The editor preview, the public page, the diff view and the search indexer all call it.

Pipeline:

1. **Parse** with `markdown-it-py` (`commonmark` preset, `html=False` so raw HTML in the source is shown as text and never rendered; `linkify=True`; `typographer=True`) plus `mdit-py-plugins`: `tasklists`, `footnote`, `container` (callouts and details), `anchors` (heading ids for the table of contents), `deflist`, and `attrs` restricted to `{width}` on images and `{.button}` on links. Add GFM tables (`enable('table')`).
2. **Custom rules** (small, ours): `[[kind:id|label]]` references, `::embed[url]` and bare allow-listed URLs on their own line, `::download[...]`, `learn-media:` image sources, figure plus caption (an image followed by an italic line, or the image title).
3. **Code** is highlighted on the server with **Pygments** (already a dependency), using CSS classes mapped to tokens for light and dark. Readers download no Prism. A small Alpine "Copy" button sits on each block.
4. **Sanitise** the result with **nh3** (Rust *ammonia* bindings; bleach is deprecated): an allow-list of tags, attributes and classes (`learn-callout--tip`, Pygments' `hl-*`, and so on). URL schemes are limited to `https`, `http`, `mailto` and relative. Every external link gets `rel="noopener noreferrer"`, and `nofollow` too when the article is from a non-editor. Embeds are **substituted after sanitising**: the sanitiser sees a placeholder `<sims-embed data-id="3">` and the embed renderer then puts in the vetted iframe. Article content therefore can never produce an iframe by itself.
5. **Cache:** the published revision's HTML is stored on the article (`rendered_html`, plus `renderer_version`). It is rebuilt on publish and when `renderer_version` changes (a CLI command re-renders everything). **References are resolved when the page is viewed**, not when it is saved (7.2), because names, statuses and visibility change. The stored HTML keeps `<sims-ref>` placeholders, and a cheap pass (one batched query per kind) fills them for the current viewer.

Side finding: the existing `markdown` Jinja filter (`SIMS_Portal/__init__.py:134`, Python-Markdown 3.3.7) and the story renderer (`stories/routes.py:53`) pass **raw HTML through unsanitised**. That is a stored-XSS path through member bios and response stories. Once `learn/render.py` exists, point both at it in a safe "basic" profile (no embeds, no refs). Fix this independently and early.

---

## 6. Media: images and files

### 6.1 Upload

- `POST /learn/media` (multipart, CSRF header, progress via XHR) takes images (PNG, JPEG, WebP, GIF, SVG not allowed) up to 10 MB, and files (pdf, docx, xlsx, pptx, csv, zip, ai, qgz and other library formats) up to 50 MB.
- **Images:** Pillow (already a dependency) checks they decode, strips EXIF and GPS data (screenshots of field maps can carry locations), and stores the original plus WebP variants at 800 px and 1600 px wide. The page uses `srcset`, `loading="lazy"` and explicit width and height. A typical screenshot shrinks from about 400 KB PNG to about 60 KB WebP.
- **Storage keys:** `learn/media/<yyyy>/<mm>/<uuid>/<slug-of-filename>.<ext>` and `.../w800.webp`, `.../w1600.webp`, through `storage.get_storage()`. Locally that is `LocalStorage`; in production it is the existing `sims-portal-uploads` bucket (owner decision 3: one bucket, new prefix).
- **Deduplication** by SHA-256: re-uploading the same screenshot reuses the stored object.
- **Alt text** is stored per use, in the Markdown (`![alt](learn-media:123)`), with a default on the media row that pre-fills the dialog.
- A **media library** picker (drawer, htmx) lists your uploads and the article's, with search, so images can be reused across a series.

### 6.2 Files and downloads

There are two ways to offer a file:

1. **Attach to the article:** `::download[Basemap style files](learn-media:456)` renders a download card (icon, name, "ZIP · 4.2 MB", a short description). This suits small companion files.
2. **Reference a library template** (preferred for anything reusable): `::download[product:1234]` renders the template's card from the Portal library, with its licence, version and permission check. The file is versioned and reviewed in one place instead of a stale copy in an article. Today's Dropbox and Drive button links become this during migration where the template already exists in the library.

### 6.3 Serving and visibility

- Images and files are served from `GET /learn/media/<id>/<variant>`. A media item is **public** when any published, public article uses it, **members** otherwise, and **admins** when only removed content uses it. The `learn_media_use` table, recomputed on every save and publish, provides this. The same idea is used for `upload_visibility()` in `permissions.py`; add a `learn/` branch there.
- Public media get `Cache-Control: public, max-age=31536000, immutable`, which is safe because keys contain a UUID. They are streamed through CloudFront rather than redirected to a presigned URL, so they cache and the page doesn't pay a redirect for each screenshot. Members-only media keep the presigned redirect with `no-store`.

---

## 7. Components, embeds and Portal links

### 7.1 Components (Markdown syntax → rendered)

| Need | Syntax | Renders as |
|---|---|---|
| Callout | `:::note`, `:::tip`, `:::warning`, `:::caution`, each with an optional title: `:::tip Before you start` | `<aside class="learn-callout learn-callout--tip" role="note">`, with icon, title and body, using the `--st-info/success/warning/danger` tokens. Always icon + word, never colour alone. |
| Collapsible | `:::details Show the full script` | `<details><summary>` |
| Steps | a normal numbered list; `:::steps` wraps it for the large numbered "step" style with an optional screenshot per step | `<ol class="learn-steps">` |
| Figure with caption | `![Alt](learn-media:12 "Caption")` | `<figure><img><figcaption>` |
| Image size | `![Alt](learn-media:12){width=50%}` | only `25/33/50/66/75/100%` allowed |
| Download | `::download[Label](learn-media:45)` or `::download[product:1234]` | download card (6.2) |
| Button link | `[Open the template](https://...){.button}` | secondary button style |
| Keyboard keys | `<kbd>` isn't available (raw HTML is off), so `[[kbd:Ctrl+Shift+P]]` | `<kbd>` sequence |
| Table, footnotes, task list, code with language | GFM / plugin syntax | styled with tokens |

The toolbar inserts every one of these, so authors don't need to remember the syntax. The Help drawer lists them with examples.

### 7.2 Portal references `[[kind:id]]`

| Kind | Example | Renders (allowed) | Renders (viewer can't see it) |
|---|---|---|---|
| `emergency` | `[[emergency:412]]` | status pill + name, linked | Removed: plain "an emergency" |
| `member` | `[[member:88]]` | avatar + name, linked to profile | profile hidden (`can_view_profile` false): name only, no link |
| `product` | `[[product:1234]]` | product mini-card (thumbnail, type, emergency) | members-only, visitor: title + "members only" lock badge, no link |
| `badge` | `[[badge:7]]` | badge art + name | — (public) |
| `article` | `[[article:creating-a-basemap-in-qgis]]` | title link (follows slug redirects) | unpublished: plain text (warning in checks) |
| `acronym` | `[[acronym:IM]]` | `<abbr>` with expansion | — |
| `skill`, `ns`, `template` | `[[skill:GIS]]` … | tag / link | — |

- The label is optional (`[[product:1234|the 3W template]]`). Otherwise the current name is used, so renames flow through.
- Resolution runs **when the page is viewed**, with the permission rules from `permissions.py`, so a public article never leaks a members-only title. This is the "never expose to a visitor what a visitor page wouldn't" rule from 07-build-contract §10.
- Each save extracts references into `learn_link`, which gives **backlinks**: product pages show "How-to articles" (replacing `Documentation.portfolio_id` and `can_connect_documentation`), emergency pages show "Articles from this response", and badge pages show "Learn more".
- Autocomplete: typing `[[` opens the picker. Typing `[[product:` limits it to products. Results come from the palette search endpoint.

### 7.3 Embeds: an allow-list, rendered as click-to-load facades

| Provider | Accepted URL forms | Rendered as |
|---|---|---|
| YouTube | `youtube.com/watch?v=`, `youtu.be/` | `youtube-nocookie.com/embed/<id>` |
| Vimeo | `vimeo.com/<id>` | `player.vimeo.com/video/<id>?dnt=1` |
| Google Slides / Docs (published) | `docs.google.com/presentation/d/e/.../pub` | `/embed` form |
| Power BI (Publish to web) | `app.powerbi.com/view?r=` | as-is |
| ArcGIS Online / StoryMaps / Experience | `*.arcgis.com/apps/...`, `storymaps.arcgis.com/stories/<id>` | as-is |
| Observable | `observablehq.com/embed/...` | as-is |
| Flourish | `public.flourish.studio/visualisation/<id>` | `/embed` |
| GitHub Gist | `gist.github.com/<user>/<id>` | **not an iframe**: fetched server-side once (cached) and rendered as a highlighted code block with a source link (gists embed via `document.write` scripts, which the CSP should not allow) |

- An embed is written as a bare URL on its own line or as `::embed[Caption](url)`. URLs that aren't on the list render as an ordinary link card, never an iframe.
- **Facade first:** a poster (YouTube thumbnail fetched and cached server-side, or a provider tile) with "Load video (YouTube)". The iframe only loads on click. This saves bandwidth on 3G, keeps tracking off until the reader opts in, and works in Lite mode.
- The iframe gets `sandbox="allow-scripts allow-same-origin allow-presentation allow-popups"`, a `title` (required in the embed dialog), `loading="lazy"`, `referrerpolicy="strict-origin-when-cross-origin"` and a 16:9 aspect-ratio box.
- **CSP:** `frame-src` and `img-src` (for posters) get the allow-listed origins **only on `/learn/*` responses**. That needs a small per-blueprint override of `SECURITY_HEADERS` in `security.py`, so the rest of the Portal keeps the tight policy.

---

## 8. Taxonomy

| Level | Cardinality | Managed by | Purpose |
|---|---|---|---|
| **Category** | exactly one per article | admins | Navigation and ownership (editor scoping, review interval). Start with the 9 current categories, possibly merged to 6 or 7 (for example, "Style Guidance" into "Information Design"). **Not in the URL.** |
| **Article type** | one: Guide, Tutorial, Reference, Checklist | fixed list | From the meta-guide; drives the template hint and a badge on cards. |
| **Tags** | 0 to 8 | members pick existing ones; editors create, rename and merge | Topics: QGIS, Kobo, Power BI, 3W… The 44 current tags carry over after a clean-up (merge "Des"/"Design", and so on). **Tools** come from the library's `vocab.SOFTWARE` list, so Learn and the template library share one tool vocabulary and filter. |
| **Hazards, regions, languages** | optional | fixed lists from `library/vocab.py` | Same facets as the template library, so "Flood" finds articles and templates. |
| **Learning path** | ordered, many-to-many | editors | Curated sequences ("New remote supporter", "GIS: from zero to basemap", "Running a response as SIMS Co"). Sections, optional items, estimated time, prev/next on each article in the path, progress for signed-in members (later: a badge on completing a path). |
| **Skills** | optional link to `Skill` | editors | "Articles that build this skill" on profile skill chips, and the reverse. |

---

## 9. URLs, slugs and redirects

- Canonical URL: **`/learn/<slug>`**. The category stays out of the path, so recategorising never breaks a link (WordPress uses `/<category>/<slug>/`).
- Slug: generated from the title (ASCII-folded, lowercase, hyphens, ≤ 80 characters), editable freely **until first publish**. After that, changing it asks for confirmation and writes a `learn_redirect` row from the old path.
- `learn_redirect(from_path → article or URL, 301)` is checked by the `/learn` 404 handler. A hit counter shows which old links still get traffic.
- **learn-sims.org cut-over:** every WordPress permalink (`/<category>/<slug>/`, `/?p=<id>`, `/category/<cat>/`, `/tag/<tag>/`, `/wp-content/uploads/...` images and files, `/feed/`) is imported as redirect rows (posts from `legacy_url`). The old domain then points at a tiny redirect service, or CloudFront with a CloudFront Function holding the map, which issues 301s to `rcrcsims.org/learn/...`. Keep it for at least two years: these URLs are in PDFs, Slack history and product footers. The 19 links from rcrcsims.org templates to learn-sims.org get updated in code.
- Old WordPress post IDs (`legacy_wp_id`) are kept for the importer's idempotency.

## 10. SEO and sharing

Per article, all optional, each with a sensible default and a live preview card in the editor's "Sharing" panel:

- **SEO title** (default: title) and **meta description** (default: summary).
- **Social image** (default: first image, otherwise a generated card with title, category and the SIMS mark, rendered by Pillow on publish).
- **Canonical URL** (for articles republished from elsewhere), and a **noindex** toggle.
- Output: `<title>`, meta description, Open Graph and Twitter tags, `<link rel="canonical">`, JSON-LD `TechArticle` (headline, author names, datePublished, dateModified, image). Avoid `HowTo`, which Google no longer shows as a rich result.
- `/learn/sitemap.xml` (public, published, not archived, `lastmod` = last publish), referenced from `robots.txt`; `/learn/feed.xml` (Atom).
- Members-only and admins-only articles are never in the sitemap or feed and send `X-Robots-Tag: noindex`. The `SIMS_ENVIRONMENT` noindex header on staging already covers non-production environments.

## 11. Search

- **Postgres full-text search**: no new service. `learn_article.search_vector` is a stored `tsvector` built from the published revision: title (weight A), summary and tags (B), headings (B), body text (C), code (D, `simple` config so identifiers aren't stemmed). It uses the `english` config by default and `simple` for non-English articles, with a GIN index. Queries use `websearch_to_tsquery` (quoted phrases, `-exclusions`) and `ts_rank_cd`; snippets come from `ts_headline`.
- **`pg_trgm`** on titles and tags gives typo tolerance ("qgsi" → QGIS) and powers the `[[article:` autocomplete.
- Results respect visibility. Visitors search public articles only.
- **The command palette** gains an "Articles" group. The build contract lists "palette does not search documentation" as a gap, and this closes it. In-article search covers the headings of the current page.
- **Editors' search** in Manage also matches drafts and authors.
- No Elasticsearch or Algolia: about 70 to 300 articles is far within what Postgres handles.

## 12. Other decisions

- **Comments:** none at launch (WordPress comments are near-empty). Instead: **"Suggest an edit"** (3.3), **"Report a problem / outdated"** feedback (to authors and editors), and **"Was this helpful?"** (anonymous counts). Discussion happens in Slack.
- **Translations:** an article has `language`. A translation is a separate article linked through `translation_group_id`, with a language switcher on the page. Translations go through the same review flow. RTL works through `dir` on the article body.
- **Authorship credit:** multiple authors with an order. Legacy WordPress authors map to Portal members where possible; otherwise a `display_name`-only author row is used (no account needed).
- **Licence:** default "CC BY 4.0", or "IFRC network" for internal ones, shown in the footer of each article. Reuses `vocab.LICENSES`.
- **Print / PDF:** a print stylesheet (people take guides into the field). No server-side PDF.
- **Offline:** the service-worker plan (03 §6.4) can add "Save for offline" on articles and paths. Articles are light because images are lazy and served as WebP.

---

## 13. Data model sketch

All new tables are prefixed `learn_`. Timestamps are UTC. JSONB is used for small lists, following `ProductTemplate`.

```text
learn_category
  id PK, slug UNIQUE, name, description, icon, position INT,
  review_interval_months INT DEFAULT 12, created_at

learn_article
  id PK
  slug VARCHAR(80) UNIQUE NOT NULL
  status VARCHAR(12) NOT NULL          -- draft | in_review | scheduled | published | archived
  visibility VARCHAR(8) NOT NULL       -- public | members | admins
  article_type VARCHAR(12) NOT NULL    -- guide | tutorial | reference | checklist
  category_id FK learn_category
  language VARCHAR(8) DEFAULT 'en', translation_group_id INT NULL
  head_revision_id FK learn_revision NULL        -- latest saved
  published_revision_id FK learn_revision NULL   -- what readers see
  -- denormalised from the published revision, for lists, feeds and search:
  title, summary, rendered_html TEXT, renderer_version INT, toc JSONB,
  word_count INT, reading_minutes INT, cover_media_id FK learn_media NULL
  search_vector TSVECTOR (GIN index); title trigram index
  -- SEO
  seo_title, seo_description, social_media_id FK learn_media NULL, canonical_url, noindex BOOL
  -- lifecycle
  publish_at TIMESTAMP NULL (scheduled), first_published_at, last_published_at,
  archived_at, archived_reason, superseded_by_id FK learn_article NULL,
  last_verified_at, last_verified_by_id FK user
  facets JSONB: {tools:[], hazards:[], regions:[]}
  licence VARCHAR(100)
  created_by_id FK user, created_at, updated_at
  lock_version INT                     -- optimistic locking on metadata edits
  legacy_wp_id INT NULL UNIQUE, legacy_url TEXT NULL

learn_revision                         -- immutable snapshots
  id PK, article_id FK (CASCADE), number INT  (UNIQUE article_id, number)
  title, summary, body_md TEXT, meta JSONB   -- tags, category, facets, SEO, visibility at that time
  kind VARCHAR(10)                     -- save | restore | import | proposal | minor
  note TEXT                            -- change summary
  base_revision_id FK learn_revision NULL
  author_id FK user (SET NULL), created_at
  body_sha256                          -- skip no-op saves

learn_autosave                         -- one rolling row per editor per article
  article_id FK, user_id FK, PRIMARY KEY (article_id, user_id)
  title, summary, body_md, base_revision_id, saved_at

learn_article_author
  article_id FK, position INT, user_id FK user NULL, display_name,  -- display_name for legacy and removed authors
  role VARCHAR(12)                     -- author | contributor
  PRIMARY KEY (article_id, position)

learn_tag              id PK, slug UNIQUE, name, merged_into_id NULL
learn_article_tag      article_id FK, tag_id FK, PK (article_id, tag_id)

learn_review_event                     -- mirrors product_review_event
  id PK, article_id FK, revision_id FK
  action VARCHAR(20)   -- submitted | resubmitted | changes_requested | approved | published
                       -- | scheduled | unpublished | archived | restored | verified | minor_published
  actor_id FK user, note TEXT, minor BOOL, override_reason TEXT NULL
  via VARCHAR(10) DEFAULT 'web', created_at

learn_editor
  id PK, user_id FK user, category_id FK learn_category NULL (NULL = all), created_by_id, created_at
  UNIQUE (user_id, category_id)

learn_media
  id PK, storage_key VARCHAR(500), kind VARCHAR(8)  -- image | file
  filename, content_type, size_bytes BIGINT, width INT, height INT
  variants JSONB                        -- {"w800": key, "w1600": key}
  sha256 CHAR(64) INDEX, default_alt TEXT, caption TEXT
  uploaded_by_id FK user, created_at
  visibility VARCHAR(8)                 -- derived cache: public | members | admins

learn_media_use                         -- recomputed on save and publish
  media_id FK, article_id FK, revision_id FK, PK (media_id, revision_id)

learn_link                              -- extracted [[refs]], for backlinks and link checks
  article_id FK, revision_id FK, kind VARCHAR(12), target_id INT NULL, target_slug VARCHAR NULL
  INDEX (kind, target_id)

learn_external_link                     -- link checker results (weekly job)
  id PK, article_id FK, url TEXT, status INT, checked_at, failing_since NULL

learn_redirect
  id PK, from_path VARCHAR UNIQUE, article_id FK NULL, to_url TEXT NULL, status_code SMALLINT DEFAULT 301,
  hits INT DEFAULT 0, last_hit_at, created_at, source VARCHAR(12)  -- slug_change | wordpress | manual

learn_preview_token
  id PK, article_id FK, token_sha256 CHAR(64) UNIQUE, created_by_id, expires_at, revoked_at

learn_path
  id PK, slug UNIQUE, title, summary, visibility, status (draft | published), cover_media_id,
  estimated_minutes, created_by_id, created_at, updated_at
learn_path_item
  path_id FK, position INT, article_id FK, section_label NULL, optional BOOL,  PK (path_id, position)
learn_path_progress (later)
  path_id, user_id, article_id, completed_at

learn_feedback
  id PK, article_id FK, revision_id FK, user_id FK NULL, kind VARCHAR(12)  -- helpful | not_helpful | outdated | error
  note TEXT, created_at, resolved_by_id NULL, resolved_at NULL
```

Migration from the existing `documentation` table: each row maps to an imported `learn_article` (matched by URL). Its `portfolio_id` becomes a `learn_link(kind='product')` backlink. `/documentation` and `/add_documentation` redirect to `/learn` and `/learn/new`. `can_add_documentation`, `can_set_documentation_author` and `can_connect_documentation` are replaced by the rules in §2.

## 14. Routes

Blueprint `learn` (`SIMS_Portal/learn/`). Fragments follow the build contract: same view, with `HX-Request` returning `templates/learn/_*.html`.

**Public (reading)**

| Method | Path | Notes |
|---|---|---|
| GET | `/learn` | Home: search, categories, paths, recently updated, featured |
| GET | `/learn/search?q=&category=&tag=&type=&tool=` | Full-text search; htmx live results |
| GET | `/learn/<slug>` | Article (published; or preview for authors and editors with `?rev=`) |
| GET | `/learn/category/<slug>` | Category listing |
| GET | `/learn/tag/<slug>` | Tag listing |
| GET | `/learn/paths` · `/learn/paths/<slug>` | Learning paths |
| GET | `/learn/media/<int:id>/<variant>` | Images and files (visibility-checked; public = immutable cache) |
| GET | `/learn/p/<token>` | Shared draft preview (signed in) |
| POST | `/learn/<slug>/feedback` | Helpful / outdated / error (rate-limited) |
| GET | `/learn/sitemap.xml` · `/learn/feed.xml` | |
| — | 404 handler under `/learn/*` | Looks up `learn_redirect` |

**Authoring (signed in)**

| Method | Path | Notes |
|---|---|---|
| GET | `/learn/manage` | Article list (tabs: Mine, Needs review, Drafts, Scheduled, Published, Re-check due, Archived); htmx filter bar |
| GET, POST | `/learn/new` | Create a draft (title, type, category), then go to the editor |
| GET | `/learn/<int:id>/edit` | The editor |
| POST | `/learn/<int:id>/save` | New revision (`base_revision_id` → 409 on conflict) |
| POST | `/learn/<int:id>/autosave` | htmx, upserts `learn_autosave`; returns the "Saved hh:mm" status |
| POST | `/learn/render` | htmx: Markdown → preview fragment + outline + checks (out-of-band swaps) |
| POST | `/learn/paste` | Clipboard HTML → Markdown |
| GET | `/learn/<int:id>/checks` | Publishing-checks fragment |
| GET | `/learn/refs?q=&kind=` | `[[` autocomplete (wraps the palette search) |
| POST | `/learn/<int:id>/submit` | Request review (note) |
| POST | `/learn/<slug>/propose` | Start a proposed change on a published article |
| GET | `/learn/<int:id>/review` | Review screen (rendered + diff + checks + thread) |
| POST | `/learn/<int:id>/review` | `approve` / `approve_schedule` / `request_changes` |
| POST | `/learn/<int:id>/publish` | Editors: publish now or at `publish_at`; `minor=1` |
| POST | `/learn/<int:id>/unpublish` | Back to draft; 410 or 301 to a replacement |
| POST | `/learn/<int:id>/archive` · `/unarchive` | With `superseded_by` |
| POST | `/learn/<int:id>/verify` | "Still accurate" stamp |
| POST | `/learn/<int:id>/delete` | Admins; drafts only, otherwise archive |
| GET | `/learn/<int:id>/revisions` | History list |
| GET | `/learn/<int:id>/diff?from=&to=&mode=source\|rendered` | Diff |
| POST | `/learn/<int:id>/revisions/<int:n>/restore` | Creates a `restore` revision |
| POST | `/learn/<int:id>/preview-links` · DELETE `/learn/preview-links/<id>` | Share a draft |
| POST | `/learn/media` | Upload (image or file); returns id + Markdown snippet |
| GET | `/learn/media/picker?q=&article=` | Media library drawer fragment |
| POST | `/learn/media/<int:id>` | Edit default alt text or caption |

**Admin**

| Method | Path |
|---|---|
| GET, POST | `/learn/manage/categories`, `/learn/manage/tags` (rename, merge), `/learn/manage/paths` (+ `/<id>/edit`, reorder) |
| GET, POST | `/learn/manage/editors` (grant or revoke, category scope) |
| GET, POST | `/learn/manage/redirects` (list with hits, add, delete) |
| GET | `/learn/manage/links` (broken links report) |

**API (later, under `/api/v1`)**: `GET /api/v1/learn/articles` (published public; `?updated_since=`), `GET /api/v1/learn/articles/<slug>` (Markdown + HTML). Useful for GO or other platforms to surface SIMS guides.

**Jobs** (in `jobs/scheduled.py`): `learn.publish_scheduled` (every 5 min), `learn.check_links` (weekly), `learn.recheck_reminders` (monthly), `learn.prune_autosaves` (daily; older than 30 days), `learn.orphan_media` (weekly report, no auto-delete).

**CLI:** `flask learn import-wordpress --since …` (idempotent by `legacy_wp_id`), `flask learn rerender`, `flask learn reindex`.

---

## 15. Dependencies

| Package | Status | Why |
|---|---|---|
| `markdown-it-py` 4.3.0 | already pinned | Parser |
| `mdit-py-plugins` | new, pure Python | Containers, footnotes, anchors, tasklists, attrs, deflist |
| `nh3` | new (wheel, Rust) | HTML sanitising; replaces any idea of bleach |
| `Pygments` 2.21 | already pinned | Code highlighting |
| `Pillow` 11.1 | already pinned | Image checks, EXIF strip, WebP variants, social cards |
| `markdownify` (+ `beautifulsoup4`) | new, pure Python | Paste and WordPress import (HTML → Markdown) |

No new JavaScript libraries. The editor is `static/js/v2/learn-editor.js` (Alpine component, about 150 to 250 lines) plus `static/css/v2/pages/learn.css` (`lrn-` prefix) for article and editor styles. It reuses `ui-*` components from `templates/v2/components.html`.

## 16. Phasing

1. **MVP (cut-over ready):** articles, categories, tags, the textarea editor with live preview, autosave, image and file upload, callouts, details, code, tables, footnotes, `[[article:]]` and `[[product:]]` references, review and publish with the four-eyes rule, revisions with source diff and restore, slugs and redirects, Postgres search plus palette, SEO basics, sitemap, the WordPress importer, legacy redirects. Fix the `markdown` filter XSS at the same time.
2. **Next:** scheduled publishing, proposals ("Suggest an edit"), rendered diff, all `[[ ]]` kinds with backlinks on Portal pages, embeds with facades plus the per-route CSP, learning paths, freshness reminders, feedback, link checker, shared preview links.
3. **Later, if asked:** CodeMirror 6 island (vendored prebuilt bundle), path progress and badges, translations UI, `/api/v1/learn`, offline "save for later".

## 17. Open questions for the owner

1. Should **any member** be able to write drafts (recommended; it matches `can_add_documentation` today), or only invited authors?
2. Who are the first **Learn editors**, and do we scope them by category?
3. Can an editor **self-publish minor edits** without a second reviewer (recommended: yes, logged)?
4. Should some articles (for example AWS, security headers and environment-variable runbooks under Portal Documentation) become **members-only or admins-only** after the move? Today they are public.
5. Do we keep the **learn-sims.org domain** redirecting for two or more years (recommended), and who controls its DNS?
6. What default **licence** for article content: CC BY 4.0?
