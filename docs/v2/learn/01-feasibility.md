# Folding learn-sims.org into the Portal: feasibility and content inventory

Status: research, 13 Dec 2026. Nothing has been built. All numbers come from learn-sims.org's public REST API (`/wp-json/wp/v2/...`), its sitemap, and pages fetched on 13 Dec 2026, plus a read of the Portal code on `v2/ideation`.

## Summary

learn-sims.org is a small, plain blog: **66 published posts, about 69,000 words, 225 media files (about 58 MB)**, 10 categories and 44 tags. Every post uses ordinary Gutenberg blocks (paragraphs, headings, lists, images, code). There are no custom post types, no members-only content, no forms in use, and only 6 comments in four years. The site carries a lot of plugin weight it does not use (Elementor, WooCommerce, Jetpack, AMP, Fluent Forms, Elementor AI and MCP endpoints) on a self-managed Apache server.

Nothing in the content needs WordPress. The recommendation is **Option A: a native "Learn" section in the Portal**, with articles stored as Markdown, a one-off importer, and 301 redirects from every learn-sims.org URL. Rough size: **about 3 to 4 weeks for one developer**, of which about a week is importing and checking the 66 articles.

## 1. Inventory of learn-sims.org

### 1.1 Content

| Item | Count | Notes |
|---|---|---|
| Posts (published) | 66 | No drafts or private posts visible; all format `standard`, no custom templates |
| Pages | 7 | None hold real content: `home` (Elementor landing page), `shop`, `cart`, `checkout`, `my-account` (WooCommerce leftovers), `sample-page`, an empty Arabic landing page |
| Categories | 10 (9 used) | All top level, no nesting. 10 posts are in two categories |
| Tags | 44 | 60 of 66 posts tagged. Most used: Design (20), Python (10), Administrators (9), SIMS Remote Coordinators (9). Half the tags are used once; one ("Des") is unused |
| Authors | 11 accounts, 10 with posts | Jonathan Garro 41, Katie Lilly 13, Alexei Schwab 3, Eero Sario 2, Dan Joseph 2, five others 1 each |
| Comments | 6 | Between Jan 2024 and Mar 2025. Comments are open on 64 posts |
| Media library | 225 files, about 58.5 MB | 203 PNG, 6 WebP, 1 JPEG, 6 PDF, 4 XLSX, 3 PPTX, 2 TXT. Largest file 16.6 MB; the rest are under 2 MB. 197 are not attached to a post |
| Featured images | 0 | No post uses one |
| Excerpts | 66 | Every post has an excerpt (WordPress generated or hand written) |

Posts per category: Portal Documentation 19, Geospatial 12, Data Transformation and Analysis 8, Resources and Standards 8, Information Design 7, Style Guidance 6, Web Visualization 6, Data Collection and Survey Design 5, SIMS Remote Coordination 5.

**Dates.** First post 30 Dec 2022, latest 8 Apr 2026. 54 posts carry the date 15 Nov 2023, which looks like a bulk move from an earlier structure (the Portal still links to old `/docs/sims-portal-documentation/...` URLs, which now 301 to the current ones). By year: 2022: 1, 2023: 54, 2024: 9, 2025: 0, 2026: 2. The site is mostly static; new writing is a few posts a year. The most recent edit was 12 Dec 2026.

**Length.** Median 704 words; shortest 32 (two XLSForm posts that are just a download link), longest 4,247 ("Creating a Basemap in QGIS").

| Words | Posts |
|---|---|
| Under 300 | 11 |
| 300 to 999 | 29 |
| 1,000 to 1,999 | 17 |
| 2,000 and over | 9 |

### 1.2 What the HTML contains

All 66 posts are Gutenberg block content. No Elementor in any post and no shortcodes (the bracketed strings found are Python and JavaScript inside code blocks).

| Block / feature | Occurrences | Posts | Notes |
|---|---|---|---|
| Paragraph | 873 | 66 | |
| Heading | 450 | 54 have h2 | Good for a table of contents |
| List | 233 | 58 | |
| Image | 104 blocks, 127 `<img>` | 35 | Screenshots mostly. **10 images point at the raw server IP (`52.206.44.88`) and fail with a certificate error in browsers today** |
| Code | 32 blocks | 19 | Mostly the "Highlighting Code Block" plugin (Prism, with language labels: Python, SQL, JSON, JS, HTML); a few core code blocks |
| Table | 9 | 4 | One uses the PublishPress (advgb) table block |
| Buttons | 7 | 4 | Download links styled as buttons |
| Quote | 4 | 1 | |
| Columns, group, spacer, separator | 16 | a few | Layout only; can be flattened |
| YouTube embed | 1 | 1 | "Badge overview"; 3 posts link to YouTube |
| Image gallery | 0 | 0 | |
| iframes other than YouTube | 0 | 0 | |
| Google Docs/Drive links | 8 | | Links, not embeds |
| Dropbox links | 16 | | Downloadable templates and sample data (CSV, ZIP, .ai, .gpl, XLSX). These live outside WordPress |
| Links to other learn-sims articles | 95 | | Need rewriting on import |
| Links to rcrcsims.org | 21 | | |

Downloadable files are a mix: 15 non-image files in the media library (handouts in EN and FR, example 3W trackers, briefing decks, XLSForm examples) and 16 Dropbox links.

### 1.3 Site features and plugins

| Feature | What is there | In use? |
|---|---|---|
| Theme | Neeon (commercial theme) with Elementor 4.3.5 | Elementor only on the home page |
| WooCommerce | Installed, with shop/cart/checkout pages | No: empty pages |
| Fluent Forms | Plugin loads CSS on every page | No form found in any post or page |
| Jetpack, Jetpack Boost | REST namespaces present | Possibly stats; no tracking script found in page source |
| AMP | Plugin present | `?amp=1` redirects back to the normal page, so effectively off |
| Akismet | Spam filter for comments | Yes, for the comment form |
| Elementor AI, Elementor MCP composer, WP abilities, `mcp` namespace | REST namespaces present | Editor tooling; adds attack surface on a public server |
| Highlighting Code Block | Prism highlighting with line numbers | Yes, 19 posts |
| PublishPress Blocks (advgb) | One table | Barely |
| Comments | WordPress comments with Akismet | 6 comments ever |
| Search | Standard WordPress search (`?s=`) | Yes, search box in header |
| Navigation | One menu: the 9 categories, plus "Remote Profiles" | Yes |
| Archives | `/category/<slug>/`, `/tag/<slug>/`, `/author/<slug>/`, paginated home (7 pages of 10) | Yes |
| RSS | `/feed/` | Available; unknown if anyone reads it |
| SEO | Core `wp-sitemap.xml` (posts, pages, categories, tags, users); OpenGraph and Twitter card tags on articles; `robots.txt` blocks only `/wp-admin/` | No SEO plugin |
| Analytics | No Google Analytics or similar script in page source | Jetpack stats possibly, server side |
| Members-only content | None. `my-account` is a WooCommerce stub | No |
| Hosting | WordPress 7.1.5 on Apache 2.4 / Debian, single server at `52.206.44.88` | Self managed: patching, backups and plugin updates fall on the team |

### 1.4 URL structure

- Articles: `https://learn-sims.org/<category-slug>/<post-slug>/` (permalink `/%category%/%postname%/`). A post in two categories lives under its first category; the other category path 301s to it.
- Category archives: `/category/<slug>/`. Tags: `/tag/<slug>/`. Authors: `/author/<slug>/`.
- `?p=<id>` and the old `/docs/sims-portal-documentation/<slug>/` paths 301 to current URLs.
- Media: `/wp-content/uploads/YYYY/MM/<file>`.

### 1.5 How the Portal points at it today

- 33 Portal templates and Python files mention learn-sims.org. The most linked pages are category pages (on role profile pages) and Portal Documentation articles such as `knowledge-management-overview`, `acronym-index`, `portfolio-overview`, `availability-tracking`. Five of these links still use the old `/docs/...` paths.
- The `Documentation` table (`models.py:305`) is a hand-typed list of article links (title, URL, category, summary, author, featured, optional product). `/documentation` lists them in the 2.0 style with client-side search and category chips. `/add_documentation` and `/portfolio/connect_documentation/<id>` let members add rows; connecting one also sets `Portfolio.learning_site_url`. `docs/v2/01-current-state.md` already flags "Documentation links typed in from WordPress" as a gap.
- `security.py` cites a learn-sims article as the reference for its headers.

### 1.6 Anything hard to reproduce outside WordPress?

Very little.

- **The block editor.** Authors get WYSIWYG editing, drag-and-drop images and a media library. This is the one real convenience lost. A Markdown editor with live preview and paste or drop image upload covers what these posts use.
- **Prism code highlighting** with language labels: easy server side with Pygments, which is already installed (it comes in with `rich`).
- **Comments**: 6 in four years. Drop them; point readers to Slack.
- **Jetpack stats**: replace with whatever the Portal uses, or nothing.
- Elementor, WooCommerce, AMP, Fluent Forms: unused; nothing to reproduce.

## 2. What the Portal already has

| Need | Exists today | Gap |
|---|---|---|
| Article model | `Documentation` (link list only), `Story` (one Markdown `entry` per emergency, with header image) | No article body, slug, status, revisions, categories or tags |
| Markdown | `Markdown==3.3.7` with a `markdown` Jinja filter (`__init__.py:134`) and a custom heading-class tree processor in `stories/routes.py`; `markdown-it-py` also installed | **The filter does not sanitise HTML.** Fine for admin-only stories, not for member-written articles. Needs `nh3` (or similar) plus `tables`, `fenced_code`, `toc` extensions |
| Code highlighting | Pygments 2.21 installed | Not wired into Markdown yet (`codehilite` extension) |
| File storage | `storage.py`: local or private S3 bucket, presigned downloads after a permission check | Articles are public, so images need a public, cacheable path (a public prefix or a route that streams with long cache headers) |
| Search | `ilike` filters per page (library, emergencies, portfolio); client-side filter on `/documentation` | No full-text search. Postgres `tsvector` on title + body is enough for 66 to a few hundred articles |
| Permissions | `permissions.py` has `can_add_documentation` (any signed-in member) and `can_set_documentation_author` | Add `can_edit_article` (author or admin) and `can_publish_article` (admin, or a "learning editor" role) |
| 2.0 design | `docs/v2/02-design-language.md`: IBM Plex, 68ch prose measure, quiet chrome, Lite mode, RTL with logical properties; components in `templates/v2/components.html`; `/documentation` already in 2.0 style | No long-form "prose" style yet (article typography, code, tables, callouts, TOC). One stylesheet |
| Public, indexable pages | Public pages exist; staging sends no-index (`SIMS_ENVIRONMENT`) | No `sitemap.xml`, no OpenGraph tags, no RSS |
| Security headers | CSP in `security.py` | YouTube embeds need `frame-src https://www.youtube-nocookie.com` (only one post needs it; a thumbnail link is also fine) |
| i18n | Flask-Babel, Arabic and RTL planned | Articles are English only today; two handouts exist in FR. Optional `language` field per article |

The Portal has every building block except a real article model, a sanitiser and a prose stylesheet. None of this is new territory for the codebase.

## 3. Options

### A. Native article system in the Portal (recommended)

A `Learn` section at `rcrcsims.org/learn/`, with an `Article` model (title, slug, category, tags, summary, body in Markdown, author and co-authors, status draft/published, published and updated dates, optional linked product, optional language), a simple revision table, and images and attachments in Portal storage. Categories and tags as small tables or a fixed list.

- One login, one design, one search, one deploy. Authors are already Portal members, so author pages link to member profiles.
- `Documentation` becomes either an Article or, for outside links, an "external article" row. Product walkthroughs link to real articles instead of pasted URLs; `Portfolio.learning_site_url` can point inside the Portal.
- The WordPress server, its plugins, theme licence and patching go away.
- Cost: build an editor and importer; authors lose WYSIWYG.

### B. Headless WordPress feeding the Portal

Keep WordPress as the editor; the Portal reads `/wp-json/wp/v2/posts` (on a schedule or cached per request) and renders in 2.0 style.

- Keeps the block editor and current accounts.
- Keeps the whole maintenance burden (the server, 10+ plugins, security updates) for a site that gains a few posts a year. Two logins, two permission systems.
- Rendering WordPress HTML in 2.0 style means restyling Gutenberg classes and fixing content on every fetch (the IP-based image links, Dropbox files). Search across both systems needs syncing anyway.
- Effort is not much smaller than A (about 2 weeks), and it does not remove anything.

### C. Static export

Export WordPress to static HTML (e.g. a static-site plugin or `wget` mirror) and host it on S3/CloudFront, or convert to Markdown in a static site generator.

- Cheapest way to kill the server (a few days).
- Does not match the Portal's design without restyling, does not integrate with members, products or search, and editing means Git and a build step, which most authors will not do. Fine as an archive, poor as a living site.

### Comparison

| | A: native | B: headless | C: static |
|---|---|---|---|
| Effort | 3 to 4 weeks | about 2 weeks | 3 to 5 days (archive) |
| Removes WordPress | Yes | No | Yes |
| Matches 2.0 design | Fully | Mostly, with CSS for WP classes | Only with extra work |
| Linked to members, products, search | Yes | Partly | No |
| Editing for non-developers | Markdown editor in the Portal | Unchanged (block editor) | Git and Markdown |
| Ongoing maintenance | Part of the Portal | Portal plus WordPress server | Low, but awkward to update |

## 4. Plan and effort for Option A

| Work | Days |
|---|---|
| `Article`, `ArticleRevision`, category and tag tables; Alembic migration; permissions (`can_edit_article`, `can_publish_article`) | 2 |
| Public pages: Learn home (by category, recent), category, tag, author, article (TOC from h2s, code highlighting, prev/next, related product), 2.0 prose stylesheet, Lite mode images | 4 |
| Editor: Markdown with preview (server-rendered via htmx), image and file upload to storage, drafts, publish, revisions | 4 |
| Sanitising (`nh3`) and Markdown extensions (`tables`, `fenced_code`, `codehilite`, `toc`, attribute lists); CSP update | 1 |
| Search (Postgres full text) wired into the Learn page and the command palette | 1 |
| Importer: pull posts, categories, tags and media from the REST API; convert HTML to Markdown (e.g. `markdownify` or a small custom converter for the ~10 block types used); download media to storage; rewrite internal links, IP-based image links and `wp-content` URLs; map WordPress authors to Portal users | 3 |
| Content QA: read all 66 imported articles side by side; fix tables, code, buttons; decide on Dropbox files (copy into storage or keep as links) | 3 to 4 |
| Redirects (`learn-sims.org` host → `rcrcsims.org/learn/...`), `sitemap.xml`, RSS, OpenGraph tags; update the 33 Portal references and `Documentation` rows | 2 |
| Tests (permissions, sanitiser, importer on fixtures, redirects) | 2 |
| **Total** | **about 22 to 23 days, so 3 to 4 weeks with slack** |

Suggested URLs: `/learn/`, `/learn/<category-slug>/<post-slug>`, `/learn/category/<slug>`, `/learn/tag/<slug>`. Keeping the WordPress category and post slugs means the redirect is a mechanical host-and-prefix swap, with one lookup table for the old `/docs/...` paths and `?p=<id>`.

## 5. Risks

| Risk | Size | Mitigation |
|---|---|---|
| **Inbound links and SEO.** External links (IFRC docs, Slack, training materials, Google) point at learn-sims.org | Medium | Keep the `learn-sims.org` domain and point it at the Portal (ALB rule or a Flask host check) with permanent 301s per article, category, tag, author, feed, `?p=`, `/docs/...` and `/wp-content/uploads/...` file paths. Keep the domain registered for years. Submit the new sitemap. Traffic is likely small; there is no analytics to say how small |
| **Content fidelity.** HTML to Markdown can mangle tables, nested lists and code | Low to medium | Only ~10 block types are used; 4 posts have tables, 19 have code. Check every article by hand (66 is small enough). Allow raw sanitised HTML inside Markdown as an escape hatch |
| **Media volume** | Low | 58.5 MB, 225 files; most are unattached, so the import should pull only files a post references, which is fewer |
| **Broken material already there** | Low | 10 images on the raw IP are already broken for readers; 16 Dropbox links depend on personal Dropbox accounts. The import fixes the first and is a chance to move the second into Portal storage |
| **Who edits.** 10 authors wrote posts; 41 of 66 are by one person; outside contributors still write (2026 posts by Kathiresan Palanisamy and Eero Sario) | Medium | Any member can draft; an admin or named editor publishes. Authors who are not Portal members need an account or an editor posts for them |
| **Loss of WordPress conveniences** (WYSIWYG, media library, plugins) | Low to medium | Markdown with preview and drag-in images. Most posts are text, headings, lists and screenshots |
| **Public pages on the Portal** expose more to crawlers and raise load slightly | Low | Articles are cacheable (Flask-Caching, CloudFront); no personal data on them except author names, which are already public on learn-sims.org |
| **Scope creep** (courses, quizzes, progress tracking) | Medium | Out of scope for the move. Add later if wanted |
| **2.0 is not on prod.** Learn would ship with 2.0 | Process | Build on `v2/ideation`; keep learn-sims.org running until 2.0 goes live, then switch DNS. Re-run the importer just before cut-over to pick up late edits |

## 6. Keep and drop

**Keep:** all 66 posts, their slugs and categories; tags (after merging single-use ones; drop "Des"); author credit, linked to member profiles; publish and updated dates; excerpts as summaries; images and downloadable files that posts actually use; code highlighting; search; RSS; sitemap; OpenGraph tags; the link between articles and portfolio products.

**Drop:** comments (6 total); WooCommerce pages; the sample page; the empty Arabic landing page; Elementor and the Neeon theme; AMP; Fluent Forms; Jetpack; the paginated "All posts" home in favour of a categorised Learn home; the ~190 unattached media files, after checking none is linked from elsewhere.

**Decide:** whether the Portal Documentation category (19 posts, mostly developer and admin how-tos) belongs in public Learn or moves to repo docs (`docs/`, `CONTRIBUTING.md`, `DEPLOYING.md`), where several of these topics already have newer write-ups. Whether the 16 Dropbox files move into Portal storage.

## 7. Recommendation

Go with **Option A**. The content is small, simple and public; it uses almost nothing WordPress offers; and the Portal already has Markdown, storage, permissions, members and a 2.0 design system to hang it on. Moving it removes a self-managed server with a dozen mostly unused plugins, joins articles to the products and people they describe, and gives one search and one look.

Order of work: model and public pages first, then the importer (so real content drives the design of the prose styles), then the editor, then redirects at 2.0 cut-over. Keep learn-sims.org live and read-only until the switch, and keep its domain afterwards for redirects.
