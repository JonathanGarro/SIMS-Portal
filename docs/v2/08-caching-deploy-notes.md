# SIMS Portal 2.0: caching and deploy notes

What the app now does with asset URLs and `Cache-Control`, how that fits CloudFront and the load balancer, and the CloudFront changes to make by hand. Nothing in AWS has been changed from this branch. Implements [03-frontend-architecture.md](03-frontend-architecture.md) §6.2–6.3 (the "no-build" phase 0 option).

## 1. What changed in the app

**Versioned static URLs.** `url_for('static', filename='css/main.css')` now returns `/static/v/<12-char sha256>/css/main.css`. No template changes are needed: `SIMS_Portal/static_assets.py` adds a second URL rule to the `static` endpoint and fills in the version through `app.url_defaults`. Hashes are computed when the app starts (for `css/` and `js/`) or on first use (everything else, including the `assets` symlink), and are rechecked against each file's size and modification time, so a file that changes while the app runs gets a new URL.

The version is in the **path**, not a `?v=` query string, so it works whatever CloudFront's cache key does with query strings. The plain `/static/<file>` URL still works.

Three templates had hard-coded `/static/...` paths and now use `url_for` (`about.html`, `resources/resources.html`, `admin_upload_badge.html`). A test fails if a new hard-coded path appears.

**Cache-Control.** Set per response in `static_assets.py`. `security.py` no longer sets it on everything.

| Response | Cache-Control |
|---|---|
| `/static/v/<hash>/…` where the hash matches the file served | `public, max-age=31536000, immutable` |
| `/static/v/<hash>/…` where it does not match | `no-cache` |
| `/static/…` without a version (JS `fetch`, old links) | `public, max-age=3600` |
| HTML page, visitor not signed in, no session cookie, status 200 | `private, max-age=60` and `Vary: Cookie` |
| Everything else: signed-in pages, pages with a form (CSRF token), JSON, redirects, errors | `private, no-store, no-cache, must-revalidate, max-age=0` (as before) |

A view that sets its own `no-store` keeps it.

- **Version doesn't match.** During a rolling ECS deploy, a page from a new task can ask an old task for `/static/v/NEW/…`, and the old task serves the old file. Sending `immutable` then would pin the old file under the new URL for a year. With `no-cache`, it is fetched again next time. The same applies to a relative `url()` inside a versioned CSS file.
- **Public pages use `private`, not `public`.** Only the visitor's browser keeps a page, for 60 seconds. CloudFront never stores HTML. This keeps us safe without knowing whether CloudFront's cache key includes the session cookie (see §3.3).
- **CSRF meta tag.** `layout.html` now adds `<meta name="csrf-token">` only for signed-in members. Before, every visitor page created a session cookie, so no page could be cached. Visitor forms (login, register, reset) still include their own hidden token, so those pages stay `no-store`. htmx and `portfolio.js` read the meta tag only on member pages.

## 2. What serves static files

- **Production (ECS Fargate behind the ALB, behind CloudFront):** gunicorn runs the Flask app (`Dockerfile` CMD), and Flask serves `/static` itself, with ETag and Last-Modified, so `304` responses work. Nothing else in the container serves or compresses files.
- **`flask_app/nginx.conf`** is not used by the Dockerfile, `docker-compose.yml` or ECS. Its `/static` alias pointed at `static/assets/img`, so it would have broken most static URLs and bypassed these headers. It now proxies `/static` to the app like every other path.
- **Compression:** gunicorn and the ALB don't compress. Only CloudFront can (see §3.2). Without it, CSS, JS and the map JSON are sent uncompressed.

## 3. CloudFront: check, then change by hand

All of these are console or CLI changes for the owner. Do them read-only first.

### 3.1 Check before deploying this branch

1. **Find the default behaviour's cache policy** (distribution `E380WF4XO8LWJ7`, Behaviors tab).
   - If it is `Managed-CachingDisabled` (likely, because sign-in works and needs cookies forwarded), CloudFront caches nothing, and this change is safe as is. Browsers still get the benefit.
   - If it is a policy with a **minimum TTL above 0**, CloudFront ignores `private` and `no-store` and caches signed-in pages. That is already a risk today. Set the minimum TTL to 0 for any behaviour that serves HTML.
2. **Check for an existing `/static/*` behaviour.** If one exists and its cache key leaves out the path, things go wrong. Every managed policy includes the path, so this only applies to a custom policy.

### 3.2 Recommended: a `/static/*` behaviour

| Setting | Value |
|---|---|
| Path pattern | `/static/*` |
| Origin | the same ALB origin |
| Viewer protocol | Redirect HTTP to HTTPS |
| Allowed methods | GET, HEAD |
| Cache policy | `Managed-CachingOptimized` (honours the origin's `max-age`; minimum TTL 1s, maximum one year; gzip and Brotli in the key) |
| Origin request policy | none (static files don't need cookies, so the session cookie is never sent to the edge cache) |
| Compress objects automatically | Yes |
| Custom error caching | 404 → minimum TTL 0, so a file added in a new deploy isn't hidden for 10s during the switchover |

After this, versioned assets come from the edge for a year, and deploys need **no invalidation** for them. A deploy changes the URLs. Unversioned `/static/` paths can be up to an hour stale (`max-age=3600`). Invalidate `/static/data/*` if a data file must change immediately.

Compression alone should take the 850 KB map JSON and the CSS/JS down by roughly 70–80%.

### 3.3 Not recommended yet: caching HTML at the edge

Public pages say `private`, so CloudFront keeps HTML out of its cache. To cache public pages at the edge later, change `CACHE_PUBLIC_HTML` in `static_assets.py` to `public, max-age=60` **and** use a cache policy for those paths that includes the `session` and `remember_token` cookies in the key. Otherwise a signed-in member could be served the visitor version of a page. (No member data could leak, because signed-in pages are always `no-store`.)

## 4. Performance budget

`flask_app/tools/perf_budget.py` reads the stylesheet and script tags in `layout.html`, gzips each local file, and exits 1 if it goes over budget. It checks the shell alone, and the shell plus each `css/v2/pages/<area>.css` and `js/v2/pages/<area>.js`. CI runs it after the tests (`.github/workflows/tests.yml`), and `tests/test_perf_budget.py` runs it too.

Budgets are 40 KB of CSS and 60 KB of JS, gzip ([02](02-design-language.md), [03 §6.3](03-frontend-architecture.md)). CDN libraries are listed separately and not counted. `--fetch-cdn` downloads and sizes them (needs a network connection; not used in CI).

Figures on 2026-12-13 (gzip level 6, each file separately):

| | CSS | JS |
|---|---|---|
| Shell, our files | 24.1 KB | 7.2 KB |
| Heaviest shell + area | 28.7 KB (members) | 10.9 KB (portfolio) |
| CDN, not counted | 48.3 KB (Bootstrap 30.4, bootstrap-icons 13.3, DataTables 4.2, Google Fonts CSS 0.4) | 145.4 KB (DataTables 47.7, jQuery 29.7, Bootstrap 23.2, Alpine 19.5, htmx 16.5, Alpine focus 8.8; gtag not sized) |

Our own files are well within budget. **With the CDN libraries counted, the page is over both budgets**: about 72 KB of CSS and 153 KB of JS. Getting under means vendoring and trimming Bootstrap, and dropping jQuery and DataTables from the global shell, as 02 and 03 plan. Once a library is vendored into `static/`, the script counts it automatically.
