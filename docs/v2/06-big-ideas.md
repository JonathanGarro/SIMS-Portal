# SIMS Portal 2.0: Big Ideas

Part of the v2 ideation set. This document is the blue-sky track: new capabilities and product vision, not fixes to what exists today. Other documents cover the current-state audit, design language, frontend architecture, workflows and integrations.

## Grounding: what the Portal is today

From `models.py`, the blueprints and `CHANGELOG.md` (through 1.15.4, Gallery Place):

- **Core objects**: `Emergency` (GO ID, GLIDE, type, Slack channel, Dropbox, Trello and GitHub links), `Assignment` (a single member in a role on an emergency, with dates, hours and availability), `Portfolio` (products, members-only or public after a SIMS Remote Coordinator approves them, collaborators, Dropbox/local file), `Learning` (a post-assignment survey with Likert scores and free text), `Review` (emergency-level lessons with recommended actions), `Story` (one narrative per emergency), `Availability`, `Alert` (GO and Molnix surge alerts, IM filter), `Checklist` and subtasks, `Task` (GitHub issues synced twice a day), `Badge`, `Skill`, `Language`, `Profile` (tiered role profiles), `WorkingGroup`, `NationalSociety`, `Acronym` (EN/ES/FR), `Documentation`.
- **Integrations already in place**: IFRC GO API (alerts, emergencies), Molnix IDs, Slack SDK (alerts to #availability, badge announcements, password resets), GitHub (org invitations, issue sync), Dropbox, S3 via boto3, Mapbox, APScheduler with a `JobRun` history, Flask-Babel with a Spanish catalogue.
- **What's notably missing**: free-text search across products, any structured tagging of products (only `type` and `format`), hazard and geography metadata on products beyond the emergency link, a notion of *requests* (the work a response needs, as opposed to assignments already filled), member workload over time, reuse tracking, an API for others to build on, and anything beyond English and partial Spanish.

The data model already holds a rare asset: years of linked records saying *who made what, for which emergency, with which skills, and how it went*. Most of the ideas below are about turning that record into something that works for the network during the next response.

---

## Product vision

> **SIMS Portal 2.0 is the network's shared memory and operations room. When an emergency starts, it puts the right people, the right past work and the right templates in front of the coordinator within minutes. During the response, it shows everyone what's needed, who's on it and what's done. Afterwards, it turns the work into knowledge that the next response, the wider Movement and the public can find and reuse, while protecting the people who did it.**

Three design principles carry through every idea:

1. **Do no harm with data.** Products about affected people and member data about volunteers are both sensitive. Default to members-only, minimise personal data, keep a human in the loop for anything published, and be explicit about what any AI feature sees.
2. **Meet members where they work.** SIMS lives in Slack, GitHub, Dropbox, ArcGIS and GO. The Portal should be the system of record that those tools feed, not one more place to type things in.
3. **Small team, low maintenance.** The Portal is maintained by a very small group of volunteers. Every idea is scored with that in mind, and anything with a heavy ongoing burden is flagged.

## North-star outcomes

| # | Outcome | Measure | Why it matters |
|---|---|---|---|
| 1 | **Faster first product** | Median hours from SIMS activation (emergency created) to the first product uploaded | The first map or situation overview is what operations feel most |
| 2 | **More reuse** | Share of new products that start from a template or past product (tracked by "derived from" links), and searches per product found | Reuse is the network's main multiplier |
| 3 | **Coordinator time saved** | Self-reported SIMS Remote Coordinator hours per emergency on admin (staffing, chasing, reporting), sampled through the Learning survey | Coordinators are the bottleneck and burn out first |
| 4 | **Broader, healthier participation** | Share of active members who take an assignment each year, spread of hours (no one above a set threshold for long), and new members reaching their first assignment within 6 months | A network that relies on the same 20 people is fragile |
| 5 | **Knowledge closes the loop** | Share of emergencies with a Learning, a Review and a Story within 30 days of close, and share of Review recommended actions marked done | Learnings that nobody acts on are only paperwork |

Each outcome can be computed from data the Portal already holds, plus a few new fields (activation timestamp, `derived_from`, review action status).

---

## Scoring

- **Impact** 1 to 5: how much it moves the north-star outcomes.
- **Effort** 1 to 5: build plus ongoing maintenance for a small volunteer team (5 = large or needs a dedicated maintainer).
- Ideas are grouped by theme and numbered for discussion.

## The ideas

### A. AI assistance

#### 1. Ask SIMS (network-memory assistant)
- **Problem**: "What products exist for floods in Mozambique?" or "Has anyone built a cholera dashboard before?" is answered today by asking in Slack and hoping the right person is awake. The portfolio list can't be searched by content.
- **Idea**: A chat and search box over products, learnings, reviews, stories, documentation and acronyms. It answers in plain language, always with links to the source records, and respects the asker's permissions (public visitors see only public products).
- **Who benefits**: Members starting a new response, coordinators, IFRC delegates, new members.
- **How it might work**: Add `pgvector` to the existing Postgres. An APScheduler job (recorded in `JobRun` like the others) embeds new or changed records. Text comes from title, description, emergency, country, hazard type, and text extracted from PDFs on upload. Hybrid search: Postgres full-text plus vector similarity, then an LLM writes the answer from the top results with citations. The permission filter is applied in SQL *before* retrieval, never left to the model. Expose it on the Portal and as a Slack slash command (`/sims ask`).
- **Risks**: Products can contain sensitive operational data, so the model must only see what the user can see, and the LLM provider's data retention terms need sign-off from IFRC data protection. Hallucination is mitigated by answers that only cite retrieved records and say "nothing found" otherwise. There is an API cost and a dependency on an external provider. Keep it switchable off with a plain-search fallback.
- **Impact 5 / Effort 3**

#### 2. Auto-tagging and metadata extraction for products
- **Problem**: Products carry only `type` and `format`. Hazard, sector, admin areas, data sources, language and audience are not recorded, so filtering and reuse are weak.
- **Idea**: When a member uploads a product, suggest tags (hazard, sector following the IFRC sector list, countries and admin areas, data sources such as HDX, OCHA CODs or GO, language, audience). The member accepts or edits them in one click.
- **How it might work**: A controlled vocabulary in new `Tag`/`product_tag` tables, seeded from GO disaster types, IFRC sectors and ISO codes. The LLM gets the title, description, extracted text and a thumbnail (vision model for maps), and returns tags from the vocabulary only, as JSON. A one-off backfill job tags the existing archive and queues the results for coordinator review.
- **Risks**: Wrong tags pollute search, so a human confirms every one. Vocabulary drift is handled by keeping the list admin-managed. Low privacy risk if the same provider rules as idea 1 apply.
- **Impact 4 / Effort 2**

#### 3. Response story drafter
- **Problem**: Only some emergencies get a `Story`. Writing one after a tiring deployment is a chore, and the material is scattered across Slack, products and GitHub issues.
- **Idea**: When an emergency closes, the Portal drafts a story: timeline (activation, assignments, first product, key products), what the team built, numbers (members, hours, countries, products) and quotes taken from Learnings (with consent). A coordinator edits and publishes.
- **How it might work**: Assemble structured facts from the database first (they're exact), then add Slack channel history through the existing Slack SDK (`conversations.history`, coordinator-triggered and limited to the emergency's channel), and use an LLM to turn it into prose in the Story template. The draft is saved unpublished.
- **Risks**: Slack messages contain personal and possibly sensitive operational content. Summarise without quoting individuals unless they opt in, never send DMs, and keep the draft members-only until a human publishes it. Tone and accuracy need human review, and humanitarian principles mean no identifying affected people.
- **Impact 4 / Effort 2**

#### 4. Learning synthesiser
- **Problem**: `Learning` and `Review` records pile up as Likert scores and free text that nobody reads across emergencies.
- **Idea**: A quarterly "what we keep learning" brief: recurring themes (for example "unclear deadlines from the field" or "no access to Dropbox in week one"), trends in the Likert scores, and which Review recommended actions keep coming back without being done. It can be filtered by region, hazard and role.
- **How it might work**: A SQL roll-up of the scores, plus LLM clustering of the free text into themes with counts and anonymised representative quotes. Output is a Portal page and a PDF for the SIMS steering group.
- **Risks**: Re-identification in small emergencies (one member, one learning). Suppress any theme with fewer than three sources and never attribute quotes. A low ongoing burden, as it's a scheduled job.
- **Impact 4 / Effort 2**

#### 5. Smart staffing matcher
- **Problem**: When a field team asks for a GIS analyst who speaks French and is awake during West African working hours, the coordinator scrolls the members list and pings people one at a time.
- **Idea**: Given a request (role, skills, languages, time window, time-zone overlap, tier), the Portal ranks members by fit and shows *why* ("GIS tier 3, French, UTC+1, no assignment in 60 days, available per their calendar"). Coordinators send a one-click Slack ping to a shortlist, and replies are tracked.
- **How it might work**: This is mostly deterministic scoring, no AI needed: `user_skill`, `user_language`, `user_profile.tier`, `time_zone`, `Availability` and recent `Assignment` hours. Add a "fairness" term that favours people who haven't been deployed recently and lowers the score of those carrying heavy loads (links to idea 17). An optional embedding match covers free-text request descriptions.
- **Risks**: Ranking people can feel like surveillance, or entrench the "usual suspects". Show reasons, let members opt out of matching, never expose the score to anyone but coordinators, and audit the distribution of pings. Uses only data members gave the Portal for this purpose.
- **Impact 5 / Effort 3**

#### 6. Product review copilot
- **Problem**: SIMS Remote Coordinators approve products for public sharing by hand. Things they need to catch include missing sources, missing disclaimers, unofficial boundaries, personal data in tables and the wrong emblem use.
- **Idea**: When public sharing is requested, an automated pre-check flags likely issues: no data source or date, no IFRC disclaimer, faces or names in images, columns that look like personal data, and map boundaries that need the standard disclaimer. The coordinator still decides.
- **How it might work**: Rules (regex for phone numbers and emails, presence of "Source:" text) plus a vision model on the thumbnail and first page. Results go on the approval screen as a checklist.
- **Risks**: False reassurance, so frame it as "things to check", never "approved". Same provider data rules as idea 1.
- **Impact 3 / Effort 2**

### B. Reuse: templates and assets

#### 7. Template and asset library
- **Problem**: Every response rebuilds the same things: a 3W template, a sitrep layout, a Kobo form, ArcGIS styles, a dashboard skeleton, a Python notebook for population exposure. Good ones live in someone's Dropbox.
- **Idea**: A curated library of reusable building blocks, each with a version, owner, licence, "how to use" notes, the tools it needs (QGIS, ArcGIS Pro, Power BI, Kobo, Figma) and a "used in" list of emergencies. Members can "fork" a template into an assignment, which records a `derived_from` link and feeds north-star 2.
- **How it might work**: New `Asset` model (with types: template, style, script, form, icon set, dataset recipe) stored on S3, or linking to a GitHub repo in the SIMS org (the GitHub integration exists already). Add `Portfolio.derived_from_asset_id` and `derived_from_product_id`. Working groups curate their own category.
- **Risks**: Stale templates. Each asset needs an owner and a "last verified" date, and the system flags anything older than 12 months. Licensing of third-party icons and fonts needs checking.
- **Impact 5 / Effort 2**

#### 8. Emergency starter kit
- **Problem**: In the first hours of a flood response, the coordinator assembles the Slack channel, Dropbox folder, GitHub repo, checklist and links by hand.
- **Idea**: When an emergency is created from a GO event, the Portal proposes a ready kit: relevant templates by hazard type (from idea 7), the top past products from similar emergencies (same hazard and region, via idea 1), standard datasets (CODs, population, OSM extracts) with links, and one click to create the Slack channel, Dropbox folder and GitHub repo from a template repo.
- **How it might work**: Builds on the existing `Emergency` creation flow, `Checklist` and GitHub/Slack/Dropbox clients. Similarity is hazard type, country and region plus embedding similarity on activation details.
- **Risks**: Automation that creates external resources needs idempotency and clean failure handling, as the GitHub sync bugs showed. Keep each step a separate button the first time.
- **Impact 5 / Effort 3**

### C. People: skills, growth and onboarding

#### 9. Skills graph and growth paths
- **Problem**: Skills are a flat list members tick once. Nobody knows that the network has 40 GIS people but 3 who can build a dashboard in Power BI in Arabic.
- **Idea**: A skills graph linking members, skills (with levels), the products that show them and the assignments where they were used. Skills are partly *evidenced*: tags on a member's products suggest skills ("You made 6 products tagged 'flood extent', add 'Remote sensing'?"). A network-level view shows gaps by region and language.
- **How it might work**: Add a level and `evidenced_by` to `user_skill`. Graph queries are fine in Postgres with recursive CTEs, no graph database needed. Visualise with d3, which the Portal already loads.
- **Risks**: A self-assessment can turn into an appraisal. Keep levels self-declared, evidence as suggestions only, and the gap view aggregated (no individual rankings).
- **Impact 4 / Effort 3**

#### 10. Mentoring and shadowing
- **Problem**: New members rarely get their first assignment, because coordinators pick people they know.
- **Idea**: A "shadow" role on assignments. A new member is paired with an experienced one on a live response, with a light structure (a co-authored product, a debrief). Members can offer mentoring in specific skills, and mentees request it. A "Mentor" badge rewards it.
- **How it might work**: An `Assignment.role` value of "Shadow" plus a `mentor_id`. A `MentoringOffer` model. Matching reuses idea 5's scoring.
- **Risks**: Extra load on already stretched senior members, so cap mentoring per mentor and make it visible in workload (idea 17).
- **Impact 4 / Effort 2**

#### 11. Onboarding and training paths
- **Problem**: A newly approved member gets a "Pending" to "Active" status change and not much else. The `Documentation` model has articles but no sequence.
- **Idea**: Role-based learning paths (for example "GIS remote supporter: first 30 days"): read these 5 docs, join these Slack channels, complete a practice task on a past emergency's data, pass a short self-check, then become "deployable". Progress shows on the dashboard. It links to IFRC Learning Platform courses where they exist.
- **How it might work**: The checklist engine (`Checklist`, `SubTask` and completion tracking) already exists for emergencies. Generalise it to member checklists. The practice tasks are "sandbox emergencies" with archived data.
- **Risks**: Content maintenance, so assign each path to a working group. Don't make paths a gate that blocks experienced people joining from other rosters.
- **Impact 4 / Effort 2**

#### 12. Gamification done well
- **Problem**: Badges exist and people like them, but they mostly reward volume (number of assignments or countries), which can push the wrong behaviour.
- **Idea**: Reward the behaviours the network needs: first product reused by someone else, contributing a template, mentoring, writing a learning, documenting a method, helping translate. Seasonal "limited edition" badges (the `limited_edition` flag exists) for things like a documentation sprint. Team-level recognition per emergency instead of leaderboards. No public rankings.
- **How it might work**: New rules in the existing badge assigners (`badges/utils.py`, the scheduled badge job), driven by new events such as `derived_from` links and mentoring records.
- **Risks**: Leaderboards and volume badges reward overwork, which is a wellbeing risk. Explicitly avoid streaks and hours-based awards.
- **Impact 3 / Effort 1**

### D. Operations

#### 13. Operations room (live view per emergency)
- **Problem**: An emergency page is a record. During a response, the coordinator needs a cockpit: who's online now, what's requested, what's in progress, what's overdue, and what's been delivered.
- **Idea**: A live "ops room" tab: a request board (new `Request` model: what the field needs, priority, deadline, requester, assignee, status), a follow-the-sun strip showing which assigned members are in working hours right now, the GitHub issues (already synced), the latest products, the checklist status, and key GO figures (people affected, DREF/EA status). A handover note per shift.
- **How it might work**: Server-sent events or htmx polling (no SPA needed). `Request` can sync two ways with GitHub issues for teams who work there. Time-zone strip from `User.time_zone`. GO figures from the GO API already in use.
- **Risks**: Duplicating Trello and GitHub. Make `Request` the thin common layer and let teams keep their tool. More live features mean more maintenance.
- **Impact 5 / Effort 4**

#### 14. Field request intake
- **Problem**: Field requests arrive through Slack DMs, email and WhatsApp, so they get lost and can't be counted.
- **Idea**: A short public request form per emergency (link shared with the field: "What do you need, by when, for whom?") that creates a `Request` in the ops room, with acknowledgement and status updates back to the requester by email. Works on a poor connection.
- **How it might work**: A form with a per-emergency signed token, rate-limited with Flask-Limiter (already in place). Optional email-in address that parses requests.
- **Risks**: Spam and abuse (token plus rate limits). Requesters' contact data is personal data, so set a retention period.
- **Impact 4 / Effort 2**

#### 15. Mobile and offline field mode (PWA)
- **Problem**: Field delegates and coordinators on bad connections need the latest maps and the contact list, and the site assumes broadband.
- **Idea**: Make the Portal a progressive web app. Members can "pin" an emergency for offline use: its key products (compressed thumbnails and PDFs), the team list, the request board (queued writes sync later) and the acronym list.
- **How it might work**: A service worker with a cache per pinned emergency, IndexedDB for queued requests, Web Push for alerts. Respect permissions by caching only for the logged-in member and clearing on logout.
- **Risks**: Members-only products on a lost device, so require device lock, give cached data an expiry, and offer remote wipe on logout. Service workers are tricky to debug, which adds a maintenance burden.
- **Impact 3 / Effort 3**

#### 16. Surge alert to staffing pipeline
- **Problem**: The Portal already sees IM surge alerts from GO and posts them to #availability, but the path from alert to an interested member applying is manual.
- **Idea**: Each alert gets an "I'm interested" button in Slack and on the Portal. The Portal checks the member's eligibility (profile tier, language, passport/region constraints if they choose to share them) and shows the coordinator a live list of interest per alert. After deployment, the alert links to the resulting `Assignment`.
- **How it might work**: Slack interactive buttons (Slack SDK in place). A new `AlertInterest` model. Matching reuses idea 5.
- **Risks**: Must not be confused with the official IFRC surge application in Molnix. Frame it as an expression of interest and link out to Molnix.
- **Impact 3 / Effort 2**

### E. Network health and analytics

#### 17. Workload and wellbeing signals (privacy first)
- **Problem**: A few members carry several responses back to back. Burnout shows up as people silently going inactive, which the inactive-member jobs then detect months later.
- **Idea**: A private "my load" view for each member (hours, overlapping assignments, nights worked across time zones, days since a break) with gentle nudges ("You've been on three responses in 6 weeks, consider declining the next"). Coordinators see only an aggregated traffic light per member when staffing ("high recent load"), never the details. Nobody sees trends for an individual except that person.
- **How it might work**: Computed from `Assignment` dates and hours, plus optional self check-ins (one emoji a week during deployment). Shown in the matcher (idea 5) as a soft penalty.
- **Risks**: This is the most sensitive idea here. Wellbeing data is close to health data under GDPR and the IFRC data protection policy. Make it opt-in, with no free-text health information, data minimisation, short retention, and a clear statement of purpose. Co-design it with members and the IFRC staff health team. Never use it in performance discussions.
- **Impact 4 / Effort 2**

#### 18. Network health dashboard
- **Problem**: The steering group can't easily answer questions like "Are we growing?", "Which regions and languages are thin?" or "How quickly do we staff a response?"
- **Idea**: A dashboard for the north-star metrics plus: active members by region, National Society and skill, coverage of hours across time zones (24-hour heatmap), concentration of work (share of hours done by the top 10% of members), time from member approval to first assignment, and emergencies by hazard type and support model.
- **How it might work**: SQL views over existing tables, cached with Flask-Caching (in place), rendered with d3 or a light chart library. Monthly snapshot table for trends.
- **Risks**: Small numbers can identify individuals, so suppress cells under 3. Metrics become targets, so pair each with context.
- **Impact 4 / Effort 2**

#### 19. Response analytics and after-action pack
- **Problem**: After-action reviews start from scratch each time.
- **Idea**: When an emergency closes, a generated pack: timeline, staffing curve, time to first product, products by type, requests met and missed (idea 13), Learning scores against the network average, and open Review actions. It feeds the story drafter (idea 3).
- **How it might work**: Templates over SQL, exported as PDF and as a Portal page.
- **Risks**: Comparing emergencies can read as grading teams. Frame it as context for learning.
- **Impact 3 / Effort 2**

### F. Knowledge hub and openness

#### 20. Public showcase and knowledge hub
- **Problem**: The public portfolio is a list. Donors, National Societies and partners can't see what SIMS does by country or hazard, or what methods it uses.
- **Idea**: A redesigned public face: an interactive map of responses, browse by hazard, country and product type, method write-ups ("How we map flood extent from Sentinel-1"), partner pages for National Societies with their members' public work, and an embeddable widget so a National Society can show "SIMS products for our country" on their own site.
- **How it might work**: Server-rendered pages over the public subset (`external` and approved), with tags from idea 2, plus a simple oEmbed or iframe endpoint. Good SEO metadata.
- **Risks**: Public exposure of operational products, so the approval workflow stays the gate. Brand and emblem guidelines apply to anything embedded on third-party sites.
- **Impact 3 / Effort 3**

#### 21. Open data and API publishing
- **Problem**: SIMS produces datasets (cleaned 3Ws, damage assessments, admin-boundary joins) that others in the Movement could reuse, but they sit in Dropbox.
- **Idea**: For products that are datasets, a "publish to HDX" path (with metadata from idea 2 and HDX's own review), and a read-only public API (`/api/v2`) for public products and anonymised network statistics so GO, the IFRC Data Hub or researchers can link to SIMS work.
- **How it might work**: The HDX CKAN API for publishing. Flask blueprint with JSON endpoints, API keys for higher rate limits, OpenAPI spec.
- **Risks**: Publishing data about affected people. Require a data responsibility checklist (sensitivity classification, k-anonymity check for microdata, consent basis) and IFRC data protection sign-off for anything beyond aggregated data. An API is a long-term commitment once others depend on it, so version it from the start.
- **Impact 3 / Effort 3**

#### 22. Multilingual Portal and auto-translation (EN, FR, ES, AR)
- **Problem**: The network and the field are multilingual, but the Portal is English with a partial Spanish catalogue. Arabic speakers in MENA and French speakers in West and Central Africa are under-represented.
- **Idea**: A full UI in the four IFRC official languages, including right-to-left support for Arabic. Machine translation of user content on demand (product descriptions, stories, learnings) with a "machine translated" label and an option for a human to edit. Acronyms already have EN/ES/FR fields, so add AR. Search (idea 1) works across languages, because embeddings are multilingual.
- **How it might work**: Flask-Babel catalogues (in place), with community translation through Weblate or Crowdin. Logical CSS properties for RTL (coordinate with the design language document). A translation cache table keyed by record, field and language, populated by an LLM or a translation API.
- **Risks**: Poor machine translation of technical terms, so feed the acronym glossary to the translator. Catalogues go stale without volunteer translators, so assign owners by language. RTL support touches every template.
- **Impact 4 / Effort 4**

### G. Platform

#### 23. Automation and plugin system ("SIMS recipes")
- **Problem**: Every new integration (Slack message, GitHub sync, badge rule) is hard-coded, so only the maintainer can add one.
- **Idea**: An internal event bus (`emergency.created`, `assignment.started`, `product.approved`, `alert.received`, `request.overdue`) with admin-configurable "recipes": when *event* and *condition*, do *action* (post to a Slack channel, create a GitHub issue, send an email, call a webhook). Later, plugins as small Python packages registering new actions.
- **How it might work**: Emit events from the service layer into an `Event` table (also giving an audit log). A worker (APScheduler now, a queue such as RQ later) runs matching recipes. `JobRun`-style history per recipe run. Outbound signed webhooks let others subscribe.
- **Risks**: Misconfigured recipes spamming members (the Manual Refresh page already flags Slack-sending tasks in red, so carry that idea over: dry-run mode, per-recipe rate limits). Plugin code is a security surface, so start with configuration only.
- **Impact 3 / Effort 3**

#### 24. Single sign-on and Movement identity
- **Problem**: Members manage another password (now 16+ characters). Many already have IFRC or National Society accounts.
- **Idea**: Sign in with the IFRC identity provider (Azure AD / Entra), GO login or GitHub, with the local password kept as a fallback for volunteers without a Movement account. This links the member to their Molnix and GO records automatically.
- **How it might work**: Authlib is already in the requirements. OIDC with account linking by verified email.
- **Risks**: Dependency on IFRC IT approval. Account-linking mistakes could merge two people, so require confirmation.
- **Impact 3 / Effort 2**

#### 25. Provenance and versioning for products
- **Problem**: Products get updated (sitrep v1, v2, v3) and uploaded as separate records, or overwritten. It's unclear which is current, and what data it used.
- **Idea**: Product series with versions, a "latest" pointer, change notes, and a data-lineage panel (sources, processing script in GitHub, template used). An optional QR code on exported maps linking back to the Portal page with the latest version.
- **How it might work**: `ProductSeries` model, `Portfolio.series_id` and `version`. The lineage panel draws on tags (idea 2) and `derived_from` (idea 7). QR generation at approval.
- **Risks**: A QR code on a public map exposes the Portal URL, so it should link to the public page only, or a members-only page with a login.
- **Impact 3 / Effort 2**

#### 26. Personal portfolio export and member CV
- **Problem**: Members, many of them volunteers, want to show their humanitarian IM work to employers and their National Society.
- **Idea**: One-click export of a member's public products, assignments, skills and badges as a PDF CV or a shareable public page, and as a verifiable credential (Open Badges 3.0) for badges.
- **How it might work**: A template over existing profile data. Open Badges signing with a Portal key.
- **Risks**: Must not include members-only products or emergency details that are sensitive. The member controls what's included.
- **Impact 2 / Effort 1**

---

## Wild ideas (probably too ambitious, worth discussing)

1. **SIMS Copilot as a team member.** An agent that joins a new emergency's Slack channel, watches GO, ReliefWeb and HDX for new data about the affected area, drafts a first situational map from templates in the first hour (population exposure from WorldPop and the hazard footprint), and posts it for a human to check and publish. The goal is to bring time to first product (north star 1) under one hour. The risk is that unreviewed automated maps reach decision-makers, so it would need a hard human-approval gate.
2. **Anticipatory mode.** Connect to forecast-based triggers (IFRC Forecast-based Action, GloFAS flood forecasts, cyclone tracks from GDACS) so the Portal opens a "watch" emergency *before* impact, pre-stages the starter kit (idea 8) and runs a soft availability check with members in suitable time zones. This would shift SIMS from response to anticipation.
3. **Federated SIMS.** Package the Portal so other IM networks (MapAction, Standby Task Force, NetHope, National Society IM teams) can run their own instance and share a common product index and a surge-capacity exchange through ActivityPub-style federation. SIMS becomes the reference implementation for humanitarian IM rosters.
4. **Digital twin of the response.** One map-first page per emergency joining every product, request and dataset in space and time ("show me everything about Sofala province from day 3 to day 10"), with a time slider. Products become map layers instead of PDFs.
5. **Product reuse market.** Any product or template can be "requested for adaptation" by another response, the original author is credited when it's reused, and the network tracks the downstream reach of each piece of work (how many responses, countries, decisions). That would give volunteers a visible measure of impact, the reward they value most.
6. **Simulation exercises in the Portal.** Run regular "SIMEX" drills on a sandbox copy with a scripted fake emergency, injected field requests and timed objectives. This trains new members, tests the ops room and keeps skills sharp between real responses.
7. **Voice and WhatsApp interface for the field.** A field delegate sends a voice note ("We need a map of health facilities in the three districts north of the river, by tomorrow"). It's transcribed, translated and turned into a structured `Request` in the ops room. This brings SIMS to people who will never log in to a Portal.
8. **Impact tracing.** Ask requesters a single follow-up question one week after delivery ("Did this product change a decision? Which one?") and build up an evidence base of what IM support actually achieves. This is the strongest possible case for funding the network.

---

## Top 5 picks

| Rank | Idea | Impact / Effort | Why |
|---|---|---|---|
| 1 | **Ask SIMS + auto-tagging (ideas 1 and 2)** | 5/3 + 4/2 | Turns years of products, learnings and reviews into something people can find. Tagging comes first (cheap and immediately useful for filtering), and search builds on it. It moves reuse (north star 2) and speed to first product (north star 1). The stack already has Postgres, so `pgvector` adds no new infrastructure. |
| 2 | **Template and asset library with `derived_from` (idea 7)** | 5/2 | The cheapest way to make the next response faster, and the `derived_from` link is what makes reuse *measurable*. It also gives working groups a concrete job. Low AI dependency, so it ships even if the provider sign-off for AI is slow. |
| 3 | **Operations room with requests (ideas 13 and 14)** | 5/4 | Introduces the one missing core object, the `Request`, which unlocks time-to-delivery metrics, field intake, the after-action pack and fair staffing. It's the step that turns the Portal from a record of the past into a tool used during the response. |
| 4 | **Smart staffing matcher with workload signals (ideas 5 and 17)** | 5/3 + 4/2 | Directly saves coordinator hours (north star 3) and, by design, spreads work beyond the usual few (north star 4). Building the wellbeing guardrails into the matcher from day one is both the right thing to do and the way to earn members' trust in it. |
| 5 | **Emergency starter kit (idea 8)** | 5/3 | Pulls 1, 2 and 7 together at the moment that matters most, the first hours. It automates the setup coordinators do by hand today using integrations the Portal already has (GO, Slack, GitHub, Dropbox, checklists). It makes a good demo for the 2.0 story. |

Honourable mentions: the **learning synthesiser** (idea 4), a quick win that closes the loop on learnings, and **multilingual EN/FR/ES/AR** (idea 22), which matters a great deal for the network's reach but needs volunteer translators and the design work for right-to-left layouts before it's realistic.

### Suggested sequencing

1. **Foundations** (the ideas depend on them): a tag vocabulary, `derived_from`, the `Request` model, an event table, and a data protection review of the AI provider.
2. **Quick wins**: auto-tagging with backfill, the asset library, the learning synthesiser, the better badges.
3. **Flagships**: Ask SIMS, the ops room, the staffing matcher with workload signals.
4. **Reach**: the starter kit, the public knowledge hub, multilingual, open data.
