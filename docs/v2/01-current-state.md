# SIMS Portal: current state (baseline for 2.0)

This is a map of the portal as it is today, written as the shared baseline for the 2.0 redesign. The design, frontend, workflow, integration and big-idea documents all build on it.

- **Source:** code on branch `v2/ideation` (head `d6cf8c6a`, December 2026). App code is in `flask_app/SIMS_Portal`. All paths below are relative to that folder unless they start with `flask_app/` or the repo root.
- **Scale:** about 9,600 lines of Python across 15 blueprints, 85 Jinja templates (about 13,300 lines), one 892-line `static/css/main.css` and one 340-line `static/js/scripts.js`.
- **Screenshots:** `flask_app/ui-snapshots/` (`00-baseline` through `10-final`).
- **Personal data:** none. Names in the screenshots are seeded demo data.

---

## 1. What the portal is for

SIMS (Surge Information Management Support) is a remote roster of Red Cross Red Crescent information-management specialists who support IFRC emergency operations. The portal does two jobs:

1. **A public shop window:** what SIMS is, who its members are, a public portfolio of maps and infographics, response stories, an acronym glossary and guides.
2. **A members' back office:**
   - Track each emergency SIMS is activated for, and who is assigned to it.
   - Collect members' weekly availability.
   - Store the products members make.
   - Hand out badges and role-profile tiers.
   - Collect post-assignment "learnings" and operational reviews.
   - Push surge alerts from IFRC GO into Slack.

Slack is the real communication channel. The portal sends Slack DMs and channel posts at almost every step, and Slack IDs are the identity anchor: password reset happens over Slack, and registration is validated against the Slack workspace.

## 2. Users and roles

The code has no role table. Permissions come from a mix of `User.is_admin` (a boolean), `User.status` (a string) and per-emergency assignments with `role == 'SIMS Remote Coordinator'`, checked by `check_sims_co()` in `main/utils.py:214`. Every route does its own checks, usually inline as `if current_user.is_admin == 1 or check_sims_co(...)`.

| Role | How it is determined | What they can do |
|---|---|---|
| **Anonymous visitor** | not logged in | Landing page (`/`); `/about` with the response-history and member maps. Public portfolio (`/portfolio`, approved and external products only), product view and download for public products. Public member directory (`/members`, `/members/inactive`) and non-private profiles (`/profile/view/<id>`). Role profiles (`/role_profile/<type>`), badges gallery (`/badges`), stories (`/story/<emergency_id>`), acronyms (browse, search, view), documentation list, privacy, portal admins, "how to find your Slack ID". Can register. Also gets the JSON APIs, **including `/api/users`** (see pain points). |
| **Pending member** | `status='Pending'` after registering | Can log in and use everything a member can: no status check at login (`users/routes.py:180-208`). Only `profile.html:162` shows a "pending approval" banner. |
| **Member** | `status='Active'` (an Inactive member is set back to Active when they log in) | Dashboard, all emergencies, emergency pages, members table, NS pages, full portfolio including members-only products, documentation. Own profile: edit, location, Slack photo. Report availability, view own assignments, upload products to own assignment, write a learning for own assignment, tag self as product collaborator, submit acronyms (auto-approved), add documentation links. In practice also: create emergencies and assignments, and edit **any** emergency or assignment (no checks; see §7). |
| **SIMS Remote Coordinator (SIMS Co)** | has an Assignment with `role='SIMS Remote Coordinator'` on that emergency (any status, any dates) | On that emergency: create assignments (`/assignment/new/<dis_id>`), approve or reject products for public release (`/portfolio/review/<dis_id>`), write and edit the response story, log operational reviews, assign badges to the members deployed there, upload products for supporters, refresh GitHub issues, tick sub-tasks on assigned checklists. Gets a Slack DM when a product needs review (only the coordinator with the latest end date). |
| **Regional IM focal point** | row in `regional_focal_point` (one per region) | No extra permissions. Shown on the dashboard and @-mentioned in surge-alert Slack posts. |
| **Admin** | `User.is_admin = True` | Everything above, for every emergency. Close out or delete emergencies, approve members, delete users, assign profiles and tiers, assign or upload badges, manage skills, approve acronyms, process reviews, manage checklist templates, send Slack DMs, view logs, run jobs by hand (`/manual_refresh`), see scheduled-job history, upload archive products with no author, and use the Flask-Admin CRUD backend at `/admin` (`admin.py`) for 11 models. |
| **Bots / system** | user id 0 or 63 ("Clara Barton") | Hard-coded user ids. Auto-badges are written with `assigner_id=0`. Acronyms submitted by members are stamped `approved_by=63` (`acronym/routes.py:277`). Some logs are written as user 0 or 63 (`users/routes.py:162, 666`). |

## 3. Feature inventory by blueprint

### 3.1 Data model at a glance

```
NationalSociety (ns_go_id = GO country/NS id)
   ├─< User (ns_id) ──< Assignment >── Emergency >── EmergencyType (by GO id)
   │     │                 │  └─1 Learning                │
   │     │                 └─< Portfolio (product) >──────┤  (Portfolio.emergency_id, creator_id, assignment_id)
   │     ├─<> Skill (user_skill)                          ├─< Availability (user_id, emergency_id, "YYYY-W", dates string)
   │     ├─<> Language (user_language)                    ├─< Review (operational review items)
   │     ├─<> Profile (user_profile + tier 1-4)           ├─< Story (one per emergency in practice)
   │     ├─<> Badge (user_badge + assigner, justification)├─< AssignmentChecklist ─< AssignmentSubTask
   │     └─<> WorkingGroup (unused)                       └── github_repo ─ Task (GitHub issues, keyed by repo string)
   ├─< Acronym (associated_ns, added_by, approved_by)
Documentation (author_id, optional portfolio_id)   Checklist ─< SubTask (templates)
Alert (GO surge alerts, no FKs)   Region ─< RegionalFocalPoint >─ User   Log   JobRun
```

Things to know about the model (`models.py`):

- **Foreign keys use GO ids, not primary keys, in places.**
  - `Emergency.emergency_location_id` holds `NationalSociety.ns_go_id`, with no FK (line 357).
  - `Emergency.emergency_type_id` has an FK to `emergencytype.id`, but the code stores and joins on `emergency_type_go_id` (`emergencies/routes.py:50, 189`). The `/api/emergencies` join uses `.id` instead (`emergencies/routes.py:540`).
  - `User.ns_id` and `Acronym.associated_ns` reference `ns_go_id`.
- **Statuses are free strings.**
  - Emergency: `Active`, `Closed`, `Removed`.
  - Assignment: `Active`, `Removed`.
  - Portfolio: `Personal`, `Pending Approval`, `Approved`, `Removed`.
  - User: `Pending`, `Active`, `Inactive`, `Removed`.
  - Review: `Open`, `Processed`, `Dropped`.
  - Every delete is a soft delete that sets `Removed`.
- **Lists are stored as strings.**
  - `Portfolio.collaborator_ids` is comma-separated user ids (line 421).
  - `Availability.dates` is a Python list `repr` such as `"['Monday, March 3', ...]"`, parsed back with `ast.literal_eval` (`availability/routes.py:40`).
  - `Alert.sectors` and `Alert.role_tags` are comma-joined.
- **Dead or legacy columns:**
  - `User`: `roles`, `birthday`, `molnix_id` (on the form, never used).
  - The `User.languages` String column is shadowed by a relationship of the same name (lines 215 and 237).
  - `Emergency`: `trello_url`, `emergency_review_id`.
  - `Portfolio.km_article_id`.
  - `Assignment.availability` (the old availability store, read only by the unused `aggregate_availability()` in `assignments/utils.py:7`).
  - The whole `WorkingGroup` model and its `user_workinggroup` table.

### 3.2 Blueprints, routes and models

`[A]` = admin only, `[C]` = SIMS Co or admin, `[M]` = any logged-in member, `[P]` = public.

#### main (`main/routes.py`, `main/utils.py`, `main/map_data.py`)

| Route | Access | What it does | Models |
|---|---|---|---|
| `/` | P | Landing page: typed.js hero, value props, carousel of the latest 3 stories | Story, Emergency |
| `/about` | P | History of the network, stats, D3 response-history map and member-location map (from cached JSON at `/data/response_history.json` and `/data/member_locations.json`) | Emergency, User |
| `/dashboard` | M | Stat tiles (active responses, supporters, open IM alerts); D3 map of active emergencies (`/get_active_emergencies`); DataTables of active responses and active deployments; regional IM focal points. Second tab: open surge alerts from the last 90 days, with an IM-only toggle. Admins see a pending-members alert. | Emergency, Assignment, Alert, RegionalFocalPoint |
| `/national_societies/<ns_id>` | M | Members from one National Society, with profile tiers (NS dropdown in the nav, built by a context processor on every request) | NationalSociety, User, Profile |
| `/role_profile/<type>` | P | Six long static pages (Geo, InfoDes, WebViz, MobData, DataTrans, SimsCo) listing members by tier 1-4 | Profile, user_profile |
| `/resources`, `/resources/slack/channels` | P / M | Static resources page; live list of public Slack channels | Slack API |
| `/portal_admins`, `/privacy`, `/get_slack_id` | P | Static or info pages | User |
| `/uploads/<path>` | P | Streams any object from the S3 bucket `sims-portal-uploads` (avatars, badges, cover images, story headers) | S3 |
| `/users/<id>` | M | JSON `{id, fullname}` | User |
| `/health` | P | Health check (`__init__.py:85`) | - |

#### users (`users/routes.py`, `users/utils.py`, `users/forms.py`)

| Route | Access | What it does |
|---|---|---|
| `/register` | P | Name, email, NS, Slack ID, password. Slack ID checked against the workspace member list. Rate-limited. Creates a `Pending` user. |
| `/login`, `/logout` | P | bcrypt login with Flask-Limiter. An Inactive member becomes Active when they log in. A non-compliant password (under 16 characters) is sent to `/change_password`. |
| `/reset_password`, `/reset_password/<token>` | P | Reset by **Slack ID**: the token link is sent as a Slack DM (`users/utils.py:65`). |
| `/change_password`, `/change_password/skip` | M | Password-length upgrade flow, with a deadline config (`password_policy.py`). |
| `/profile`, `/profile/view/<id>` | M / P | Own profile and someone else's profile. Two near-duplicate route bodies (`users/routes.py:221-322`): bio, NS, skills, languages, role-profile icons, 4 badges, 3 products, assignment history. |
| `/profile_edit`, `/profile_edit/<id>` | M / A | Edit profile (photo resized and sent to S3; skills and languages as multi-selects). Setting a GitHub username sends a GitHub org invite. The admin version adds skills and languages but never removes them. |
| `/save_work_location/<id>` then `/confirm_work_location/<id>` | M (self) | PositionStack geocode, then a Google Maps embed to confirm, then coordinates, timezone and label saved for the member map. |
| `/user/save_slack_photo/<id>` | M (self) | Copies the Slack avatar to S3. |
| `/badges_more/<id>`, `/support_profiles/<id>` | M | All of a member's badges and profiles. |
| `/members`, `/members/inactive` | P | Paginated card grid (24 per page) of public profiles. |
| `/members/all` | M | DataTable of every active member with languages, skills and profiles (`?show=all` adds inactive members). |
| `/user/approve/<id>`, `/user/delete/<id>` | A (delete: self or admin) | Approve sets Active and sends a Slack DM; delete is a soft delete. |
| `/api/users` | **P** | JSON of all users (see §7). |

Models: User, NationalSociety, Skill, Language, Profile, Badge, Assignment, Portfolio, Log.

#### emergencies (`emergencies/routes.py`, `emergencies/utils.py`)

| Route | Access | What it does |
|---|---|---|
| `/emergencies/all` | M | DataTable of every non-removed emergency. |
| `/emergency/new` | M | Form with name, country, type, GLIDE, GO id, activation details, Slack channel, Dropbox URL and GitHub repo. The page also shows the 11 latest GO events (id and name) **for the user to copy by hand**. If no Slack channel is given, it creates the public channel `YYYY_iso3_type` and shows a modal. |
| `/emergency/<id>` | M | The central hub, a 362-line view function (`emergencies/routes.py:97-362`) and an 849-line template. Sections are below this table. |
| `/emergency/edit/<id>` | M (**no check**) | Edit every field. |
| `/emergency/gantt/<id>` | M | Chart.js Gantt of SIMS Co assignments. |
| `/emergency/closeout/<id>`, `/emergency/delete/<id>` | A | Close out (status `Closed`, then Slack DM learning requests to remote supporters) or soft-delete. |
| `/emergency/refresh_github/<id>` | C | Syncs GitHub issues for the repo. |
| `/emergency/manage_checklist/update/task/...` and `.../subtask/...` | M (task, **no check**) / C (sub-task) | Tick checklist items. |
| `/api/emergencies` | P | JSON with `status`, `emergency_id` (GO id) and `iso3` filters. Documented in `apiary.apib`. |

Sections of the emergency page `/emergency/<id>`:

- **Left column:**
  - Header card with an "Active Response" toggle.
  - Quick action for your own remote assignment.
  - Availability planning (report this or next week).
  - Coordinator actions (new assignment, review products, story, badges, ops review).
  - Record management (edit, closeout, delete, view on GO).
  - Response tools: Slack, Dropbox and GitHub icons, lit when linked.
  - Checklist with sub-tasks.
  - Country card with GO, ReliefWeb and HDX links.
- **Right column:**
  - Overview tab: activation details; remote coordinators, field deployments and remote supporters tables; latest 3 products; members available this week and next week; GitHub tasks.
  - Learning tab: radar or bar chart of learning averages for this emergency against all emergencies.
  - Assignment Reviews and Operational Reviews.

#### assignments (`assignments/routes.py`)

| Route | Access | What it does |
|---|---|---|
| `/assignment/new` | M (**no check**) | Generic form: pick a member, emergency, role, dates. |
| `/assignment/new/<dis_id>` | C | Same, from the emergency page. Stops duplicate Remote IM Support assignments. Non-remote roles need an end date. Sends the member a Slack DM. |
| `/assignment/<id>` | M | Assignment page: details, products, links to upload, availability and learning. |
| `/assignment/edit/<id>` | M (**no check**) | Edit role, dates, details, hours. |
| `/assignment/delete/<id>` | self or A | Soft delete. |

Roles are a hard-coded list (`assignments/forms.py:9`): Remote IM Support, SIMS Remote Coordinator, Information Management Coordinator, Information Analyst, Primary Data Collection Officer, Mapping and Visualization Officer.

#### availability (`availability/routes.py`, `availability/utils.py`)

| Route | Access | What it does |
|---|---|---|
| `/availability/report/<dis_id>`, `/availability/report/next_week/<dis_id>` | M | Checkbox list of the remaining days this week, or next week's days. Stored as one `Availability` row per user, emergency and ISO week (it replaces any earlier row). |
| `/availability/result/<dis_id>`, `/availability/result/next_week/<dis_id>` | M | A second, parallel POST path for the same thing that also sends a confirmation Slack DM. |
| `/availability/view/<user_id>/<emergency_id>` | M | FullCalendar view of one member's days. |

There is no route that shows "who is available across all emergencies". The emergency page shows the current and next week for that emergency only.

#### portfolios (`portfolios/routes.py`, `portfolios/utils.py`)

| Route | Access | What it does |
|---|---|---|
| `/portfolio`, `/portfolio/filter/<type>` | P | Paginated (18 per page) cards of approved and external products. |
| `/all_products`, `/portfolio_private/filter/<type>` | M | DataTable of every non-removed product. |
| `/portfolio/new_from_assignment/<a>/<u>/<e>` | self, C or A | Upload: title, description, type (9), format (33 options), file, optional cover, "Share Publicly". The file is saved to local disk **and** Dropbox (with a shared link); the cover is resized and sent to S3. Status is `Personal`, or `Pending Approval` if public sharing was asked for. Slack DMs go to the creator and to the SIMS Co with the latest end date. |
| `/portfolio/new_for_emergency/<e>` | A | Archive upload with no author; approved on upload. |
| `/portfolio/view/<id>`, `/portfolio/download/<id>` | P if public, else M | Product page; file download from **local disk**. |
| `/portfolio/review/<dis_id>`, `/portfolio/approve/<p>/<d>`, `/portfolio/reject/<p>/<d>` | C | Review queue. Approve sets `Approved`; reject sends it back to `Personal` with no message to the creator (there is an `approver_message` column, but nothing writes to it). |
| `/portfolio/add_supporter/<id>`, `/portfolio/remove_supporter/<id>` | M | Add or remove *yourself* as a collaborator. |
| `/portfolio/emergency_more/<id>`, `/portfolio/profile_more/<id>` | M | All products for an emergency, or for a member. |
| `/documentation`, `/add_documentation`, `/portfolio/connect_documentation/<id>` | P / M / M | List of guides that link to the external learning site (`learn-sims.org`), and forms to add them. |
| `/api/portfolio?emergency_id=<GO id>` | P | Approved products for a GO emergency. |

Visibility rules live in `portfolios/utils.py:167-221` (`can_view_product`, `product_visibility_label`). They are the most recently cleaned-up part of the code (#223, #224).

#### stories (`stories/routes.py`)

- `/story/<emergency_id>` (P): a public markdown story with a header image on S3.
- `/story/create`, `/story/edit` (C), `/story/delete` (A): create, edit and delete it.
- A story is keyed by emergency, so there is one per emergency in practice.

#### learnings (`learnings/routes.py`, `learnings/utils.py`)

- `/learning/assignment/new/<user_id>/<assignment_id>` (self or A): a one-time survey per assignment. It has an overall score from 1 to 5 with an explanation, and seven Likert items.
- Members are asked for it only by a Slack DM sent at closeout (`learnings/utils.py:6`), and only those with Remote IM Support assignments.
- The results are shown as aggregates on the emergency page's Learning tab.

#### reviews (`reviews/routes.py`)

- Operational review items per emergency: category, type, title, description, recommendation and status.
- Created by the SIMS Co (`/operation_review/new/<dis_id>`).
- Processed (governance follow-up added) by admins (`/operation_review/process/<id>`, `/admin/process_reviews`).
- Dropped via `/operation_review/drop/<id>`.

#### badges (`badges/routes.py`, `main/utils.py` auto-assigners)

- `/badges` (P): gallery with how many members hold each badge, plus a "limited edition" section.
- `/badges/create` (A): create a badge.
- `/badge_assignment_simsco/<dis_id>` (C): a SIMS Co assigns badges, with a justification, to members deployed on their emergency.
- Admins assign any badge at `/admin/assign_badge` and upload images at `/admin/upload_badges`.
- About 11 badges are awarded automatically every day (§5).

#### acronym (`acronym/routes.py`)

- Trilingual glossary (EN, ES, FR fields), linkable to a National Society.
- `/acronyms` (paginated), `/acronyms/search`, `/acronyms/api/search` (JSON), `/view_acronym/<id>`.
- Member submissions (`/submit_acronym/member`) are auto-approved as user 63. Anonymous submission was removed, but `Acronym.anonymous_submitter_*` columns remain.
- Admins approve, edit or delete; the submitter can edit their own.

#### checklists (`checklists/routes.py`, all admin via `before_request`)

- Admins maintain template `Checklist` items with `SubTask`s, attach them to emergencies (`AssignmentChecklist`, `AssignmentSubTask`) and tick, untick or back-date them.
- Shown and ticked on the emergency page. A coordinator can tick sub-tasks.

#### portal_admin (`portal_admin/routes.py`)

Left-nav admin area (`templates/partials/admin_nav.html`):

- Manage Profiles (assign profile and tier)
- Assign Badges
- Upload Badges
- Approve Members
- Open Reviews
- Skills List
- Process Acronyms
- Focal Points
- Activity Logs (the last 1,000 `Log` rows)
- Slack Message (DM any member)
- Checklists
- Manual Refresh (16 jobs listed with descriptions and a "sends Slack" flag; `portal_admin/routes.py:119-224`)
- Scheduled Jobs (next run and last 50 `JobRun`s; `portal_admin/routes.py:260`)
- Admin Backend (Flask-Admin at `/admin`, Bootstrap 4 theme)

#### alerts, tasks, errors

- **alerts** (`alerts/utils.py`, 937 lines; the blueprint file is 6 lines with no routes): syncs surge alerts from GO and posts them to Slack.
- **tasks** (`tasks/utils.py`): syncs GitHub issues into the `Task` table.
- **errors** (`errors/handlers.py`): templates for 403, 404, 413, 429 and 500. The 403 page lists the admins, and every route passes `list_of_admins` itself, which is copy-pasted about 40 times.

## 4. End-to-end journeys as they work today

### 4.1 Joining

1. Find your Slack member ID (`/get_slack_id`), then register at `/register`. The Slack ID is validated live against the workspace. The user is created as `Pending`.
2. No one is told automatically. Admins see a banner on `/dashboard` and the list at `/admin/approve_members`.
3. An admin clicks approve (`/user/approve/<id>`). Status becomes `Active` and the member gets a Slack DM ("you now have full access").
4. The member fills in their profile at `/profile_edit` and their location at `/save_work_location`, and optionally copies their Slack photo.
5. Admins later assign role profiles and tiers by hand (`/admin/manage_profiles`).
6. Badges accrue automatically.

### 4.2 An emergency is activated

1. The activation decision happens **outside the portal** (Slack, email, GO).
2. Any member (in practice an admin or coordinator) opens `/emergency/new`.
3. They look up the GO id in the "latest GO emergencies" table on the same page and type it in. They pick the country and type from dropdowns, type the GLIDE number, and paste the Dropbox URL and GitHub repo name.
4. On save, the portal creates the Slack channel `YYYY_iso3_type` if none was given, logs the action and clears the response-history map cache.
5. They land on `/emergency/<id>`, which shows a modal if a Slack channel was created.
6. An admin optionally attaches checklist templates (`/admin/manage_checklist`, "assign to emergency").

### 4.3 Staffing the response

1. The SIMS Co is assigned. Someone uses `/assignment/new` or `/assignment/new/<id>` to create a "SIMS Remote Coordinator" assignment with dates. That assignment *is* the coordinator permission.
2. Members say they can help **in Slack**. The portal's own "Request Availability Updates" job posts a request to each active emergency's channel, but only when an admin runs it from `/manual_refresh`; it is not scheduled.
3. Members report availability. From the emergency page or their assignment page, they open `/availability/report/<id>` (or `/next_week/`), tick days and submit. Then `/availability/view/<user>/<emergency>` shows a calendar.
4. The SIMS Co reads availability on the emergency page ("Members Available This Week" and the next-week table, plus a bar chart by day).
5. The SIMS Co creates a "Remote IM Support" assignment for each supporter at `/assignment/new/<id>`. Each member gets a Slack DM with a link back to the assignment.
6. Tasks themselves are managed in **GitHub issues** (synced twice a day or on demand onto the emergency page) and in Slack. The portal does not create or assign tasks.

### 4.4 Producing and publishing products

1. From `/assignment/<id>`, the supporter (or the SIMS Co for them) opens `/portfolio/new_from_assignment/...` and uploads the file, cover, type, format and description, with "Share Publicly" ticked or not.
2. The file goes to local disk and to Dropbox under `/SIMS Portal/Portfolio/`; the cover goes to S3. Slack DMs go to the creator and to one SIMS Co.
3. The SIMS Co opens `/portfolio/review/<dis_id>` (linked from the DM, and from the pending count on the emergency page) and clicks Approve or Reject. The creator is not told the outcome.
4. Approved and external products appear on `/portfolio`, on the emergency's product list, on the creator's profile and in `/api/portfolio` (used by GO to show SIMS products).
5. Other members can tag themselves as collaborators from the product page.

### 4.5 Closing out, learning and recognition

1. An admin clicks Closeout on the emergency page (a modal, then a POST to `/emergency/closeout/<id>`). Status becomes `Closed`.
2. `request_learnings()` DMs each Remote IM Support member a link to `/learning/assignment/new/<user>/<assignment>`.
3. Supporters fill in the learning survey once per assignment. The aggregates show on the emergency's Learning tab.
4. The SIMS Co writes the public story at `/story/create/<id>`. It appears in the home-page carousel.
5. The SIMS Co logs operational review items at `/operation_review/new/<id>`. Admins process them at `/admin/process_reviews` by adding a governance follow-up.
6. The SIMS Co awards badges to their team at `/badge_assignment_simsco/<id>`. Automatic badges are added by the daily job.
7. Assignments are never "ended" explicitly. Their status stays `Active`, and "active" lists filter on `end_date > today` (`main/routes.py:96-98`). Remote IM Support assignments often have no end date.

### 4.6 Surge alerts (automated)

1. Every three hours, `run_surge_alert_refresh` pulls the 50 newest GO surge alerts, upserts `Alert` rows and re-checks the ones still open.
2. A new alert tagged with the "Information Management" sector is posted to the Slack availability channel, with the role, rotation, language, modality, GO and RRMS links, and an @-mention of the regional focal point.
3. Members see open alerts on the dashboard's Open Alerts tab.
4. Members apply in RRMS (Molnix). The portal does not track who applied or who was deployed. Field deployments are entered later by hand as assignments.

### 4.7 Staying active

1. Thursdays: Slack DM to members whose last "logged in" log entry is over six months old.
2. Tuesdays: those past 194 days are set to `Inactive` and sent a DM.
3. Logging in sets them back to `Active`.

## 5. External systems and scheduled jobs

### 5.1 Integrations

| System | How it is used | Code |
|---|---|---|
| **IFRC GO API** (`goadmin.ifrc.org/api/v2`) | `surge_alert/` list and detail for the alert sync (with retries and backoff); `event/` for the "latest emergencies" table on the new-emergency form (unauthenticated `requests.get`, no timeout). Links out to GO emergency and country pages. Read-only; nothing is written back to GO. | `alerts/utils.py:293, 494-937`; `models.py` `Emergency.get_latest_go_emergencies` |
| **GO consuming the portal** | `/api/portfolio?emergency_id=<GO id>` and `/api/emergencies` are public JSON, documented on Apiary (`apiary.apib`). | `portfolios/routes.py:526`, `emergencies/routes.py:511` |
| **Molnix / RRMS** | No direct integration. Molnix fields (`molnix_id`, `molnix_tags`, `molnix_status`) arrive through GO surge alerts, and Slack posts link to `rrms.ifrc.org/positions/show/<molnix_id>`. `User.molnix_id` is on the profile form but never used. | `alerts/utils.py:130-210` |
| **Slack** (bot token `SIMS_PORTAL_SLACK_BOT`) | DMs: assignment created, availability saved, product uploaded or awaiting review, member approved, learning request, inactivity warnings, password-reset link, admin free-text DM. Channel posts: surge alerts (channel `CDUMNN3J8`), admin/error notices (`C046A8T9ZJB`, which also gets non-error notices such as "new documentation added"). Creates a response channel. Lists channels; validates Slack IDs at registration; fetches avatars. Mix of `slack_sdk.WebClient` and raw `requests.post`. | `users/utils.py:91-335, 395-560`; `main/utils.py:12, 150`; `emergencies/utils.py:11`; `availability/utils.py:7` |
| **Dropbox** | Product files are uploaded to `/SIMS Portal/Portfolio/<type>-user<id>-<hex>.<ext>` and a shared link is stored in `Portfolio.dropbox_file`. Refresh-token auth. Each emergency also has a Dropbox URL, used as a link only. | `portfolios/utils.py:14-69` |
| **AWS S3** (`sims-portal-uploads`) | Avatars, badge images, product cover images, story headers. All are served through the app's `/uploads/<path>` proxy. Hosting is ECS Fargate plus RDS Postgres 14 in us-east-2 (`DEPLOYING.md`). | `users/utils.py:18`, `main/utils.py:245`, `portfolios/utils.py:71`, `stories/utils.py:8`, `main/routes.py:225` |
| **GitHub** | (a) Invites a member to the SIMS org when they set a GitHub username. (b) Syncs issues of each emergency's `github_repo` into `Task` (adds, updates and deletes issues no longer on GitHub; assignees matched to members by GitHub username). | `users/utils.py:556`, `tasks/utils.py` |
| **PositionStack** | Geocodes a member's typed location. | `users/utils.py:337` |
| **Google Maps Embed** | Confirms the location on `/save_work_location`. | `users/routes.py:559` |
| **Google Analytics (gtag)** | On every page. | `templates/layout.html:15-27` |
| **Better Stack** | Uptime heartbeats after the surge and badge jobs; "Site Status" link in the footer. | `scheduler.py`, `main/utils.py:129` |
| **reCAPTCHA** | Keys are configured (`config.py:71-72`) and allowed in the CSP, but **no form uses it any more** (dead config). | - |
| **learn-sims.org** (WordPress) | External guides site. `Documentation` rows are hand-entered links to it. | `portfolios/routes.py:455-525` |
| **ReliefWeb, HDX** | Outbound country links on the emergency page. | `templates/emergency.html` |

### 5.2 Scheduled jobs (`scheduler.py`)

APScheduler runs only in production (`SCHEDULER_ENABLED`, otherwise `not DEBUG`), in one gunicorn worker per host chosen by a file lock. Each run is recorded in `JobRun` and shown at `/admin/scheduled_jobs`.

| Job id | When (America/New_York) | Does |
|---|---|---|
| `run_surge_alert_refresh` | 01, 04, 07, 10, 13, 16 h daily | Newest 50 GO alerts, repairs missing statuses, re-checks open alerts, posts new IM alerts to Slack, heartbeat |
| `run_auto_badge_assigners` | 17 h daily | 11 auto-badges: Maiden Voyage, Big Wig, Self Promoter, Polyglot, Autobiographer, Edward Tufte, World Traveler, Old Salt, Eratosthenes, Super Scholar, Teaching Moment. Jack of All Trades is manual only. |
| `run_set_user_inactive` (named that, but runs `alert_inactive_members`) | Thu 09 h | DM warnings at six months |
| `run_process_inactive_members` | Tue 09 h | Sets `Inactive` after 194 days and sends a DM |
| `run_github_issue_sync` | 06, 18 h | Syncs GitHub issues for every active emergency |

Manual-only jobs, on `/manual_refresh`:

- Full surge-alert backfill
- Request availability updates (Slack post to every active emergency)
- Bulk Slack-avatar update
- Each badge assigner on its own

## 6. Tech stack and frontend approach

- **Backend:**
  - Python 3.11, Flask 3.1, SQLAlchemy 2 / Flask-SQLAlchemy 3.1, Alembic via Flask-Migrate.
  - PostgreSQL. `README.md` still says SQLite, which is stale.
  - Flask-Login with bcrypt; Flask-WTF forms with CSRF; WTForms-SQLAlchemy `QuerySelectField` for dropdowns.
  - Flask-Limiter (in-memory per worker unless `RATELIMIT_STORAGE_URI` is set); Flask-Caching (`simple`, per process).
  - Flask-Admin 2 (Bootstrap 4 theme); Flask-APScheduler; Flask-Babel; gunicorn with 3 workers.
- **App structure:**
  - App factory in `__init__.py` with 15 blueprints.
  - Each feature folder has `routes.py`, `forms.py` and `utils.py`.
  - No service layer; queries are written inline in routes, often as raw SQL through `text()`.
  - Security headers and CSP in `security.py`.
- **Rendering:**
  - Server-rendered Jinja2 throughout. Every page `extends "layout.html"`.
  - Forms post and redirect, with `flash()` messages.
  - No SPA and no HTMX; a few JSON endpoints feed D3 maps.
  - Page-specific JS sits inline in templates (`emergency.html`, `dashboard.html`, `about.html`, `index.html`, `view_acronym.html` and others).
- **CSS:**
  - Bootstrap **5.3.3** and Bootstrap Icons 1.11.3 from jsDelivr.
  - One `static/css/main.css` with custom classes (`Montserrat`, `emergency-title`, `card-hover-primary`, etc.).
  - Fonts: Google Fonts Open Sans, Montserrat and Oswald.
  - Lots of inline `style=` attributes (14 in `emergency.html` alone) and inline SVG icons pasted into templates.
- **JS libraries** (CDN, pinned with SRI):
  - Loaded on every page: jQuery 3.7.1, Bootstrap bundle, DataTables 2.1.8 (Bootstrap 5 styling, with Buttons/HTML5 export and RowGroup).
  - Loaded per page through `templates/partials/assets.html` macros: D3 7.9 with topojson (world map from `static/data/world-110m.json`), Chart.js 3.9.1 with moment adapter, FullCalendar 6.1.15, and typed.js on the home page.
  - `static/js/scripts.js` holds global helpers: the random login background, tooltips and DataTables initialisation.
- **Maps:**
  - D3 choropleth and point maps (dashboard active emergencies, about-page response history and member locations).
  - Data comes from `main/map_data.py`, cached and invalidated on writes.
  - There is no Leaflet or Mapbox, although `mapbox` is in `requirements.txt`.
- **i18n:** Flask-Babel is initialised and an `es` catalogue exists, but there is no locale selector and only `index.html` wraps strings in `_()`. The UI is English-only in practice. Acronyms are the only trilingual content.
- **Unused requirements:** Flask-Mail, mapbox, pandas, numpy, Authlib, flask-talisman, func_timeout and iso3166 are not imported anywhere. The Dockerfile installs compilers and BLAS for numpy and pandas.
- **Tests:** 33 pytest modules in `flask_app/tests` (privacy, POST-only actions, scheduler, surge alerts, migrations, smoke tests and more) with a seed fixture. `flask_app/tools/ui_preview` generated the screenshots.

### 6.1 How it looks today (screenshots)

The snapshot folders record a visual-polish series. `00-baseline` matches the current templates; `10-final` is the latest polish pass, which adds a light/dark toggle (sun icon) and small typography and icon tweaks. The current `main.css` has no dark theme, so the dark variants in `10-final` come from that exploration branch.

- **Chrome:**
  - Red (`bg-danger`) top bar with the SIMS logo and "SIMS Portal".
  - Icon-only links on the right (admin, dashboard/map, profile, logout), with tooltips as the only labels.
  - A second dark-maroon bar with the National Societies dropdown, About, Emergencies, Members, Portfolio and Documentation.
  - Below `lg`, everything collapses into one off-canvas menu.
  - Footer in dark grey (#404040) with four link groups, and a licence strip.
- **Dashboard** (`dashboard--desktop--light.png`):
  - Page-title card with "Active Operations | Open Alerts" pill tabs.
  - Three black stat tiles with red labels.
  - A large black D3 world map with white countries and active countries in red.
  - Two long striped DataTables (Active SIMS Responses, Active Deployments) separated by thick red rules.
  - Regional IM Focal Point cards; in the baseline, a broken image for a member without a photo.
  - It is dense and table-heavy, with red used for nearly every link, so emphasis is lost.
- **Emergency page** (`emergency--desktop--light.png`):
  - Two columns. A black hero card with the name and an "Active Response" toggle; a stack of grey-bordered side cards (Availability Planning, Record Management, Response Tools with Slack, Dropbox and GitHub icons, and a country card with a large "KE" placeholder and GO, ReliefWeb and HDX links).
  - The main column has Overview and Learning tabs, activation details, coordinator, field and supporter tables ("Nothing to show here yet"), and product cards that use a generic giant ".pdf" icon.
  - Lots of vertical scrolling. Coordinator actions are mixed in with read-only content.
- **Home** (`home--phone--dark.png`): dark hero with a typed.js headline, a long single column of six value-prop blocks with red icons, and a "Latest Response Stories" carousel showing a "PLACEHOLDER" image. The phone layout is a very long scroll with the footer links stacked.
- **Overall:** Bootstrap-default components; Montserrat headings; heavy IFRC-style red (#dc3545-ish) on white or near-black. Tables are the main way content is shown. Product thumbnails are mostly format icons, not previews.

## 7. Pain points and rough edges

### 7.1 Security and privacy (fix regardless of 2.0)

| # | Issue | Where |
|---|---|---|
| S1 | **`/api/users` is public.** It returns every user's email, Slack ID, job title, location, timezone, admin flag and status, including private profiles and removed accounts. | `users/routes.py:806-830` |
| S2 | **Pending and removed users can log in.** Login checks only the password, so an unapproved registrant or a self-deleted account gets full member access. | `users/routes.py:180-208` |
| S3 | **Missing authorisation on writes:** any logged-in member can edit any emergency, create or edit any assignment, mark any emergency checklist task done, drop any operational review, or add documentation. | `emergencies/routes.py:385-427` (edit), `:364-383` (task); `assignments/routes.py:19-35, 106-131`; `reviews/routes.py:84-87`; `portfolios/routes.py:460` |
| S4 | **Admin queues are readable by any member:** `/admin/approve_members` (pending registrants' details), `/admin/process_reviews` and `/admin/process_acronyms` render without an admin check. | `portal_admin/routes.py:180-234` |
| S5 | `/uploads/<path>` streams any S3 key without authentication, including cover images of members-only products. | `main/routes.py:225-240` |
| S6 | Learnings are described to members as "not attributable", but each is stored against `assignment_id`, so it is one join away from the member. | `learnings/routes.py:46`, `models.py` Learning |

### 7.2 Broken or dead features

- `/portfolio/connect_documentation/<id>` crashes on submit: it reads `form.wp_id`, which the form doesn't have, and writes `wp_id`, which the model doesn't have (`portfolios/routes.py:514`).
- Closing out an emergency with no Remote IM Support assignments raises `IndexError` in `request_learnings()` (`learnings/utils.py:31`). The `Closed` status is already committed, but the user sees "Error closing emergency" (`emergencies/routes.py:470-483`).
- Removing the last collaborator sets `collaborator_ids` to `0`, which later parses as user id 0 (`portfolios/routes.py:439-443`, `:196-203`).
- Product download serves from local container disk (`portfolios/routes.py:211-219`, written at `portfolios/utils.py:48-50`). On Fargate that disk is wiped on every deploy, so downloads 404 for older products and only the Dropbox link works. Products end up in three stores (local, Dropbox, S3).
- Dead code and config:
  - reCAPTCHA keys (`config.py:71`); `UPLOAD_EXTENSIONS` is never enforced (`config.py:65`), so any file type is accepted.
  - `aggregate_availability()` (`assignments/utils.py:7`), `test_surge_alert()`, `audit_inactive_members()` (only used by itself).
  - The `WorkingGroup` model and table; `trello_url`, `emergency_review_id`, `km_article_id`, `roles`, `birthday`, `molnix_id`.
  - Anonymous-acronym columns.
  - `templates/search.html` (no route renders it).
  - Babel set up for one string.
- The "latest GO emergencies" table on `/emergency/new` is just a list to copy from. The GO id isn't used to prefill the name, country, type or GLIDE (`emergencies/routes.py:89-95`; `models.py` `get_latest_go_emergencies`, no timeout).

### 7.3 Data-model debt

- **Availability weeks don't line up:**
  - Saves use `f"{year}-{week}"` (`availability/routes.py:92, 128, 164`), but the emergency page looks up `f"{year}-{week:02d}"` (`emergencies/routes.py:241-243`). In ISO weeks 1-9 the "available this week" list is empty.
  - "Next week" is `week + 1` in the same year, which is wrong in the last week of the year (`availability/routes.py:31, 163`).
  - Dates are stored as strings without a year and re-dated with the current year (`availability/routes.py:50-53`).
  - The availability chart only counts members who have a role profile, because it inner-joins `user_profile` (`emergencies/utils.py`, `emergency_availability_chart_data`).
- Lists stored in strings (collaborators, availability dates); GO ids used as join keys without FKs; inconsistent joins on emergency type (`emergencies/routes.py:189` vs `:540`).
- Wrong join on `/emergencies/all`: `Assignment.id == Emergency.id` (`emergencies/routes.py:38`).
- "Last login" is inferred by matching `Log.message LIKE '%logged in%'` (`users/utils.py:625, 683`). There is no `last_login_at` column, so rewording that log line would mark everyone inactive.
- Badge ids are hard-coded in each auto-assigner (3, 22, 31, 18, 8, 6, 5, 25, ...), and the older ones build SQL with `.format()` (`main/utils.py:276-642`).
- User ids 0 and 63 and Slack channel ids are hard-coded (`users/utils.py:115, 145, 175, 205`; `main/utils.py:36`; `acronym/routes.py:277`).
- Production URLs are hard-coded instead of `ROOT_URL` (`portfolios/routes.py:134`, `learnings/utils.py:39`, `users/utils.py:648, 714`).
- Role names are magic strings repeated across queries (`emergencies/routes.py:111-171`, `assignments/forms.py:9`), and the two assignment forms order them differently.

### 7.4 Inconsistent patterns

- Permission checks are written by hand in every route, in four styles: `is_admin == 1`, `== True`, `is True`, and an `abort(403)` versus a rendered `errors/403.html` with `list_of_admins` that is copy-pasted about 40 times. Only `checklists` uses a `before_request` guard.
- `check_sims_co()` is re-implemented inline in `emergencies/routes.py:111-120`, `portfolios/routes.py:257-265, 280-286, 332-337` and `badges/routes.py:82`. A SIMS Co keeps their powers after their assignment ends or is removed, because none of these copies filters on status or dates.
- Two endpoints each save availability (`report*` and `result*`), and only one of them sends the Slack confirmation.
- Own and other-member profiles are two nearly identical 50-line routes (`users/routes.py:221-322`). Self edit and admin edit behave differently: admin edit can't remove skills, and self edit triggers a GitHub invite.
- Logging: `Log` rows with free-text `[INFO]`/`[Error]`/`[ERROR]` tags (with a DB trigger parsing the tag), `current_app.logger`, *and* Slack `send_error_message()`, which is also used for non-errors.
- Error handling with bare `except:` that swallows failures (`emergencies/routes.py:392-404, 481, 503`; `learnings/routes.py:49`).
- The view functions are very large and fire many queries per request:
  - `view_emergency` runs about 20 queries plus N+1 loops over checklist sub-tasks (`emergencies/routes.py:292-321`).
  - `get_full_portfolio` loads every product in the database to find one member's products (`portfolios/utils.py:116-164`).
  - `/about` loads every emergency (`main/routes.py:36`).
  - The NS dropdown query runs on every request (`__init__.py:104-106`).

### 7.5 Clunky flows and missing validation

- **Many hand-offs happen in Slack, not the portal.** Activation, availability requests (a manual job), who applied to a surge alert, task assignment (GitHub), and product feedback all happen in Slack or GitHub. The portal records results after the fact.
- No in-app notifications or inbox. Everything is a Slack DM, so a member without a Slack ID silently gets nothing.
- Product rejection gives the creator no message or reason. Only one SIMS Co is notified of a review. There is no queue across all emergencies for SIMS Cos and admins.
- Assignments never end: there is no "end assignment" action and no automatic close when the end date passes. Remote IM Support assignments can have no dates, so counts like "active supporters" are approximate (`main/routes.py:100-103` counts every non-removed assignment on active emergencies).
- Closing out is an admin-only, all-or-nothing click. Learnings are requested from Remote IM Support only, not from coordinators or field roles, with no reminder.
- Member approval is manual, and the only notice to admins is a dashboard banner.
- Profile tiers are assigned by hand from one admin form, with no evidence trail.
- Form validation:
  - Learning scores are `IntegerField`s with no 1-5 range (`learnings/forms.py`).
  - Assignment dates have no validators and no start-before-end check (`assignments/forms.py`).
  - The emergency GO id is not checked against GO.
  - Slack channel, Dropbox and GitHub fields are free text (a GitHub repo has to be typed as `owner/name`).
  - File type and size are not checked against the config (only `MAX_CONTENT_LENGTH`).
  - `/assignment/new` doesn't apply the duplicate and date rules that `/assignment/new/<id>` does.
- **Navigation:**
  - Top-bar actions are unlabelled icons.
  - Admin features live in two places: the custom `/admin/*` pages (Bootstrap 5) and Flask-Admin `/admin` (Bootstrap 4, a different look).
  - Public and member portfolios are different pages (cards vs DataTable) with different URLs.
  - Six role-profile pages are 470-894-line hand-written templates with copy that duplicates the external learning site.
- **Mobile:** a single off-canvas menu works, but DataTables-heavy pages (dashboard, members, emergencies, portfolio) scroll sideways, and the emergency page is very long on a phone.
- Accessibility work is in progress (`06-a11y`, `07-a11y` snapshots; axe reports in each snapshot folder). Icon-only nav, red-on-black contrast and placeholder images remain weak spots.

### 7.6 Manual work that could be automated

| Manual today | Could be |
|---|---|
| Copy the GO id, country, type and GLIDE into `/emergency/new` | Pick a GO event and prefill everything; link alerts to emergencies through `disaster_go_id` |
| Admin runs "Request Availability Updates" by hand | A weekly schedule per active emergency, with reminders to people who haven't answered |
| Deployments entered by hand after RRMS selection | Link to the surge alert or Molnix deployment; open an assignment from an alert |
| Approving members, with only a dashboard banner | Notify admins on registration; auto-approve with a verified Slack ID plus NS rules |
| Assignment end and emergency closeout | Auto-end on the end date; nudge coordinators to close out stale emergencies; ask everyone for learnings, with reminders |
| Telling a creator their product was approved or rejected | Notify them automatically, with a reason |
| Profile tiers assigned by admins | Suggest them from assignment and product history |
| Documentation links typed in from WordPress | Pull them from the learn-sims.org feed |
| Slack channel, Dropbox folder and GitHub repo set up separately | One "set up response workspace" step that creates and links all three |

---

## 8. Quick reference: page inventory

Anonymous visitors see 17 pages:

- `/`, `/about`, `/portfolio` (with type filter), `/portfolio/view/<id>`
- `/members`, `/members/inactive`, `/profile/view/<id>`, `/role_profile/<6 types>`
- `/badges`, `/story/<id>`, `/acronyms`, `/acronyms/search`, `/view_acronym/<id>`
- `/documentation`, `/resources`, `/portal_admins`, `/privacy`, `/get_slack_id`
- `/login`, `/register`, `/reset_password`

Members get about 40 more:

- Dashboard and lists: `/dashboard`, `/emergencies/all`, `/members/all`, `/national_societies/<id>`, `/all_products`, `/resources/slack/channels`
- Emergency: `/emergency/<id>` with its gantt, more-products, story, review and badge sub-pages
- Assignments and availability: assignment view and edit, availability report and view, learning form
- Products: upload and review
- Profile: own profile, edit, location, change password
- Acronyms: submit and edit

Admins get about 15 more: the `/admin/*` pages, `/manual_refresh`, `/admin/scheduled_jobs` and Flask-Admin at `/admin`.
