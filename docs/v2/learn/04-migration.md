# Learn 04: migrating learn-sims.org into the Portal

This is the plan for moving every article on learn-sims.org (WordPress) into the Portal's native Learn section at `rcrcsims.org/learn/`, redirecting the old domain, and switching WordPress off. It assumes the decisions in `01-feasibility.md`: articles stored as Markdown, URLs `/learn/<category>/<slug>`, `/learn/category/<slug>`, `/learn/tag/<slug>`. A draft of the import command is in `import_sketch.py` next to this file. It is a sketch only and is not wired into the app.

Survey date: 2026-12-13. It used the public REST API, page fetches, `dig` and `whois`. The AWS CLI session had expired, so the hosting details below come from DNS and reverse lookups and still need checking in the console. Those items are marked **(verify)**.

---

## 1. What has to move

### 1.1 Content inventory

| Thing | Count | Notes |
|---|---|---|
| Published posts | **66** | 54 from 2023, 9 from 2024, 1 from 2022, 2 from 2026. **24 were edited between 2026-11-26 and 2026-12-12**, so the site is being edited now and the delta import (section 4) matters. |
| Drafts, pending, private posts | unknown | The public API shows published posts only. Pull with an Application Password (`context=edit&status=any`) to see the rest. Then decide for each one whether it moves as a Portal draft or gets dropped. |
| Words | 69,132 | 32 to 4,247 per post |
| Pages | 7 | None worth moving: `home` (built in Elementor), `shop`, `cart`, `checkout`, `my-account` (left over from WooCommerce), `sample-page`, and an empty Arabic landing page (`sims-learning-platform-العربية`). All of them redirect to `/learn/`. Before the freeze, check the Arabic page in a browser in case Elementor holds content the API does not show. |
| Categories | 9 used, plus `Uncategorized` (0 posts) | Geospatial 12, Portal Documentation 19, Data Transformation 8, Resources and Standards 8, Information Design 7, Style Guidance 6, Web Visualization 6, Data Collection 5, SIMS Remote Coordination 5. **10 posts have 2 categories.** |
| Tags | 44 (1 unused: `des`) | Top: design 20, python 10, administrators 9, sims-remote-coordinators 9 |
| Authors | 11 WordPress users, 10 who wrote posts | Jonathan Garro 41, Katie Lilly 13, Alexei Schwab 3, then 1 or 2 each for Dan Joseph, Eero Sario, Kathiresan Palanisamy, David Callaghan, Frida Archibold, Paul Knight, Helen Campbell. One account is a placeholder called `user`. |
| Comments | 6 (2024-01 to 2025-03) | 64 posts allow comments. Comments are not moved into the Portal. They are archived (section 4.6). |
| Featured images | 0 | No post uses one, so there is nothing to map |

Blocks used in post bodies: paragraph 873, heading 450, list 233, image 104, code 32 (and 111 `<pre>` in total, because 14 posts use the *Highlighting Code Block* plugin's `hcb_wrap` markup), table 9 (one from the *advgb* plugin), spacer 9, buttons 7, quote 4, columns 2, separator 2, group 1, YouTube embed 1. No shortcodes, no Elementor content in posts, and no forms. Fluent Forms is installed, but no post embeds a form.

Totals for the fidelity check (section 2.6): **127 `<img>`, 120 with empty `alt`; 111 code blocks; 10 tables; 1 iframe; 95 links to other learn-sims articles; 229 links to `/wp-content/uploads/`; 51 in-page `#anchor` links; 65 element ids.**

### 1.2 Media

| | Files | Size |
|---|---|---|
| Media library originals | 225 | **58.5 MB** (from `media_details.filesize`) |
| WordPress resized copies | 1,289 | 74.4 MB. These are not copied (section 2.4). |
| Types | 203 PNG, 6 WebP, 1 JPEG, 6 PDF, 4 XLSX, 3 PPTX, 2 TXT | Largest file: `Copy-of-Daily-Coordination-Briefing_Turkiye.pptx` at 16.6 MB. The next is 1.9 MB. |
| Upload months | 2023-01 to 2024-07, plus 1 WooCommerce placeholder | Paths look like `/wp-content/uploads/YYYY/MM/<file>` |

About 60 MB goes to S3, which costs nothing worth counting. Only 28 media items are "attached" to a post in WordPress, so the importer finds images by reading the post HTML, not from the media library's `post` field.

Hazards found in the content:
- **10 image links point at `http://52.206.44.88/wp-content/...`**, the server's raw IP over plain HTTP. They break the moment the server goes. The importer rewrites them.
- **15 links use old `/docs/<section>/<slug>` paths** from an earlier docs plugin. These include `/docs/sims-portal-documentation/...`. Today WordPress rescues them by guessing the slug and returning a 301. Once WordPress is gone, both the importer and the redirect rules have to handle them.
- 4 template links in the Portal and some posts also use `/docs/...` (section 1.5).

### 1.3 URL patterns on the old site

The permalink structure is `/%category%/%postname%/`, and tested URLs behave as follows:

| Pattern | Example | Today |
|---|---|---|
| Home | `/` | 200 (Elementor) |
| Article | `/geospatial/creating-a-basemap-in-qgis/` | 200 |
| Article under its second category | `/web-visualization/creating-a-basemap-in-qgis/` | 301 to the first category |
| Article AMP | `/<cat>/<slug>/amp/`, `?amp=1` | 301 to `?amp=1` (AMP plugin) |
| Attachment page | `/<cat>/<slug>/attachment/<media-slug>/` | 200. There are 225 of them, and they are thin pages Google may have indexed. |
| Upload | `/wp-content/uploads/YYYY/MM/file.png` and `-300x169` style sizes | 200 |
| Category archive | `/category/<cat>/`, `/category/<cat>/page/N/`, and bare `/<cat>/` | 200 |
| Tag archive | `/tag/<tag>/` | 200 |
| Author archive | `/author/<user-slug>/` | 200 |
| Date archive | `/2023/`, `/2023/09/` | 200 |
| Paging | `/page/N/` | 200 |
| Search | `/?s=qgis` | 200 |
| Feeds | `/feed/`, `/comments/feed/`, `/category/<cat>/feed/`, `/<cat>/<slug>/feed/` | 200 |
| Sitemap | `/sitemap.xml` (301), `/wp-sitemap.xml`, `/wp-sitemap-posts-post-1.xml`, plus taxonomy and user sitemaps | 200 |
| Short links | `/?p=<id>`, `/?page_id=<id>`, `/?attachment_id=<id>`, `/?cat=<id>` | WordPress resolves them |
| Legacy docs plugin | `/docs/<section>/<slug>` | 301 (WordPress guesses the slug) |
| Old pages | `/shop/`, `/cart/`, `/checkout/`, `/my-account/`, `/sample-page/`, `/home/`, Arabic page | 200 |
| Admin and API | `/wp-admin/`, `/wp-login.php`, `/wp-json/...`, `/xmlrpc.php` | 200 |

`robots.txt` disallows `/wp-admin/` only and points at `wp-sitemap.xml`.

### 1.4 Hosting and DNS

- **Domain:** `learn-sims.org`. Registrar is Amazon Registrar (Route 53 Domains). Created 2023-05-09; **expires 2027-05-09**. Whois privacy is on.
- **DNS:** a Route 53 hosted zone (`ns-428.awsdns-53.com` and three others). Records: `A learn-sims.org 52.206.44.88`, **TTL 60** (already low, which helps the cutover). There is no `www` record, so `www.learn-sims.org` does not resolve. There are no MX or TXT records, so no email runs on the domain and there is no Search Console DNS verification yet.
- **Server:** `52.206.44.88` reverse-resolves to `ec2-52-206-44-88.compute-1.amazonaws.com`, which is an EC2 or Lightsail instance in us-east-1. It serves Apache 2.4 on Debian with a Let's Encrypt certificate (expires 2027-01-27, renewed on the server). There is no CDN in front of it. The 2023 changelog says the site "was moved from a separate host to the same AWS account as the Portal". **(verify:** the instance ID and type, whether it is EC2 or Lightsail, the Elastic IP, whether the hosted zone and domain are in the `sims` account, and whether auto-renew is on.)
- **Software:** WordPress 7.1.5, theme *Neeon*, Elementor 4.3.5, Jetpack (with Boost, stats and the activity log), AMP, Akismet, Fluent Forms, Highlighting Code Block, WooCommerce leftovers, and an `mcp` / `elementor-mcp-composer` REST namespace. **(verify in wp-admin:** whether any plugin is on a paid licence, and whether Jetpack has **email subscribers**. If it has, export them and tell them about the move or move them to the Portal's notifications.)

### 1.5 What links in, and would break

In the Portal itself (`grep -rn learn-sims flask_app`):
- About 20 template links. These include the role-profile "guides" links (`/category/geospatial/` and so on), `emergency.html`, `acronyms.html`, `portfolio_approve.html`, and `portfolio_view.html`. Four of them use old `/docs/sims-portal-documentation/portfolio-overview/` paths, which only work today because WordPress guesses the slug. The same links appear in `templates/v1/*`. There is also a comment in `security.py`.
- `add_documentation.html` and `documentation.html` describe learn-sims.org as where guides are written. That copy has to change with the Learn section.
- **Database rows:** `documentation.url` (hand-entered article links) and `portfolio.learning_site_url`. Count them in production:
  ```sql
  SELECT count(*) FROM documentation WHERE url ILIKE '%learn-sims.org%';
  SELECT count(*) FROM portfolio WHERE learning_site_url ILIKE '%learn-sims.org%';
  ```
  These are rewritten to `/learn/...` paths during cutover (section 4.3). After that, `Documentation` probably becomes a view onto `Article` (02/03 docs).
- `tests/test_documentation_routes.py` uses an example learn-sims URL.

Outside the Portal, where the redirects are the only protection:
- Slack messages and pinned links, IFRC and National Society documents, Solferino Academy course material, GitHub READMEs (`Surge-Information-Management-Support/*`), Google Drive and SharePoint documents, and bookmarks. None of these can be found exhaustively. The redirects cover them.
- Search engines, through indexed article, attachment and archive pages.
- RSS readers on `/feed/`.
- Anything that loads images straight from `/wp-content/uploads/` (hotlinks, emails, slide decks).

---

## 2. Export and import design

### 2.1 REST API or WXR export

| | REST API (`/wp-json/wp/v2`) | WXR (Tools > Export) |
|---|---|---|
| Content | `content.rendered` gives the final HTML, after plugins (code highlighting, lazy-loading, srcset). With an Application Password, `context=edit` also gives `content.raw` with the block comments. | Raw `post_content` (block markup) only, so plugin output has to be re-rendered |
| Drafts, private posts, emails | With an Application Password | Yes |
| Media | Full metadata and URLs. The files have to be downloaded separately. | URLs only. Files are downloaded separately. |
| Old slugs (`_wp_old_slug`), comments, post meta | No (meta is not exposed) | Yes |
| Delta runs | `modified_after=`, filter by date | Re-export everything and diff |
| Scriptable from the Portal | Yes, over HTTPS, with no server access | Someone has to log in and download it, then parse the XML (`lxml`) |

**Decision:** the importer reads the **REST API**, using an Application Password made for a dedicated WordPress user, so it can see drafts and author emails. It converts `content.rendered`, because that is what readers see and what the fidelity check compares against. A **WXR export is taken too**, for the archive and for two lookups the API cannot give: `_wp_old_slug` values (more legacy URLs to redirect) and the 6 comments. The Application Password is revoked when WordPress is frozen.

### 2.2 The command

A one-off command in `SIMS_Portal/cli.py`, inside `init_cli(app)`, following `reconcile-production-schema`: it uses `click` options, `--dry-run`, prints a plan, and changes nothing in dry-run. The helpers live in a module such as `SIMS_Portal/learn/wp_import.py`, so the tests can call them without HTTP.

```
flask --app run.py import-learn-sims --dry-run --authors author_map.yml
flask --app run.py import-learn-sims --authors author_map.yml            # full import
flask --app run.py import-learn-sims --since 2026-12-20T00:00:00 --skip-media   # delta run
flask --app run.py import-learn-sims --verify-only                        # fidelity report only
flask --app run.py learn-check-links --base https://staging.rcrcsims.org
```

It runs as a one-off ECS task, the same way migrations run (DEPLOYING.md §5): staging first, then production. On staging the media goes to `sims-portal-uploads-staging` through `get_storage()`, so it never touches production.

Steps:
1. **Fetch:** users, categories, tags, media and posts (paged, 100 per page).
2. **Taxonomy:** upsert a topic for each category (skipping `Uncategorized`) and a tag for each tag. WordPress slugs are kept unchanged. A post's first category becomes its primary topic, which matches the WordPress canonical URL. Every category the post is in is stored.
3. **Media:** copy every original to storage (section 2.4).
4. **Convert:** clean the HTML, sanitise it and convert it to Markdown (section 2.3), rewriting the URLs inside.
5. **Authors:** map each WordPress author to a Portal user (section 2.5).
6. **Upsert the article**, keyed on `wp_id`. It keeps `date_gmt` as `published_at` and `modified_gmt` as `updated_at`, and sets `status` (publish becomes published, private becomes members-only, everything else becomes a draft) and `legacy_url`.
7. **Redirects:** record `old_path → new path` for every post, plus every `_wp_old_slug` from the WXR.
8. **Report:** write a CSV with one row per article (section 2.6) and a problems CSV (missing media, internal links it could not map, empty alt text, dropped iframes, unmatched authors).

**Idempotent:** every imported row has a unique `wp_id` (articles, topics, tags) or a unique key (media storage key, redirect `old_path`). Reruns update rows in place. Media is skipped when the storage object already exists with the same size. One rule protects editors: **if an article has been edited in the Portal after its WordPress `modified_gmt`, the importer skips it and reports it**, so a delta run never overwrites review fixes. `--dry-run` rolls back. The import commits in one transaction per run, which is fine at 66 posts.

### 2.3 Storage format: Markdown or sanitised HTML

| | Markdown (recommended, as in 01) | Sanitised HTML |
|---|---|---|
| Editing in the Portal | Plain text editor with preview, readable diffs and revisions | Needs a WYSIWYG editor (TipTap, Trix and so on) to be pleasant |
| Conversion risk | `markdownify` loses some structure. Tables with merged cells, captions, button groups and columns need HTML passthrough. Every article needs checking. | Close to lossless: what WordPress rendered, cleaned up |
| Rendering | `Markdown` (already installed) with `tables`, `fenced_code`, `codehilite` (Pygments is installed) and `toc` for heading ids, then **sanitised** | Sanitise on save and on render |
| Security | The existing `markdown` filter **does not sanitise** (`__init__.py:134`). Learn must run the rendered HTML through `nh3`. | Same: sanitise with `nh3` |
| Longevity, export | Portable plain text | Tied to the HTML the editor emits |

Libraries:
- **`nh3`**: Python bindings to the Rust `ammonia` sanitiser. It is fast and maintained, and allowlists tags, attributes and URL schemes. Use it in place of **`bleach`**, which has been deprecated since 2023.
- **`markdownify`**: converts HTML to Markdown on top of BeautifulSoup. It has hooks for code-block language and heading style. The alternative is `html2text`, which is less configurable.
- **`beautifulsoup4`**: pre-cleans WordPress markup before sanitising and converting.
- `lxml`: only if the WXR is parsed.

The importer keeps **both**. It stores `body` (Markdown, the editable source) and keeps the sanitised HTML it made from WordPress in `body_html` (or a sidecar table) until review is done, so reviewers and the fidelity check can compare. The column can be dropped after cutover.

What the cleaner does with each block used (`clean_html` in the sketch):
- `hcb_wrap` code blocks: unwrap them, and turn `data-lang="SQL"` into `class="language-sql"` so the result is a fenced block with that language.
- Images: strip `srcset`, `sizes`, `class` and `decoding`; point `src` at the copied original; add `loading="lazy"`; report an empty `alt`.
- Image links to `/wp-content/uploads/...-1024x574.png`: point them at the original.
- Buttons, columns and groups: unwrap them to plain links and paragraphs. Spacers: remove. Separators become `---`. Quotes become `>`.
- Tables (10): keep them. Simple ones become Markdown tables. Anything with merged cells or a caption stays as an HTML block.
- YouTube iframe (1): keep it (the allowlist includes `youtube.com` and `youtube-nocookie.com`) and add the host to the CSP `frame-src`.
- Heading `id`s (65) and in-page `#anchor` links (51): keep the ids, so anchors like `#approval-guidance`, which the Portal templates link to, keep working.

### 2.4 Media to S3

- **Key scheme:** `learn/media/YYYY/MM/<filename>`. This mirrors `/wp-content/uploads/YYYY/MM/<filename>`, so the redirect for uploads is a prefix swap with no table.
- **Only originals are copied** (225 files, 58.5 MB). References to resized copies (`name-300x169.png`) are rewritten to the original. The redirect layer does the same (section 3.2). The Portal can make its own thumbnails later.
- **Serving:** `storage.py`'s S3 backend is private and hands out presigned URLs that expire after 5 minutes, so a CDN cannot cache them. Article media is public, so add a route `GET /learn/media/<path:key>` that streams the object (`storage.read`) with `Cache-Control: public, max-age=31536000, immutable`. CloudFront then caches it and the app is hit roughly once per file. An alternative is a separate public-read prefix behind a second CloudFront origin, which is faster, but it is a new piece of infrastructure and not worth it for 60 MB.
- **Attachments** (PDF, PPTX, XLSX, TXT) go into the same scheme. The route sets `Content-Disposition` with `content_disposition()`.
- The copy compares the size with `media_details.filesize`, so reruns are cheap. A hash is unnecessary.

### 2.5 Authors

There are 10 WordPress authors. Matching runs in this order: **the manual map file, then email (only with the Application Password), then a single exact first-and-last-name match**, and finally a fallback account.

`author_map.yml` is kept out of git if it holds emails, or uses Portal user ids:
```yaml
jonathan-garro: 1          # WordPress user slug: Portal user id or email
katielilly: 57
another-slug: author2@example.org
user: null                 # placeholder account goes to the fallback
_fallback: 1               # who owns posts by people with no Portal account
```
The report's `author_match` column says how each article was matched. Anything matched by `name` or `fallback` gets checked by a person. If a former author has no Portal account, **do not create one**. Either credit them in a free-text `original_author` field (assumed to be on `Article`) or attribute the article to the fallback account with a line saying "Originally written by …". This should agree with the Learn data model in 02/03.

### 2.6 Fidelity check

The command writes one CSV row per article with WordPress figures and Portal figures for **words, images, links, headings, code blocks and tables**, computed on the WordPress HTML and on the rendered Portal HTML. Rows are flagged when the word count drifts by more than 2% (or more than 5 words), or when any other count differs. Expected totals across the site: 66 articles, about 69,100 words, 127 images, 111 code blocks, 10 tables, 1 embed.

Then:
- `learn-check-links` requests every `href` and `src` in every article on staging. Every internal `/learn/...` link and `/learn/media/...` file must return 200. External failures (GitHub, Dropbox, Medium, kobo.ifrc.org, `tiny.cc` and others) are reported for authors to fix. They are not blockers.
- Check the redirects: run every URL in the old `wp-sitemap*.xml` files, every attachment page, every upload URL and every `/docs/...` link found above through the redirect layer. Each must end in a 200 under `rcrcsims.org/learn/` in **one** hop.
- `grep` the converted bodies for `learn-sims.org`, `52.206.44.88`, `wp-content`, `wp-block`, `hcb_` and `[` shortcodes. All should return nothing.

### 2.7 Manual review checklist (per article)

Split the 66 articles among editors, by author where possible: Jonathan 41, Katie 13, the rest shared.

- [ ] Title, author, primary category, tags and published date match WordPress
- [ ] Headings come in the right order and levels, with no stray `#` and no empty headings
- [ ] Lists keep their nesting and numbering, and ordered lists that started at a number other than 1 still do
- [ ] Code blocks are complete, with the right language and no HTML entities left (`&#39;`)
- [ ] Tables render, and merged cells are intact
- [ ] Every image shows, at the right place and a sensible size. **Write alt text**: 120 of 127 images have none, so this is the moment to fix it.
- [ ] Download links (PDF, PPTX, XLSX) open the file
- [ ] Links to other articles go to `/learn/...`, and `#anchor` links jump to the right heading
- [ ] Button groups and columns read sensibly as plain links and paragraphs
- [ ] The YouTube embed plays
- [ ] Content is still current. Portal Documentation articles describing 1.x screens are flagged for rewrite, not fixed during migration.
- [ ] The excerpt or summary reads well in lists and in link previews

---

## 3. URL and SEO continuity

### 3.1 Where the redirects live

| Option | Fit |
|---|---|
| Keep the WordPress server running only to redirect | No. It keeps the cost and the patching. |
| Tiny redirect service (Lambda function URL or container) | Works, but it is one more thing to deploy and watch |
| **S3 redirect bucket** (website routing rules) | No. Website endpoints are HTTP only, so CloudFront is needed anyway, routing rules are limited to 50 and cannot handle query strings (`?p=`), and the patterns are awkward. |
| **The Portal handles the `Host: learn-sims.org` header** | Works. It means adding `learn-sims.org` to the production CloudFront distribution `E380WF4XO8LWJ7` (new ACM certificate with both names, the host in the cache key) and a `before_request` hook. It ties the old domain to the app and touches the production distribution and certificate. |
| **CloudFront Function on its own small distribution** (recommended) | A distribution just for `learn-sims.org` (and `www`), with a 30-line viewer-request function that always returns a 301. It has no real origin (a placeholder origin that is never reached). It is independent of Portal deploys and of the production distribution, costs about $0 at this traffic, and can stay up for years untouched. |

**Recommendation:** the CloudFront Function does **mechanical** rewriting, and the Portal does the **smart** resolving. That keeps the function tiny and table-free, and every special case lives in the database, where tests can cover it.

### 3.2 Redirect rules (the function)

Every response is a `301` to `https://rcrcsims.org` plus a path:

| Old | New |
|---|---|
| `/` , `/home/`, `/page/N/`, `/shop/`, `/cart/`, `/checkout/`, `/my-account/`, `/sample-page/`, Arabic page, `/YYYY/`, `/YYYY/MM/` | `/learn/` |
| `/<cat>/<slug>/` (also `/amp/`, `?amp=1` and `/feed/` on the end) | `/learn/<cat>/<slug>` |
| `/<cat>/<slug>/attachment/<x>/` | `/learn/<cat>/<slug>` (the article the image sat in) |
| `/<cat>/` and `/category/<cat>/` (with any `/page/N/`) | `/learn/category/<cat>` |
| `/category/<cat>/feed/` | `/learn/category/<cat>/feed.xml` (or `/learn/feed.xml`) |
| `/tag/<tag>/` | `/learn/tag/<tag>` |
| `/author/<slug>/` | `/learn/?author=<slug>` (the Portal maps it to a member profile or a filter) |
| `/feed/`, `/comments/feed/` | `/learn/feed.xml` |
| `/sitemap.xml`, `/wp-sitemap*.xml` | `/sitemap.xml` |
| `/wp-content/uploads/<rest>` | `/learn/media/<rest>` (the Portal strips `-WxH` when no such file exists) |
| `/?p=<id>`, `/?page_id=<id>`, `/?attachment_id=<id>` | `/learn/wp/<id>` (the Portal looks up `wp_id`) |
| `/?s=<q>` | `/learn/?q=<q>` |
| `/docs/<anything>/<slug>` | `/learn/wp-slug/<slug>` |
| `/wp-admin/*`, `/wp-login.php` | `/login` |
| `/wp-json/*`, `/xmlrpc.php` | `410 Gone` (the function returns it directly) |
| anything else | `/learn/?from=<url-encoded path>` |

What the Portal resolves:
- `/learn/<cat>/<slug>`: if the slug exists under another category (the 10 posts with two categories) or was renamed (the `ArticleRedirect` table, `_wp_old_slug`), it returns a 301 to the canonical path. Otherwise it returns 404.
- `/learn/wp/<id>` and `/learn/wp-slug/<slug>`: look the article up, then 301 to it. A slug that only appears in old `/docs/` URLs goes through the redirect table.
- `/learn/?from=...`: shows the Learn index with search pre-filled, and **logs the unmatched legacy path** (structured log line `learn_legacy_miss`). That feeds the 404 monitoring in section 4.
- `/learn/media/<path>`: when the derivative is missing, it returns a 301 to the original.

The function handles `learn-sims.org` and `www.learn-sims.org`. Add a `www` A/AAAA alias. It costs nothing and catches people who type it, but remember the 24-hour negative-cache TTL on the zone. Plain HTTP on port 80 goes through the same function, which sends it straight to HTTPS on `rcrcsims.org`.

Tests: a table-driven test (Node, or `cloudfront test-function`) with one case per row above, plus every URL from the old sitemaps. Running the same list through `curl` after the DNS flip is the acceptance test.

### 3.3 Sitemap, canonicals, metadata

- The Portal's `/sitemap.xml` lists `/learn/`, every published article (with `<lastmod>` from `updated_at`), every category and every tag. `/robots.txt` on rcrcsims.org points at it. Staging already sends `noindex` (`SIMS_ENVIRONMENT`), so it does not leak.
- Every article has `<link rel="canonical" href="https://rcrcsims.org/learn/<cat>/<slug>">`, plus OpenGraph and Twitter tags (title, summary, first image) and `article:published_time` / `modified_time`.
- RSS or Atom at `/learn/feed.xml`, so subscribers' readers follow the 301.
- No `hreflang` for now. Nothing is translated, apart from the empty Arabic page.

### 3.4 Search Console

1. Before cutover, add a **Domain property** for `learn-sims.org`, verified with a DNS TXT record in its Route 53 zone. Do the same for `rcrcsims.org` if it does not exist yet. Note the current indexed page count and the top queries and pages for a baseline.
2. At cutover, submit `https://rcrcsims.org/sitemap.xml` in the rcrcsims.org property. Keep the old sitemap URLs redirecting, so Google can re-crawl them and see the 301s.
3. Optionally use **Change of Address** from learn-sims.org to rcrcsims.org. Google's tool is meant for whole-site moves. This is a whole-site move, but into a section of an existing site, so if the tool refuses, the 301s alone are enough.
4. Watch the coverage reports on both properties (pages "redirected" on the old one, "indexed" on the new) and the Links report, which shows external sites linking to learn-sims.org. Those sites are worth emailing.

### 3.5 How long to keep the redirects

Google says at least a year. **Keep them indefinitely.** The CloudFront distribution and function cost cents a month, and the links in slide decks, PDFs and Slack threads never expire. So:
- **Keep the domain registered and set to auto-renew** (it expires 2027-05-09; a .org costs about $15 a year). Letting it lapse means someone else can buy it and serve content on SIMS's old URLs.
- Review in 2029. If the CloudFront logs show almost no traffic, the function can collapse to "everything goes to `/learn/`", but the domain should still be kept.

---

## 4. Cutover plan

### 4.1 Phases

| # | Phase | What happens | Exit criteria |
|---|---|---|---|
| 0 | **Prepare** (week 1) | Set up Search Console and the baseline. Check the hosting details marked "verify". Make an Application Password. List drafts. Fill in the author map. Check Jetpack subscribers and paid plugins. Take a **first full backup** (section 4.6). | Backup restored once into a scratch database to prove it works |
| 1 | **Build on staging** (weeks 1 to 3) | Learn models and migration, routes, Markdown, `nh3`, media route, editor, sitemap, feed, the `learn/media` route, the `import-learn-sims` command with tests on saved API fixtures, and the CloudFront function with its tests. Deploy with `tools/deploy_staging.sh`. | Tests pass. Staging renders a hand-made article. |
| 2 | **Import to staging** | Run `import-learn-sims` as a one-off staging task. Read the report CSV and the problems CSV. Fix the converter and rerun as many times as needed (it is idempotent). | Fidelity report clean, or every flag explained. Link check shows 0 internal failures. |
| 3 | **Editors review** (about 1 week, alongside phase 4) | Authors work through the checklist (section 2.7) on staging and **fix in the Portal**. Those edits are protected from later imports. The fixes are also kept in a short list, because staging is not production. | Every article ticked off |
| 4 | **Production import (soft)** | Deploy Learn to production with articles hidden (a feature flag, or `status=draft`). Run the full import there. Reapply the staging fixes (or import with the fixes, if the review was done against production drafts; see the note below). | Production shows all 66 as drafts. Report matches staging. |
| 5 | **Freeze WordPress** | Announce it in Slack. Put WordPress into read-only (remove editor roles, or use a maintenance plugin for logged-in users). Revoke every Application Password except the importer's. | Nobody can edit |
| 6 | **Final delta import** | `import-learn-sims --since <last run>` picks up anything edited since phase 4. Take the **final backup** (section 4.6). Publish all articles. Rewrite the Portal's own links: templates, `documentation.url`, `portfolio.learning_site_url` (a data migration or a `--rewrite-portal-links` step). | All articles published on rcrcsims.org/learn. No `learn-sims.org` left in templates or those columns. |
| 7 | **Flip DNS and redirects** | Create the learn-sims distribution and function ahead of time and test them through its `*.cloudfront.net` name with a `Host` header. Request the ACM certificate (us-east-1) for `learn-sims.org` and `www.learn-sims.org`, validated by DNS. Then change the `A` record (TTL 60) from `52.206.44.88` to an **alias to the distribution**, and add AAAA and `www`. Run the redirect test list against the live domain. | All old-URL tests return 301 in one hop to a 200 |
| 8 | **Monitor** (4 weeks, then monthly) | Daily for the first week: the learn-sims distribution's CloudFront logs (top requested paths and referrers), the Portal's `learn_legacy_miss` log lines and 404s under `/learn/`, and Search Console coverage. Add a redirect entry or a function rule for every real miss. | No unexplained misses for 2 weeks |
| 9 | **Decommission** (4 to 12 weeks after the flip) | Stop the instance (do not terminate it) at once. At 90 days, take a final snapshot or AMI, then terminate the instance, release the Elastic IP and delete stale DNS records. Remove the "write on learn-sims.org" copy and the `Documentation` link form. | WordPress costs nothing |

A note on review in phases 3 and 4: reviewing on staging and then redoing the fixes on production is double work. The simpler variant is to review against **production drafts**: deploy Learn to production hidden behind a flag early, import there, and have editors review and fix there. Staging is then only for converter development. Choose this variant if the Learn feature can ship dark.

### 4.2 Timeline (rough)

| Week | |
|---|---|
| 1 | Phase 0, and phase 1 starts |
| 2 to 3 | Phase 1 (the Learn feature itself is about 3 to 4 developer-weeks per `01-feasibility.md`; the migration-specific part, meaning importer, media route, redirects and tests, is about 1 to 1.5 of those weeks) |
| 4 | Phases 2 and 4 |
| 5 | Phase 3 (review) |
| 6 | Phases 5, 6 and 7 on one day, early in the week: freeze in the morning, delta import, flip in the afternoon |
| 6 to 10 | Phase 8. Stop the server at week 7, terminate it at about week 18. |

The freeze lasts **one day**. It is announced a week ahead, and editors draft any urgent changes in the Portal from then on.

### 4.3 Portal links to rewrite at cutover

- Templates: replace every `https://learn-sims.org/...` link with `url_for('learn.article', ...)`, or with a relative `/learn/...` path. The four `/docs/...` links get their real targets (`/learn/portal-documentation/portfolio-overview#product-approvals` and so on). Make the same change in `templates/v1/`.
- Database: `UPDATE ... SET url = <mapped>` for `documentation.url` and `portfolio.learning_site_url`. Generate it from the same mapping the redirect uses, as a data migration, so staging and production get identical results.
- Leave CHANGELOG entries alone.

### 4.4 Rollback

- **Before phase 7:** nothing public has changed. Unpublish or flag Learn off, and WordPress is still live.
- **After the DNS flip:** point the `A` record back to `52.206.44.88`. With TTL 60 this takes effect within minutes. It needs the instance **stopped, not terminated**, and the **Elastic IP kept** for the 90-day window. If the IP is not elastic, note the new IP when the instance restarts. The Let's Encrypt certificate on the server is valid until 2027-01-27 (and renews itself while running). Unfreeze WordPress.
- Edits made in the Portal after cutover would not be in WordPress. If a rollback happens, list the articles with `updated_at > cutover` and copy them back by hand, or keep WordPress frozen and only flip DNS back while the problem is fixed.
- The production database backup from DEPLOYING.md §3 is taken before the Learn migrations as usual. Learn tables can be dropped without touching anything else.

### 4.5 Responsibilities

The import is run by whoever deploys (DEPLOYING.md). Review is done by the article authors. The DNS and CloudFront change is a single person with the `sims` AWS profile, in a slot announced in advance.

### 4.6 What to archive

Into a private, versioned S3 bucket (for example `sims-archive`, with a Glacier Deep Archive lifecycle rule), **and** one offline copy (an encrypted drive or SharePoint, held by two people):
- A **WXR export**: all content, drafts, comments, authors.
- A **full database dump** (`wp db export` or `mysqldump`), which holds post meta, `_wp_old_slug`, Elementor data and options.
- A **tarball of `wp-content/`**: all uploads with derivatives (about 133 MB), themes and plugins.
- `wp-config.php` **with secrets redacted** (rotate them anyway when the server is retired).
- A **static mirror** (`wget --mirror --page-requisites --convert-links --adjust-extension`) for a "what did it look like" reference.
- A final **EBS snapshot or AMI** before termination (90-day retention, then delete it, since the files above are the real backup).
- The 6 comments and the user list. These hold personal data (names and emails). Keep them restricted, and delete them after 1 year unless there is a reason to keep them.

### 4.7 Cost

| | Monthly, before | Monthly, after |
|---|---|---|
| WordPress instance (EC2/Lightsail, size **verify**) | about $10 to $25 (for example t3.small $15, plus 20 to 30 GB gp3 at about $2.50, plus a public IPv4 at $3.65) | $0 after decommission (an AMI or snapshot for 90 days costs about $1) |
| Paid plugins (**verify**: Jetpack, Elementor, theme) | ? | $0 |
| Route 53 zone `learn-sims.org` | $0.50 | $0.50 (kept) |
| Domain | about $1.25 (≈ $15 a year) | about $1.25 (kept) |
| CloudFront redirect distribution and function, ACM certificate | — | about $0 (cents; certificate free; functions $0.10 per million) |
| S3 for 60 MB of media, plus the archive | — | under $0.10 |
| Portal ECS and RDS | unchanged | unchanged (66 articles add nothing measurable) |

Net saving: about **$10 to $25 a month** plus any plugin licences. The larger gain is no longer patching a public WordPress server (WordPress core, 12+ plugins, PHP, Apache, the OS and Let's Encrypt renewal), which is the biggest security exposure SIMS currently has.

---

## 5. Open questions

1. Is the instance EC2 or Lightsail, which account is it in, and is the Elastic IP retained? (needs `aws` access)
2. Are there drafts or private posts, and which of them move?
3. Does Jetpack have email subscribers?
4. Which former authors have no Portal account, and how should they be credited? (agree with the data model in 02/03)
5. Should review happen on staging or on hidden production drafts? (section 4.1 note)
6. Should the Portal render comments? This plan says no: the 6 existing comments are archived only.
