# SIMS Portal 2.0: frontend and application architecture

Status: ideation draft (December 2026). Scope: how 2.0 can feel modern and interactive, with more JavaScript, while one volunteer developer can still maintain it. Other documents in `docs/v2/` cover the current-state audit, design language, workflows, integrations and big ideas. This one covers the plumbing those depend on.

**Short version:** keep Flask, Jinja and server rendering. Add **htmx** for partial page updates and **Alpine.js (CSP build)** for small local state. Build a few rich **islands** (map, upload, command palette, charts) as plain ES modules bundled by **Vite**. Put a small, versioned, documented **JSON API** (`/api/v1`) beside the pages instead of underneath them. Do not build a SPA. Do the hygiene work first, because some of it is cheap and fixes problems users have today: cache-busting, the global `no-store` header, the 850 KB map file, and the unauthenticated `/api/users`.

---

## 1. Current frontend architecture

### 1.1 How a page is built

- **Server-rendered Jinja.** 85 templates sit in a flat `flask_app/SIMS_Portal/templates/` folder, plus `admin/`, `errors/`, `partials/` and `resources/`. 78 of them extend `layout.html`. Routes pass ORM rows straight to templates. For example, `emergencies/routes.py::view_emergency` runs about 20 queries and passes them all to `emergency.html` (849 lines, the largest template).
- **One global layout** (`templates/layout.html`) loads, on every page:
  - from CDNs: Bootstrap 5.3.3 CSS and JS, DataTables 2.1.8 (Buttons and RowGroup) CSS and JS, Bootstrap Icons, Google Fonts (three families), jQuery 3.7.1 and Google Analytics;
  - then `/static/css/main.css` and `/static/js/scripts.js`.
  - On `/` only it adds typed.js.
- **Page libraries on request.** `templates/partials/assets.html` has macros for d3 7.9, topojson, Chart.js **3.9.1** (two majors behind) with **moment.js** (deprecated), and FullCalendar 6. Each is pinned with an SRI hash, and its origin must also be allowed in `security.py`'s CSP.
- **One global script.** `static/js/scripts.js` is 340 lines, mostly about 25 `$(document).ready(...)` blocks. Each one initialises DataTables on a fixed element id (`#members-datatable`, `#alert-table`, `#datatable-documentation`, and so on), whether or not that element is on the page. It also contains leftover template code: navbar-shrink and scrollspy for `#mainNav`, which no page has, and a regex that rewrites every `<h5>` to colour hashtags.
- **Inline scripts in templates.** Charts, maps and checklist behaviour live in `<script>` blocks inside templates. Data is injected with `{{ x | tojson | safe }}`, for example `emergency.html` lines 587-632 (Chart.js) and 738-804 (d3 bar chart). Each map does its own `d3.json(...)` fetch: `index.html` globe, `about.html` and `dashboard.html` choropleths.
- **Forms.** Flask-WTF with `CSRFProtect` everywhere. State changes are full-page POST and redirect, using the `post_button` macro in `partials/forms.html`. Flash messages fade out after 6 s (in `scripts.js`). There is almost no async submission. The only exceptions are `admin_manage_checklist.html`, which calls `fetch()` with an `X-CSRFToken` header read from a hidden input, and the checklist subtask endpoints in `checklists/routes.py`, which return `{'success': ...}` JSON.
- **Tables.** DataTables works on fully rendered HTML on the client. `/all_products` (`portfolios/routes.py`) and `/members/all` load every row and leave search and sort to DataTables. `/members` and `/portfolio` paginate on the server with `.paginate()` (24 and 18 per page) and reload the whole page for each page.

### 1.2 JSON that exists today

| Endpoint | File | Auth | Notes |
|---|---|---|---|
| `/data/response_history.json`, `/data/member_locations.json` | `main/routes.py`, `main/map_data.py` | public | Cached 15 min with Flask-Caching (per process) |
| `/get_active_emergencies`, `/get_ns_member_location_data` | `main/routes.py` | public | Map feeds; unversioned names |
| `/users/<id>` | `main/routes.py` | login | `{id, fullname}`; used by the checklist admin page |
| `/api/emergencies` | `emergencies/routes.py:510` | public | Filters: `status`, `emergency_id`, `iso3` |
| `/api/portfolio?emergency_id=` | `portfolios/routes.py:525` | public | Approved products only |
| `/api/users?status=` | `users/routes.py:807` | **none** | **Returns every member's email, Slack ID, location and admin flag to anyone.** See 1.3. |
| `/acronyms/api/search` | `acronym/routes.py:114` | public | Documented |
| checklist subtask mark/override | `checklists/routes.py` | login, role check | Ad hoc `{'success': bool}` envelope |

`apiary.apib` (151 lines, API Blueprint format, published at simsportal.docs.apiary.io) documents Users, Portfolio, Emergencies and Acronyms. It has no versioning, no auth scheme and no error format, and nothing checks it against the code.

### 1.3 Limits and problems found while reading the code

1. **Stale CSS and JS after every deploy.** `main.css` and `scripts.js` are linked through `url_for('static', ...)` without a version or hash, so their URLs never change.
2. **Nothing can be cached at all.** `security.py` adds `Cache-Control: no-store, no-cache, must-revalidate, max-age=0` to **every** response in an `after_request` hook, static files included. Browsers and CloudFront (which follows origin headers unless a cache policy overrides it) therefore download `main.css`, `scripts.js`, every image and the map data again on every page view. On a slow field connection this probably costs more than anything else here. The header is right for authenticated HTML and wrong for fingerprinted static assets.
3. **The dashboard map downloads 850 KB of uncompressed JSON on every visit.** `dashboard.html:110` and `about.html:48` fetch `/static/data/response-locations-base.json` (849,898 bytes; with no-store it is never cached). `index.html` fetches `world-110m.json` (100 KB), which is the better choice. The large file could be replaced by `world-110m` or a simplified TopoJSON of about 60-100 KB, or by vector tiles.
4. **Render-blocking third-party chain.** Every page needs five or six origins (jsdelivr, datatables.net, googleapis ajax and fonts, gstatic, GTM) before it is usable. Each one costs a DNS lookup, a TLS handshake and an SRI check. This is fragile where some CDNs are throttled or blocked. jQuery, DataTables and Bootstrap JS load on pages that use none of them.
5. **The CSP is weak because of the architecture.** `script-src 'unsafe-inline' 'unsafe-eval'` is needed only because of the inline `<script>` blocks and Jinja-injected JS. Moving scripts into modules would allow dropping both.
6. **Global imperative JS keyed by id.** Every page runs every DataTables initialiser. Behaviour lives far from the markup it affects, and nothing tests it.
7. **Everything is a full reload.** Ticking a checklist item, approving a product, adding a supporter or changing a members filter reloads the page and re-runs the roughly 20 queries on the emergency page.
8. **Tabs hide expensive content that is fetched anyway.** `emergency.html` builds Overview, Availability, Learning and GitHub Issues on the server for every view, even though most visitors open one tab.
9. **Uploads up to 75 MB (`MAX_CONTENT_LENGTH`) are a single multipart POST with no progress indicator.** The form label says 50 MB. The app then forwards the file to Dropbox and S3 (`portfolios/utils.py`). A field user on 3G sees a frozen page for minutes.
10. **Sync gunicorn (`-w 3`, Dockerfile) with APScheduler running in-process.** Any long-lived connection (SSE or websockets) would occupy one of only three workers. The in-process scheduler also means the service cannot simply scale to more tasks.
11. **No browser tests.** The roughly 1,170 pytest tests cover routes and HTML responses, not JS behaviour. There is a precedent for screenshots, though: `flask_app/ui-snapshots/` (desktop and phone, light and dark, plus an `axe-report.json`) and compiled leftovers of a `tools/ui_preview/snapshots.py` harness, and Playwright 1.49 is already installed in `venv`. That harness is the obvious starting point for section 7.

---

## 2. Options compared

| Criterion | (a) htmx + Alpine.js on Flask/Jinja | (b) Flask JSON API + SPA (React, Vue or Svelte) | (c) Islands: server pages plus a few Vite-built rich components | (d1) Hotwire (Turbo + Stimulus) on Flask | (d2) Full rewrite on a "batteries" framework (Django + htmx, Rails, Next/SvelteKit full-stack) |
|---|---|---|---|---|---|
| **Maintainability by one developer** | Best. One language for logic (Python), one template system, about 20 KB of library. Interactivity is declared in attributes next to the markup. | Worst. Two apps, two dependency trees, state management, routing twice, auth and CSRF across the boundary, npm churn. Roughly doubles the surface area. | Good when islands are few (3 to 6) and each owns one job. Each island is an isolated ES module. | Good. Stimulus controllers give better structure than Alpine for bigger behaviours. Turbo Drive's page-cache surprises (stale DOM, double-initialised widgets) cost real debugging time. | Rewrite risk is very high. All 1,170 tests and the domain code would have to be ported. |
| **Test story** | Excellent. Fragments are server-rendered HTML, so the existing pytest client tests them as it does now (`assert b'...' in resp.data`). Playwright only for the JS glue. | The API gets pytest. The UI needs Vitest or Jest plus Playwright: a second suite and a second CI job. | pytest for pages and fragments, Vitest only for island logic, Playwright for the islands end to end. | As (a), plus Stimulus unit tests if wanted. | Start from zero. |
| **Performance on slow networks** | Excellent. HTML arrives usable, swaps send small fragments, no client bundle to parse first. | Poor at first load: a JS bundle has to download and run before content appears, unless SSR is added, which brings back a Node server. Good afterwards. | Excellent. Only pages with an island pay for it, and islands can load lazily (`loading="lazy"`, on visibility). | Good. Turbo Drive makes navigation feel instant. | Varies. |
| **Accessibility** | Good. Real links and forms work without JS. Swaps need `aria-live` regions and focus management (a known checklist). | Risky. Focus, route announcements and history all have to be rebuilt by hand. | Good, provided each island is audited (maps and drag-drop especially). | Good. | Varies. |
| **SEO for public pages** (`/`, `/about`, `/portfolio`, `/members`, `/acronyms`, role profiles) | Native. | Needs SSR or prerendering. | Native: islands enhance pages that are already indexable. | Native. | Varies. |
| **Incremental migration** | Ideal. One page, one button at a time, alongside jQuery and DataTables. | Big-bang per section. Two navigation models coexist awkwardly. | Ideal, and combines with (a). | Good, but Turbo Drive changes the whole site's navigation at once. | None. |
| **Hosting changes** | None. Still one container. Vendored JS served by Flask or WhiteNoise. | Node build in CI; probably a separate static host (S3 + CloudFront), CORS or same-origin routing, token auth. | A Node build step (Vite) at image build time only. Runtime stays a single Python container. | None (vendored). | New stack. |
| **"Feels modern"** | High for CRUD: inline edit, live filter, optimistic toggles, lazy tabs, infinite scroll. | Highest ceiling. | High where it matters (map, upload, palette, charts). | High. | Varies. |

Other options considered and rejected:

- **Unpoly.** Like htmx but more opinionated, with layers and modals built in. Nice, but a smaller community, and its implicit behaviour is harder for a future volunteer to pick up.
- **Web components only (Lit).** A fine way to build islands (see section 3), too heavy as the base layer for every page.
- **Datastar.** A combined SSE and signals hypermedia framework, attractive for live updates, but young. Worth revisiting if real-time becomes central.
- **"Do nothing but tidy up."** Undervalued. The hygiene fixes in phase 0 deliver a large share of the perceived speed-up.

---

## 3. Recommendation

**Choose (a) plus (c): hypermedia-first with a few islands.**

1. **htmx** for anything that is "click, then the server changes something, then part of the page updates": lazy tabs, inline edit, filters and search, approve or reject, checklist ticks, pagination and infinite scroll, polling. htmx 4.0 was released on 28 Aug 2026 and moved its transport to `fetch()`. htmx 2.x remains the default npm tag until early 2027. Pick one major, vendor it with a pinned version, and record the choice. 4.x is reasonable for a 2027 build. Note that 4.x swaps 4xx and 5xx responses into the target by default unless `noSwap` is configured. ([htmx 4 announcement](https://four.htmx.org/announcements/2026-08-28-htmx-4.0.0-is-released), [what's new](https://four.htmx.org/docs/whats-new-in-htmx-4), [InfoQ](https://www.infoq.com/news/2026/09/htmx-4-released/), [flaviocopes](https://flaviocopes.com/htmx-4.md))
2. **Alpine.js, CSP build (`@alpinejs/csp`)** for state that lives only in the browser: dropdowns, show-if-checked, character counters, confirm dialogs, theme toggle. Use the CSP build because standard Alpine needs `unsafe-eval`, which phase 4 removes. If a behaviour grows past about 30 lines, make it a Stimulus-style controller or an island rather than a large `x-data` blob.
3. **Islands** as ES modules (plain modules or small Lit or Preact custom elements) for the four or five truly rich widgets: MapLibre maps, the upload dropzone, the command palette, charts, and later perhaps a virtualised big table. Each one mounts on a tag such as `<sims-map data-src="/api/v1/...">` with its server-rendered fallback inside it.
4. **Vite** only as a build step that produces hashed files and a `manifest.json`. A small Jinja helper reads the manifest. The runtime stays a single gunicorn container.
5. **Strangle jQuery and DataTables page by page.** Do not rewrite them in one go.

Why: it keeps everything the project does well (server rendering, Flask-WTF and CSRF, Flask-Login, the pytest suite, a single container) and adds interactivity where users feel it. A SPA would double the codebase and hurt exactly the users the portal exists for: slow connections, old Android phones, intermittent links. The bus-factor argument decides it. A Python-literate volunteer can read `hx-post="/emergency/12/checklist/5" hx-target="closest li"` without learning a framework.

---

## 4. Interactive upgrades, page by page

Effort: S is half a day to a day, M is two to four days, L is about a week or more, for one developer including tests. "Prereq" refers to the phases in section 8.

| # | Page / area | Upgrade | Technique | Effort | Prereq |
|---|---|---|---|---|---|
| 1 | Emergency page (`emergency.html`) | **Lazy tabs**: Overview renders on the server; Availability, Learning and GitHub Issues load on first click (`hx-get=".../tab/issues" hx-trigger="intersect once"` or on click). This cuts most queries from the initial view. | htmx and fragment routes | M | P1 |
| 2 | Emergency page | **Checklist ticks without reload**, optimistic: tick, the row updates, the progress bar recalculates on the server and comes back out of band (`hx-swap-oob`), with rollback on error. Replaces about 120 lines of inline JS (lines 311-431). | htmx and Alpine | M | P1 |
| 3 | Emergency page | **Live-ish updates**: "3 new products since you opened this page" banner and pending-review count, by polling `hx-trigger="every 60s"` against an endpoint that returns 304 or 204 when nothing changed. SSE later if needed (section 6.5). | htmx polling, ETag | S-M | P0 (caching headers) |
| 4 | Emergency page and review queue | **Approve or reject products inline** with undo toast; supporter add/remove inline. | htmx | S | P1 |
| 5 | Members (`/members`, `/members/all`, NS view) | **Instant search and filter** (name, NS, skill, language, status) with `hx-get` on `input changed delay:250ms`, `hx-push-url` so filters are shareable, and keyset pagination with "load more". Replaces client-side DataTables, which loads every row. | htmx, server filtering | M | P1 |
| 6 | Portfolio (public and all) | Same pattern: **faceted filter chips** (type, emergency, year, visibility), infinite scroll (`hx-trigger="revealed"`) with a real paginated fallback link, lazy images (`loading="lazy"`, `srcset` thumbnails). | htmx | M | P1 |
| 7 | Product upload (`portfolios` new_from_assignment, new_for_emergency) | **Drag-and-drop with progress, cancel and retry**; client-side checks for type and size before sending; cover-image preview. Phase 1: XHR or fetch upload with progress to the existing endpoint (no backend change). Phase 2: resumable chunked uploads (tus or S3 multipart with presigned URLs, then a server task pushes to Dropbox), so a 50 MB file survives a dropped 3G link. | island (`<sims-upload>`) | M, then L | P2 |
| 8 | Profile edit | **Inline edit per section** (click to edit, save, swap back to read view); skills and languages as tag inputs; live validation with WTForms errors returned as a fragment. | htmx, Alpine | M | P1 |
| 9 | Global | **Command palette (Ctrl/Cmd-K)**: jump to emergency, member, product or acronym, plus actions ("Log availability", "New assignment"). Backed by `/api/v1/search?q=` returning grouped results with permission filtering. Also `/` to focus search, `g d` for the dashboard. | island, about 8 KB | M | P2 |
| 10 | Dashboard | Personal widgets (my assignments, open alerts, pending reviews) each load as a lazy fragment; alert-table "IM only" switch becomes a server filter. | htmx | S-M | P1 |
| 11 | Maps (index globe, about, dashboard, NS) | **MapLibre GL JS** island: one shared map component with vector or simplified tiles, clustering of member locations, a click-through popover to the emergency or NS, keyboard pan and zoom, and a **table fallback** for screen readers and no-WebGL devices. Stay with d3 plus a small TopoJSON for the static choropleths if MapLibre's about 230 KB gzip is too heavy, and load MapLibre only on the dashboard and NS map. | island | L | P2, P0 (#3) |
| 12 | Charts (availability, learning, response history) | Replace Chart.js 3 with moment and hand-rolled d3 by **one** library loaded per page (Chart.js 4 with date-fns adapter, or Observable Plot). Data comes from JSON endpoints instead of `tojson` blocks; each chart ships its accessible data table. | island | M | P2 |
| 13 | Availability calendar | FullCalendar stays, but saving a week becomes an htmx POST with an optimistic update. | htmx | S | P1 |
| 14 | Big tables (logs, all products, acronyms) | Server-side paging, sorting and search (DataTables `serverSide` as an interim step, then htmx tables); CSV export as a server endpoint. Virtualisation only if a table really exceeds about 2,000 rows (logs). | htmx or DataTables server mode | M | P1 |
| 15 | Acronyms | Instant search over the existing `/acronyms/api/search`, with typeahead and result highlighting. | htmx | S | P1 |
| 16 | Forms in general | Unsaved-changes guard, autosave drafts for long forms (learning, reviews, stories) to `localStorage`, `hx-indicator` spinners, disable on submit to prevent double posts. | Alpine | S-M | P1 |
| 17 | Toasts and flash | Flash messages become an `aria-live` toast region that htmx responses can also fill (through an `HX-Trigger: {"toast": ...}` header). | Alpine | S | P1 |
| 18 | Dark mode and theme | Uses Bootstrap 5.3's `data-bs-theme`; the toggle is an Alpine one-liner. The `ui-snapshots/03-dark` work suggests this is already being explored. | Alpine | S | — |

---

## 5. API design for 2.0

### 5.1 Principles

- **REST and JSON, not GraphQL.** The consumers are a handful of partners and dashboards (GO, Power BI, IM scripts) and our own islands. GraphQL's query flexibility does not justify a schema server, N+1 management and a new security surface for one maintainer.
- **The API sits beside the HTML, not underneath it.** Pages keep querying the domain layer directly. The API and the pages share **service functions** (for example `services/emergencies.py::list_emergencies(filters, viewer)`) so permission logic lives in one place. This avoids the SPA trap of every page depending on the API.
- **Versioned prefix `/api/v1/`.** Keep today's `/api/*` and `/acronyms/api/search` working as deprecated aliases for at least six months, with `Deprecation` and `Sunset` headers, then remove them.

### 5.2 Shape

- Resources: `emergencies`, `emergencies/{id}/products`, `products`, `members` (public subset), `national-societies`, `assignments` (auth), `availability` (auth), `acronyms`, `alerts` (auth), `search` (auth, for the palette).
- Collections return `{ "data": [...], "next_cursor": "...", "count": n }` with cursor (keyset) pagination, `?fields=` to select fields, and `?updated_since=` for incremental sync, which partners pulling over slow links will appreciate.
- Errors follow RFC 9457 Problem Details (`application/problem+json`).
- `ETag` and `Last-Modified` on every GET, with conditional `304` responses. This needs the `security.py` header change in phase 0.
- Public responses only expose fields a public page already shows. **`/api/users` must stop returning emails, Slack IDs and admin flags without authentication.** This is a privacy problem today, independent of 2.0. Flag it for an immediate fix: require login or an API token, or cut the fields down to the public profile.

### 5.3 Auth

- **Browser (islands and htmx):** the existing Flask-Login session cookie, same origin, CSRF via the `X-CSRFToken` header (already the pattern in `admin_manage_checklist.html`; centralise it with `hx-headers` on `<body>` or an htmx `configRequest` hook).
- **Machine clients:** personal or partner **API tokens** (hashed in the database, scoped read or write, revocable from the profile or admin page), sent as `Authorization: Bearer`. CSRF-exempt only when a bearer token is present. Rate-limit per token with the existing Flask-Limiter (set `RATELIMIT_STORAGE_URI` to Redis if more than one task ever runs).
- No OAuth server. If GO or IFRC single sign-on arrives later, it covers login, not the API.

### 5.4 Spec and docs

- Generate **OpenAPI 3.1** from code. Use **APIFlask** (a drop-in Flask subclass with marshmallow schemas) or **flask-smorest** on the API blueprint only, so the schemas also validate input. Serve `/api/v1/openapi.json` with a Scalar or Redoc page at `/api/docs`.
- Retire `apiary.apib`: convert it once as the starting point, then link the footer "API Documentation" to `/api/docs`.
- Add a pytest test that loads the spec and checks every documented route exists and every example validates (schemathesis is an option for fuzzing in CI).

---

## 6. Build tooling, assets, caching, performance, offline, real-time

### 6.1 Build and asset pipeline

```
flask_app/frontend/            # new: source
  package.json  vite.config.js
  src/main.js                  # htmx, Alpine (csp), toast, csrf glue: global, small
  src/islands/map.js upload.js palette.js charts.js
  src/css/main.css             # moves from static/css
flask_app/SIMS_Portal/static/dist/   # build output (gitignored), hashed names + manifest.json
```

- **Vite** in library or manifest mode with no dev-server dependency. A Jinja global `asset('src/main.js')` reads `static/dist/.vite/manifest.json` and emits `<script type="module" src="/static/dist/main-3f9a1c.js">` plus its CSS and `modulepreload` links. A single helper of about 40 lines is enough. Avoid flask-vite style extensions that tie the app to a dev server.
- **Dockerfile:** a multi-stage build. A `node:22-alpine` stage runs `npm ci && npm run build` and the Python stage copies `static/dist`. The production image needs no Node at runtime. CI runs the same build.
- **Vendor instead of CDN** for Bootstrap, htmx, Alpine, DataTables (while it remains) and fonts. Self-host Open Sans, Montserrat and Oswald as WOFF2 subsets. This removes four or five third-party origins from the critical path, so `security.py`'s CSP can shrink to `'self'` plus GA.
- **No-build escape hatch:** if Node in the image is unwanted at first, phase 0 can use a Python-side hash (`?v=<sha256[:8]>` from a startup scan of `static/`) with vendored files. Vite comes in phase 2 when the first island needs bundling.

### 6.2 Caching and cache-busting

Fix the stale `main.css` problem and the global `no-store` together:

1. **Fingerprinted URLs.** Vite hashes, or the `?v=` helper in phase 0, so every deploy changes the asset URLs.
2. **Split cache policy** in `security.py`:
   - `/static/dist/*` (hashed): `Cache-Control: public, max-age=31536000, immutable`.
   - Other `/static/*`: `public, max-age=86400` (images, data files).
   - Public HTML (`/`, `/about`, `/portfolio`): `no-cache` plus an ETag, which allows `304`s.
   - Authenticated HTML and fragments: keep `private, no-store`. This is still what the AmRC compliance requirement aims at.
   - JSON: public data endpoints get `public, max-age=300` plus an ETag; authenticated JSON stays `private, no-cache`.
3. **CloudFront:** add a cache behaviour for `/static/*` that honours origin headers and compresses (Brotli and gzip). Today the 850 KB map JSON probably travels uncompressed unless CloudFront compression is on; check this when making the change, read-only.
4. **Flask:** `SEND_FILE_MAX_AGE_DEFAULT` for static files, or WhiteNoise (which serves static files with compression and caching headers from gunicorn efficiently).

### 6.3 Performance budget (enforced in CI)

| Metric (Moto G-class phone, "Slow 4G" or 3G profile) | Budget |
|---|---|
| JS shipped on a typical page (gzip) | ≤ 60 KB global; islands extra, only where used |
| CSS (gzip) | ≤ 40 KB, Bootstrap trimmed to used components with Sass imports |
| Third-party origins on the critical path | 0 (GA async excepted) |
| LCP on `/`, `/portfolio`, emergency page | ≤ 2.5 s on Slow 4G, ≤ 4 s on 3G |
| Map data per map view | ≤ 150 KB gzip |
| HTML fragment swaps | ≤ 15 KB typical |

Enforce with **Lighthouse CI** (or `@lhci/cli`) against the Playwright-seeded app on a few key URLs, plus a bundle-size check (`size-limit`) in the Node job. Fail the PR above budget.

### 6.4 Offline and PWA

Field users would benefit, but keep it modest:

- **Phase 2:** a web app manifest (installable to the home screen) and a **service worker** (Workbox, or about 60 hand-written lines) that precaches the shell, CSS, JS and fonts, uses stale-while-revalidate for public pages, and shows an **offline page** listing what is cached.
- **Phase 3, optional:** "save for offline" on an emergency page (caches that page and its products' thumbnails), and a **background-sync outbox** for small writes such as availability, checklist ticks and learnings, queued in IndexedDB and replayed when online. Do not attempt offline uploads of large products.
- Never cache authenticated HTML in the service worker without scoping it per user, and clear it on logout.

### 6.5 Real-time on ECS Fargate behind ALB and CloudFront

Constraints: three **sync** gunicorn workers, APScheduler in-process (one task), ALB idle timeout (60 s by default), and CloudFront's origin read timeout (30 s by default) between bytes.

| Option | Fit |
|---|---|
| **Polling with htmx** (`every 30-60s`) plus ETag/304 | **Start here.** No infrastructure change. Cheap once conditional requests work. Plenty for "new product or alert appeared". |
| **Server-Sent Events** | Good next step: one-way, fits htmx's SSE support. Needs async-capable workers (gunicorn `gthread` with enough threads, or gevent) or a small separate SSE process, heartbeats every 15-20 s to get through ALB and CloudFront, and a pub/sub backbone: **Postgres `LISTEN/NOTIFY`**, already available and needing no new service, or Redis if added for rate limiting. |
| **WebSockets** | Overkill. Nothing in the portal needs two-way low-latency traffic (no chat or co-editing). Slack already fills the chat role. |
| **Push notifications (Web Push)** | Worth considering later for "you were assigned" or "new IM alert", fed by the same events, and works through the service worker. |

Prerequisite for anything beyond polling: move APScheduler out of the web process (a separate ECS task or EventBridge-triggered `flask` commands) so the web service can run more than one task. This also matters for resilience generally.

---

## 7. Testing strategy

Layered, so pytest remains the main suite:

1. **pytest stays primary (about 1,170 tests).** htmx fragments are just routes that return HTML, so test them like today with `client.get('/emergency/3/tab/issues', headers={'HX-Request': 'true'})`. Add a fixture or helper for `HX-Request` and for asserting `HX-Trigger` and `HX-Retarget` headers. API endpoints get pytest tests plus OpenAPI conformance (section 5.4).
2. **Playwright end-to-end, in Python (`pytest-playwright`)**, not a separate JS test runner. Playwright 1.49 is already in `venv`, the earlier `tools/ui_preview` harness used it, and the same fixtures (`tests/seed.py`, the test Postgres) can seed data. Run a live server against the test DB (`pytest-flask`'s `live_server` or a thread running `werkzeug.serving`). Keep the suite small and critical: login; tick a checklist item and see the progress update; filter members; upload with progress; approve a product; palette navigation; map fallback table present.
   - The conftest network blocker must allow localhost only, which it already does.
   - Mark these tests `@pytest.mark.e2e` and run them in a separate CI job so the fast job stays fast.
3. **Accessibility:** run `axe-core` through Playwright on about 15 key pages, in both themes. A baseline `axe-report.json` exists in `ui-snapshots/00-baseline`. Fail on new serious or critical violations.
4. **Visual regression, optional:** Playwright screenshots like the existing `ui-snapshots/*` (phone and desktop, light and dark) compared against approved baselines. Run it only on PRs labelled `ui` to avoid noise.
5. **Island unit tests:** Vitest for the non-trivial logic inside islands only (upload chunking and retry, palette ranking). Expect dozens of tests, not hundreds.
6. **Performance:** Lighthouse CI on three URLs (section 6.3).

CI layout for `.github/workflows/tests.yml`:
- the existing `test` job (ruff and pytest, unchanged, required);
- a new `frontend` job (Node: `npm ci`, eslint, vitest, `vite build`, size-limit);
- a new `e2e` job (needs `frontend`; Postgres service; `playwright install --with-deps chromium`; `pytest -m e2e`; axe; upload traces and screenshots as artifacts on failure).

Make `e2e` required once it has been stable for two weeks.

---

## 8. Phased migration plan (shippable at every step)

**Phase 0: hygiene (about 1-2 weeks, high value, no new framework)**
- Asset fingerprinting (`?v=` helper) and the split cache policy in `security.py`, with tests asserting headers per path class. Fixes stale CSS after deploys.
- Swap `response-locations-base.json` (850 KB) for a small TopoJSON on the dashboard and about page.
- Lock down `/api/users` (auth or field reduction). Audit the other public JSON endpoints for fields that should not be exposed.
- Vendor Bootstrap, jQuery, DataTables and fonts locally; trim the CSP's origins.
- Make `scripts.js` initialisers opt-in (`data-datatable='{"order":[[1,"asc"]]}'` read by one generic initialiser) and delete the dead `#mainNav` and `<h5>` hashtag code.
- Add the e2e CI job with three smoke tests and axe on five pages.

**Phase 1: hypermedia layer (about 3-5 weeks, page by page)**
- Add htmx and the Alpine CSP build (vendored), plus global CSRF header and toast glue.
- Fragment pattern: `templates/fragments/…`, routes return the fragment when `HX-Request` is set and the full page otherwise (one decorator), so every URL still works without JS and after a hard refresh.
- Ship upgrades 1, 2, 4, 5, 6, 10, 13, 15, 16 and 17 from section 4, emergency page first because it is the highest-traffic workflow.
- Retire DataTables from each page as it migrates; drop jQuery when the last user goes.

**Phase 2: islands, build step and API v1 (about 4-6 weeks)**
- Vite plus manifest helper, and the multi-stage Dockerfile.
- `/api/v1` via APIFlask or flask-smorest with the shared service layer, OpenAPI docs at `/api/docs`, token auth, old endpoints aliased with deprecation headers, `apiary.apib` retired.
- Islands: upload (7), command palette (9), charts (12), MapLibre map (11).
- PWA shell, manifest and offline page; Lighthouse CI budgets enforced.

**Phase 3: live and offline (optional, driven by need)**
- Move the scheduler out of the web process, then SSE via Postgres `LISTEN/NOTIFY` for emergency pages and alerts.
- Resumable uploads; background-sync outbox; Web Push for assignments and alerts.
- Remove `'unsafe-inline'` and `'unsafe-eval'` from `script-src` once inline scripts are gone (nonce-based CSP for any that remain).

Rules for every step: each PR leaves every URL working without JS; each migrated page gets a pytest fragment test and, if it has JS behaviour, one Playwright test; no page depends on the API to render; no new runtime service is added without removing an older one or justifying it in `DEPLOYING.md`.

---

## 9. Risks and mitigations

| Risk | Mitigation |
|---|---|
| "htmx soup": behaviour scattered across attributes | Conventions doc in CONTRIBUTING: fragments in `templates/fragments/`, one route per fragment, Alpine components only from a registered list, islands only in `frontend/src/islands/`. |
| Node toolchain churn | Vite only as a bundler; few dependencies (htmx, Alpine, MapLibre, a chart library); Renovate or Dependabot monthly; lockfile committed. |
| Partial swaps break accessibility | `aria-live` toast region, `hx-swap` with focus restore (`focus-scroll`), axe in CI, keyboard tests in Playwright. |
| Two ways of doing things during migration | Track migrated pages in a checklist; remove jQuery and DataTables from a page the moment it moves. |
| Compliance team pushback on cache header changes | `no-store` stays for authenticated content; only public, fingerprinted static assets become cacheable. Document the reasoning in `security.py`. |

Sources (library facts): [htmx 4.0.0 release announcement](https://four.htmx.org/announcements/2026-08-28-htmx-4.0.0-is-released), [What's new in htmx 4](https://four.htmx.org/docs/whats-new-in-htmx-4), [InfoQ: htmx 4 released](https://www.infoq.com/news/2026/09/htmx-4-released/), [flaviocopes: HTMX 4 is here](https://flaviocopes.com/htmx-4.md), [OpenReplay: htmx 4.0 release](https://blog.openreplay.com/htmx-4-0-release/).
