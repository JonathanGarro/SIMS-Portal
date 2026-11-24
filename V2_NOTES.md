# SIMS Portal 2.0 UI refresh: branch notes

Branch `v2/ui-refresh` turns the 2.0 ideas into working code you can try. Each idea is its own commit, so you can test them together or drop any one. Nothing here has been merged, deployed or pushed.

Everything stays on Bootstrap 5.3 (no Tailwind) and adds no build step. New libraries load from the CDN, pinned with SRI hashes, like the existing ones.

## Try it

The preview server runs the Portal against a throwaway database of fictional demo data. It never touches a real database and blocks every outside connection (Slack, GO, GitHub, AWS).

```bash
# 1. a throwaway Postgres (port 5434, wiped on every start)
docker run -d --rm --name sims-preview-db -e POSTGRES_USER=sims -e POSTGRES_PASSWORD=sims \
  -e POSTGRES_DB=sims_preview -p 5434:5432 postgres:16-alpine

# 2. the preview server
cd flask_app
../venv/bin/pip install -r requirements-dev.txt     # adds Playwright (for screenshots only)
../venv/bin/python -m tools.ui_preview.serve        # http://localhost:5055/__preview
```

Open **http://localhost:5055/__preview** and sign in as the demo admin (Ada) or member (Max) with one click. Every demo account's password is `test-password`. Restart the server to reset the data.

Things worth clicking:

- **The theme switcher** (sun / moon / half-circle in the top bar): light, dark, or match your device.
- **Dashboard:** the stat cards, the map, and the tables at phone width (narrow the window below 768px).
- **Edit Profile:** type into Skills, Languages or National Society.
- **Manual Refresh** (admin): run "Big Wig". The result appears under the button, with no page reload.
- **Any form that saves:** the confirmation is now a toast in the top corner.
- **An emergency page → Availability tab**, and **Coordinators and Deployments** (Gantt): charts follow the theme.

### Screenshots and accessibility checks

```bash
cd flask_app
../venv/bin/python -m tools.ui_preview.snapshots                       # all pages
../venv/bin/python -m tools.ui_preview.snapshots --compare ui-snapshots/<earlier run>
```

This saves full-page screenshots of 19 pages at desktop and phone width, in light and dark, to `ui-snapshots/<timestamp>/` (gitignored). It also writes an axe accessibility report (`axe-report.json`). `--compare` reports how much of each page changed and saves a diff image. It drives your installed Google Chrome, so there's no browser download.

## The commits

In order. Each builds on the ones before it, but each is self-contained.

| Commit | What it does |
|---|---|
| `v2(tools)` ×2 | The preview server, demo data, screenshot and axe tool. Placeholder images stand in for `/uploads`, which comes from S3 in production. |
| `v2(tokens)` | The whole brand palette is CSS variables in `static/css/tokens.css`. Bootstrap's **primary** is now the SIMS red, so brand uses moved from `danger` to `primary` (543 classes). `danger` now only means delete, error or warning. Light mode looked pixel-identical after this commit. |
| `v2(typography)` | Montserrat with every weight (only Bold was loaded before), Inter for body text (was the system font), and one type scale. Unused Open Sans and Oswald are dropped. |
| `v2(dark-mode)` | The theme switcher; `static/css/dark.css`; 202 fixed-colour classes swapped for theme-aware ones (they look the same in light mode). No flash of the wrong theme on load. |
| `v2(fix)` buttons | Buttons written as links (`<a class="btn">`) had red text on grey; they now use their button colours. |
| `v2(charts)` | Chart.js 3.9 → 4.4 with the date-fns adapter, so `moment.js` is gone. Charts, the home globe and the About map all follow the theme and re-colour when it changes. |
| `v2(toasts)` | Flash messages are toasts, rendered once from the layout. 40 copies of the alert block are removed. Errors stay until dismissed; before, every message, errors included, vanished after 5 seconds. |
| `v2(fix)` profile save | See "Bugs found along the way" below. |
| `v2(selects)` | Tom Select: Skills and Languages are searchable tag pickers instead of long checkbox lists, and the ~190-entry National Society dropdown is searchable. Any `<select data-enhance>` gets the same treatment. |
| `v2(htmx)` | htmx: Manual Refresh runs tasks in place with a spinner and an inline result. Failures show the error instead of a 500 page. |
| `v2(a11y)` ×2 | Accessibility fixes; see below. |
| `v2(surfaces)` | Dashboard stat cards (the counters used to be three `<h1>`s), a hover lift on member and product cards, and friendlier DataTables (search placeholder, empty messages). |
| `v2(tables)` | Below 768px, list tables become labelled cards instead of scrolling sideways. Opt in with `class="table-stack"`. |

New files: `static/css/{tokens,typography,components,dark}.css`, `static/js/{theme,charts,selects,toasts,stack-tables}.js`, `templates/partials/{flash_toasts,manual_refresh_result}.html`, `tools/ui_preview/`.

## Accessibility

axe issues on the 19 snapshot pages: **297 → 42** (light) and **297 → 40** (dark).

Fixed:
- **Card markup:** in 12 card templates the link closed before the card did, so browsers split each into an empty link plus an unlinked card.
- **Alt text:** added to every image in the main templates.
- **Navigation:** the two nav bars are labelled, the icon links have names, and there's a skip-to-content link and a visible keyboard focus ring.
- **Home carousel:** the arrows used Bootstrap 4 attributes and never worked; now they do.
- **Headings:** every main page has one `<h1>`.
- **Unlabelled controls:** now labelled.
- **Red text:** a shade deeper (`#d32f3f`), so it passes contrast. Buttons, the nav bar and backgrounds keep the brand red.
- **Reduced motion:** honoured.

`tests/test_accessibility.py` guards the easy-to-reintroduce ones.

Still open:
- **Heading levels that skip** (h2 → h4) on about 20 pages. Fixing them properly means restructuring those pages' headings.
- **White text on the brand red** (`#dc3545`) is 4.29:1, just under 4.5:1 for normal-size text. Bold or large text passes. This needs a decision (below).

## Bugs found along the way (fixed on this branch)

These also exist in production today:

1. **Profile saves duplicated skills and languages.** Every save re-added each selected one, so `user_skill` / `user_language` gained duplicate rows. (A test member's one skill became three rows after two saves.)
2. **Profile saves without a GitHub username sent GitHub an invite for an empty username**, which failed and logged an error every time.
3. **The home page's story carousel arrows didn't work** (Bootstrap 4 attributes).
4. **Buttons written as links had red text** on their button colour, e.g. the grey "View Acronyms" button, at 1.8:1 contrast.
5. **The profile picture input** pasted the whole rendered field into its own `id`. It only worked because the browser recovered the `name` from the mess.
6. **Manual Refresh said "ran successfully"** even when the surge alert refresh couldn't reach GO; it catches its own errors and returns `False`.

Fixes 1 and 2 are in their own commit (`v2(fix): profile save`), so they could go to production ahead of the rest.

## Decisions for you

- **Brand red and white text.** Darkening the brand red to about `#c82333` would make white text pass 4.5:1 everywhere. That's a visible brand change, so I left it.
- **Google Analytics is partly blocked by the security policy, in production too.** The page loads an image from `www.googletagmanager.com`, which `img-src` in `security.py` doesn't allow, so some analytics hits fail. Adding that origin to `img-src` (and probably `connect-src`) would fix it.
- **The admin back end (`/admin`)** is still Flask-Admin on Bootstrap 4 and stays light. Flask-Admin has no Bootstrap 5 theme yet.
- **Which commits to keep.** The cosmetic ones (typography, surfaces, tables) are the most a matter of taste. Tokens, dark mode, toasts, the profile fix, accessibility and the tooling are the most broadly useful.

## Tests

All 1,119 tests pass, including new ones in:
- `test_theme.py`
- `test_flash_toasts.py`
- `test_selects.py`
- `test_profile_save.py`
- `test_accessibility.py`
- `test_security.py` (Manual Refresh in place)

ruff is clean apart from the existing unused import in `run.py`.
