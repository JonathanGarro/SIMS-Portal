# SIMS Portal 2.0: Design Language

Status: ideation draft. Companion mockup: [`mockups/design-language.html`](mockups/design-language.html) (open it in a browser; it works offline, and has light/dark and LTR/RTL toggles and a working command palette on `Ctrl/Cmd + K`).

This document proposes the visual and interaction language for SIMS Portal 2.0: what is wrong with the current look, the principles that replace it, a full token set, component specs, four key screen concepts, and the accessibility, field and i18n rules that apply to all of it. It is about how the portal looks and behaves, not which features it has; those are covered by the other v2 documents.

---

## 1. Critique of the current visual design

Sources are the screenshots in `flask_app/ui-snapshots/`: `00-baseline` (before the recent cleanup) and `10-final` (after it), plus `static/css/main.css` and `templates/layout.html`. The cleanup (tokens, typography, dark mode, anchor buttons, accessibility, surfaces, stacking) fixed many bugs: broken images, `No data available in table`, missing dark mode, unreadable link states. The problems left are structural. The portal is a Bootstrap theme with red applied on top, not a design system.

### 1.1 Red is everywhere, so it means nothing

- The top bar is a solid `bg-danger` red block with a second dark maroon bar under it (`layout.html`, `#navbar_top` + `#navbar_top_login`). About 140px of every logged-in page is red chrome before any content (`emergency--desktop--light.png`, `dashboard--desktop--light.png`).
- Every link is red (`a { color: #df4759 }` in `main.css`). On `dashboard` the Active Deployments table has four red columns (member, emergency, assignment, plus the section counts), so the one thing that should be alarming, an emergency, looks the same as a job title.
- Section titles on `profile` (`About Max`, `Operations Supported: 1`, `Portfolio Highlights: 1`, `Badges: 1`) are red, and counts are red (`Response Products: 2` on `emergency`, `Active SIMS Responses: 5` on `dashboard`).
- Placeholder art is red too: the member silhouettes on `members` are 10 large red blobs; the `.pdf` placeholder on `portfolio` and `emergency` is a huge red-and-black file icon that dominates each card. On `portfolio--desktop--dark.png` there are six identical red `.pdf` icons in a row.
- The links' red `#df4759` is only **4.05:1** on white and **3.81:1** on the dark cards (`#212529`): below WCAG AA for body text. Bootstrap's `#dc3545` scrapes through at 4.53:1.

In a humanitarian tool, red is the language of crisis and of the Red Cross emblem. 2.0 should spend it carefully.

### 1.2 No hierarchy between chrome, context and content

- The emergency page (`emergency--desktop--light.png`) opens with a black hero card ("Response Operation / Kenya Floods 2026 / Active Response") in a 1/3 sidebar, while the actual work (coordinators, supporters, products) sits in the 2/3 column with four h2-sized headings of equal weight: *Activation Details*, *Operational Support*, *Remote Supporters: 0*, *Response Products: 2*. Nothing tells you what is happening *now*.
- The status of the emergency is a decorative toggle switch (`.status-circle`, a green Bootstrap switch) that looks interactive but is not.
- The page header pattern on `dashboard` and `portfolio` is a bordered box with a big title and pill tabs on the right ("Active Operations | Open Alerts", "Cards | Table"): it looks like a card, not a header, and wastes a row.
- The *Kenya* country card on `emergency` spends about 240px on a grey "KE" placeholder.

### 1.3 Type is loud and inconsistent

- Three families are loaded from Google Fonts: Montserrat Bold, Open Sans Bold, Oswald (`layout.html`), plus Bootstrap's system stack for body. Montserrat Bold is used for headings, nav, card titles, table first columns and links, so almost everything is bold (see the member names on `dashboard`'s deployment table).
- `p { font-size: 18px; font: Verdana; }` and `li { font-size: 18px }` in `main.css` make body text large and the second rule is invalid CSS; meanwhile table cells and badges are 12 to 14px. The scale is improvised per page.
- Montserrat has no Arabic, and its wide letterforms waste horizontal space in tables and on phones (see the wrapped "Remote Coordinators" heading on `emergency--phone--dark.png`).

### 1.4 Cards everywhere, information nowhere

- Member cards on `members` are 195x275px tiles with only a name: 10 members fill a whole desktop screen, and the page will not scale to a roster of hundreds. No role, skills, region, availability or deployment status is visible.
- Product cards spend 70% of their height on a placeholder icon; the type badge (grey `Dashboard`) and the title are the only data. Emergency, date, author and visibility are missing or tiny.
- The profile page puts skills, languages, contact and location in a grey side card, and the bio and history in the main column, each with its own heading and count. The hero is a 366px square avatar.

### 1.5 Mobile is the desktop page, stacked

- `emergency--phone--dark.png` is 3237px tall at 430px wide. The phone user must scroll past the hero, availability, record management, response tools and a 240px country placeholder before reaching Overview/Learning tabs, and the product grid is clipped (the first card is cut off at the edge).
- Tables on phones keep all columns (`Member / National Society / Start`) instead of collapsing to rows.
- The footer is about 600px tall on phones and repeats on every page.

### 1.6 Ad-hoc styling and legacy overrides

`main.css` is around 900 lines of one-off fixes: `!important` link colors, DataTables 1 vs 2 parity patches, a `card-hover` block copied from a theme with an indigo `#6366f1` hover color the brand never uses, `.info { color: blue }`, `.warning { color: orange }`, `.error { color: red }`, inline `style="background-color: #404040"` on the footer, star colors hard-coded in four places. There are no tokens to change in one place, which is why dark mode needed a dedicated pass (`03-dark`) and still shows mixed surfaces (light Bootstrap list groups inside dark cards on `emergency--phone--dark.png`).

### 1.7 What works and should survive

- The dark "hero" surfaces hint at an operational, map-room mood worth keeping.
- The dashboard's world map with highlighted countries is the single most useful visual on the site.
- Product visibility labels (Public / Awaiting review / Members only, PR #224) are the right idea: explicit status words, not just color.
- Dark mode exists and is toggleable; 2.0 should keep it as a first-class theme.

---

## 2. Design principles for 2.0

1. **Operational clarity first.** Every screen answers "what is happening, what needs me, what do I do next" above the fold. Status, owners and dates beat decoration.
2. **Red is a signal.** Brand red is reserved for the logo, the single primary action on a page, and live emergency status. Links, headings and counts are neutral. If everything is urgent, nothing is.
3. **Data-dense but calm.** IM specialists read tables and maps all day. Use compact rows, tabular numbers, quiet borders and generous gutters rather than big cards and big headings. Density is a setting (comfortable / compact), not a fixed choice.
4. **Works in the field.** Design for a 360px phone on a 3G link in bright sun first: system fonts fallback, under 150KB of CSS+fonts+JS for the shell, images lazy and optional, high-contrast by default, nothing essential behind hover.
5. **One system, every language.** Logical CSS properties only (`margin-inline-start`, not `margin-left`), a type stack that covers Latin and Arabic with matching metrics, and layouts that mirror cleanly in RTL.
6. **Show the work.** The portfolio is the network's proof of value. Products get real thumbnails, clear provenance (emergency, author, date) and visibility status, displayed like a professional gallery.
7. **Quiet chrome, loud content.** The app shell (navigation, headers) uses neutral surfaces and gets out of the way. Content (maps, products, people) carries the color.
8. **Accessible by construction.** Tokens are pre-checked for WCAG 2.2 AA; components ship with focus, keyboard and screen-reader behavior defined, not bolted on later.

---

## 3. Design tokens

Tokens are defined as CSS custom properties in three tiers:

- **Primitive** (`--red-600`, `--n-200`): raw palette, never used directly in components.
- **Semantic** (`--color-text`, `--color-surface`, `--status-active-fg`): what components use; these switch between light and dark themes.
- **Component** (`--btn-height`, `--card-padding`): only where a component needs a tunable.

Bootstrap 5.3 can be kept in the transition by mapping its variables (`--bs-body-bg`, `--bs-primary`, `--bs-border-color`, etc.) to the semantic tokens, so existing templates pick up the new look before they are rewritten.

### 3.1 Color: primitives

**Brand red.** A deeper, cleaner red closer to the Red Cross emblem than Bootstrap's coral `#df4759`. `--red-600 #C8102E` is 5.88:1 on white, so it is safe for text and for white text on it.

| Token | Hex | Use |
|---|---|---|
| `--red-50` | `#FEF2F3` | Tint backgrounds (active emergency banner, danger alert) |
| `--red-100` | `#FDE3E5` | Hover on tinted rows |
| `--red-200` | `#FAC4C9` | Borders on tinted surfaces |
| `--red-300` | `#F48F99` | Dark-mode text on red tint |
| `--red-400` | `#FF6B76` | Dark-mode brand/link accent (6.6:1 on `#12161C`) |
| `--red-500` | `#E02B3A` | Map highlight fill, chart accent |
| `--red-600` | `#C8102E` | **Brand**. Primary button, logo, active status dot |
| `--red-700` | `#A30D25` | Primary button hover; text on `--red-50` (6.97:1) |
| `--red-800` | `#7E0B1E` | Pressed |
| `--red-900` | `#3C1218` | Dark-mode red tint background |

**Neutrals (graphite).** Slightly cool, so maps and product thumbnails look true.

| Token | Hex | Light-mode use | Dark-mode use |
|---|---|---|---|
| `--n-0` | `#FFFFFF` | Surface (cards, tables) | Text on brand |
| `--n-25` | `#FAFBFC` | Page background | |
| `--n-50` | `#F5F6F8` | Sunken surface, table header, sidebar | |
| `--n-100` | `#EEF0F3` | Hover, neutral tag background | Primary text alt |
| `--n-200` | `#DDE1E6` | Borders, dividers | Primary text (`#E6E9ED` is used) |
| `--n-300` | `#C3C9D1` | Strong borders, disabled fill | |
| `--n-400` | `#98A2AE` | Placeholder icons only (not text) | Secondary text (7.0:1) |
| `--n-500` | `#6F7885` | Tertiary text, large only | Tertiary text |
| `--n-600` | `#5B6470` | Secondary text (6.0:1 on white) | |
| `--n-700` | `#3A424D` | | Strong borders |
| `--n-800` | `#242A33` | | Raised surface (popovers, modals) |
| `--n-850` | `#1A1F27` | | Surface (cards, tables) |
| `--n-900` | `#171B22` | Primary text (17.3:1) | |
| `--n-950` | `#12161C` | | Page background |

### 3.2 Color: semantic status

Status always pairs **color + icon/shape + word**, never color alone. Each status has a foreground (text/icon), a background (tint), and a solid (dot/fill) token per theme. All fg/bg pairs are at least 5.5:1.

**Emergency status** (`Emergency.emergency_status`):

| Status | Meaning | Shape | Light fg / bg | Dark fg / bg | Solid |
|---|---|---|---|---|---|
| Active | SIMS is supporting a live response | Filled dot, slow pulse (off with reduced motion) | `#A30D25` / `#FDECEE` | `#FF8F98` / `#3C1218` | `#C8102E` |
| Monitoring / Alert | IM alert open, not yet activated | Hollow ring | `#8A4B00` / `#FFF1D6` | `#FFC266` / `#3A2A0E` | `#E59400` |
| Closed | Response finished, record kept | Check in circle | `#4A525D` / `#EEF0F3` | `#B7BFC9` / `#242A33` | `#6F7885` |
| Removed | Soft-deleted (admins only) | Dashed outline, strikethrough name | `#4A525D` / transparent | `#B7BFC9` / transparent | none |

**Product visibility** (`product_visibility()` in `portfolios/utils.py`):

| Label | Icon | Light fg / bg | Dark fg / bg |
|---|---|---|---|
| Public | globe | `#136C42` / `#E3F4EA` | `#6EDB9F` / `#123323` |
| Awaiting review | clock | `#8A4B00` / `#FFF1D6` | `#FFC266` / `#3A2A0E` |
| Members only | lock | `#1D4FC4` / `#E7EEFD` | `#8FB2FF` / `#14254A` |

**Availability and deployment** (availability reports, assignments):

| State | Icon | Light fg / bg | Dark fg / bg | Solid (calendar cell) |
|---|---|---|---|---|
| Available | filled square | `#136C42` / `#E3F4EA` | `#6EDB9F` / `#123323` | `#2E9E62` |
| Partly available | half square | `#8A4B00` / `#FFF1D6` | `#FFC266` / `#3A2A0E` | `#E59400` |
| Deployed / on assignment | diamond | `#1D4FC4` / `#E7EEFD` | `#8FB2FF` / `#14254A` | `#3D6FE0` |
| Not reported | empty square | `#4A525D` / `#EEF0F3` | `#B7BFC9` / `#242A33` | `#C3C9D1` |

**Feedback** (toasts, alerts, form validation): success = the Public greens, warning = the Awaiting ambers, info = the Members blues, danger = `#B4152B` / `#FDECEE` (dark `#FF8F98` / `#3C1218`). Danger shares the red family deliberately but always carries an icon (`!` triangle) and a verb ("Upload failed").

**Data-viz categorical palette** (charts, map layers; tested for deuteranopia by ordering and lightness spread; use at most 6, then group "Other"):

`#3D6FE0` blue, `#E59400` amber, `#2E9E62` green, `#8A5CD1` violet, `#0F9BA8` teal, `#6F7885` graphite. Red `#E02B3A` is *not* in the categorical set; on charts it only marks the current emergency or a threshold.

Sequential (choropleths, e.g. members per country): `#EEF0F3 → #C9D6F5 → #8FAEF0 → #3D6FE0 → #1D3F94`.

### 3.3 Typography

**Families**

| Role | Family | Why |
|---|---|---|
| UI and body | **IBM Plex Sans** (400, 500, 600) | Open license, humanist, narrower than Montserrat, excellent Latin Extended for French/Spanish, tabular figures. |
| Arabic | **IBM Plex Sans Arabic** (400, 500, 600) | Designed as a companion to Plex Sans: matching weights and x-height, so mixed Arabic/Latin lines (e.g. an Arabic member name next to "GIS Officer") stay even. |
| Mono | **IBM Plex Mono** (400) | GO IDs, coordinates, file names, API keys, dates in dense tables. |
| Fallback | `system-ui, -apple-system, "Segoe UI", Roboto, "Noto Sans", "Noto Sans Arabic", sans-serif` | Used immediately (`font-display: swap`) and permanently in **Lite mode** (section 8). |

Fonts are self-hosted as woff2, subset to Latin + Latin Extended and Arabic separately with `unicode-range`, so a French-only user never downloads Arabic glyphs. Budget: around 30KB per weight for Latin, 3 weights, so around 90KB total; Arabic loaded only when needed. Montserrat, Open Sans and Oswald are dropped.

**Scale** (root 16px; ratio about 1.2 below `lg`, wider above):

| Token | Size | Line height | Weight | Use |
|---|---|---|---|---|
| `--fs-2xs` | 0.6875rem (11px) | 1rem | 600, caps tracking +0.04em (Latin only) | Overlines, table group labels |
| `--fs-xs` | 0.75rem (12px) | 1rem | 500 | Badges, metadata, timestamps |
| `--fs-sm` | 0.875rem (14px) | 1.25rem | 400 | Compact tables, secondary text, form help |
| `--fs-md` | 1rem (16px) | 1.5rem | 400 | Body, inputs (16px prevents iOS zoom) |
| `--fs-lg` | 1.125rem (18px) | 1.75rem | 500 | Lead text, card titles |
| `--fs-xl` | 1.375rem (22px) | 1.75rem | 600 | Section headings (h2) |
| `--fs-2xl` | 1.75rem (28px) | 2.25rem | 600 | Page titles (h1) |
| `--fs-3xl` | 2.25rem (36px) | 2.75rem | 600 | Emergency name in ops room header (desktop) |
| `--fs-4xl` | 3rem (48px) | 3.5rem | 600 | Public site hero only |

Rules:
- Max 3 weights. Bold (600) for headings and key numbers only; body and table data at 400; names and links at 500.
- Numbers in tables, KPIs and dates use `font-variant-numeric: tabular-nums`.
- Measure: 60 to 75 characters for prose (`max-inline-size: 68ch`).
- **Arabic:** line heights are multiplied by 1.15 (`:lang(ar)` sets `--lh-scale: 1.15`); never apply `letter-spacing` or `text-transform: uppercase` (they break Arabic shaping); overlines in Arabic use weight 600 at `--fs-xs` instead of caps.

### 3.4 Spacing

4px base grid. Components use the scale; layouts use `--space-6` and up.

| Token | Value | Typical use |
|---|---|---|
| `--space-0` | 0 | |
| `--space-px` | 1px | Hairline offsets |
| `--space-0-5` | 0.125rem (2px) | Icon nudges |
| `--space-1` | 0.25rem (4px) | Badge padding, icon gap |
| `--space-2` | 0.5rem (8px) | Inline gaps, compact cell padding |
| `--space-3` | 0.75rem (12px) | Default cell padding, input padding |
| `--space-4` | 1rem (16px) | Card padding (compact), stack gap |
| `--space-5` | 1.25rem (20px) | Card padding (comfortable) |
| `--space-6` | 1.5rem (24px) | Section gap, page gutter (mobile) |
| `--space-8` | 2rem (32px) | Page gutter (desktop), section separation |
| `--space-10` | 2.5rem (40px) | |
| `--space-12` | 3rem (48px) | Major section separation |
| `--space-16` | 4rem (64px) | Public pages only |

Density: `[data-density="compact"]` reduces table row height from 44px to 32px and card padding from `--space-5` to `--space-4`.

### 3.5 Radius

| Token | Value | Use |
|---|---|---|
| `--radius-xs` | 3px | Badges, tags, kbd |
| `--radius-sm` | 6px | Buttons, inputs, chips |
| `--radius-md` | 8px | Cards, tables, dropdowns |
| `--radius-lg` | 12px | Modals, sheets, map container |
| `--radius-full` | 999px | Avatars, status dots, toggles |

Sharper than today's 0.375 to 0.5rem everywhere plus pill tabs: small radii read as a tool, not a marketing site.

### 3.6 Elevation

Light mode uses borders first and shadows only for things that float. Dark mode replaces shadows with lighter surfaces (`--n-850` → `--n-800`) plus a 1px top highlight.

| Token | Light value | Dark value | Use |
|---|---|---|---|
| `--elev-0` | `none` + 1px `--color-border` | same | Cards, tables, sidebars |
| `--elev-1` | `0 1px 2px rgb(16 24 40 / .06), 0 1px 3px rgb(16 24 40 / .08)` | surface `--n-800` | Hovered card, sticky header when scrolled |
| `--elev-2` | `0 4px 8px -2px rgb(16 24 40 / .10), 0 2px 4px -2px rgb(16 24 40 / .06)` | surface `--n-800` + `0 4px 12px rgb(0 0 0 / .4)` | Dropdowns, popovers, toasts |
| `--elev-3` | `0 20px 24px -4px rgb(16 24 40 / .10), 0 8px 8px -4px rgb(16 24 40 / .04)` | surface `--n-800` + `0 24px 48px rgb(0 0 0 / .55)` | Modals, command palette |

Z-index: `--z-sticky 100`, `--z-sidebar 200`, `--z-dropdown 300`, `--z-overlay 400`, `--z-modal 500`, `--z-toast 600`.

### 3.7 Motion

| Token | Value | Use |
|---|---|---|
| `--dur-instant` | 0ms | Reduced motion |
| `--dur-fast` | 120ms | Hover, focus, toggles |
| `--dur-base` | 200ms | Dropdowns, tabs, toasts in |
| `--dur-slow` | 320ms | Modals, drawers, sheets |
| `--ease-standard` | `cubic-bezier(.2, 0, 0, 1)` | Most transitions |
| `--ease-enter` | `cubic-bezier(0, 0, .2, 1)` | Elements appearing |
| `--ease-exit` | `cubic-bezier(.4, 0, 1, 1)` | Elements leaving |

Rules: animate opacity and transform only; no card lift on hover (today's `translateY(-0.25rem)` jitter on `.card-hover`); one ambient animation allowed (active emergency pulse), disabled under `prefers-reduced-motion: reduce` and in Lite mode. Remove the typed.js headline animation on the public home page.

### 3.8 Breakpoints and layout

| Token | Min width | Layout |
|---|---|---|
| `xs` | 0 | Single column, bottom tab bar, 16px gutters |
| `sm` | 576px | Single column, 2-up cards |
| `md` | 768px | Collapsed icon sidebar (64px), 24px gutters |
| `lg` | 1024px | Full sidebar (248px) |
| `xl` | 1280px | Content + right context rail (320px) |
| `2xl` | 1536px | Max content width 1440px, centred |

12-column grid with 24px gaps; tables and maps may go full-bleed within the content area.

### 3.9 CSS custom properties

```css
/* ==== SIMS 2.0 tokens ==================================================== */
:root {
  /* primitives: brand red */
  --red-50:#FEF2F3; --red-100:#FDE3E5; --red-200:#FAC4C9; --red-300:#F48F99;
  --red-400:#FF6B76; --red-500:#E02B3A; --red-600:#C8102E; --red-700:#A30D25;
  --red-800:#7E0B1E; --red-900:#3C1218;
  /* primitives: graphite neutrals */
  --n-0:#FFFFFF; --n-25:#FAFBFC; --n-50:#F5F6F8; --n-100:#EEF0F3; --n-200:#DDE1E6;
  --n-300:#C3C9D1; --n-400:#98A2AE; --n-500:#6F7885; --n-550:#646E78; --n-600:#5B6470; --n-700:#3A424D;
  --n-800:#242A33; --n-850:#1A1F27; --n-900:#171B22; --n-950:#12161C;
  /* primitives: data-viz */
  --viz-1:#3D6FE0; --viz-2:#E59400; --viz-3:#2E9E62; --viz-4:#8A5CD1; --viz-5:#0F9BA8; --viz-6:#6F7885;
  --seq-1:#EEF0F3; --seq-2:#C9D6F5; --seq-3:#8FAEF0; --seq-4:#3D6FE0; --seq-5:#1D3F94;

  /* typography */
  --font-sans: "IBM Plex Sans", system-ui, -apple-system, "Segoe UI", Roboto, "Noto Sans", sans-serif;
  --font-arabic: "IBM Plex Sans Arabic", "Noto Sans Arabic", "Segoe UI", Tahoma, sans-serif;
  --font-mono: "IBM Plex Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  --lh-scale: 1;
  --fs-2xs:.6875rem; --fs-xs:.75rem; --fs-sm:.875rem; --fs-md:1rem; --fs-lg:1.125rem;
  --fs-xl:1.375rem; --fs-2xl:1.75rem; --fs-3xl:2.25rem; --fs-4xl:3rem;
  --lh-2xs:calc(1rem * var(--lh-scale)); --lh-xs:calc(1rem * var(--lh-scale));
  --lh-sm:calc(1.25rem * var(--lh-scale)); --lh-md:calc(1.5rem * var(--lh-scale));
  --lh-lg:calc(1.75rem * var(--lh-scale)); --lh-xl:calc(1.75rem * var(--lh-scale));
  --lh-2xl:calc(2.25rem * var(--lh-scale)); --lh-3xl:calc(2.75rem * var(--lh-scale));
  --fw-regular:400; --fw-medium:500; --fw-semibold:600;

  /* spacing */
  --space-0:0; --space-px:1px; --space-0-5:.125rem; --space-1:.25rem; --space-2:.5rem;
  --space-3:.75rem; --space-4:1rem; --space-5:1.25rem; --space-6:1.5rem; --space-8:2rem;
  --space-10:2.5rem; --space-12:3rem; --space-16:4rem;

  /* radius */
  --radius-xs:3px; --radius-sm:6px; --radius-md:8px; --radius-lg:12px; --radius-full:999px;

  /* motion */
  --dur-instant:0ms; --dur-fast:120ms; --dur-base:200ms; --dur-slow:320ms;
  --ease-standard:cubic-bezier(.2,0,0,1); --ease-enter:cubic-bezier(0,0,.2,1); --ease-exit:cubic-bezier(.4,0,1,1);

  /* layers */
  --z-sticky:100; --z-sidebar:200; --z-dropdown:300; --z-overlay:400; --z-modal:500; --z-toast:600;

  /* layout */
  --sidebar-w:248px; --sidebar-w-collapsed:64px; --rail-w:320px; --content-max:1440px;
  --row-h:44px; --card-pad:var(--space-5); --focus-ring-w:3px;

  /* ---- semantic: light (default) ---- */
  color-scheme: light;
  --color-bg:var(--n-25);
  --color-surface:var(--n-0);
  --color-surface-sunken:var(--n-50);
  --color-surface-raised:var(--n-0);
  --color-surface-hover:var(--n-100);
  --color-border:var(--n-200);
  --color-border-strong:var(--n-300);
  --color-text:var(--n-900);
  --color-text-muted:var(--n-600);
  --color-text-subtle:var(--n-550);       /* 4.5:1 on surface, bg, sunken and hover (axe checks this in tests_e2e) */
  --color-text-on-brand:#FFFFFF;
  --color-link:var(--n-900);              /* links are neutral + underlined on hover */
  --color-link-accent:var(--red-700);     /* in-prose links only */
  --color-brand:var(--red-600);
  --color-brand-hover:var(--red-700);
  --color-brand-pressed:var(--red-800);
  --color-brand-tint:var(--red-50);
  --color-focus:#1D4FC4;                  /* blue focus ring: visible on red and on maps */
  --color-shell:var(--n-950);             /* sidebar is always dark */
  --color-shell-text:#C9CED6;
  --color-shell-active:#FFFFFF;

  --elev-1:0 1px 2px rgb(16 24 40 / .06), 0 1px 3px rgb(16 24 40 / .08);
  --elev-2:0 4px 8px -2px rgb(16 24 40 / .10), 0 2px 4px -2px rgb(16 24 40 / .06);
  --elev-3:0 20px 24px -4px rgb(16 24 40 / .10), 0 8px 8px -4px rgb(16 24 40 / .04);

  /* status: emergency */
  --st-active-fg:#A30D25;  --st-active-bg:#FDECEE;  --st-active-solid:#C8102E;
  --st-alert-fg:#8A4B00;   --st-alert-bg:#FFF1D6;   --st-alert-solid:#E59400;
  --st-closed-fg:#4A525D;  --st-closed-bg:#EEF0F3;  --st-closed-solid:#6F7885;
  /* status: visibility / availability / feedback */
  --st-success-fg:#136C42; --st-success-bg:#E3F4EA; --st-success-solid:#2E9E62;
  --st-warning-fg:#8A4B00; --st-warning-bg:#FFF1D6; --st-warning-solid:#E59400;
  --st-info-fg:#1D4FC4;    --st-info-bg:#E7EEFD;    --st-info-solid:#3D6FE0;
  --st-danger-fg:#B4152B;  --st-danger-bg:#FDECEE;  --st-danger-solid:#C8102E;
  --st-neutral-fg:#4A525D; --st-neutral-bg:#EEF0F3; --st-neutral-solid:#C3C9D1;
}

:root[data-theme="dark"] {
  color-scheme: dark;
  --color-bg:var(--n-950);
  --color-surface:var(--n-850);
  --color-surface-sunken:#0E1116;
  --color-surface-raised:var(--n-800);
  --color-surface-hover:#222833;
  --color-border:#2C333D;
  --color-border-strong:var(--n-700);
  --color-text:#E6E9ED;
  --color-text-muted:var(--n-400);
  --color-text-subtle:#8A93A0;
  --color-link:#E6E9ED;
  --color-link-accent:var(--red-400);
  --color-brand:var(--red-600);           /* fills keep brand red; white text 5.9:1 */
  --color-brand-hover:#DB1F3B;
  --color-brand-tint:var(--red-900);
  --color-focus:#8FB2FF;
  --color-shell:#0B0E12;

  --elev-1:0 0 0 1px #2C333D;
  --elev-2:0 4px 12px rgb(0 0 0 / .40), inset 0 1px 0 rgb(255 255 255 / .04);
  --elev-3:0 24px 48px rgb(0 0 0 / .55), inset 0 1px 0 rgb(255 255 255 / .05);

  --st-active-fg:#FF8F98;  --st-active-bg:#3C1218;
  --st-alert-fg:#FFC266;   --st-alert-bg:#3A2A0E;
  --st-closed-fg:#B7BFC9;  --st-closed-bg:#242A33;
  --st-success-fg:#6EDB9F; --st-success-bg:#123323;
  --st-warning-fg:#FFC266; --st-warning-bg:#3A2A0E;
  --st-info-fg:#8FB2FF;    --st-info-bg:#14254A;
  --st-danger-fg:#FF8F98;  --st-danger-bg:#3C1218;
  --st-neutral-fg:#B7BFC9; --st-neutral-bg:#242A33; --st-neutral-solid:#4D5560;
}

/* follow the OS until the user chooses */
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) { /* same values as [data-theme="dark"] */ }
}

:root[dir="rtl"], :lang(ar) { --font-sans: var(--font-arabic); --lh-scale: 1.15; }
[data-density="compact"] { --row-h:32px; --card-pad:var(--space-4); }

@media (prefers-reduced-motion: reduce) {
  :root { --dur-fast:0ms; --dur-base:0ms; --dur-slow:0ms; }
}

/* Bootstrap 5.3 bridge during migration */
:root {
  --bs-body-bg:var(--color-bg); --bs-body-color:var(--color-text);
  --bs-border-color:var(--color-border); --bs-primary:var(--color-brand);
  --bs-link-color:var(--color-link); --bs-border-radius:var(--radius-sm);
  --bs-font-sans-serif:var(--font-sans);
}
```

---

## 4. Component inventory and specs

Each component lists anatomy, sizes, states and the token(s) it consumes. All interactive components have: default, hover, focus-visible (3px `--color-focus` ring, 2px offset), active/pressed, disabled (40% opacity is *not* used; disabled uses `--n-300` fill and `--color-text-subtle`), and loading where relevant.

### 4.1 App shell and navigation

Replaces the two red bars with a **dark left sidebar** + **slim top bar** + **command palette**.

```
┌────────────┬──────────────────────────────────────────────────────────┐
│ [◆] SIMS   │  Emergencies / Cyclone Ilse 2026        [⌘K Search…] ◐ 🔔 │ ← top bar 56px, surface, border-bottom
│            ├──────────────────────────────────────────────────────────┤
│ ▸ Home     │                                                          │
│ ▸ Emergenc.│                 page content                             │
│ ▸ Portfolio│                                                          │
│ ▸ Members  │                                                          │
│ ▸ Availab. │                                                          │
│ ▸ Learning │                                                          │
│ ─────────  │                                                          │
│ ACTIVE (3) │                                                          │
│ ● Cyclone… │                                                          │
│ ● Floods…  │                                                          │
│ ○ Alert…   │                                                          │
│ ─────────  │                                                          │
│ ▸ Admin    │                                                          │
│ [AV] You ▾ │                                                          │
└────────────┴──────────────────────────────────────────────────────────┘
```

- **Sidebar**: 248px, `--color-shell` (always dark, both themes; the brand mark is the only red). Items 36px tall, 20px icon + `--fs-sm` 500 label. Active item: `--n-800` background, 3px brand-red inline-start bar, white text. Sections: primary nav; **"Active responses"** list showing every active emergency with its status dot (the fastest route into the work); admin; user menu (profile, theme, language, density, Lite mode, sign out).
- Collapses to 64px icon rail at `md`, hidden behind a bottom tab bar at `xs`.
- **Top bar**: 56px, `--color-surface`, breadcrumb at start, command palette trigger (looks like a search input, shows `⌘K` / `Ctrl K`), theme toggle, notifications. Becomes sticky with `--elev-1` after scroll.
- **Command palette** (`Ctrl/Cmd + K`, or `/`): modal at `--elev-3`, 640px wide, top-aligned at 12vh. Groups: *Jump to* (emergencies, members, products, national societies, fuzzy search), *Actions* ("Report availability", "Upload product to Cyclone Ilse", "Create assignment", "Toggle dark mode"), *Recent*. Arrow keys move, Enter runs, Esc closes; results announced via `aria-live`. This also replaces the current National Societies dropdown, which is a 190-item menu.
- **Mobile bottom bar** (`xs`): 5 items: Home, Emergencies, Search (opens palette as a full-screen sheet), Portfolio, Me. 56px + safe-area inset.
- Footer: reduced to one 48px line inside the app (version, status, privacy, source); the full footer only on public pages.

### 4.2 Page header

- Anatomy: overline (context, e.g. "Emergency · Flood"), title (`--fs-2xl` 600), status badge inline, meta row (`--fs-sm` muted: dates, GO ID in mono, location), actions at inline-end (one primary, up to two secondary, rest in `⋯` menu), optional tabs underneath.
- No box around it. 24px bottom padding then a 1px border or the tab bar.
- Tabs: underline style, 40px tall, `--fs-sm` 500, active tab gets 2px `--color-text` underline (not red), count badges in neutral tags. Replaces Bootstrap pills ("Cards | Table", "Overview | Learning").
- On phones the title clamps to 2 lines, actions collapse into a single `⋯` button, tabs scroll horizontally with fade edges.

### 4.3 Buttons

| Variant | Fill | Text | Use |
|---|---|---|---|
| Primary | `--color-brand` | white | One per view: "Upload product", "Report availability" |
| Secondary | `--color-surface` + 1px `--color-border-strong` | `--color-text` | Most actions |
| Ghost | transparent | `--color-text-muted` | Toolbars, table row actions |
| Danger | `--st-danger-solid` | white | Destructive confirm only, inside modals |
| Link | none | `--color-link-accent`, underlined | In prose |

Sizes: sm 32px / md 40px / lg 48px (touch default on phones). Padding inline `--space-3`/`--space-4`/`--space-5`, `--radius-sm`, `--fs-sm` 500 (lg uses `--fs-md`). Icon buttons are square and always have `aria-label` and a tooltip.

### 4.4 Cards

General: `--color-surface`, 1px `--color-border`, `--radius-md`, `--card-pad`. Hover only on clickable cards: border goes to `--color-border-strong` and `--elev-1`; whole card is one link (title is the anchor, card uses the "stretched link" pattern so screen readers hear one link).

**Product card**

```
┌───────────────────────────────┐
│ ┌───────────────────────────┐ │  thumbnail 4:3, object-fit: cover,
│ │      [thumbnail / type     │ │  fallback = tinted type tile with
│ │       tile if none]        │ │  icon + type word (not a giant .pdf)
│ └───────────────────────────┘ │
│ MAP · Cyclone Ilse 2026       │  overline: type + emergency, --fs-2xs
│ Affected districts, 14 Dec    │  title --fs-md 600, 2-line clamp
│ ◷ Awaiting review    PDF 2.1MB│  visibility badge + format/size
│ (AV) A. Moreau · 3 days ago   │  avatar 20px + author + relative date
└───────────────────────────────┘
```

Min width 240px, grid `repeat(auto-fill, minmax(240px, 1fr))`. Thumbnails are generated server-side (first page of PDF / PNG downscale) at 480px WebP, about 25KB.

**Emergency card** (home, emergencies list on mobile): status badge + type icon at top, name `--fs-lg` 600, location + GO ID, a 3-stat row (members deployed, products, days active, tabular nums), and a mini "coverage" strip showing this week's availability coverage. Active emergencies carry a 3px brand-red inline-start border; closed ones do not.

**Member card** (directory grid view): 56px avatar (initials on `--n-100` when no photo; never a red silhouette), name 500, role and national society muted, skill chips (max 3 + "+n"), availability dot + word ("Available this week"), languages as 2-letter codes in mono. Height about 140px, so 4 to 5 per row and 3 rows per screen, instead of 6 tiles with only a name.

### 4.5 Tables

- Default data component for lists (members, deployments, emergencies, products in table view).
- Header row: `--color-surface-sunken`, `--fs-xs` 600, muted, sticky. Rows `--row-h` (44 / 32 compact), 1px bottom border, no zebra striping (it fights with status tints), hover `--color-surface-hover`.
- First column (the entity) is the link: `--color-text` 500, underline on hover. Other cells are plain text; at most one accent per row (a status badge).
- Numbers and dates: right aligned (left in RTL via `text-align: end`), tabular.
- Toolbar above: search input, filter chips, column/density menu, export (CSV). Selection with a checkbox column enables a bulk action bar.
- Below `md`: rows become stacked "list items" (entity on line 1, two key fields on line 2, status at inline-end), not horizontally scrolling tables.
- Empty: inline empty state row (see 4.9) instead of "Nothing to show here yet."
- DataTables is replaced or restyled to these tokens; sort indicators are a single chevron on the sorted column only.

### 4.6 Status badges and tags

- **Status badge**: 22px tall, `--radius-xs`, `--fs-xs` 500, padding `0 --space-2`, leading 8px dot or 12px icon, `--st-*-fg` text on `--st-*-bg`. Always a word, never a lone dot (dots alone are allowed in dense lists only when a legend is visible and the word is in the accessible name).
- **Tag / chip** (skills, product type, languages): 24px, 1px `--color-border`, `--color-surface`, `--fs-xs`, `--radius-sm`. Removable chips have a 16px `×` with `aria-label`.
- **Filter chip**: tag that toggles `aria-pressed`; pressed = `--color-text` fill, `--color-surface` text.
- **Count**: neutral pill `--n-100`, mono-tabular `--fs-2xs`.
- Badges (gamification) keep their own rarity tiers but get muted, accessible versions: common `#2E9E62`, unusual `#B88600`, rare `#D45A12`, exceptional `#7E0B1E`, each with a shape (circle, square, hexagon, star).

### 4.7 Forms and file upload

- Labels above fields, `--fs-sm` 500; help text below `--fs-xs` muted; errors below in `--st-danger-fg` with an icon, field border `--st-danger-solid`, and `aria-describedby` linking both.
- Inputs 40px (48px on touch), `--radius-sm`, 1px `--color-border-strong`, `--fs-md` (avoids iOS zoom). Focus: border `--color-focus` + 3px ring at 35% alpha.
- Required fields marked "(required)" in words; optional fields not marked.
- Long forms (create emergency, product upload) use sections with a sticky summary/side nav on desktop and a single column with a sticky bottom action bar on phones.
- Selects with more than 10 options (national societies, members) become comboboxes with type-ahead.
- **File upload** (product upload, profile photo, badge): drop zone with dashed 1.5px `--color-border-strong` border, `--radius-md`, icon + "Drop a file or **browse**" + accepted types and max size. States: drag-over (border `--color-focus`, tint `--st-info-bg`), uploading (per-file row with name in mono, size, progress bar, cancel), done (thumbnail preview, replace/remove), error (message + retry). Uploads are resumable/chunked so a dropped field connection does not lose a 40MB map. Visibility choice (Members only / Request public) is a segmented control directly under the upload, using the visibility badge colors.

### 4.8 Toasts and inline alerts

- Replace Bootstrap flash alerts that push the page down. Toasts stack at bottom inline-end (bottom-centre on phones, above the tab bar), 360px max, `--color-surface-raised`, `--elev-2`, 4px inline-start bar in the status solid color, icon + one-line message + optional action ("Undo", "View").
- Auto-dismiss 6s for success/info; warning/danger persist until dismissed. Pause on hover/focus. `role="status"` (polite) for success/info and `role="alert"` for errors.
- Inline alerts (inside a page, e.g. "This emergency is closed") use status bg tint, `--radius-md`, icon, title + body.

### 4.9 Empty states

- Small (in a table/card): 20px icon muted, one sentence on what goes here, one action. "No remote coordinators yet. **Assign a coordinator**".
- Page-level: 48px line illustration in `--n-300` (no red), `--fs-lg` headline, one-line explanation, primary + secondary action.
- Never show a count of 0 as a red headline ("Remote Supporters: 0").

### 4.10 Modals, drawers and sheets

- Modal: max 560px (forms) / 800px (previews), `--radius-lg`, `--elev-3`, overlay `rgb(10 12 16 / .55)`. Header (title + close), body, footer with actions at inline-end (primary last). Focus trapped, returns to the trigger on close, Esc closes unless there are unsaved changes (then confirm).
- **Drawer** (inline-end, 480px): used for detail-without-leaving: open a member or product from a table, see details, act, close. Preferred over full page navigation in the ops room.
- On phones both become bottom **sheets** with a drag handle and snap points (50% / 90%).
- Destructive confirms name the object: "Remove *Affected districts map* from the portfolio?" with a danger button labelled with the verb ("Remove product").

### 4.11 Maps

- Map container `--radius-lg`, 1px border, controls in a vertical group at inline-end top (zoom, layers, fullscreen, locate), 36px buttons on `--color-surface-raised` with `--elev-2`.
- Basemap: a muted, low-saturation vector style (light: land `#F1F2F4`, water `#DCE6F2`, borders `#C3C9D1`; dark: land `#1E242C`, water `#12161C`, borders `#3A424D`) so that data layers carry all the color.
- Active emergency countries: `--red-500` fill at 70% with `--red-700` stroke; alerts: amber hatched; member locations: 6px blue dots, clustered with counts.
- Legend is always visible (bottom inline-start), never hover-only; every layer listed with swatch + word.
- Low bandwidth: static PNG map rendered server-side first (around 40KB), interactive map loaded on tap ("Load interactive map"). In Lite mode the map is replaced with a table of locations.

### 4.12 Charts

- Line/bar/area only, plus availability heatmap and Gantt (deployments). Use the data-viz palette; one series in `--viz-1` by default.
- Gridlines `--color-border` at 1px, axis labels `--fs-xs` muted, no chart borders, no 3D, no pie charts over 3 slices.
- KPI tile: label `--fs-xs` muted, value `--fs-2xl` 600 tabular, delta with arrow + word ("+2 this week"), optional 80x24 sparkline.
- Every chart has a "View as table" toggle and a text summary for screen readers (`<figcaption>`).
- **Availability heatmap**: rows = members, columns = days, cells use availability solids with distinct patterns (filled / half / diamond / empty) so it works in grayscale and for color-blind users.

### 4.13 Timelines

- Vertical activity timeline on emergency and profile pages: 2px `--color-border` spine, 10px nodes colored by event type (status change = red, product = blue, deployment = green, note = graphite), timestamp `--fs-xs` mono muted, actor avatar 20px, one-line event with links, optional attached product thumbnail.
- Group by day with sticky day headers. "New since your last visit" divider in `--color-brand` 1px with a label.
- Horizontal timeline (Gantt) for deployments: bars `--radius-xs`, 20px tall, colored by role, today line in `--color-brand`.

### 4.14 Other primitives

Avatars (20/24/32/56/96px, initials fallback on `--n-100`, never decorative red), tooltips (`--n-900` bg, white `--fs-xs`, 120ms delay in / 0 out, never the only carrier of information), skeleton loaders (`--color-surface-sunken` blocks, shimmer disabled in reduced motion and Lite mode), pagination (prefer "Load more" + counts; numbered pages for admin tables), breadcrumbs (`/` separators, mirrored in RTL), kbd (`--font-mono`, 1px border, `--radius-xs`).

---

## 5. Key screen concepts

### 5.1 Emergency "operations room"

Goal: one screen that tells a coordinator and a supporter the state of a response in 10 seconds, and lets them act without leaving.

```
┌──────────┬──────────────────────────────────────────────────────────────────────┐
│ sidebar  │ Emergencies / Cyclone Ilse 2026                    [⌘K Search…]  ◐  🔔 │
│          ├──────────────────────────────────────────────────────────────────────┤
│          │ EMERGENCY · TROPICAL CYCLONE                                          │
│          │ Cyclone Ilse 2026   ● Active · day 12                                 │
│          │ Coastal Region, Fictionland · GO 0000 · Activated 30 Nov 2026         │
│          │                     [Report availability] [Upload product ▸] [⋯]      │
│          │ Overview  Products 18  People 9  Availability  Timeline  Learning     │
│          ├─────────────────────────────────────────────────┬────────────────────┤
│          │ ┌─────────┐┌─────────┐┌─────────┐┌─────────┐   │ NEEDS ATTENTION    │
│          │ │People 9 ││Products ││Coverage ││Open     │   │ ◷ 3 products await │
│          │ │+2 /wk   ││18  ▁▃▅▇ ││this wk  ││requests │   │   review [Review]  │
│          │ │         ││         ││ 71% ███░││ 4       │   │ ! Next week cover- │
│          │ └─────────┘└─────────┘└─────────┘└─────────┘   │   age 40% [Ask]    │
│          │ ┌───────────────────────────────┐┌──────────┐  │                    │
│          │ │                               ││REQUESTS  │  │ LINKS              │
│          │ │  MAP: affected districts,     ││□ Basemap │  │ GO · ReliefWeb ·   │
│          │ │  product footprints, team     ││  due Thu │  │ HDX · Slack ✓ ·    │
│          │ │  locations      [Layers ▾]    ││□ 3W dash │  │ Dropbox ✓ · GitHub │
│          │ │                               ││  in prog.│  │ ✗ (not linked)     │
│          │ └───────────────────────────────┘└──────────┘  │                    │
│          │ LATEST PRODUCTS                      View all → │ TEAM ON SHIFT      │
│          │ [card] [card] [card] [card]                     │ (AV) A. Moreau  SC │
│          │ ACTIVITY                                        │ (KO) K. Osei   GIS │
│          │ ● 10:42 K. Osei uploaded "Shelter map v3"       │ (LR) L. Ruiz   DAT │
│          │ ● 09:15 Status: response extended to 28 Dec     │ + 6 more           │
└──────────┴─────────────────────────────────────────────────┴────────────────────┘
```

- **Header** carries identity and state: name, status badge with "day 12" counter, location, GO ID (mono, copyable), activation date. One primary action, role-aware: coordinators see "Upload product" and "Assign", supporters see "Report availability" first if they have not reported this week.
- **KPI strip**: four tiles, tabular numbers, each a link to its tab. Coverage tile uses the availability colors.
- **Map** is the centrepiece (replaces the grey "KE" country card): affected admin areas, product footprints (click a footprint to open the product drawer), and team locations as dots (opt-in, city-level only, for privacy).
- **Requests** (task board-lite): open IM requests with owners and due dates; check to complete.
- **Right rail** (`xl` and up; below that it moves under the header as a collapsible "Needs attention" banner): what needs *me*, external links and tool integration state (Slack/Dropbox/GitHub with linked/not linked shown as icon + word), and who is currently on the team with role codes.
- **Activity timeline** at the bottom, with "new since last visit" divider.
- **Closed emergencies** switch the header to the neutral Closed badge, hide availability and requests, and promote Products and Learning (the after-action review).
- **Phone**: header (title, status, one action), "Needs attention" banner, KPI tiles in a 2x2 grid, then tabs as a horizontal scroller; the map is a static image with "Open interactive map". Total height before first product drops from about 3200px to about 900px.

### 5.2 Portfolio / product gallery

Goal: browse the network's work like a professional gallery; find a product by emergency, type, region or author in seconds.

```
┌──────────┬──────────────────────────────────────────────────────────────────────┐
│ sidebar  │ Portfolio                                        [Upload product ▸]   │
│          │ 1,284 products from 212 emergencies                                   │
│          ├──────────────────────────────────────────────────────────────────────┤
│          │ [🔍 Search products, emergencies, people…      ]  [Grid ▦|List ☰]     │
│          │ Type: (All) (Map 512) (Infographic 233) (Dashboard 61) (+5)           │
│          │ Region ▾  Year ▾  Emergency ▾  Visibility ▾      Sort: Newest ▾       │
│          ├──────────────────────────────────────────────────────────────────────┤
│          │ DECEMBER 2026                                                         │
│          │ ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐                          │
│          │ │thumb │ │thumb │ │thumb │ │thumb │ │thumb │                          │
│          │ │MAP · │ │INFO ·│ │DASH ·│ │MAP · │ │MAP · │                          │
│          │ │title │ │title │ │title │ │title │ │title │                          │
│          │ │◎ Pub │ │◷ Rev │ │🔒Mem │ │◎ Pub │ │◎ Pub │                          │
│          │ └──────┘ └──────┘ └──────┘ └──────┘ └──────┘                          │
│          │ NOVEMBER 2026                                                         │
│          │ …                                                                     │
└──────────┴──────────────────────────────────────────────────────────────────────┘
```

- Filter chips for type with counts (replaces the row of grey Bootstrap badges on `portfolio`), dropdown filters for region/year/emergency/visibility, all reflected in the URL so filtered views can be shared.
- Grid grouped by month with sticky month headers; list view is a dense table (thumbnail 40px, title, type, emergency, author, date, visibility, size).
- Selecting a card opens a **preview drawer** (or full page on phones): large preview with zoom, metadata, description, collaborators, download (with file size shown before download), "Copy link", and for coordinators "Approve for public" / "Keep members only".
- Public portfolio (logged out) is the same gallery without visibility badges, author contact or upload, and with a lighter, more editorial header.
- Infinite scroll with explicit "Load 24 more" button and count (works without JS as paginated links).

### 5.3 Member profile

Goal: a credible professional profile that answers "can this person help with X, and are they available?"

```
┌──────────┬──────────────────────────────────────────────────────────────────────┐
│ sidebar  │ Members / A. Moreau                                                   │
│          ├──────────────────────────────────────────────────────────────────────┤
│          │ (AV)  A. Moreau                         [Message on Slack] [Edit] [⋯] │
│          │ 96px  GIS Officer · Fictionland Red Cross · Lyon (UTC+1)             │
│          │       ● Available this week   ◆ 14 deployments   EN FR ES             │
│          │ Overview  Portfolio 37  Deployments 14  Badges 6  Learning           │
│          ├─────────────────────────────────────────────┬────────────────────────┤
│          │ ABOUT                                       │ SKILLS                 │
│          │ Two-line bio, 68ch max …                    │ GIS ●●●●○  Design ●●○○○│
│          │                                             │ QGIS ArcGIS Kobo Python│
│          │ SELECTED WORK                    View all → │                        │
│          │ [card] [card] [card]                        │ AVAILABILITY (4 weeks) │
│          │                                             │ M T W T F S S          │
│          │ DEPLOYMENT HISTORY                          │ ■ ■ ◧ □ □ □ □          │
│          │ ━━━━ Cyclone Ilse 2026  GIS Officer  active │ ◆ ◆ ◆ ◆ ◆ □ □          │
│          │ ━━━━━━ Floods 2025       Remote IM   12 d   │                        │
│          │ (horizontal year timeline)                  │ BADGES                 │
│          │                                             │ ⬡ ⬡ ★ ●  +2            │
└──────────┴─────────────────────────────────────────────┴────────────────────────┘
```

- Compact identity header (96px avatar, not a 366px square) with role, national society, city and timezone (useful for a 24/7 remote network), availability status and languages as codes.
- Skills shown with proficiency levels from the competency framework, plus tools as chips.
- Deployment history as a horizontal year timeline (Gantt-like) instead of a one-row DataTable with pagination.
- Own profile adds a "Complete your profile" checklist card (photo, skills, languages, Slack ID) and inline edit per section instead of a separate long form.
- Privacy: contact details are a button ("Message on Slack", "Email"), not a displayed address; location is city-level.

### 5.4 Member home (dashboard)

Goal: replace the current dashboard (KPI tiles, large map, two long tables, focal point cards) with a personal "what needs me today" page; the network-wide map moves to Emergencies.

```
┌──────────┬──────────────────────────────────────────────────────────────────────┐
│ sidebar  │ Good morning, Noor                       Fri 12 Dec · 09:14 UTC+3    │
│          ├──────────────────────────────────────────────────────────────────────┤
│          │ ┌ YOUR WEEK ──────────────────────────────────────────────────────┐  │
│          │ │ ! You haven't reported availability for next week [Report now]   │  │
│          │ │ ◷ 2 of your products are awaiting review                         │  │
│          │ │ □ "Basemap update" for Cyclone Ilse is due Thursday   [Open]     │  │
│          │ └──────────────────────────────────────────────────────────────────┘  │
│          │ YOUR ACTIVE ASSIGNMENTS                                              │
│          │ ┌──────────────────────────┐ ┌──────────────────────────┐            │
│          │ │● Cyclone Ilse 2026       │ │● Coastal Floods 2026      │            │
│          │ │GIS Officer · ends 28 Dec │ │Remote IM · ends 19 Dec   │            │
│          │ │3 open requests · 18 prod.│ │1 open request             │            │
│          │ └──────────────────────────┘ └──────────────────────────┘            │
│          │ NETWORK NOW                                                          │
│          │ ┌Active 5┐┌Deployed 9┐┌Alerts 3┐┌Products this wk 23┐               │
│          │ ┌──────────────────────────────┐┌───────────────────────────────┐   │
│          │ │ mini map of active responses ││ Open IM alerts (need people)  │   │
│          │ │                              ││ ○ Earthquake, … [Volunteer]   │   │
│          │ └──────────────────────────────┘└───────────────────────────────┘   │
│          │ RECENT FROM THE NETWORK  (product cards, 1 row)                      │
└──────────┴──────────────────────────────────────────────────────────────────────┘
```

- **Your week** is a prioritized task list generated from data: missing availability, pending reviews, due requests, profile gaps. Empty state: "You're all caught up."
- **Your assignments** as emergency cards with personal context (your role, end date).
- **Network now**: KPIs and a mini map, plus open IM alerts with a "Volunteer" action: the main recruiting surface.
- Coordinators get an extra "Coordinate" block: unfilled requests, products awaiting their approval, coverage gaps per emergency.
- Phone: "Your week" and assignments only above the fold; network section below.

---

## 6. Accessibility

- **Target:** WCAG 2.2 AA on every page, AAA (7:1) for body text where possible. All token pairs in section 3 are checked: body text 17.3:1 light / 14.9:1 dark; muted text 6.0:1 / 7.0:1; brand red on white 5.88:1; every status fg/bg pair 5.5:1 or more. `--n-400` and `--n-500` are not used for text under 18px on white; subtle text uses `--n-550`, which keeps 4.5:1 on white, `--color-bg`, `--color-surface-sunken` and `--color-surface-hover`.
- **Links**: identifiable without color: prose links are underlined; navigational links inside tables/cards are the entity name in 500 weight with underline on hover/focus.
- **Focus**: `:focus-visible` ring 3px `--color-focus` (blue, so it is visible on red buttons, maps and dark sidebar) with 2px offset; never `outline: none` without a replacement. Focus order follows visual order in both LTR and RTL.
- **Keyboard**: every action reachable; skip link "Skip to content" as the first element; `Ctrl/Cmd+K` or `/` for the palette, `g` then `e/p/m/h` to jump to Emergencies/Portfolio/Members/Home, `?` shows shortcuts. Shortcuts are disabled while typing in fields and can be turned off (WCAG 2.1.4).
- **Targets**: min 24x24px (WCAG 2.5.8), 44x44px on touch layouts.
- **Status**: never color alone (word + icon/shape); maps have visible legends and a table alternative; charts have table toggles and captions.
- **Semantics**: landmarks (`nav`, `main`, `aside`, `header`), one `h1` per page, tables with `<th scope>`, `aria-current="page"` in nav, `aria-sort` on sortable headers, live regions for toasts and palette results, dialogs with `aria-modal` and labelled titles.
- **Motion**: honours `prefers-reduced-motion`; nothing auto-plays (the home carousel becomes a static grid of stories).
- **Zoom/reflow**: usable at 400% zoom / 320px width without horizontal scroll (except maps and data tables, which scroll within their own container).
- **Testing**: axe in CI on the snapshot pages (the existing `axe-report.json` flow), plus manual keyboard and screen reader (NVDA, VoiceOver) passes per release.

## 7. Responsive and mobile

- Mobile first. Layouts are designed at 360px, then `md` (collapsed rail), `lg` (sidebar), `xl` (right rail).
- Phone navigation: bottom tab bar; sidebar items beyond 5 live under "Me" and in the palette.
- Primary page action becomes a sticky bottom button (above the tab bar) on long pages (e.g. "Report availability").
- Tables reflow to list rows; cards go 1-up (products 2-up with smaller thumbnails).
- Forms are single column with 48px inputs, correct `inputmode`/`autocomplete`, and native date inputs.
- Availability reporting gets a dedicated one-screen phone flow: 7 large day toggles + "Same as last week" + submit.

## 8. Low bandwidth and field conditions

- **Budgets** (compressed): shell CSS 40KB, shell JS 60KB (no jQuery in 2.0), fonts 90KB (optional), first page HTML under 50KB. Pages must be usable with JS disabled for reading and basic forms (server-rendered Flask templates remain the base; JS enhances).
- **Lite mode** (user setting, auto-suggested when `navigator.connection.saveData` is true or effective type is `2g`/`slow-2g`): system fonts only, no thumbnails until tapped (type tile shown instead), static maps replaced by tables, no animations, no analytics script.
- Images: responsive `srcset`, WebP/AVIF, `loading="lazy"`, explicit dimensions to avoid layout shift; product thumbnails capped at about 25KB.
- Downloads show file size and format before download ("PDF · 18.4 MB").
- Caching: static assets with long-lived hashed filenames; a service worker caches the shell and the user's active emergency pages for offline reading, with a visible "Offline: showing data from 08:40" banner.
- Third-party CDNs (Bootstrap, DataTables, jQuery, Google Fonts) are replaced with self-hosted, bundled assets so a blocked or slow CDN does not break the page.
- Sunlight: the light theme uses true dark text (`#171B22`) and strong borders; a "high contrast" toggle bumps borders to `--n-400` and muted text to `--n-700`.

## 9. Internationalization and RTL

- All layout CSS uses **logical properties** (`margin-inline-start`, `padding-inline`, `inset-inline-end`, `border-inline-start`, `text-align: start/end`). No `left`/`right` in component CSS; lint for it.
- `<html lang="…" dir="…">` set from the user's language; `[dir="rtl"]` switches `--font-sans` to the Arabic stack and `--lh-scale` to 1.15.
- Icons that imply direction (back/forward arrows, chevrons in breadcrumbs, "View all →", progress) mirror in RTL via `transform: scaleX(-1)` on `[dir=rtl] .icon-directional`; icons that do not (search, globe, clock, check, play) never mirror.
- Maps, charts' time axes and code/IDs stay LTR (`dir="ltr"` on mono spans like GO IDs, coordinates and email).
- Mixed-direction strings (Arabic UI with English product titles) are wrapped with `<bdi>` or `unicode-bidi: isolate`.
- Text expansion: French and Spanish run 15 to 30% longer than English; buttons and tabs must not have fixed widths, nav labels wrap to 2 lines in the sidebar rather than truncate.
- Dates, numbers and relative times via `Intl.DateTimeFormat` / `Intl.NumberFormat` / `Intl.RelativeTimeFormat` (Arabic users may choose Western or Arabic-Indic digits; tables default to Western digits for data consistency).
- Avoid text in images (product type tiles, empty-state illustrations use live text).

## 10. Migration notes

1. Ship `tokens.css` + the Bootstrap bridge first: the existing templates immediately get the new neutrals, red, fonts and radii.
2. Replace the header/footer in `layout.html` with the app shell (sidebar, top bar, palette) behind a feature flag.
3. Rebuild components as Jinja macros (`components/badge.html`, `card_product.html`, `table.html`, …) consuming tokens; delete the matching `main.css` overrides as each lands (target: `main.css` under 200 lines).
4. Rebuild the four key screens in order: emergency ops room, home, portfolio, profile.
5. Retire DataTables/jQuery once the table component supports sort, filter and export.

See `mockups/design-language.html` for a working reference of the tokens, components and the emergency operations-room screen.
