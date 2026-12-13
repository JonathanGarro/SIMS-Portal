# SIMS Portal 2.0: overview

This folder is ideation for a major redesign of the SIMS Portal. It lives on the `v2/ideation` branch and is not meant to ship as is. Six agents each explored one area; this page pulls their work together.

| Doc | Area | Read it for |
|---|---|---|
| [01-current-state.md](01-current-state.md) | What the portal is today | Roles, every blueprint and route, seven end-to-end journeys, integrations, stack, pain points with file:line |
| [02-design-language.md](02-design-language.md) | Design language | Critique, principles, tokens (colour, type, spacing, dark mode, RTL), components, four key screens |
| [mockups/design-language.html](mockups/design-language.html) | Mockup | Open in a browser: tokens, components and an emergency "operations room" in the new style, with light/dark, RTL and density toggles. Fictional data. |
| [03-frontend-architecture.md](03-frontend-architecture.md) | Frontend architecture | How to get "more JS" without a rewrite, API v1, caching, testing, phased migration |
| [04-workflows.md](04-workflows.md) | Workflows | 12 workflows today vs 2.0, automatic covers, Slack approvals, one inbox, 36 prioritised proposals |
| [05-integrations.md](05-integrations.md) | Integrations | GO, Slack, GDACS, ReliefWeb, HDX, GitHub, Microsoft sign-in; facts marked [Code], [Doc] or [Assumption] |
| [06-big-ideas.md](06-big-ideas.md) | Big ideas | Vision, north-star outcomes, 26 scored ideas, wild ideas, top 5 |
| [08-caching-deploy-notes.md](08-caching-deploy-notes.md) | Caching and deploy | Versioned static URLs, the Cache-Control policy, CloudFront changes to make by hand, the CSS/JS size budget |
| [09-jobs-storage-deploy.md](09-jobs-storage-deploy.md) | Jobs, storage, notifications | Built in phase 1: the Postgres job queue and `flask worker`, S3 storage and automatic covers, `notify()`, and the AWS changes production needs |
| [10-slack-app.md](10-slack-app.md) | Slack app | Built in phase 2: Sign in with Slack, approve/reject from Slack, the weekly availability DM, and the Slack app settings to create by hand |

## Before any 2.0 work: security fixes on `main`

The agents found access-control problems in today's site. These need fixing in production now, separately from this branch:

- `/api/users` has no login check and returns every member's email, Slack ID, location, time zone and admin flag (`users/routes.py:807`). Confirmed reachable in production.
- Login ignores account status, so accounts still awaiting approval get full member access (`users/routes.py:180-208`).
- Several edit routes only require a login: emergency edit, assignment new and edit, review drop, and some admin queue pages (`emergencies/routes.py:385`, `assignments/routes.py:19`, `:106`, `portal_admin/routes.py:180`, `:188`). Coordinator rights also never expire.
- Lower risk: `/uploads/<path>` serves any file in the upload bucket without a check. The bucket holds only images with random names, so the exposure is limited to shared links.

See 01 §7 and 04 Appendix A for the full lists, plus bugs such as the availability week-key bug (empty lists in weeks 1-9), product files stored on container disk that is wiped each deploy, and broken documentation, badge and closeout routes.

## What 2.0 is

The agents converged on one idea: **today the Portal mostly records what happened elsewhere (Slack, GitHub, GO); 2.0 should be where a response is run.** In practice that means:

1. **Start from GO, not a blank form.** An activation wizard creates the emergency from a GO event and sets up Slack, GitHub, Dropbox and the checklist (04 §2, 05 #1, 06 "starter kit").
2. **An operations room per emergency.** A live page with status, KPIs, a map, open requests, a "needs your attention" rail and an activity timeline (02 §5, 06 ideas 13-14). This adds the one missing core object: a **Request** (work asked of the network), which makes delivery measurable.
3. **Remove the clerical work.** Automatic covers, drag-and-drop upload with auto-filled details, product versions, approvals and availability from Slack, one inbox for coordinators and admins (04).
4. **Make the knowledge reusable.** A template and asset library with "derived from" links, then search and Q&A across products and learnings ("Ask SIMS") (06 top picks 1-2).
5. **A sharper, calmer interface that works in the field.** Red becomes a signal, not decoration; graphite neutrals; IBM Plex with Arabic; dark mode; WCAG 2.2 AA; Lite mode and strict size budgets for slow connections (02).

## How the agents' recommendations fit together

- **Architecture and design agree.** Keep Flask and Jinja server rendering; add htmx and Alpine.js for interactivity and a few Vite-built "islands" (MapLibre map, upload, command palette, charts). The design doc's budgets (40 KB CSS, 60 KB JS, no jQuery or CDNs) fit that plan. No SPA.
- **Workflows and integrations share a foundation.** Automatic covers, Slack actions, GO sync and notifications all need the same three things: a **background job queue** separate from the web process, **S3 as the single file store** (replacing local disk and per-product public Dropbox links), and **one notification service** (Slack first, email fallback, so members without Slack hear about things).
- **Design and big ideas both add a "Requests" tab and a personal "your week" home.** These depend on the Request model, so it should be designed once, early.
- **The API is the bridge.** A versioned `/api/v1` with OpenAPI (03 §5) serves the islands, Slack actions and partners, and replaces the ad hoc JSON endpoints, including the leaking `/api/users`.

## Suggested roadmap

Each phase ships on its own. Estimates are the agents' rough ones for a single developer.

| Phase | Theme | Main items | Rough size |
|---|---|---|---|
| **0. Fix and clean** (on `main`) | Security and hygiene | Security fixes above; one permission helper in place of about 40 hand-written checks; availability and broken-route bugs; versioned asset URLs and a proper cache policy (03 §6, fixes stale CSS after deploys); remove dead code and unused packages | 2-3 weeks |
| **1. Foundations** | Plumbing for everything else | Job queue and worker; S3 for product files with an asset table; notification service; `/api/v1` skeleton; design tokens bridged into Bootstrap; Playwright e2e and accessibility checks in CI | 4-6 weeks |
| **2. Less clerical work** | Quick wins members feel | Automatic covers plus backfill; drag-and-drop upload; Slack sign-in, approvals and one-tap availability; one inbox; fair reviews with reasons and outcomes | 4-6 weeks |
| **3. New shell and key screens** | The visible redesign | App shell with sidebar and command palette; operations room; portfolio gallery with preview drawer; member profile; "your week" home; htmx page by page, retiring jQuery and DataTables | 6-10 weeks |
| **4. Run responses in the Portal** | New capabilities | GO activation wizard and sync; Request model and field intake; GO documents and situational data panels; GDACS watch board; template library | 6-8 weeks |
| **5. Intelligence and reach** | Bigger bets | Auto-tagging, then Ask SIMS; staffing matcher with workload signals; Microsoft/IFRC sign-in; publishing to HDX/ReliefWeb/GO; multilingual UI; offline mode | Ongoing |

## Decisions needed

- **Fix the security issues now?** Recommended: yes, as a hotfix on `main`, then check request logs for past use of `/api/users`.
- **Architecture:** confirm "server-rendered plus htmx/Alpine plus islands" over a SPA.
- **Visual direction:** review the mockup. Main calls are the deeper red used only as a signal, IBM Plex in place of Montserrat/Open Sans/Oswald, and a sidebar in place of the red top bars.
- **Licensing:** PyMuPDF (best for PDF covers) is AGPL and the repo has no LICENSE file. Choose a licence, or use pypdfium2 (permissive).
- **AI and data protection:** which provider, if any, is acceptable for tagging and Ask SIMS, and what IFRC data protection needs to approve. Permission filtering must happen before any data reaches a model.
- **Partners:** GO service token (field reports, surge data), ReliefWeb app name, Microsoft/IFRC tenant for sign-in, and whether products may be published outside SIMS.
- **Personal data:** availability, workload and wellbeing signals need opt-in and a data protection review before they are built.

## Decided (2026-12-13)

Settled by the portal owner; the build follows these.

- Coordinator rights last 30 days after the coordinator assignment ends or the emergency closes. Admins act as coordinators on every emergency.
- Product files stay in the `sims-portal-uploads` bucket, and new uploads keep being mirrored to Dropbox.
- The public `/api/emergencies` feed no longer returns `slack_channel` or `activation_details` (PR #227).
- Only admins and regional focal points can start a response, whether through the activation wizard, the blank form or the watch board.
- New GitHub repositories for responses are created private.
- Slack sign-in uses the main SIMS workspace, and members who sign in with Slack are exempt from the portal's password rules.
- The portal gets a GO API token and a ReliefWeb app name. Until the GO token arrives, the public GO API is used.
- Review requests go to every active coordinator of the emergency. A resubmitted product notifies the reviewers again. The fixed list of reject reasons ships as is.
- Decision emails to authors (`NOTIFY_PRODUCT_DECISIONS`) stay off at launch.
- A new version of a public template goes back to review before it is public again, and only admins can make a template public.
- Watch followers are notified once per alert level: once at Orange, and again if the event goes Red.
- Members can volunteer for a request only after a coordinator has triaged it.
- Request intake tokens are stored hashed; the link is shown once, when it is made.

## To do

- **Template repository for new responses.** There is none today. Create one (README, folder layout, issue templates, labels), then point the activation wizard's GitHub step at it.
- **GO API token.** Request one from the IFRC GO team, then set `GO_API_TOKEN`.
- **ReliefWeb app name.** Request one, then set `RELIEFWEB_APPNAME`.
- **Slack app for sign-in.** Turn on "Sign in with Slack" in the SIMS Slack app and add the portal's redirect address.
