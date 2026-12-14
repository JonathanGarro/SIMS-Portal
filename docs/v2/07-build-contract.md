# SIMS Portal 2.0: build contract

This is the contract between the foundation (tokens, shell, components) and the page work. Read it before converting a page. The design reasoning is in [02-design-language.md](02-design-language.md) and the architecture in [03-frontend-architecture.md](03-frontend-architecture.md). This file covers how to build pages with what is already in place.

The live reference is the styleguide at **`/__preview/styleguide`** (preview runner only: `cd flask_app && ../venv/bin/python tools/v2_preview/run.py`). Every component below is rendered there, with fictional data, in light, dark, compact and RTL.

---

## 1. File layout

```
flask_app/SIMS_Portal/
  templates/
    layout.html                 app shell (owned by foundation)
    v2/
      components.html           macros, import as c (owned by foundation)
      icons.html                inline SVG sprite, included once by layout (owned by foundation)
      styleguide.html           the living reference (owned by foundation)
      shell/
        sidebar.html            member sidebar
        palette.html            command palette (Ctrl/Cmd-K)
        public_header.html      visitor header
        public_footer.html      visitor footer
  static/
    css/
      main.css                  legacy styles; shrinking, never add to it
      v2/
        tokens.css              primitives, semantic tokens (light + dark), layout tokens
        base.css                element defaults, focus, icons, u-* utilities
        bridge.css              Bootstrap 5.3 variables mapped onto the tokens
        components.css          ui-* components
        shell.css               app-* (member shell) and site-* (public shell)
        pages/
          styleguide.css        example of a page stylesheet
          <area>.css            one per page area (yours)
    js/
      v2/
        app.js                  SIMS.toast, palette, menus, drawers, prefs, htmx glue
        <area>.js               optional, one per page area (yours)
  v2_shell.py                   shell_nav(), palette data, toast/flash handling
```

Load order in `layout.html`: Bootstrap, DataTables and bootstrap-icons CSS, then `main.css`, then `tokens.css`, `base.css`, `bridge.css`, `components.css`, `shell.css`, then your `{% block head %}`. Page CSS loads last, so it can override anything without `!important`.

Scripts: jQuery, Bootstrap bundle, DataTables, `scripts.js` (all blocking, as before), then deferred htmx 2.0.11, `app.js`, **`{% block v2_scripts %}`**, the Alpine focus plugin, and Alpine 3.17.6. `{% block scripts %}` comes last.

## 2. How a page opts in

Every page already gets the new shell (sidebar or public header, toasts, palette, fonts, theme). Converting the page content is opt-in:

```jinja
{% extends "layout.html" %}
{% import "v2/components.html" as c %}

{% block head %}<link rel="stylesheet" href="{{ url_for('static', filename='css/v2/pages/emergency.css') }}">{% endblock %}
{% block body_class %}is-v2{% endblock %}
{% block breadcrumbs %}{{ c.breadcrumb([('Emergencies', url_for('emergencies.view_all_emergencies')), (emergency.emergency_name, none)]) }}{% endblock %}

{% block content %}
<div class="ui-page">
  {% call c.page_header(emergency.emergency_name, eyebrow='Emergency', badge=c.status_pill(emergency.emergency_status)) %}
    {{ c.button('Upload product', href=url_for(...), variant='primary', icon_name='upload') }}
  {% endcall %}
  ...
</div>
{% endblock %}
```

- **`is-v2`** in `body_class` turns off the legacy global element rules in `main.css` (the `h2` size, the red `label`, the custom checkbox). Without it, those rules still apply. Add it only once the page uses v2 markup.
- Wrap content in `.ui-page`. Use `ui-page--narrow` for forms and reading pages, `ui-page--full` for full-width tables or maps, and `ui-page--flush` for no top padding (under a hero).
- Do not wrap the page in `.container`. `.ui-page` sets the gutter and maximum width.
- Pass `title=` from the view as before. It sets `<title>` and is the default top-bar label when there is no `breadcrumbs` block.
- Remove the page's own inline flash-message loop. `layout.html` takes the flashed messages first and shows them as toasts, and `get_flashed_messages()` then returns `[]` to the page. A leftover loop is harmless, but it is dead code.

## 3. Block names (layout.html)

| Block | Where | Use |
|---|---|---|
| `title` | `<title>` | Rarely. Pass `title=` from the view instead. |
| `head` | end of `<head>` | Page CSS (`css/v2/pages/<area>.css`), page-specific `<meta>`. |
| `body_class` | `<body class>` | `is-v2` once converted; add more classes if needed. |
| `breadcrumbs` | top bar, after the menu button | `c.breadcrumb([...])`. Defaults to the page title. |
| `content` | inside `<main id="main">` | The page. |
| `v2_scripts` | after `app.js`, **before Alpine** | Scripts that register Alpine components (`alpine:init`). |
| `scripts` | end of `<body>` | Everything else: jQuery/DataTables setup, D3, legacy JS. |

All the old block names (`title`, `head`, `content`, `scripts`) still exist and work.

## 4. Components (`templates/v2/components.html`)

Import once per template with `{% import "v2/components.html" as c %}`. Macros that wrap content take a `caller` block (`{% call c.card(...) %}...{% endcall %}`). Extra HTML attributes (htmx, Alpine, data-*) go in an `attrs={...}` dict where a macro accepts one.

### Primitives

| Macro | Signature | Notes |
|---|---|---|
| `icon` | `icon(name, label=none, size=none, cls='', directional=false)` | Sprite icon. With `label` it has an accessible name; without, it is `aria-hidden`. `size`: `sm`, `lg`, `xl`. `directional=true` mirrors it in RTL (arrows, chevrons). Names are the `i-*` symbols in `v2/icons.html` (home, siren, grid, users, user, cal, book, shield, flag, search, bell, upload, download, more, pin, clock, globe, lock, check, checkc, alert, info, x, plus, layers, expand, arrow, chev, chev-down, map, chart, image, file, dashboard, link, external, inbox, edit, trash, award, filter, settings, refresh, help, message, activity, briefcase and more). |
| `button` | `button(label, href=none, variant='secondary', size=none, icon_name=none, icon_only=false, type='button', cls='', attrs={})` | Renders `<a>` when `href` is set, otherwise `<button>`. `variant`: `primary` (one per view), `secondary`, `ghost`, `danger`, `link`. `size`: `sm`, `lg`. `icon_only=true` keeps `label` as `aria-label` and `title`. |
| `badge` | `badge(label, tone='neutral', icon_name=none, dot=false, pulse=false, size=none, title=none, cls='')` | `tone`: neutral, active, alert, closed, removed, success, warning, info, danger, public, pending, members. |
| `status_pill` | `status_pill(status, suffix=none, size=none, pulse=true)` | Emergency status: Active, Alert, Monitoring, Closed, Removed. `suffix='day 12'` gives "Active · day 12". |
| `visibility_pill` | `visibility_pill(visibility, size=none)` | `public`, `pending`, `members`. Pass `product_visibility(product)` (a template global). |
| `availability_pill` | `availability_pill(state, label=none)` | `available`, `partial`, `deployed`, `none`. Uses colour plus shape. |
| `tag` | `tag(label, href=none)` | Skills, languages, software. |
| `count` | `count(n, label=none)` | Small number bubble for tabs and chips. |
| `chip` | `chip(label, pressed=false, n=none, href=none, attrs={})` | Filter toggle (`aria-pressed`), or a link with `aria-current` when `href` is set. |
| `kbd` | `kbd(key)` | Keyboard key. |
| `avatar` | `avatar(name, src=none, size=32, cls='')` | Initials on a neutral disc, never a red silhouette. When `src` fails to load, the initials show. Sizes: 20, 24, 32, 40, 56, 96. Do **not** pass the default `image_file` (`default.png`) as `src`; pass `none` to get initials. |
| `person` | `person(name, href=none, src=none, size=24, sub=none)` | Avatar and name (and an optional sub-line) for table cells and team lists. |
| `initials` | `initials(name)` | Two letters. |

### Page structure

| Macro | Signature | Notes |
|---|---|---|
| `page_header` | `page_header(title, eyebrow=none, lead=none, meta=[], badge=none, tab_items=none, current_tab=none, tabs_label='Sections', hero=false, surface=false, cls='')` + caller for actions | `meta` is a list of `(icon, text)` pairs. `badge` is rendered markup (for example `c.status_pill(...)`). `tab_items` uses the same format as `tabs`. The caller holds the actions; on phones only `.ui-btn--primary` and `.ui-btn--keep` buttons stay visible, so put the rest in a `c.menu()`. Use `{% call c.page_header(...) %}{% endcall %}` even with no actions. |
| `section_head` | `section_head(title, href=none, link_label='View all', level=2, overline=false, id=none)` | Section title with an optional "View all" link. |
| `tabs` | `tabs(items, current=none, label='Sections', alpine=none)` | Items are `(key, label, href[, count])` tuples or dicts with those keys. Link tabs set `aria-current="page"`. Client tabs: wrap in `x-data="{ tab: 'cards' }"`, pass `alpine='tab'` and leave out `href`. |
| `breadcrumb` | `breadcrumb(items)` | `[(label, href), ..., (current_label, none)]`. Put it in the `breadcrumbs` block. |
| `card` | `card(title=none, href=none, eyebrow=none, head_end=none, accent=false, flush=false, attention=false, sunken=false, level=2, overline_title=false, id=none, cls='')` + caller | `href` makes the title a stretched link, so the whole card is clickable. `head_end` is markup for the right side of the head. `attention` gives an amber outline for "needs you"; `sunken` is for tool and link lists. |
| `kpi` | `kpi(label, value, delta=none, delta_tone=none, href=none, spark=none)` | Put several inside `<div class="ui-kpis">`. `delta_tone`: `up`, `down`, `flat`. |
| `empty_state` | `empty_state(title, body=none, icon_name='inbox', page=false)` + optional caller for actions | Says what will appear and how to add it. `page=true` gives a taller, page-level version. |
| `alert` | `alert(body=none, title=none, tone='info', icon_name=none)` + optional caller | Inline, persistent message (not a toast). |

### Data

| Macro | Signature | Notes |
|---|---|---|
| `data_table` | `data_table(caption=none, stack=false, flush=false, id=none, cls='')` + caller containing `<thead>`/`<tbody>` | Rows are 44px (32px compact), no zebra stripes, sticky header. Cell classes: `is-entity` (the linked name), `is-num` (numbers and dates, aligned to the end, tabular), `is-end`. With `stack=true`, rows become cards on phones and each `<td>` needs `data-label="Column"`. For sortable headers use `<th aria-sort=...><button>`. DataTables still works on a plain `.ui-table` if you need its search and paging. |
| `filter_bar` | `filter_bar(action='', search_name='q', search_value='', placeholder='Search', search_label='Search', id='filters', attrs={})` + caller | A GET `<form>`, so filters live in the URL. The caller holds `.ui-filterbar__chips` and `.ui-filterbar__end`. Add `attrs={'hx-get': ..., 'hx-target': '#results', 'hx-trigger': 'input changed delay:300ms from:find input, change', 'hx-push-url': 'true'}` for live filtering. |
| `timeline` / `timeline_item` / `timeline_divider` | `timeline(label=none)`, `timeline_item(time=none, kind='note', datetime=none)`, `timeline_divider(label='New since your last visit')` | `kind`: status, product, deployment, alert, note. |
| `field` | `field(label, id, help=none, error=none, required=false)` + caller holding the control | Label above, help below, the error in words with an icon. The help and error get ids `<id>-help` and `<id>-error`. The control is in your caller, so **you** add `aria-describedby` (and `aria-invalid="true"` when there is an error). Controls: `ui-input`, `ui-select`, `ui-textarea`, `ui-search`, `ui-seg` (segmented choice). WTForms: `{{ form.title(class='ui-input', id='title', **{'aria-describedby': 'title-help'}) }}`. |

### Overlays and feedback

| Macro | Signature | Notes |
|---|---|---|
| `drawer` | `drawer(id, title, wide=false)` + caller | Side panel (a bottom sheet on phones), with focus trapped and focus returned on close. Open it with `data-drawer-open="<id>"` on any button, or `SIMS.drawer.show('<id>')`. The body element is `#<id>-body`, a target for `hx-get`. |
| `menu` | `menu(label='More actions', icon_name='more', icon_only=true, variant='secondary', align='end', up=false, size=none)` + caller of `.ui-menu__item` links/buttons | Arrow keys and Escape work. `.ui-menu__sep` divides, `.ui-menu__label` labels a group, and `aria-pressed="true"` shows a checkmark. |
| `toast` | `toast(message, tone='success', action_label=none, action_href=none)` | Rarely called directly: flashed messages already become toasts. success and info auto-dismiss after 6s; warning and danger stay until closed. |

### Composites

| Macro | Signature |
|---|---|
| `product_card` | `product_card(title, href, type=none, emergency=none, visibility=none, thumb=none, author=none, author_src=none, date=none, size=none, level=3)` |
| `emergency_card` | `emergency_card(name, href, status='Active', type=none, place=none, go_id=none, stats=[], since=none, level=3)`; `stats` is a list of `(n, label)` pairs |
| `member_card` | `member_card(name, href, src=none, role=none, org=none, tags=[], availability=none, languages=none, level=3)` |

### Layout and utility classes (no macro)

- `ui-section` (vertical rhythm), `ui-grid` with `--auto` / `--cards` / `--2` / `--3` / `--4` (responsive), and `ui-split` (`__main` + `__rail`, `--sticky` rail; stacks below 1024px).
- `ui-list` (rows with dividers), `ui-dl` (key/value grid), `ui-stretched` and `ui-above` (stretched-link card pattern).
- `ui-skeleton`, `ui-progress`, `ui-spinner`, `ui-indicator` (shown while htmx is busy).
- `u-stack` (`--xs`/`--sm`/`--lg`/`--xl`), `u-cluster` (`--lg`/`--between`), `u-push`, `u-grow`.
- `u-muted`, `u-subtle`, `u-strong`, `u-medium`, `u-text-xs`/`sm`/`md`/`lg`, `u-overline`, `u-mono`, `u-num`, `u-measure`, `u-truncate`, `u-clamp-2`, `u-ltr`, `u-nowrap`, `u-end`.
- `u-m-0`, `u-mt-0`, `u-mb-0`, `u-hide-phone`, `u-phone-only`, `u-desktop-only`, `sr-only`, and `x-cloak`.

Example (a page fragment):

```jinja
<section class="ui-section">
  {{ c.section_head('Latest products', href=url_for('portfolios.portfolio')) }}
  <div class="ui-grid ui-grid--cards">
    {% for p in products %}
      {{ c.product_card(p.title, url_for('portfolios.view_portfolio', id=p.id), type=p.type,
                        emergency=p.emergency_response.emergency_name, visibility=product_visibility(p),
                        author=p.creator.firstname ~ ' ' ~ p.creator.lastname, date=p.created_at.strftime('%d %b %Y')) }}
    {% else %}
      {{ c.empty_state('No products yet.', body='Products uploaded for this emergency show here.') }}
    {% endfor %}
  </div>
</section>
```

## 5. CSS naming

- **Use tokens, never raw values.** Colours come from `var(--color-*)` / `var(--st-*)`, spacing from `var(--space-*)`, radius from `var(--radius-*)`, type from `var(--fs-*)` / `var(--fw-*)`, shadows from `var(--shadow-*)` and motion from `var(--dur-*)` / `var(--ease-*)`. Raw hex values in page CSS break dark mode.
- Prefixes:
  - `ui-`: components (foundation only)
  - `u-`: utilities (foundation only)
  - `app-` / `site-`: the shells (foundation only)
  - **`<area>-`**: yours, for example `em-`, `pf-`, `mem-`, `dash-`, `prof-`, `adm-`
- BEM-ish: `em-hero`, `em-hero__map`, `em-hero--closed`. States use `is-*` (`is-open`, `is-selected`) or ARIA attributes (`[aria-current]`, `[aria-expanded]`), never ids.
- **Logical properties only**: `margin-inline-start`, `padding-inline`, `inset-inline-end`, `text-align: start`/`end`, `border-inline-start`. A test (`tests/test_v2_components.py::test_v2_css_uses_logical_properties`) fails on `left`/`right` in `static/css/v2/**`.
- **Page CSS** goes in `static/css/v2/pages/<area>.css`, loaded from the page's `head` block. Keep each file scoped to its area's class prefix. Never add to `main.css`.
- **No inline `style=""`**. `test_inline_styles_do_not_increase` caps the count (now 59) and fails if it goes up; when you remove some, it asks you to lower the cap.
- In new markup, do not use Bootstrap utility classes (`mt-3`, `d-flex`, `text-danger`, `btn`, `card`, `row`/`col`). The bridge exists so unconverted pages keep working.

## 6. JavaScript conventions

- **No build step.** Plain ES2019 or later in `static/js/v2/<area>.js`. No npm and no imports.
- **Alpine** (3.17.6, standard build, focus plugin loaded) handles local UI state: tabs, toggles, menus, disclosure, small forms.
  - Register components in a file loaded from **`{% block v2_scripts %}`**, so it runs before Alpine starts:
    ```html
    {% block v2_scripts %}<script src="{{ url_for('static', filename='js/v2/emergency.js') }}"></script>{% endblock %}
    ```
    ```js
    document.addEventListener('alpine:init', () => {
      Alpine.data('emAvailability', () => ({ week: 'this', ... }));
    });
    ```
  - Keep `x-data` expressions short. Anything over a line belongs in `Alpine.data`.
  - Put `x-cloak` on anything hidden until Alpine starts.
  - Shared stores: `$store.prefs` (theme, density, collapsed) and `$store.drawer` (`show(id, trigger)`, `hide()`).
- **htmx** (2.0.11) handles server round-trips: lazy tabs, filters, inline edits, pagination.
  - Return HTML fragments from the same Flask view by checking `request.headers.get('HX-Request')`, or from a small `_partial` route. Fragments are templates under `templates/<area>/_*.html`.
  - CSRF is automatic: `app.js` sends `X-CSRFToken` from `<meta name="csrf-token">` on every htmx request.
  - Toast from the server: set the response header `HX-Trigger: {"toast": {"message": "Saved", "tone": "success"}}`.
  - Network and server errors already show a danger toast; you do not need to handle them.
  - Busy state: add `class="ui-indicator"` to a spinner and point `hx-indicator` at it.
- **JS API** (`window.SIMS`):
  - `SIMS.toast(message, tone)`
  - `SIMS.openPalette(scope)` (`scope` is optional; `'ns'` opens it filtered to national societies)
  - `SIMS.drawer.show(id)` / `SIMS.drawer.hide()`
- **jQuery and DataTables stay** for unconverted pages and for any table that needs them. Initialise them in `{% block scripts %}` as before. Don't write new jQuery for anything Alpine or htmx handles.
- Inline `<script>` blocks are allowed (the CSP allows `'unsafe-inline'` today), but prefer files.
- **Keyboard shortcuts** are reserved by the shell:
  - `Ctrl`/`Cmd`-`K` and `/`: open the palette
  - `g` then `h` / `e` / `p` / `m`: go to a section
  - `Esc`: close overlays

  Don't bind these on a page.

## 7. Dark mode, density, RTL and phone rules

- **Theme**: `data-theme="light|dark"` on `<html>` is set before paint from `localStorage['sims-theme']` (`light`, `dark` or `system`). `data-bs-theme` is set to match, so Bootstrap components follow. Every page must look correct in both themes. If you use tokens it does, automatically. To check, toggle the theme in the user menu, or shoot both with `tools/v2_preview/shoot.py`, which takes light and dark by default.
  - Images and maps: don't invert them. Give map containers a token background.
  - Charts: read colours from CSS custom properties at draw time (`getComputedStyle(document.documentElement).getPropertyValue('--viz-1')`) and redraw on the `prefers-color-scheme` change and on theme toggles (watch `$store.prefs.theme`).
- **Density**: `data-density="compact"` shrinks `--row-h`, the control heights and the card padding. Use `var(--row-h)` and `var(--control-h)` rather than fixed heights.
- **RTL**: Arabic content is set with `dir="rtl"` / `lang="ar"` on the element (or the whole page). Use logical properties and `directional=true` on arrow icons. Numbers, emails, URLs and codes go in `.u-ltr` or `<bdi>`. The styleguide has an RTL toggle.
- **Phones** (the shell switches at 768px; design at 390px):
  - The sidebar becomes a drawer opened from the top-bar menu button. Never build a second phone nav.
  - Tables need `stack=true` with `data-label`, or a `.ui-table-wrap` that scrolls sideways. The page itself must never scroll sideways.
  - Page header actions: one primary button stays visible (`.ui-btn--keep` for a second one); the rest go into `c.menu()`.
  - Tap targets are at least 44px. Inputs are 16px so iOS does not zoom.
  - Drawers become bottom sheets automatically.
- **Reduced motion**: `prefers-reduced-motion` already zeroes the motion tokens. Use `var(--dur-*)` for transitions and don't add autoplay animation.

## 8. Accessibility checklist (per page)

- [ ] One `<h1>` (the `page_header` title). Headings in order, with no skipped levels. Use the `level=` argument on cards and section heads to keep the order right.
- [ ] Every interactive element is reachable and usable by keyboard, with a visible focus ring. Never set `outline: none` without a replacement.
- [ ] Icon-only buttons have a label (`icon_only=true` handles this).
- [ ] Status never relies on colour alone. The pill macros pair colour with a word and an icon or shape; keep it that way.
- [ ] Text contrast is at least 4.5:1 and UI parts at least 3:1, in both themes. Use the tokens; `--color-text-subtle` is only for non-essential text at 14px and above.
- [ ] Form fields have a `<label>` (`c.field`). Errors are in words, linked with `aria-describedby`, and the first invalid field gets focus.
- [ ] Tables have a caption (visible or `sr-only`) and `scope="col"` headers. Sortable headers use `aria-sort`.
- [ ] Tabs: link tabs use `aria-current`; client tabs use `role="tab"` and `aria-selected` (the macro does both).
- [ ] Live updates (htmx swaps that change content) announce through a toast or an `aria-live="polite"` region.
- [ ] Images have `alt`. Decorative ones use `alt=""`. Avatars are decorative next to a name.
- [ ] Nothing animates without respecting reduced motion. No content appears only on hover.
- [ ] Check at 390px and 1440px, in light and dark, and test once with RTL.

## 9. What not to edit

Foundation owns these files. Page agents **add, never change**. If you truly need a change (a missing token, a component variant, a layout block), make the smallest change possible, keep it backwards compatible, and **note it in your report** (file, what, why) so it can be reviewed:

- `templates/layout.html`
- `templates/v2/components.html`, `templates/v2/icons.html`, `templates/v2/shell/*`, `templates/v2/styleguide.html`
- `static/css/v2/tokens.css`, `base.css`, `bridge.css`, `components.css`, `shell.css`
- `static/js/v2/app.js`
- `SIMS_Portal/v2_shell.py`
- `static/css/main.css`: deletions of rules your converted page no longer needs are fine; no additions.

Yours to create freely: `static/css/v2/pages/<area>.css`, `static/js/v2/<area>.js`, `templates/<area>/_*.html` partials, and new macros in your own `templates/<area>/macros.html`. Only promote a macro to `components.html` through the foundation (via your report).

Adding an icon: add the `<symbol>` to `v2/icons.html` (24×24 viewBox, `stroke="currentColor"`, 1.75 stroke width, no fill) and note it in your report. This is the one routine addition to a foundation file.

## 10. Data and privacy rules for page work

- Never put real member names, emails or photos in committed files, docs, tests or the styleguide. Use the fictional set (K. Example, L. Demo, M. Placeholder, T. Sample, Fictionland Red Cross, Cyclone Ilse 2026).
- Screenshots of the preview database contain real data, so keep them outside the repository.
- Respect the existing permission checks in views. The shell only hides links; routes still enforce access. Removed emergencies and members-only products must stay hidden from people without access in any new list, palette entry or fragment.
- Analytics: Google Analytics loads only when `config.ANALYTICS_ENABLED` is true (the default; set `ANALYTICS_ENABLED=0` to turn it off; the preview config turns it off).

## 11. Known gaps (for page agents)

- **Legacy pages render inside the new shell, styled through the bridge.** Known leftovers, which disappear as pages convert:
  - Red entity links in some tables (`<a class="text-danger">` / `link-danger`, about 25 links in 16 templates). These are left alone because some, like the delete links, are meant to be red.
  - Large bold table text on `/members/all`.
  - The bordered grey "dashboard header" boxes.
  - The legacy dark hero on the emergency page.
- The legacy dashboard, emergency and profile templates still contain their own flash-message loops. They are inert now (the layout takes the messages first); remove them when you convert those pages.
- The command palette searches emergencies, active members and national societies (`/search/palette.json`, login required, Removed emergencies hidden from non-admins) plus pages and actions. It does not search products or documentation yet. A search endpoint over those would be a good addition from the portfolio and resources work.
- The topbar bell and notifications are not built (no data source yet).
- `/__preview/styleguide` exists only in the preview runner, not in the production app.

## 12. Classic (v1) and 2.0 side by side

2.0 ships with the classic Portal as the default. Members switch with "Try the new SIMS Portal" (banner in the classic layout) and "Switch back to the classic Portal" (account menu, and the public footer for visitors). The choice is stored in `user.ui_version` and the `sims_ui` cookie; anyone who has not chosen gets `UI_DEFAULT_VERSION` (`v1` unless set; set `v2` to make 2.0 the default). Switches are logged. The admin inbox shows how many members use 2.0.

- `templates/v1/` holds the classic templates as they were on `main` (only the stylesheet path, the analytics flag and the switch banner changed), and `static/v1/css/main.css` the classic stylesheet. Do not restyle them.
- Routes still call `render_template('page.html')`. In v1 mode `VersionedEnvironment` (`SIMS_Portal/ui_version.py`) renders `v1/page.html` when it exists, and everything it extends, includes or imports from `v1/` too. A page with no classic copy (new 2.0 pages, htmx fragments) renders as 2.0 in either mode.
- When you change what a route passes to its template, check that the classic page still renders: `tests/test_ui_version.py` requests every GET route in both UIs as a visitor, member and admin, and fails on a variable the classic template prints or loops over but the route no longer passes. Add the missing context in `SIMS_Portal/v1_compat.py` (an adapter per classic template), not in the route.
