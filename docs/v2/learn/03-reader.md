# Learn 03: the reader (public article pages)

Status: ideation draft (13 Dec 2026). Part of the plan to move learn-sims.org into the Portal as `/learn`. This document covers **what readers see and do**: the Learn home, topic, path and search pages, the article page, and how articles connect to the rest of the Portal. Writing and review are in [`02-editor.md`](02-editor.md), the content inventory in [`01-feasibility.md`](01-feasibility.md), and the move itself in [`04-migration.md`](04-migration.md).

Mockups (open offline in a browser; each has **Visitor / Signed-in member**, **Light / Dark** and **LTR / RTL** toggles in the black bar at the top, and the two link to each other):

- [`../mockups/learn-index.html`](../mockups/learn-index.html): the Learn home. Type in the search box (or press `/`) to see live results with topic filters.
- [`../mockups/learn-article.html`](../mockups/learn-article.html): one long article showing every long-form element. Try the copy buttons, the heading links, the figure zoom, the video, the checklist, the feedback buttons, and print preview (`Ctrl/Cmd+P`).

All content in the mockups is invented: the people, Fictionland and its P-codes, the products and the article itself. No member data and no learn-sims.org text is used.

**Short version.** Learn pages use the same 2.0 shell as the rest of the Portal: the public header and footer for visitors, the dark sidebar for signed-in members. Inside it, the article gets a dedicated **reading surface**: a 68-character column at 18 px/28 px, a sticky "On this page" rail when there is room, server-highlighted code with copy buttons, captioned and zoomable figures, click-to-load video, and callouts that always pair colour with an icon and a word. Pages are server-rendered, readable with JS off, cacheable for visitors and printable. Every article links back into the Portal: authors to member profiles, products made with the guide, the response it came from, library templates, role profiles and path badges. The Portal links into Learn the same way, so help for any Portal page lives in Learn and opens in context.

---

## 1. What readers get on learn-sims.org today

From the public site and its REST API (13 Dec 2026):

| Aspect | Today | What the reader design does with it |
|---|---|---|
| **Organisation** | 9 categories in a flat top menu (10 items with "Remote Profiles"), 44 tags; the home page is a reverse-chronological list of all posts, 10 per page, 7 pages | Topic grid, learning paths, recently updated list and search on one home page |
| **Search** | WordPress `?s=` in a header overlay; no filters, no snippets | Postgres full-text search with live results, highlighted snippets and topic/tool/type facets (02 §11) |
| **Article structure** | Title, categories, "by Author", body, tags, comments. No date shown on the page, no reading time, no table of contents, no related posts | Header with topic, type, level, authors, checked-by, updated and published dates, time to read and do, tools and versions, path position; TOC rail; related and next-in-path |
| **Long-form features** | 54 of 66 posts have H2s, 37 have H3s; 35 have screenshots (only 6 with captions); 19 have code (Prism: Python, SQL, JSON, JS, HTML); 4 have tables; 1 YouTube embed and 3 YouTube links; download buttons pointing at Dropbox and Drive | Each has a designed component in section 6 |
| **Cross-links** | 17 posts hand-write "See also" or "Alternative guides" paragraphs; 95 links between articles | Structured "Related guides" with a reason ("Alternative approach", "Next step", "Also uses pandas") plus `[[article:]]` links |
| **Authors** | Name only, linked to a WordPress author archive | Avatar, name and role, linked to the Portal member profile (when visible), plus "Checked by" |
| **Freshness** | 34 posts last modified in 2023; the page doesn't show any date | "Updated", "Published" and "Last checked" dates; a stale notice past the review interval |
| **Reader actions** | Comments (6 in four years, plus pingbacks), share via the browser | Copy link, copy a section link, print or save as PDF, "Did this help?", "Suggest an edit" (members), "Tell us on Slack" (visitors) |
| **Portal links** | None from articles; the Portal links out to learn-sims.org in about 20 places, four of them to stale `/docs/...` URLs | Two-way links (section 7) |
| **SEO** | Canonical and Open Graph via the theme; the `og:url` carries a cache-busting `?v=` | Clean canonical, OG, JSON-LD, sitemap, feed (section 9) |

Two kinds of reader matter:

1. **A supporter mid-task** (a remote supporter on shift, a coordinator during activation): arrives from a Portal page, a Slack link or a search result, needs one section fast, often on a phone or a slow connection, often copies code or follows steps with the software open beside the page.
2. **A learner** (a new member, someone building a skill for a role profile): browses a topic or follows a path, reads start to finish, may print it.

The design serves the first without getting in the way of the second: section links, a TOC, copy buttons and a fast page for the first; paths, progress and "next" for the second.

---

## 2. Principles for the reader

1. **The words are the product.** On article pages the chrome steps back further than elsewhere in the Portal: no KPI tiles, no cards inside the prose, one accent colour (the link accent) inside the text.
2. **One reading width.** Prose never runs wider than 68ch. Code, tables and figures may use the full column (720 px), never the rail.
3. **Built for the task, not the scroll.** Every heading is linkable, every code block copyable, every step numbered, every screenshot captioned and enlargeable.
4. **Works without JS and on 3G.** The server renders the full article, TOC and code highlighting. JS adds copy, scrollspy, zoom and the video facade. A typical article with 6 screenshots is under 400 KB on first view.
5. **Public by default, honest about visibility.** Articles are indexable. Members-only Portal objects inside a public article degrade to a title and a lock, never a leak (02 §7.2).
6. **Two-way with the Portal.** An article shows what it was used for; Portal pages show the guides behind them.
7. **Same system.** Tokens, components and the shell from `02-design-language.md` and `static/css/v2/*`. Reader-only styles go in one page stylesheet, `static/css/v2/pages/learn.css` (class prefix `learn-`, as in 02).

---

## 3. Information architecture and URLs

Routes follow 02 §14. Reader-facing pages:

| Page | URL | Indexed | Notes |
|---|---|---|---|
| Learn home | `/learn` | yes | Section 4 |
| Article | `/learn/<slug>` | yes (public only) | Section 6 |
| Topic (category) | `/learn/category/<slug>` | yes | Section 5.1 |
| Tag or tool | `/learn/tag/<slug>` | yes if 3+ articles, else `noindex, follow` | Section 5.2 |
| Paths | `/learn/paths`, `/learn/paths/<slug>` | yes | Section 5.3 |
| Search | `/learn/search?q=` | `noindex, follow` | Section 5.4; the home page's search box swaps results in place and updates the URL |
| Feed, sitemap | `/learn/feed.xml`, `/learn/sitemap.xml` | n/a | Section 9 |

**Conflict to settle:** 02 §9 makes the canonical article URL `/learn/<slug>` (category not in the path, so recategorising never breaks a link). 04 §3 assumes `/learn/<category>/<slug>`. This document and the mockups follow 02. With 02's choice, 04's redirect rule `/<cat>/<slug>/ → /learn/<cat>/<slug>` becomes `/<cat>/<slug>/ → /learn/<slug>`, which is still one hop.

**"Topic" in the UI, `learn_category` in the data.** Readers see "Topic" (a friendlier word than "category"). The nine current categories carry over, with two renames suggested for readers:

- "Portal Documentation" becomes **"Using the SIMS Portal"**, holding member-facing help (portfolio, availability, badges, emergencies).
- Its developer and operations articles (upgrading Postgres on RDS, pushing updates to AWS, environment variables, security headers, GitHub tokens) are better as `docs/` in this repository, next to `DEPLOYING.md`. If they stay in Learn, they belong in an admins-only category and out of the public sitemap. This is the owner's call (section 15).

**Navigation entry points.**

- Visitors: a "Learn" item in the public header, between Members and Acronyms; a Learn column in the public footer (topics, paths, feed, contribute).
- Members: "Learn" replaces "Documentation" in the sidebar's Resources group (`v2_shell.py::shell_nav`, icon `book`, matching `/learn` and the old `/documentation`, which redirects).
- The command palette gets an **Articles** group (02 §11), so `Ctrl/Cmd+K`, "p-codes", Enter works from anywhere in the Portal.
- Contextual help: every "How this works" link in the Portal (there are about 20 today, all pointing at learn-sims.org) points at a Learn article, optionally at a section anchor.

---

## 4. Learn home (`/learn`)

See `learn-index.html`. Top to bottom:

1. **Hero** (public pages only use `--fs-4xl`): overline "SIMS Learn", one-line purpose, a one-sentence lead ("free to read, print and share"), a **large search field** (52 px, `role="search"`, `/` and `Ctrl/Cmd+K` focus it), "Popular" chips (tool names that run a search), and a row of plain-text stats (guides, topics, paths, updated this year, member authors). No illustration and no carousel.
2. **Learning paths**: up to four path cards. Each shows an icon tile, title, one-line description, audience ("For new remote supporters"), size ("6 guides, about 1 h 10 min") and, if the path awards a badge, a "Badge" chip. Signed-in members also see a progress bar and "Continue: guide 3" or "4 of 6 read". Progress is never shown to anyone else.
3. **Browse by topic**: a grid of the nine topics. Each card has an icon tile in its topic hue, name, article count, one-line scope and two links to the most-read articles in it. The whole card links to the topic page (stretched link); the two article links sit above it (`z-index`) and stay separately focusable.
4. **Recently updated** (main column): the last six publishes, each row with topic icon, title, topic, authors, an optional one-line change note from the revision ("Steps re-checked in QGIS 3.34"), the date, and a "New" (info) or "Updated" (neutral) badge. This is what regular readers come back for, and it replaces WordPress's date-ordered home page.
5. **Side column**: "Find guides for your role" (links to the six Portal role profiles, which list the guides for each role, see 7), "For your active response" (members with an active assignment: guides the coordinators pinned to that emergency), and "Share what you know" (members: "Start a guide"; visitors: log in to contribute).
6. **Guides behind recent products**: four recent public products that have a walkthrough, as product cards whose meta line reads "Made with: <article>". This shows the network's work and the guides together, and makes the case for writing guides.

**Search behaviour** (mockup filters a fixed list in the browser; the Portal does it on the server):

- `hx-get="/learn/search"` on `input changed delay:250ms`, target the results region, `hx-push-url` so a search is shareable and Back works. With JS off the form submits to `/learn/search?q=`.
- While a query is active, the browse sections hide and the results region shows: a count sentence ("4 guides for "qgis" in Geospatial") in an `aria-live="polite"` region, topic filter chips (`aria-pressed`, also in the URL), and result rows with matches marked by `<mark>` from `ts_headline`.
- Empty state: says what was searched, suggests tool names, links to Slack and (members) "suggest a guide". Searches with no results are logged (query only, no user) so editors see what's missing.
- `Esc` clears; "Clear search" restores the browse view.

---

## 5. Topic, tag, path and search pages

### 5.1 Topic page (`/learn/category/<slug>`)

- Page header: topic icon tile, name, description (from `learn_category.description`), counts, and "Role profile: Geospatial" when a role profile maps to it.
- Paths that live mostly in this topic, as a row of path cards.
- All articles in the topic as a list (same row component as "Recently updated"), sortable by **Recommended** (editor order, then most helpful), **Recently updated** and **A-Z**, filterable by type (Guide, Tutorial, Reference, Checklist), tool and level. Filters are links with query parameters, so they work without JS and are shareable.

### 5.2 Tag and tool pages

The same list, titled "QGIS" with a line of context ("Guides that use QGIS. Templates for QGIS are in the library"), linking to the library filtered by the same tool, because 02 makes Learn and the library share `vocab.SOFTWARE`.

### 5.3 Path page (`/learn/paths/<slug>`)

- Header: title, audience, total time, number of guides, linked badge (if any), and "Start" or "Continue" as the one primary button.
- An ordered list of guides grouped by section label (02's `learn_path_item.section_label`), each with time, type and a status for members (read, current, not started; ticks for visitors are kept in `localStorage` only).
- A path is not a course: there are no quizzes, gates or certificates. "Read" means the reader reached the end of the article (the last section scrolled into view) or ticked "Mark as read" at the bottom; members can untick.
- Badge link: a path can name an existing `Badge`. Finishing the path shows "You've read every guide in this path. Badges are given by admins: ask in #sims-learning or mention it in your next assignment review." Badges stay admin-assigned (`/admin/assign_badge`); the path only points at it. Automatic badge awards are a later decision (section 15).

### 5.4 Search page

`/learn/search` is the full-page version of the home page's results region, with all facets (topic, type, tool, level, language, hazard, region) as chip groups. It is `noindex` and never cached for longer than 60 seconds.

---

## 6. The article page (`/learn/<slug>`)

See `learn-article.html`, built around a fictional tutorial, "Matching assessment data to admin boundaries with P-codes", chosen because it needs every long-form element: prerequisites, a download, a terminal command, a table, two Python blocks and an output block, a numbered procedure with a screenshot, a video, a data-protection warning, a themed Portal screenshot, a library template card, and links back into the Portal.

### 6.1 Layout

```
visitor, ≥ 1000 px of content width                         member (sidebar 248 px), same rule
┌ public header ───────────────────────────────────┐        ┌side┬ top bar: Learn › Geospatial › … ┐
│ Learn / Geospatial                               │        │    │                                 │
│ [map] Geospatial · Tutorial · Intermediate       │        │    │ article column (≤ 720)  │ rail  │
│ Matching assessment data to admin               ┊ ON THIS PAGE                                  │
│ boundaries with P-codes                         ┊ Before you start                              │
│ lead …                                          ┊ Why joins fail                                │
│ (AM)(KO) By … · ✓ Checked by …                  ┊ ▌Normalise the codes …                        │
│ Updated · Published · 14 min · Python, QGIS     ┊ …                                             │
│ ⤳ Guide 3 of 5 in Mapping a response   ▬▬▬▭▭     ┊ LEARNING PATH  1 ✓ 2 ✓ 3 ● 4 5              │
│ [Copy link] [Print] [Suggest an edit]           ┊ IN THE PORTAL  7 products · 3 responses …    │
│ ─────────────────────────────────────────────   ┊                                              │
│ prose, 68ch …                                    (rail is sticky under the top bar)            │
│ ─────────────────────────────────────────────                                                   │
│ tags · Did this guide help? · History · Licence                                                 │
│ [← Previous in path]                [Next in path →]                                           │
│ Made with this guide  [card][card][card]                                                        │
│ Related guides        [card][card][card]                                                        │
└─────────────────────────────────────────────────────────────────────────────────────────────────┘
```

- **Column + rail by container width, not viewport width.** The layout uses a CSS container query on the content area (`container-type: inline-size`; rail at ≥ 1000 px of container). This is what makes one rule work for both shells: a visitor on a 1100 px window gets the rail; a member on the same window (with the 248 px sidebar) does not, and gets the inline TOC instead. Viewport media queries would need two sets of breakpoints.
- Column: up to 720 px; prose inside it capped at 68ch (about 650 px at 18 px). Rail: 256 px, sticky under the top bar, scrolls on its own if taller than the window.
- Below the rail breakpoint the TOC becomes a collapsed `<details>` "On this page" box after the header; the path card and Portal card move below the article as the "Next in path" row and the "Made with this guide" section, which are always present anyway.
- The page uses the existing `ui-page` padding and `--page-gutter`; the article does not use `ui-page-header`, because the article header has a different hierarchy (section 6.2), but it reuses its tokens.

### 6.2 Article header

In order, each piece optional except the title:

| Element | Source | Display |
|---|---|---|
| Breadcrumb | category | Visitors: a small trail above the eyebrow. Members: in the top bar (as on every 2.0 page), so not repeated |
| Eyebrow | category, `article_type`, level | Topic icon tile + topic link, then neutral tags: "Tutorial", "Intermediate". Level is a new optional field (Beginner, Intermediate, Advanced; see 15) |
| Title | `title` | `h1`, `--fs-3xl` (phones `--fs-2xl`), weight 600, `text-wrap: balance`, max 24ch so long titles break into two even lines |
| Lead | `summary` | `--fs-lg`, muted, max 62ch. The same text is the meta description and the card summary, so authors write it once |
| Byline | ordered authors | Overlapping 24 to 32 px avatars (initials fallback), "By A and B", each linked to `/profile/view/<id>` when `can_view_profile` allows it, plain text otherwise (and for `display_name`-only legacy authors). Second line: role and national society from the profile, muted |
| Checked by | `last_verified_by`, `last_verified_at`, tool versions | "Checked by Lucía Ruiz, steps tested in QGIS 3.34 on 28 Nov 2026". This is the trust signal for software tutorials |
| Meta row | dates, reading time, facets | Updated (bold), Published, "14 min read, about 45 min to do" (reading time is computed; "to do" is an optional author field for tutorials), tools with versions |
| Path bar | `learn_path_item` | "Guide 3 of 5 in <path>" plus a segmented progress strip (read = green, current = text colour, rest = border), each segment a link with an accessible name. If the article is in several paths, show the one the reader arrived from (`?path=` on path links), else the first |
| Actions | | Copy link, Print or save as PDF, and Suggest an edit (members) or Ask on the SIMS Slack (visitors). Authors and editors also see Edit. All secondary or ghost: the page has no primary (red) action, because reading is the action |
| Stale notice | `last_verified_at` past `review_interval_months` | A neutral `ui-alert` under the actions: "Last checked Mar 2025. Menus in newer versions of QGIS may differ. Report a problem." Not amber: old does not mean wrong |
| Archived notice | `archived_at`, `superseded_by_id` | Warning alert with a link to the replacement; archived articles stay readable at their URL and are `noindex` |

### 6.3 Typography for long-form

Body text in the Portal is 16 px/24 px for UI. Long-form needs more. New component tokens in `learn.css` (02-design-language §3 allows component tokens):

| Token | Desktop | Phone (< 768) | Why |
|---|---|---|---|
| `--prose-fs` | `--fs-lg` (18 px) | 17 px | Comfortable for 10-minute reads; 17 px matches native reading apps on phones |
| `--prose-lh` | 28 px (1.56) | 28 px (1.65) | Arabic multiplies by 1.15 like all line heights |
| `--prose-measure` | 68ch | 100% | The design language's measure |
| `--prose-gap` | 1.25em between blocks | same | |
| `--prose-fg` | `--color-text` (light) / `#D5DAE0` (dark) | same | See 6.12 |

- **Headings:** H2 `--fs-xl` (22 px) with 2.4em above, H3 `--fs-lg` 600 with 1.8em above, H4 `--fs-md` 600. The space after a heading is 0.6em, so a heading belongs visibly to what follows. Article bodies start at H2 (02's publishing checks forbid H1 in the body and skipped levels).
- **Links in prose:** `--color-link-accent` (red-700 light, red-400 dark), always underlined, 1 px offset 3 px, 2 px on hover. Links to Portal pages (`a.portal`) use the neutral link colour with an underline, so a paragraph about the Portal isn't a wall of red.
- **UI names in steps** ("click **Properties**"): `<span class="uiref">`, rendered 600 in text colour. Markdown bold maps to it inside `:::steps`. Keys use `<kbd>` (from `[[kbd:]]`).
- **Inline code:** mono at 0.86em on the tag background with a hairline border; wraps with `break-spaces` so long identifiers don't overflow on phones.
- **Abbreviations:** `[[acronym:IM]]` and the first use of any term in the Portal's acronym index render as `<abbr title>` with a dotted underline. Phase 2: tap or focus opens a small popover with the expansion and a link to the acronym page (title tooltips alone are not keyboard or touch accessible).
- **Lists:** markers in the subtle colour, 0.4em between items; ordered list numbers are tabular.
- Numbers in tables and dates use tabular figures. `hanging-punctuation: first` where supported.

### 6.4 Headings, anchors and the table of contents

- Every H2, H3 and H4 gets a stable id from the renderer (`mdit-py-plugins` anchors, slugified, de-duplicated), stored in `toc` JSON with the published revision so links survive re-renders. When an edit changes a heading's text, the editor offers to keep the old id as an alias (`<span id="old-id">` before the heading) so shared section links keep working.
- **Anchor link:** a 28 px link icon after the heading text, `aria-label="Link to section: <heading>"`, visible on hover or focus (always at 60% on touch). Clicking navigates to the section and copies its URL, with a toast "Link to this section copied".
- `scroll-margin-block-start` = top bar height + 24 px, so a section opened from a link isn't hidden under the sticky header.
- **TOC:** H2s and H3s (H3s indented), rendered on the server from `toc`. In the rail it's a `nav` labelled "On this page" with a 2 px rule along the inline-start edge; the current section gets `aria-current="location"`, a solid rule and medium weight (scrollspy: the last heading above the top bar line). Only shown when the article has 3 or more H2s. No smooth scrolling (it fights reduced-motion settings and screen readers).
- **Reading progress:** a 3 px blue bar at the top of the window (decorative, `aria-hidden`); the TOC's current item is what conveys position to assistive tech. Hidden in print and when the article is shorter than two screens.

### 6.5 Code blocks

```
┌ PYTHON  clean_pcodes.py                              [⧉ Copy] ┐  bar: language, optional file name, copy
│ import pandas as pd                                            │
│ ▌    code = code.removesuffix(".0")   # Excel made it a number │  highlighted lines: amber tint + bar
│ …                                                              │  scrolls sideways; never wraps on screen
└ OUTPUT ────────────────────────────────────────────────────────┘  output block joined underneath, muted
```

- Highlighted on the server with Pygments (02 §5), emitting short classes mapped to **syntax tokens** that switch with the theme. All pairs are at least 4.5:1 on the code background:

| Role | Light (on `#F5F6F8`) | Dark (on `#0E1116`) |
|---|---|---|
| Text | `#171B22` | `#E6E9ED` |
| Comment (italic) | `#646E78` (4.8:1) | `#8A93A0` (6.1:1) |
| Keyword | `#6B3FB0` (6.6:1) | `#C9A2F2` (9.0:1) |
| String | `#136C42` (6.0:1) | `#7FD1A8` (10.4:1) |
| Number, constant | `#8A4B00` (6.3:1) | `#E6B450` (9.9:1) |
| Function | `#1D4FC4` (6.5:1) | `#9CC2FF` (10.4:1) |
| Builtin, attribute | `#0B6E78` (5.5:1) | `#5DC8D2` (9.6:1) |

  Red is deliberately not a syntax colour (02-design-language: red is a signal).
- Code blocks follow the page theme (sunken surface), rather than always dark: a permanently dark block in the light theme is a high-contrast slab in the middle of the prose, and screenshots next to it are usually light.
- **Bar:** language label (overline), optional file name in mono (Markdown info string: ` ```python title=clean_pcodes.py {8,10} `), Copy button. Copy joins lines with newlines, strips shell prompts (`$ ` and `> ` are rendered with `user-select: none`), shows "Copied" for 2 s and a toast. Works without the Clipboard API by selecting the text.
- `pre` is `tabindex="0"` with an `aria-label` ("Python code, clean_pcodes.py") so keyboard users can scroll it; it is always `dir="ltr"` even in Arabic articles.
- Long lines scroll sideways rather than wrap (wrapped code misleads when copied by eye); on phones the block bleeds to the screen edges to win 32 px. Print wraps instead.
- **Output blocks** (```` ```output ````) render muted, joined to the code above with a shared border.
- Optional line highlights (amber tint and inline-start bar) for "the lines that matter"; line numbers are off by default and available per block for long scripts that the prose refers to by line.
- Collapsible long blocks: `:::details Show the full script` around a code block, for scripts over about 40 lines.
- A GitHub Gist or repository file is rendered the same way, with a "View on GitHub" link in the bar (02 §7.3).

### 6.6 Tables

- Inside a scroll container (`role="region"`, `tabindex="0"`, labelled by the caption) with the `ui-table` look: sunken header row, 1 px row rules, no zebra striping, top-aligned cells, tabular numbers right-aligned.
- **Captions are required** by the editor for tables over 3 rows ("Table 1. Why P-code joins fail"), numbered automatically, with optional muted context after the title.
- Tables in prose are reference grids, not entity lists, so they **scroll** on phones (with a "Scroll the table sideways" hint that only shows when it overflows) instead of stacking into cards like the Portal's data tables. Two-column tables of 6 rows or fewer stack as definition lists on phones (renderer decides by column count).
- Cells may hold inline code, links and line breaks; nothing else.

### 6.7 Figures and screenshots

- `<figure>` with a framed button around the image (`aria-label="Enlarge figure 1: <alt>"`), and a `figcaption` that starts with "**Figure n.**" (auto-numbered). Alt text is required (the editor blocks publish without it, or an explicit "decorative" flag); captions are strongly encouraged and say what to look at ("The two highlighted fields must hold codes in the same format").
- **Zoom:** a native `<dialog>` lightbox (focus trapped, `Esc` closes, focus returns to the figure) showing the 1600 px variant and the caption on a dark backdrop. On phones it fills the screen and allows pinch zoom. No zoom for images narrower than the column.
- Images are WebP at 800 and 1600 px with `srcset`, explicit `width`/`height`, `loading="lazy"` except the first figure, and `decoding="async"` (02 §6.1).
- **Screenshots of other software** (QGIS, Power BI, Kobo, Excel) are almost always light. On a dark page a large white rectangle glares and its edges vanish into light UI. The figure style `learn-fig--shot` therefore:
  - sits the image on a **mat** (sunken surface, 12 px padding) with a hairline border, so its edges are defined in both themes;
  - in the dark theme applies `filter: brightness(.88) contrast(1.04)`, removed on hover, focus and in the lightbox, so the reader can always see true colours;
  - **never inverts** screenshots (`invert()` turns map colours and red highlight boxes into nonsense).
  
  The renderer applies `--shot` automatically to images marked "screenshot" in the media library (the default for PNG uploads with UI-like dimensions; the author can change it).
- **Screenshots of the Portal itself** can be uploaded as a **light and dark pair** (media field `dark_variant_id`). The page shows the one matching the reader's theme (`.learn-shot-light` / `.learn-shot-dark`, toggled by `data-theme`, both with the same alt text); print always uses light. Figure 2 in the mockup does this: switch the theme to see it. Pairs are optional; a single Portal screenshot is treated like any other.
- **Transparent images** (logos, diagrams with black strokes on transparent PNG) get a white mat in both themes (`learn-fig--mat`), set automatically when the upload has an alpha channel, so dark strokes never disappear on the dark surface. Diagrams made as SVG by the author are the exception: if they use `currentColor`, they adapt.
- Maps in figures keep their own colours; no dimming for images tagged "map" (the reader may be comparing colours with a legend).
- Width options from 02 (`{width=50%}` and so on) apply in the column; small images are centred.

### 6.8 Callouts, steps and checklists

- **Callouts** (02's `:::note`, `:::tip`, `:::warning`, `:::caution`): `<aside role="note">` labelled by its title, with a 20 px icon, a title word (the default title is the type: "Note", "Tip", "Warning", "Caution"; authors may write "Data protection" or "Before you start"), and body text at `--fs-md` (slightly smaller than prose, so callouts read as asides). Colours from the status tokens: note = info blue, tip = success green, warning = warning amber, caution = danger red tint (used for "this deletes data" or "this exposes personal data", sparingly). Icon + word + colour, never colour alone.
- **Steps** (`:::steps`): numbered circles in the inline-start gutter, 0.9em between steps, a screenshot allowed inside any step (it aligns with the step text, not the margin). Step numbers are real list numbers, so screen readers announce "3 of 5".
- **Checklists** (task-list Markdown) render as real checkboxes. Ticks are kept in `localStorage` per article and list, never sent to the server, and print as empty boxes. Checklist-type articles (final product checklist, accessibility checklist, remote supporter preparation) are the most-printed content today, so this matters. A "Clear ticks" link appears once something is ticked.
- `:::details` renders `<details><summary>` with the same disclosure style as the inline TOC.

### 6.9 Video and other embeds

- Click-to-load **facade** (02 §7.3): a 16:9 poster (cached server-side) with a 72 px play button and the duration, as one `<button>` whose label names the video, its length, and that it plays from YouTube. Nothing is requested from YouTube until it is pressed; then the `youtube-nocookie.com` iframe replaces the button, receives focus and starts with captions on (`cc_load_policy=1`, `hl` from the article language).
- Below the video: title, duration, caption languages, the plain sentence "The video loads from YouTube only when you press play", and a **Transcript** disclosure with timestamps. Authors are asked for a transcript or summary for every video; field users on metered data should never need to play it to follow the guide.
- In Lite mode, or with `Save-Data`, the poster is not loaded either: the facade becomes a link card.
- Other allow-listed embeds (Power BI, ArcGIS, Flourish, Observable, Slides) use the same facade with a provider tile instead of a thumbnail and "Load interactive <provider> content".
- Print shows "Video: <title> · <URL>" in place of the player.

### 6.10 Downloads and Portal objects inside the text

- **File card** (`::download`): file-type icon, file name in mono, "ZIP · 184 KB · contents", and a secondary "Download" button whose accessible name includes the file name and size (02-design-language §8: always show size and format before a download).
- **Library template card** (`::download[product:1234]` or `[[template:]]`): thumbnail, "Template · Portal library" overline, title, usage count, owner and licence. If the template is members-only and the reader is a visitor: title, lock badge and "Members can download this from the Portal library. Log in", no thumbnail.
- **Portal references** (`[[member:]]`, `[[emergency:]]`, `[[product:]]`, `[[badge:]]`) render inline per 02 §7.2, resolved at view time with the viewer's permissions. Inline product references are a text link plus a type tag; block-level ones (a product on its own line) render the same card as the library template.

### 6.11 Footer, feedback and what comes after

- **Tags** as neutral tag links.
- **"Did this guide help?"** Yes / Not really. "Not really" opens an optional free-text box ("What was missing or wrong?"). Counts go to the authors and editors (02 §12); the text goes to the article's feedback queue. Visitors are rate-limited (and a honeypot field), not captcha'd. Below it: "Something out of date? Suggest an edit" (members, opens the proposal flow) or "Tell us on the SIMS Slack" (visitors).
- **History of this guide**: a closed `<details>` listing published revisions with their public change note, date and editor ("Lucía Ruiz checked every step in QGIS 3.34 and replaced figure 1"). Drafts and review comments are never shown.
- **Licence** line ("Text and code: CC BY 4.0", 02 §12) plus any notes on data used.
- **Previous / Next in path** cards (only when in a path).
- **Made with this guide**: up to 3 product cards (public products only for visitors), "All 7 products" link to the portfolio filtered by this article. Source: backlinks from `learn_link` and products whose walkthrough is this article.
- **Related guides**: three cards, each with a **reason** overline: "Alternative approach" (an editor-set relation, replacing the hand-written "Alternative guides" paragraphs found in 17 posts), "Next step", "Same path", or "Also uses pandas" (shared tool), "Same topic". Ranking: editor-set relations first, then same path, then shared tools and tags weighted by tag rarity, then same topic; never more than one from the same path as "next in path" already shows.

### 6.12 Light and dark

The reader follows the Portal theme (`sims-theme`, or the OS when unset). Long-form reading in dark mode needs care that UI screens don't:

- **Halation.** `#E6E9ED` on `#12161C` is 14.9:1. That is ideal for labels and short UI text but makes long paragraphs shimmer for many readers, especially with astigmatism. Prose in the dark theme uses `--prose-fg: #D5DAE0` (12.9:1), still far above AAA. Headings, code and table text keep full `--color-text`, so hierarchy survives.
- **Weight.** Light text on dark looks heavier; prose stays at 400 (never 300), and the 600 headings are not made bolder.
- **Link accent** is red-400 in dark (6.6:1), as everywhere in the Portal.
- **Screenshots, maps and transparent images**: section 6.7.
- **Code**: theme-matched syntax tokens (6.5).
- **Callouts** use the dark status tints, which are already designed for 5.5:1 or more.
- Print always uses the light palette.

---

## 7. Connections to the Portal

| Portal feature | From the article | Into Learn |
|---|---|---|
| **Member profiles** (`/profile/view/<id>`) | Authors and "Checked by" link to profiles (if `can_view_profile`) | Profile gets a **Guides** section (02-design-language §5.3 already sketches a "Learning" tab): articles authored, with counts of products made with them. Public profiles show only public articles |
| **Badges** | Path pages and the rail name the path's badge; `[[badge:]]` in prose | Badge pages (`/badges`) list "Guides for this badge" (the path, or articles that reference it). Awarding stays with admins |
| **Portfolio / products** | "Made with this guide" cards; "All N products" link to the portfolio filtered by article | The product page's **Walkthrough** button (today `learning_site_url`, external) becomes an internal link with a mini card ("How this was made: <title>, 14 min"). Upload form keeps the Walkthrough field but offers article search instead of a raw URL. The "Add a walkthrough" page (`connect_documentation`) becomes a picker of existing articles plus "Write one" |
| **Template library** | Template cards inside articles (`::download[product:]`) | Template page gets "Guides that use this template" |
| **Emergencies: Learning tab** | Rail "Used in 3 responses", from products of those emergencies | The emergency's Learning tab gains **"Guides for this response"**: articles coordinators pin (a small `emergency_article` link, coordinators and admins can pin and unpin), plus articles behind this response's products. Closed responses add "Write up what you learned" (starts a draft with `[[emergency:id]]` filled in). The tab's "About learning" link points to the Learn article on knowledge management |
| **Role profiles** (`/role_profile/<type>`) | Rail "Role profile: Geospatial"; topic pages link their role profile | Each role profile's "Guides" link (today `learn-sims.org/category/...`) becomes an embedded list of that topic's recommended articles and paths |
| **Skills** | Optional skill links (02 §8) | Skill chips on profiles link to "Guides that build this skill" |
| **Acronyms** | `<abbr>` for terms in the index | Acronym pages list articles that use the term |
| **Contextual help** | n/a | All "How this works" links in Portal templates go to `/learn/<slug>#section`. Phase 2: open them in the 480 px drawer (02-design-language §4.10) via htmx, with "Open full guide" |
| **Command palette** | n/a | "Articles" group; palette results open the article (or the section if a heading matched) |
| **Home dashboard** | n/a | Members with an unfinished path see "Continue: <guide>" in "Your week" at the lowest priority. Never shown to coordinators during an active response unless pinned |
| **Documentation page** (`/documentation`) | n/a | Redirects to `/learn`. `Documentation` rows become article links during migration (04 §4.3) |

---

## 8. Shell, rendering and caching

- **Visitors** get `site-header` / `site-footer`; **members** get the sidebar and top bar, with "Learn" current in Resources. The article markup inside `<main>` is identical, which keeps one template (`learn/article.html` extending `layout.html`).
- **Personal bits are fragments.** Path progress, "Suggest an edit", Edit, the pinned-for-your-response card and read ticks load with `hx-get` after the page (or render server-side for members, since member HTML is `no-store` anyway). The visitor HTML of an article is therefore the same for everyone and can be cached: `Cache-Control: public, max-age=300, stale-while-revalidate=86400` with an `ETag` from `published_revision_id` + `renderer_version`, and CloudFront caches it for anonymous requests only (no session cookie; `layout.html` already avoids a CSRF token for visitors so public pages stay cacheable). This needs the split cache policy from `03-frontend-architecture.md` §6.2 for `/learn/*`.
- Feedback POSTs carry their own CSRF token in the form, like other visitor forms.
- `rendered_html` is stored with the published revision; per-view work is only the `[[ ]]` permission resolution (02 §7.2), done with one batched query per kind, so an article page costs a handful of queries.
- **JS budget for the reader:** about 4 KB of Alpine-style behaviour on top of the shell: copy buttons, anchor copy, scrollspy and progress, lightbox, video facade, checklist storage, feedback. No Prism, no MathJax, no YouTube API.

---

## 9. SEO and sharing

Everything here is in the `<head>` of both mockups.

- **Indexable**: public, published, non-archived articles; topic pages; tags with 3+ articles; path pages; the home page. `noindex, follow`: search results, thin tags, archived articles, previews (also `X-Robots-Tag`). Members-only and admins-only articles return `noindex` and never appear in feeds, sitemaps or Open Graph (02 §10). Staging is already `noindex` through `SIMS_ENVIRONMENT`.
- **Canonical**: `https://rcrcsims.org/learn/<slug>`, absolute, no query string (path context like `?path=` is stripped). Translations add `hreflang` alternates for each language in the translation group, plus `x-default`.
- **Titles**: `<SEO title or title> · SIMS Learn` (under 65 characters where possible); description from `seo_description` or `summary`, cut at 155 characters on a word boundary.
- **Open Graph / Twitter**: `og:type=article`, title, description, url, `og:image` (author-chosen image, otherwise a generated 1200×630 card with title, topic and the SIMS mark, rendered with Pillow at publish time like the product covers in `portfolios/covers.py`), `og:image:alt`, `article:published_time`, `article:modified_time`, `article:section` (topic), `article:tag`; `twitter:card=summary_large_image`. Slack unfurls use the same tags, which matters most: most links to guides are shared in Slack.
- **JSON-LD**: `TechArticle` (headline, description, inLanguage, dates, `author` as `Person` with the profile URL when public, `publisher` SIMS, `license`, `proficiencyLevel`, `timeRequired`, `isPartOf` the path) and a `BreadcrumbList`. The home page has `WebSite` with a `SearchAction`. Not `HowTo` (02 §10).
- **Sitemaps**: `/learn/sitemap.xml` with `lastmod` from the last publish, referenced from `/sitemap.xml` (index) and `robots.txt`.
- **Feed**: `/learn/feed.xml` (Atom), new and materially updated articles (an update counts when the editor ticks "notify readers", so typo fixes don't spam feeds), advertised with `<link rel="alternate">`.
- **Redirects** from learn-sims.org and old slugs: 04 §3 and 02 §9.
- **Performance is SEO**: server-rendered HTML, no layout shift (image dimensions), LCP is the title text.

---

## 10. Print and "save as PDF"

People take checklists and tutorials into the field, so print is a first-class output (no server-side PDF, 02 §12):

- Hide the shell, rail, inline TOC, actions, feedback, related and products, anchors, copy buttons and the progress bar. Keep the header (title, authors, dates, checked-by), the prose, tags, history and licence.
- A print-only line at the top: "Printed from rcrcsims.org/learn/<slug>. Guides change: check the online version before you rely on a printout."
- External and Portal links print their URL after the text (`data-print-url` holds a short form), except in-page anchors.
- Code wraps (`pre-wrap`) at 9 pt; tables, figures, callouts, code and file cards avoid page breaks inside; headings avoid breaks after.
- Light palette regardless of theme; syntax colours become black (comments grey) so code prints legibly on any printer; callouts keep icon and title word with a border instead of a fill.
- Themed screenshots print the light variant; dimming is off.
- Checklists print as empty boxes; videos print as title + URL; `<details>` transcripts print expanded.
- `@page` margins 18 mm × 16 mm; body 11 pt.

---

## 11. Mobile and low bandwidth

- Single column at < 768 px; 16 px gutters; title at `--fs-2xl`; prose 17 px/28 px.
- TOC is the collapsed "On this page" box after the header. (Phase 2: a slim sticky bar under the top bar showing the current section, opening the TOC as a bottom sheet.)
- Code blocks and tables bleed to the screen edges (no side borders) and scroll sideways inside themselves; the page itself never scrolls sideways (checked at 320 px and 400% zoom).
- Figure zoom fills the screen with pinch zoom; tap targets are 44 px (`pointer: coarse`).
- Actions collapse: "Ask on Slack" hides on phones; Copy link and Print stay.
- The path card and Portal links move below the article.
- **Weight:** HTML about 30 to 60 KB; images lazy and WebP; fonts optional (system stack in Lite mode); no third-party request before the reader asks for a video. In Lite mode figures show a "Show image (64 KB)" button instead of loading, except the first.
- **Offline** (03-frontend-architecture §6.4, phase 2 or 3): "Save for offline" on articles and whole paths caches the HTML and images in the service worker, listed on the offline page.

---

## 12. Accessibility

On top of 02-design-language §6:

- Landmarks: `main` holds the `article` (labelled by its `h1`); the rail is an `aside` "Guide tools" with the TOC `nav` "On this page"; breadcrumbs are a `nav` "Breadcrumb"; one `h1`.
- Heading order is enforced by the editor (no skips, no H1 in the body). TOC current item uses `aria-current="location"`.
- Anchor links, copy buttons, zoom buttons and the video facade all have specific accessible names ("Link to section: Why joins fail", "Enlarge figure 1: <alt>", "Play video: <title>, 4 minutes 12 seconds. Plays from YouTube.").
- Toasts for "Copied" use the existing polite `aria-live` region; the button label changes too, so the result is perceivable without the toast.
- Scrollable code and tables are focusable regions with names; Pygments spans don't affect how screen readers read code.
- Callouts are `role="note"` labelled by their title; never colour alone.
- Figures require alt text or an explicit decorative flag; captions are visible text, not tooltips; the lightbox is a native modal `<dialog>` with focus return.
- Videos require captions (checked in the embed dialog when the provider exposes it) and a transcript is requested; nothing autoplays.
- `<abbr>` gets a keyboard-reachable popover in phase 2 (title tooltips are not enough).
- Path progress and "read" ticks have text equivalents ("Guide 2, read").
- Language: `lang` and `dir` on the `article` element come from the article's language; `dir="ltr"` on code and file names; `<bdi>` around Latin product titles in Arabic articles.
- Reduced motion: no smooth scroll, no transitions on the progress bar or lightbox.
- Contrast: all prose, syntax and callout pairs above 4.5:1 (most above 6:1), computed in sections 6.5 and 6.12.
- Test: add the home, one long article and one Arabic article to the axe pages in the e2e job, in both themes.

---

## 13. Right to left and translations

- An Arabic article sets `lang="ar" dir="rtl"` on the `article`; the shell follows the reader's UI language separately, so an Arabic article can sit in an English shell and vice versa.
- Plex Sans Arabic and the 1.15 line-height multiplier apply through the existing `:lang(ar)` rules; overlines drop caps and tracking.
- Rail and TOC rule mirror (logical properties throughout `learn.css`); "Previous" and "Next" arrows mirror; code, tables of codes, file names and URLs stay LTR.
- The language switcher (02 §12, `translation_group_id`) sits in the meta row: "Also in: Français · العربية", each with `hreflang` and `lang` attributes.

---

## 14. Implementation notes

- Templates: `templates/learn/index.html`, `article.html`, `category.html`, `path.html`, `search.html`, fragments `learn/_results.html`, `_progress.html`, `_feedback.html`; macros in `learn/macros.html` (article card, list row, path card, topic card) next to `v2/components.html`.
- CSS: `static/css/v2/pages/learn.css` (the mockups' `/* ==== Learn */` block is a starting point, about 450 lines unminified). Reuses `ui-btn`, `ui-badge`, `ui-tag`, `ui-chip`, `ui-card`, `ui-avatar`, `ui-count`, `ui-section-head`, `ui-alert`, `ui-toast`.
- JS: one module `static/js/v2/learn.js` (copy, anchors, scrollspy/progress, lightbox, video facade, checklist storage), registered as small Alpine components so it fits `app.js` and the CSP build.
- Renderer output contract (02 §5) needs, for the reader: heading ids and `toc` JSON; figure numbering; `learn-fig--shot` / `--mat` classes from media metadata; dark variant `<img>` pairs; code blocks with language, title and highlighted lines; output blocks; callout, steps, details and checklist markup; facade placeholders; `data-print-url` on links.
- New data beyond 02 §13, all optional: `learn_article.level`, `learn_article.time_to_do_minutes`, `learn_article.tested_versions` (text, shown in "Checked by"), `learn_media.kind` (`screenshot`/`map`/`diagram`/`photo`), `learn_media.dark_variant_id`, `learn_revision.change_note` (public), `learn_relation(article_id, related_id, kind='alternative'|'next'|'see_also')`, `emergency_article(emergency_id, article_id, pinned_by_id)`, `learn_feedback`.
- Tests: pytest for visibility (visitor sees no members-only titles via `[[product:]]`), canonical and robots headers per page type, ETag/304 for visitors, feed and sitemap contents, legacy redirects; Playwright for copy, scrollspy, lightbox focus return and the video facade loading nothing until clicked.

---

## 15. Open questions for the owner

1. **URL shape:** `/learn/<slug>` (02, this document) or `/learn/<category>/<slug>` (04)? Recommendation: `/learn/<slug>`.
2. **Developer and operations articles** (AWS, Postgres, security headers, tokens): move to `docs/` in this repo, or keep in Learn as admins-only?
3. **Level field** (Beginner, Intermediate, Advanced): worth asking authors for, or leave it to paths and article type?
4. **Path badges:** paths only point at a badge (admins still award it), or award automatically when every guide is read? Automatic awards would devalue badges that today mean real response work; the recommendation is manual.
5. **Reading progress for members:** store server-side (shown only to the member, usable for "Continue" on the dashboard) or keep everything in the browser like visitors? Server-side is more useful; it is personal data and needs a line in the privacy policy and a "clear my reading history" button.
6. **Coordinator-pinned guides** on emergencies: wanted?
7. **Default licence:** 02 proposes CC BY 4.0 for articles; the Portal footer is CC BY-NC-SA 4.0. Pick one for Learn so the footer and article licence lines agree.
