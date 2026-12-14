# SIMS Portal 2.0: Integrations with other systems

Status: ideation draft, December 2026. Scope: how the Portal talks to the rest of the humanitarian and collaboration ecosystem today, and what 2.0 could do.

How to read the evidence markers:

- **[Code]** read in this repository (file:line under `flask_app/SIMS_Portal/`).
- **[Doc]** checked against public documentation, with the URL given. For IFRC GO, the source is the live OpenAPI schema served at <https://goadmin.ifrc.org/api-docs/> (read December 2026; endpoints, filters, field names and per-endpoint security blocks below come from it).
- **[Assumption]** reasonable belief not verified; needs confirming with the owner of the other system.

No API was called with credentials and no SIMS data was sent anywhere while preparing this.

---

## 1. Current integration inventory

### 1.1 Summary table

| System | Direction | Trigger | Where | Auth |
|---|---|---|---|---|
| IFRC GO: surge alerts (Molnix data via GO) | pull | APScheduler cron, 6x/day (01,04,07,10,13,16 ET) + per-alert recheck | `scheduler.py:38-54,87`, `alerts/utils.py:290-312,500-665,690-780,820-940` | none (anonymous) |
| IFRC GO: event list for "New emergency" form | pull | on page load | `models.py:376-391`, `emergencies/routes.py:88-94` | none |
| IFRC GO / RRMS / ReliefWeb / HDX / GLIDE | links only | template render | `templates/emergency.html:112,190,439-445`, `templates/dashboard.html:284`, `create_emergency.html:18` | n/a |
| Slack: DMs (assignments, approvals, badges, reviews, availability, password reset, learnings, inactive members) | push | inline in request handlers and cron jobs | `users/utils.py:212-265` (`send_slack_dm`), callers in `assignments/routes.py:76-82`, `portfolios/routes.py:125-136`, `users/routes.py:716-723,610-627`, `badges/utils.py:27-33`, `reviews/routes.py:42`, `availability/routes.py:144-183`, `learnings/*`, `users/utils.py:600-715` | bot token `SIMS_PORTAL_SLACK_BOT` |
| Slack: channel posts (new-user alert, surge alert broadcast, errors, acronyms, availability request) | push | inline | `users/utils.py:91-210` (hard-coded channel IDs `C046A8T9ZJB`, `CDUMNN3J8`), `main/utils.py:12-40` (`send_error_message`), `availability/utils.py:7-34`, `alerts/utils.py:386-495` | bot token |
| Slack: create response channel | push | when an emergency is created without a channel | `emergencies/utils.py:20-60`, `emergencies/routes.py:64-71` | bot token |
| Slack: read users / profile photos / channel list | pull | on registration, on demand, admin bulk job | `users/utils.py:267-335` (cached 120 s), `users/utils.py:395-555`, `main/utils.py:150-190`, `alerts/utils.py:317-350` | bot token |
| GitHub: issue sync per emergency repo into `Task` | pull | cron 06:00/18:00 + manual button + on emergency page load (read) | `tasks/utils.py:1-180`, `scheduler.py:79-90`, `emergencies/routes.py:289,429-440` | PAT `GITHUB_TOKEN` |
| GitHub: invite member to org | push | when a user saves a GitHub username | `users/utils.py:556-600`, `users/routes.py:395-397` | PAT |
| Dropbox: product (portfolio) file upload + shared link | push | inline on upload | `portfolios/utils.py:14-75`, `portfolios/routes.py:97` | app key/secret + refresh token |
| AWS S3 (`sims-portal-uploads`): profile pics, cover images, badges, story images; proxied download | push/pull | inline | `users/utils.py:60,509`, `portfolios/utils.py:109`, `stories/utils.py:42`, `main/utils.py:271`, `main/routes.py:225-240` | ambient AWS credentials (boto3 default chain) |
| PositionStack geocoding | pull | on "save work location" | `users/utils.py:337-393`, `users/routes.py:540-570` | `POSITION_STACK_TOKEN` (sent over plain HTTP) |
| Google Maps Embed | browser | confirm-location page | `users/routes.py:559-561` | `GOOGLE_MAPS_TOKEN` in iframe URL |
| Better Stack heartbeats | push | after cron jobs | `main/utils.py:129-148`, `scheduler.py:50,66`, status link `templates/layout.html:120` | secret URL |
| Google Analytics (gtag) | browser | every page | `templates/layout.html:17` | n/a |
| Public JSON API (`/api/emergencies`, `/api/users`, `/api/portfolio`) | outbound to anyone | on request | `emergencies/routes.py:510-571`, `users/routes.py:807+`, `portfolios/routes.py:525`; docs link to Apiary `layout.html:123` | none [Code: no `login_required` on these routes as read] |
| reCAPTCHA | none in practice | — | keys in `config.py:71-72`; no `RecaptchaField` or template reference found | — |
| CDN libraries (d3, topojson, Chart.js, FullCalendar, moment) | browser | every page | `templates/partials/assets.html` (SRI hashes present) | n/a |

Libraries in `requirements.txt` that are never imported: `Authlib`, `mapbox`, `PyGithub`, `Flask-Mail` [Code: grep found no imports]. They are candidates to remove or to actually use (Authlib for SSO).

### 1.2 Integration-by-integration notes and weaknesses

**IFRC GO surge alerts** (the most mature integration).
- Polls `GET /api/v2/surge_alert/` (first page only, ~50 rows), then re-fetches every alert still "Open" one by one (`/surge_alert/{id}/`, 0.2 s apart), plus a repair pass. Uses `get_from_go` with retry on 429/5xx/timeouts (15/45/90 s back-off) and records runs in `JobRun`; Better Stack heartbeat is skipped when GO is unreachable. New IM alerts are posted to Slack.
- Weaknesses: the code comment says GO's `ordering` parameter has no effect, so the job relies on "latest page + recheck everything open". The GO schema [Doc] shows `surge_alert` accepts `created_at__gte`, `start__gte`, `end__lte`, `molnix_id`, `event`, `country__iso3` filters, so an incremental "created or changed since last run" query is possible (whether there is an `updated_at` filter for surge alerts: not in the schema; changes to existing alerts still need the open-alert recheck). Notifications are only as fresh as the 3-hour cron, and nothing runs overnight ET (which is daytime in Asia-Pacific). Molnix/RRMS is only reached through GO; there is no direct Molnix integration [Assumption: a direct Molnix API exists but is not public].

**IFRC GO events (create emergency).**
- `Emergency.get_latest_go_emergencies()` calls `GET /api/v2/event/` synchronously on page load, with no timeout, no pagination, no filter, and keeps the 11 highest IDs. On failure it shows a fake "GO API CALL FAILED" option (`emergencies/routes.py:91-93`).
- Only the GO event ID is stored; name, GLIDE, countries, disaster type and dates are re-typed by hand. Nothing is refreshed afterwards, so appeals, field reports, severity and documents published on GO never appear in the Portal: the emergency page only links out.

**Slack.**
- Two clients side by side: `slack_sdk.WebClient` and raw `requests.post` to `chat.postMessage` (token posted in the form body, `users/utils.py:242-250`). Channel IDs are hard-coded in four functions.
- All messages are sent synchronously inside web requests; failures are swallowed and only logged, so a Slack outage slows page saves and loses notifications silently.
- One-way only: no Events API, no slash commands, no interactive buttons. Approvals, availability and assignment confirmations all require opening the Portal.
- Slack user ID is the identity key for registration and password reset (`users/routes.py:129-153,610-627`): Slack is effectively the Portal's identity provider for account recovery.
- `create_response_channel` builds names like `2026_phl_flood`, so a second flood in the same country and year fails with `name_taken`; the error is logged and the emergency ends up with no channel.

**GitHub.**
- Well-built pull sync with pagination, error classes and rate-limit messages. But it is polling twice a day, the repo must live in one hard-coded org, and the Portal never writes back (cannot create an issue from the Portal, no link between a Portal product request and an issue).
- The org invite uses an org-admin PAT kept in the web process; a broad long-lived token is the single biggest secret-handling risk in the inventory.

**Dropbox.**
- Upload writes the file to local disk under `static/assets/portfolio` first, then uploads to `/SIMS Portal/Portfolio/`, then creates a public shared link. The local copy is never cleaned [Code: no removal seen]. Files are in a single account folder, not organised by emergency, and the link is public to anyone holding it (relevant for "members only" products).

**S3.**
- Used for images; the `/uploads/<path>` route streams any key in the bucket through the app without an auth check [Code: `main/routes.py:225`; confirm intended]. No signed URLs, no CDN.

**PositionStack / Google Maps.**
- Plain-HTTP request carrying the access key; no timeout. Third party geocoder for a feature that could use the free OSM Nominatim or the country list already held in the DB.

**General patterns across all integrations.**
- No shared HTTP client: timeouts, retries and logging are reimplemented per module (GO has good retries, Slack/PositionStack/event list have none).
- Jobs run in an in-process APScheduler guarded by a file lock (`scheduler.py:150-170`); this works on one host but not across containers.
- `Flask-Caching` is `simple` (per process), so caches are not shared between gunicorn workers.
- Secrets are environment variables, fine, but several are high-privilege (GitHub org admin, Slack bot with `channels:manage`, Dropbox full account) with no rotation story.
- Data is copied, not linked: GO data typed by hand, products stored in Dropbox and linked, GitHub issues mirrored into `Task`.

---

## 2. External systems: what is available and what 2.0 could do

Effort scale: **S** = days, **M** = 1-3 weeks, **L** = a month or more / needs a partner agreement.

### 2.1 IFRC GO (highest value)

Verified [Doc, GO OpenAPI schema at <https://goadmin.ifrc.org/api-docs/>, wiki at <https://go-wiki.ifrc.org/en/go-api/api-overview>]:
- Base `https://goadmin.ifrc.org/api/v2/`, DRF pagination (`count/next/previous/results`, `limit`/`offset`).
- Auth schemes: `Authorization: Token <key>`, basic, session cookie. Token obtained from `POST /get_auth_token` with a GO account.
- Endpoints that list anonymous access (`{}` in their security block): `event/`, `appeal/`, `appeal_document/`, `situation_report/`, `surge_alert/`, `personnel/`, `deployment/aggregated`, `api/v1/search/`. **`field-report/`, `flash-update/` and `ops-learning/` list only authenticated schemes**, so they need a GO token.
- `event/` filters: `updated_at__gte`, `created_at__gte`, `disaster_start_date__gte`, `dtype`, `countries__in`, `regions__in`, `id`. Event objects carry `glide`, `countries`, `dtype`, `ifrc_severity_level`, `num_affected`, `appeals`, `field_reports`, `summary`, `parent_event`; detail adds `contacts`, `key_figures`, `featured_documents`, `links`.
- `appeal_document/?event_id=` (fields `name`, `document_url`, `type`, `iso`, `created_at`); `situation_report/?event=` (`name`, `document_url`, `type`, `visibility`).
- `personnel/` filters `event_deployed_to`, `is_active`, `start_date__gte`, `deployment__updated_at__gte`, `role__icontains`; fields include `name`, `gender`, `molnix_id`, `surge_alert_id`, `role`, `country_from/to`.
- Also present: `ops-learning/` (+`/summary/`), `dref/`, `dref-op-update/`, `flash-update/`, `eru/`, `local-units/`, `country/`, `country_key_figure/`, `go-historical/`, `user/me/`.

Ideas:

1. **Create an emergency from a GO event (S-M).** Replace the 11-item dropdown with a searchable picker over `event/?updated_at__gte=...&dtype=...` (cached locally), and on selection prefill name, GLIDE, country, disaster type and start date. Store the GO event ID as the canonical key; keep a `go_synced_at` stamp. Gain: no re-typing, consistent naming, GLIDE always present for ReliefWeb/HDX joins. Risk: GO event names change; keep a local override field.
2. **Keep emergencies in sync with GO (S).** Nightly + hourly-for-active job: `event/{id}/` for every active emergency, update severity, affected people, countries, linked appeals. Surface "GO severity raised to Red" as an activity item and a Slack notice to the SIMS coordinator.
3. **"Operation documents" panel on the emergency page (S).** Pull `appeal_document/?event_id=` and `situation_report/?event=` (anonymous, verified) and show them with type and date; with a GO service token also pull `field-report/?...` (events carry `field_reports`), flash updates and DREF op updates. Gain: the remote team sees the Emergency Appeal, Ops Updates and field reports in the same place as their tasks. Link, do not copy, the files.
4. **Surge alert sync, incremental (S).** Use `created_at__gte=<last_run - margin>` plus `event=` to fetch only new alerts and keep the "recheck open alerts" pass. Run hourly. Auto-link alerts to the Portal emergency via `event` ID (today done by matching after the fact).
5. **Deployments roster from GO personnel (M).** `personnel/?event_deployed_to=<id>&is_active=true` filtered to IM roles gives who is deployed in-country; show the in-country IM delegate next to the remote team, and prefill Portal assignments when a SIMS member's `molnix_id` matches. [Assumption: anonymous responses may hide names; needs a token and a data-protection conversation with IFRC surge desk, since the payload contains names and gender.]
6. **Country context (S).** `country/`, `country_key_figure/` and `local-units/` give NS contacts, key figures and branch locations for the emergency's country sidebar.
7. **Operational learning (M).** `ops-learning/?...` (auth) filtered by country/hazard to seed the Portal's "learnings" and to give new coordinators past lessons for similar responses.
8. **Write back to GO (L).** Publishing SIMS products to GO (as event "links" or documents) has no public write endpoint for third parties in the schema that fits this; needs agreement with the GO team (IM@IFRC). Near-term alternative: give the GO team a stable Portal URL per GO event (`/emergency/go/<go_id>`) that GO can link to, and a public JSON feed of approved products per GO event that GO could ingest.

Auth needed: a GO service account token (read) stored as a secret; per-user GO tokens not required.

### 2.2 Montandon (IFRC risk/disaster data, STAC)

[Doc: <https://ifrcgo.org/montandon-notebooks/>, <https://ifrcgo.org/monty-stac-extension/model/stac-api/>] STAC API aggregating events/hazards/impacts from GDACS, GLIDE, USGS, IBTrACS, EM-DAT and IFRC events; CQL2 filters; bearer token generated through a GO account. Documented endpoint is staging (`montandon-eoapi-stage.ifrc.org/stac`); production URL was not confirmed.

Idea (M, later phase): use Montandon instead of separate GDACS/USGS/GLIDE clients once production is stable, because it already correlates hazards to IFRC events, which is exactly the join SIMS needs. Risk: staging status, token from GO admin.

### 2.3 GDACS (anticipating activations)

[Doc: GDACS API quickstart <https://data.gdacs.org/Documents/2025/GDACS_API_quickstart_v1.pdf>; Elastic integration notes it needs no key <https://www.elastic.co/docs/reference/integrations/gdacs>] `gdacsapi/api/events/geteventlist/SEARCH` returns GeoJSON filtered by hazard (`EQ;TC;FL;VO;DR;WF`), dates and alert level; max 100 events per search; polygons via a separate geometry call; RSS also available.

Ideas:
1. **"Watch" board (S).** Every 30 min pull Orange/Red GDACS events; create a lightweight "watch" item (not an emergency) showing hazard, countries, population exposed, and whether GO already has an event (match by GLIDE/country/date). Gain: SIMS coordinators see likely activations hours or days before a surge alert.
2. **Pre-alert availability ping (S).** On a Red alert in a country with no open emergency, post to the SIMS Slack availability channel with a one-click "I could support" button (see Slack below), pre-collecting availability. Risk: alert fatigue; make it opt-in per region and Red-only by default.
3. **Promote watch to emergency (S).** One click creates the emergency once a GO event exists, carrying the GDACS ID for later map products.

### 2.4 ReliefWeb (OCHA)

[Doc: <https://apidoc.reliefweb.int/>] API v2 at `https://api.reliefweb.int/v2/`; endpoints reports, disasters, countries, sources, jobs, training. Every request needs a **pre-approved `appname`**; unrequested appnames were disabled from 1 November 2025 [Doc: <https://reliefweb.int/blogpost/upcoming-changes-reliefweb-api-what-you-need-know>]. Max 1000 items per call (current docs); historical limit of 1000 calls/day [Doc: archived help page, treat as approximate]. Publishing API exists (API key + provider headers) and is only open to organisations already publishing on ReliefWeb [Doc: <https://apidoc.reliefweb.int/publishing>].

Ideas:
1. **Situational feed on the emergency page (S).** Query `reports` by the emergency's GLIDE (disaster) or `primary_country.iso3` + date, newest first: maps and infographics from OCHA, UNOSAT, iMMAP, REACH next to the SIMS products. Cache 1 h. Request an appname such as `rcrcsims-portal`.
2. **Duplicate-check before mapping (S).** Show existing ReliefWeb `Map`/`Infographic` format reports for the same disaster when a member creates a product request, to avoid redoing work.
3. **Publish approved public products to ReliefWeb (M-L).** IFRC already publishes on ReliefWeb; SIMS products would go out under IFRC as source. Needs IFRC comms/IM sign-off and their publishing key; realistic route is "Portal prepares the submission, IFRC IM approves" rather than SIMS holding the key.

### 2.5 HDX (CKAN) and HXL

[Doc: CKAN action API <https://docs.ckan.org/en/latest/api/index.html>; HDX API overview <https://docs.humdata.org/build/hdx-apis/hdx-api-overview>; Python library <https://docs.humdata.org/build/hdx-python-library>] `GET /api/3/action/package_search`, `package_show` are public; writes (`package_create`, `resource_create`) need an API token of an org member; HDX recommends `hdx-python-api`, testing against the stage server, and tags from an approved list. IFRC has an HDX organisation [Assumption: "IFRC" org on HDX accepts additions via IFRC IM].

Ideas:
1. **Data finder (S).** On the emergency page, `package_search` with `fq=groups:<iso3>` and terms from the hazard, sorted by `metadata_modified`: admin boundaries (COD-AB), population (COD-PS), 3W, plus HXL-tagged resources. Gain: the first hours of a remote response are spent finding these exact datasets.
2. **HXL awareness (S).** Flag resources that carry HXL hashtags so members know they can be merged; optional HXL Proxy links for quick filtering. [Doc: HXL standard <https://hxlstandard.org/>, not fetched in detail]
3. **Publish datasets SIMS produces (M).** For approved "dataset" products, push to the IFRC HDX org with a metadata form prefilled from the Portal (title, dates, country, source, licence), behind an IFRC IM approval step. Risk: data-sharing policy; sensitive data must never go (HDX has a sensitive-data review process; keep personal data out entirely).

### 2.6 GLIDE, Copernicus EMS, UNOSAT

- **GLIDE**: the Portal already stores it. Use it as the join key across GO, ReliefWeb, GDACS (GO events expose `glide` [Doc]).
- **Copernicus EMS Rapid Mapping** [Doc: <https://mapping.emergency.copernicus.eu/about/how-to-harvest-cems-mapping-data/emergency-response-data/>; Jan 2026 viewer note <https://mapping.emergency.copernicus.eu/news/launch-of-the-new-rapid-mapping-viewer/>]: public JSON lists of activations with AOIs and products; exact current endpoint path differs between sources. Idea (S-M): show activations for the emergency's country/dates with links to delineation/grading maps and vector downloads, so SIMS GIS members can start from them.
- **UNOSAT** [Assumption: products are published via ReliefWeb and HDX; no dedicated public API checked]. Get them through the ReliefWeb/HDX feeds above rather than a separate client.

### 2.7 Kobo Toolbox

[Doc: <https://support.kobotoolbox.org/api.html>, <https://support.kobotoolbox.org/migrating_api.html>] KPI v2: `/api/v2/assets/`, `/api/v2/assets/{uid}/data/`, token header `Authorization: Token ...`. "REST Services" push each new submission to a URL; they fire on creation only and are not signed (protect with basic auth / secret path) [Doc via secondary guide: <https://hookdeck.com/webhooks/platforms/guide-to-kobotoolbox-webhooks-features-and-best-practices>]. IFRC runs its own Kobo server [Assumption: kobo.ifrc.org].

Ideas (M): register a Kobo project against an emergency to show submission count / last submission / data-quality flags on the emergency page, and let a SIMS member request "clean + dashboard" as a Portal task. Do not mirror submission data into the Portal (personal data); store only counts and metadata. Tokens must be per-project service accounts held by the NS/IFRC, not by SIMS members.

### 2.8 ArcGIS Online / Esri, Mapbox, MapLibre

- Portal maps today use d3 + topojson with a static world file (`static/data/world-110m.json`); `mapbox` Python package is unused.
- Ideas:
  1. **MapLibre GL JS + an open basemap (S-M)** for the emergency map and the member map (no per-load fees; vector tiles from e.g. OpenFreeMap/Protomaps or a hosted style) [Assumption: pick provider after checking terms and IFRC brand]. Overlay GDACS/Copernicus polygons and GO local units.
  2. **ArcGIS Online (M)**: IFRC and many NSs hold AGOL orgs. Let a product link to an AGOL item/web map/dashboard by item ID and show the thumbnail and last-modified via the public REST `sharing/rest/content/items/{id}` [Assumption: endpoint shape from Esri REST conventions; not fetched]. Gain: dashboards appear as products without file uploads.

### 2.9 Slack (deepen) and Microsoft Teams

[Doc: slash commands <https://docs.slack.dev/interactivity/implementing-slash-commands>: HTTP POST to a request URL, must be acknowledged with HTTP 200 within 3000 ms, `response_url` for later replies, verify with signing secret; Socket Mode <https://docs.slack.dev/apis/events-api/using-socket-mode/> receives events without a public endpoint, supported by Bolt for Python <https://docs.slack.dev/tools/bolt-python/tutorial/modals/>.]

Slack-first ideas:
1. **Interactive approvals (M).** Registration approvals, product review ("Approve / Request changes / Members only"), assignment confirmations as Block Kit messages with buttons; the click calls back into the Portal, which applies the same permission checks as the web UI. Gain: most admin actions happen where coordinators already are.
2. **Availability in Slack (S-M).** The current availability request is a link to a form; replace with a modal of day checkboxes for the next 14 days and a "same as last week" button. Daily coverage summary posted to the response channel.
3. **Slash commands (S each):** `/sims status <emergency>` (open tasks, who is on today, latest products), `/sims request <emergency> <need>` (creates a product request / GitHub issue), `/sims available`, `/sims whois <skill> <language>` (member search by skill, timezone).
4. **Response channel lifecycle (S).** Create channel with collision-safe naming (`2026_phl_flood_2`), set topic/purpose with Portal + GO links, invite the SIMS coordinator and assigned members automatically, bookmark the Portal page, archive when the emergency closes.
5. **Unified notifier (S).** One `notify(user, event)` service that respects per-user preferences (Slack DM, digest, email) and queues delivery; drop the raw-`requests` client and hard-coded channel IDs (move to config/DB).
6. **Identity linkage:** keep Slack ID as an attribute, not as the password-reset channel, once SSO exists.

Implementation: Bolt for Python, HTTP mode behind the existing Flask app (`/slack/events`) with signing-secret verification, or Socket Mode in the worker process to avoid exposing an endpoint.

**Microsoft Teams**: IFRC staff largely work in Microsoft 365 [Assumption]. Office 365 Connectors (incoming webhooks) are being retired in favour of Workflows (Power Automate) webhooks, with dates still moving in 2026 [Doc: <https://devblogs.microsoft.com/microsoft365dev/retirement-of-office-365-connectors-within-microsoft-teams/>]. Idea (S): optional per-emergency "Teams Workflows webhook URL" so the Portal can post Adaptive Card summaries (new product, daily sitrep of SIMS support) into the operation's Teams channel, keeping Slack as the SIMS internal space. A full Teams bot is L and not recommended.

### 2.10 File storage: Dropbox, SharePoint/OneDrive, Google Drive, S3

Ideas:
1. **Storage abstraction (M).** `StorageBackend` interface (put, get, signed_url, delete) with S3 as the default for Portal-owned files; signed, expiring URLs for "members only" products instead of public Dropbox links; stop writing to local disk.
2. **Per-emergency workspace folder (M).** On emergency creation, create a folder (Dropbox today; optionally a SharePoint document library folder via Microsoft Graph if IFRC wants operation files in its tenant) with a standard structure (`01_data`, `02_products`, `03_admin`), linked from the emergency page and Slack channel bookmark. [Assumption: Graph `driveItem` create-folder/upload; needs IFRC tenant app registration.]
3. **Link, don't copy (S).** Allow a product to be a link to an existing file in Dropbox/SharePoint/Drive/AGOL, with metadata (thumbnail, type, size) fetched by the backend, instead of forcing upload.
4. Keep Google Drive out of scope unless members ask: most NS/IFRC partners are on Microsoft 365 [Assumption].

### 2.11 GitHub

[Doc: webhooks must be answered with 2XX within 10 s, use a secret to verify, missed deliveries must be redelivered by you <https://docs.github.com/en/webhooks/using-webhooks/best-practices-for-using-webhooks>]

Ideas:
1. **Webhooks instead of twice-daily polling (S).** Org-level webhook on `issues`, `issue_comment`, `repository`; verify `X-Hub-Signature-256`; enqueue and process. Keep the nightly full sync as reconciliation.
2. **GitHub App instead of a PAT (S-M).** Installation tokens are short-lived and scoped to the org's repos; org invites can be done with a narrower permission. Removes the most dangerous long-lived secret.
3. **Two-way tasks (M).** Create an issue from a Portal product request (template with emergency, deadline, requester), auto-label by product type; link closed issues to uploaded products. Create a repo from a template when an emergency is created (optional).

### 2.12 IFRC Learning platform

No public API found [Doc search: nothing official; a national society guide describes a vendor-side sync of completions only <https://volunteerinfo.redcross.fi/...syncing-ifrc-learning-platform-with-rest_0.pdf>]. Ideas: (S) deep-link recommended courses per SIMS role profile and let members record completion + certificate upload, which feeds badges and the skills matrix; (L) ask IFRC L&D whether xAPI/LRS or a completion export is available [Assumption: the platform is a commercial LMS that might support xAPI].

### 2.13 Identity: IFRC login / Entra ID (Azure AD) / OIDC

[Doc: Microsoft identity platform OIDC <https://learn.microsoft.com/en-us/entra/identity-platform/v2-protocols-oidc>: discovery at `https://login.microsoftonline.com/{tenant}/v2.0/.well-known/openid-configuration`; tenant can be a specific tenant ID, `organizations` (any work/school account) or `common`; guests must sign in against the resource tenant ID.] GO's own codebase documents an OIDC provider used by an IFRC app (SDT) [Doc, via mirror of `IFRCGo/go-api/docs/go-sso.md`; confirm on github.com]. No public "Sign in with GO" for third parties was found.

Ideas:
1. **OIDC login (M).** Add "Sign in with Microsoft" using Authlib (already a dependency). Use the `organizations` authority so IFRC staff and NS staff on their own Entra tenants can sign in, then match to a Portal user by verified email and require existing approval for access. Keep password login for volunteers without corporate accounts, with mandatory MFA option later. Store `iss`+`oid`/`sub`, not email, as the stable link.
2. **IFRC tenant app registration (L, organisational).** If IFRC agrees, register the Portal in the IFRC tenant; IFRC staff and B2B guests get true SSO with conditional access. Needs IFRC IT.
3. **GO as identity provider (L).** If GO opens its OIDC provider to partner tools, "Sign in with GO" would align identities with surge rosters (Molnix ID). Ask the GO team.
4. Side benefit: password reset via Slack DM can be retired for SSO users.

---

## 3. Integration architecture proposal

### 3.1 Principles
- **Link by ID, cache for display, never become the system of record for someone else's data.** GO owns events/appeals/alerts/deployments, GitHub owns issues, storage owns files. The Portal stores foreign keys (`go_event_id`, `glide`, `gdacs_id`, `github_issue`, `storage_uri`) plus a cached snapshot with `fetched_at`.
- **Nothing external in the request path.** Page renders read the cache; external calls happen in jobs. User actions that must reach an external system (Slack DM, upload) enqueue a job and show "pending" state.
- **Webhooks where offered, polling with incremental filters elsewhere, nightly reconciliation everywhere.**

### 3.2 Components

```
            +-------------------+       +--------------------+
 webhooks ->| /hooks/<provider> |--+    | Scheduler (cron)   |
 (GitHub,   | verify signature, |  |    | enqueue sync jobs  |
  Slack,    | enqueue, 2xx fast |  |    +---------+----------+
  Kobo)     +-------------------+  v              v
                              +------------------------+
                              |  Job queue (Redis/RQ   |
                              |  or Postgres-backed)   |
                              +-----------+------------+
                                          v
                         +-------------------------------+
                         | Workers: connector modules    |
                         |  go, gdacs, reliefweb, hdx,   |
                         |  github, slack, storage, kobo |
                         +---+-----------+---------------+
                             |           |
                   +---------v--+   +----v-----------------+
                   | ext_cache  |   | sync_state / job_run  |
                   | (Postgres  |   | cursors, last success,|
                   |  JSONB)    |   | error, attempts       |
                   +------------+   +----------------------+
```

- **Connector modules** (`integrations/<provider>.py`) each expose `fetch_*`, `push_*`, built on one shared HTTP client with: timeout always set, retry with exponential back-off + jitter on 429/5xx/timeouts (generalise today's `get_from_go`), honouring `Retry-After`, a per-provider rate limiter (e.g. ReliefWeb daily budget, GitHub `X-RateLimit-Remaining`), and structured logging with provider, endpoint, status, latency.
- **Job queue.** Replace in-process APScheduler + file lock with a real queue so jobs survive restarts and run outside web workers. Options: RQ or Dramatiq on Redis (Redis also fixes the per-process cache and Flask-Limiter memory storage), or a Postgres-backed queue (procrastinate/pg-boss style) to avoid a new service. Keep the existing `JobRun` table and admin "Scheduled Jobs" page as the UI.
- **Idempotency.** Every inbound event and outbound push has a key (`provider:object:id:version`); webhook handlers store delivery IDs to ignore replays; outbound Slack/GitHub writes record the remote ID so retries don't duplicate.
- **Cursors.** `sync_state(provider, stream, cursor, last_success_at)` drives incremental pulls (`updated_at__gte` for GO events, `created_at__gte` for surge alerts, `metadata_modified` for HDX).
- **Caching.** External snapshots in Postgres (JSONB, with `fetched_at`, `etag` if provided) for things shown on pages; Redis for short-lived lookups (Slack user list, GDACS feed). Pages show "updated 12 min ago" and degrade to the last snapshot when a provider is down.
- **Monitoring.** Keep Better Stack heartbeats but per connector; alert on "no successful sync in N x interval", dead-letter queue size, and webhook signature failures. Post a daily integration health summary to the existing errors Slack channel instead of one message per error.
- **Secrets.** Move from plain env vars to a secret manager (AWS Secrets Manager or SSM Parameter Store, since AWS is already in use), loaded at start-up; prefer short-lived credentials: GitHub App installation tokens, IAM role for S3 instead of keys, Dropbox refresh token already OK, GO service token rotated yearly. Separate dev/stage/prod credentials; dev never posts to production Slack channels (route through a "sandbox" channel flag). Never send tokens in query strings or over HTTP (fix PositionStack).
- **Data protection.** Integrations that touch personal data (GO personnel, Kobo, Slack profiles) store the minimum, document retention, and are covered in the Portal privacy notice.

### 3.3 Sync jobs vs webhooks, per system

| System | Mechanism | Frequency |
|---|---|---|
| GO events (active emergencies) | poll `event/{id}` + `event/?updated_at__gte` | 30-60 min; nightly full |
| GO surge alerts | poll `surge_alert/?created_at__gte` + recheck open | 30-60 min, 24/7 |
| GO appeal docs / sitreps / field reports | poll by `event_id` for active emergencies | 2-6 h |
| GDACS | poll `geteventlist/SEARCH` | 15-30 min |
| ReliefWeb / HDX feeds | poll on demand with 1-6 h cache | lazily per page view, via job |
| GitHub | webhooks + nightly reconcile | real time |
| Slack | Events API / interactivity (HTTP or Socket Mode) | real time |
| Kobo | REST Service push (counts only) | real time |
| Storage | synchronous enqueue at upload | real time |

---

## 4. Prioritised roadmap

| # | Integration | Value | Effort | Depends on |
|---|---|---|---|---|
| 1 | Shared HTTP client + job queue + notifier service | foundation, removes silent failures | M | — |
| 2 | Create/sync emergency from GO event (prefill, GLIDE, severity) | high | S-M | 1 |
| 3 | GO documents panel (appeal docs, sitreps; field reports with token) | high | S | 1, GO token |
| 4 | Slack interactive approvals + availability modal + channel lifecycle | high | M | 1, Slack app config |
| 5 | GDACS watch board + opt-in pre-alert | high | S | 1 |
| 6 | Incremental hourly surge alert sync | medium | S | 1 |
| 7 | OIDC "Sign in with Microsoft" (organizations authority) | high | M | Authlib |
| 8 | GitHub App + webhooks + create-issue-from-request | medium | S-M | 1 |
| 9 | ReliefWeb + HDX + Copernicus "situational data" panel | medium | S | appname request |
| 10 | Storage abstraction, signed URLs, per-emergency folder | medium | M | 1 |
| 11 | MapLibre maps with hazard overlays | medium | M | 5 |
| 12 | Publish approved products to HDX / ReliefWeb / GO via IFRC approval | high but political | L | IFRC IM agreement |
| 13 | GO personnel roster, Kobo status, Teams Workflows posts, Learning links | situational | S-M each | partner agreements |

## 5. Open questions for partners
- GO team: is a service token for `field-report/`, `flash-update/`, `ops-learning/`, `personnel/` acceptable for SIMS, and is there any write path (event links/documents) or OIDC client registration for partner tools? Is the production Montandon endpoint live?
- IFRC IT: will IFRC register the Portal in its Entra tenant, or should we use the multi-tenant `organizations` authority?
- IFRC IM / comms: who approves publishing SIMS products to ReliefWeb and HDX under IFRC, and with which licence?
- ReliefWeb: request a dedicated appname for the Portal.
- SIMS leadership: Slack stays the internal backbone; do operations want Teams posts too?

## 6. Sources
- GO OpenAPI schema: <https://goadmin.ifrc.org/api-docs/> (Swagger UI <https://goadmin.ifrc.org/api-docs/swagger-ui/>); GO wiki API pages <https://go-wiki.ifrc.org/en/go-api/api-overview>, <https://go-wiki.ifrc.org/en/go-api/Data_dictionary_surge_alert>, <https://go-wiki.ifrc.org/en/go-api/appeal_documents_by_appeal_code>
- Montandon: <https://ifrcgo.org/montandon-notebooks/>, <https://ifrcgo.org/monty-stac-extension/model/stac-api/>
- ReliefWeb: <https://apidoc.reliefweb.int/>, <https://apidoc.reliefweb.int/publishing>, <https://reliefweb.int/blogpost/upcoming-changes-reliefweb-api-what-you-need-know>
- CKAN / HDX: <https://docs.ckan.org/en/latest/api/index.html>, <https://docs.humdata.org/build/hdx-apis/hdx-api-overview>, <https://docs.humdata.org/build/hdx-python-library>
- GDACS: <https://data.gdacs.org/Documents/2025/GDACS_API_quickstart_v1.pdf>, <https://www.elastic.co/docs/reference/integrations/gdacs>
- Copernicus EMS: <https://mapping.emergency.copernicus.eu/about/how-to-harvest-cems-mapping-data/emergency-response-data/>
- Kobo: <https://support.kobotoolbox.org/api.html>, <https://support.kobotoolbox.org/migrating_api.html>
- Slack: <https://docs.slack.dev/interactivity/implementing-slash-commands>, <https://docs.slack.dev/apis/events-api/using-socket-mode/>, <https://docs.slack.dev/tools/bolt-python/tutorial/modals/>
- Teams: <https://devblogs.microsoft.com/microsoft365dev/retirement-of-office-365-connectors-within-microsoft-teams/>
- GitHub: <https://docs.github.com/en/webhooks/using-webhooks/best-practices-for-using-webhooks>
- Entra ID OIDC: <https://learn.microsoft.com/en-us/entra/identity-platform/v2-protocols-oidc>
