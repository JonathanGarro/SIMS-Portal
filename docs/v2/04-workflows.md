# SIMS Portal 2.0: Workflow Usability

Part 4 of the v2 ideation set. Scope: the main jobs people do in the Portal, where those jobs are manual, repetitive or confusing today, and what each one should look like in 2.0.

File references are relative to `flask_app/SIMS_Portal/` and point at the code as of 1.15.4 (Gallery Place, 2026-12-12).

---

## 0. Summary

Members, coordinators and admins do much of the Portal's bookkeeping by hand. Six patterns repeat across workflows:

1. **People type what the system already knows.** A product's format is picked from a 35-item list even though it is in the file extension. An emergency's name, country, type and GLIDE are typed in by hand while the GO event they came from sits in a table under the form. A Slack ID has to be dug out of Slack's UI to register.
2. **People make what the system could make.** Members are asked to make a cover screenshot for every product. Coordinators write response stories from a blank Markdown box.
3. **Notifications are one-way links.** Slack messages say "click here to review" and nothing else. Nobody can act from Slack. Some messages go to one person only: product review requests go to the *latest* coordinator, not to all of them. Some important events send nothing: new registrations, approvals, rejections.
4. **Nobody has an inbox.** A coordinator finds pending work by opening each emergency page and looking for a banner. Admins find pending members on the dashboard and pending reviews and acronyms on separate pages.
5. **Errors lose the user's work.** Several forms redirect when validation fails, which empties every field the user filled in.
6. **Data stored as strings makes features hard to add.** Collaborators are a CSV of IDs. Availability is a stringified Python list of "Monday, May 20" with no year. Cover images are told apart from placeholders by checking whether the filename contains `user`.

The 2.0 flows below aim to: **infer first, ask second; let people act where they already are (Slack); give everyone one queue of things waiting on them; never make people upload something the server can derive.**

---

## 1. Product upload and review

### 1.1 How it works today

Entry points: an assignment page's **Upload Product** link (`templates/assignment_view.html:28`) goes to `/portfolio/new_from_assignment/<assignment>/<user>/<emergency>`. Admins also have the archive upload at `/portfolio/new_for_emergency/<emergency>` (`portfolios/routes.py:143-184`).

1. The member opens their assignment. There's no product upload from the emergency page, the profile or a global "+ New" button, so the member has to know to go to the assignment first.
2. The member fills in `PortfolioUploadForm` (`portfolios/forms.py:9-19`), in this order: title, description, type (9 options), **format (35 options, typed by hand, `forms.py:17`)**, cover image (optional), file, Share Publicly.
3. **Cover image.** The sidebar asks the member to make and upload a screenshot themselves (`templates/create_portfolio_from_assignment.html:28`). If they skip it, `image_file` is set to `'<FORMAT>.png'`, a generic placeholder per format (`portfolios/routes.py:102-105`). Most products end up with a grey file-type icon.
4. Submit. The file is written to the container's local disk under `static/assets/portfolio/` *and* uploaded to Dropbox, synchronously, inside the request (`portfolios/utils.py:14-69`). The form warns users not to navigate away or click Upload again (`create_portfolio_from_assignment.html:145`). There's no progress bar.
5. If the file field is empty, the route redirects back to a blank form, and **everything the member typed is lost** (`portfolios/routes.py:96-101`). `file` has no `FileRequired` validator (`forms.py:15`), so the check only runs after the rest of the form passes.
6. The cover image is resized to 850 px wide in the request. Small images are upscaled (`utils.py:103-107`). If resizing fails, the error is logged and **the S3 path is still returned and saved**, so the card points at a file that doesn't exist (`utils.py:111-114`).
7. The uploader gets a Slack DM (`routes.py:125-131`). If they asked for public sharing, **only the coordinator whose assignment ends latest** gets a DM with a link to the review page (`routes.py:84, 133-136`). Any other coordinators on the response don't hear about it.
8. The coordinator opens `/portfolio/review/<emergency>` (`routes.py:252-274`), which covers one emergency at a time, and clicks Approve or Reject (`templates/portfolio_approve.html:51-52`).
9. **Approve** sets the status and logs it, but **doesn't tell the uploader** (`routes.py:276-326`). **Reject** sets the status back to `Personal` with **no reason, no log entry and no notification** (`routes.py:328-359`), even though the model has an unused `approver_message` column (`models.py:423`).
10. There's **no way to edit a product** after upload: no route for it anywhere in `portfolios/routes.py`. A typo, a wrong type, a newer file or a better cover means deleting and re-uploading, which loses the approval, the collaborators and the URL.
11. **Collaborators.** Other members can only *add themselves* to a product, from its page (`routes.py:378-415`). The uploader can't tag the people who worked with them. IDs are kept as a comma-separated string (`models.py:421`), and on removal the value can become the integer `0` (`routes.py:441-443`). The upload form has a `creator_id` field that's never used (`forms.py:12`).
12. Templates decide whether a product has a real cover by checking `'user' in image_file` (`templates/portfolio_view.html:100`, `templates/portfolio_public.html:25`) or `image_file|length > 10` (`templates/portfolio_approve.html:38`). Archive uploads only work because `'userarchive'` happens to contain `user` (`routes.py:166`).

**Main friction:** manual cover image, manual format, lost input on error, a synchronous upload with no feedback, no edit or versioning, a reviewer who's notified alone and has no way to give reasons, an uploader who's never told the outcome, and collaborators who can only add themselves.

### 1.2 The 2.0 flow

**Principle: drop a file, check what the Portal filled in, publish.**

1. **Entry points everywhere.** "+ Add product" appears on the emergency page, the assignment page, the profile and the global header. Each pre-selects the context it came from. The global button defaults to the member's active assignment if there's exactly one, and asks otherwise.
2. **Drop zone first.** The first thing on the screen is a drop zone for files *or* a pasted URL (dashboards, ArcGIS, Power BI, web maps). The upload goes **straight from the browser to S3** through a presigned POST with a progress bar, so the Flask request is never held open.
3. **Instant client preview.** PDFs render page 1 in the browser with pdf.js, and images show at once, so the member sees a cover in under a second. The server makes the canonical thumbnail in the background (section 13.1).
4. **Metadata fills itself in** (section 13.3): format from the file's bytes, title from the filename or PDF title, date, page size, emergency (from the assignment, or from an appeal code or GLIDE in the filename), and a suggested type. Every inferred field shows an "auto" chip the member can override.
5. **Collaborators.** A typeahead lists people on the same emergency first. Tagged people get a DM to confirm (section 13.5).
6. **Visibility** is a segmented control: Members only | Request public. The default is the member's last choice. Short helper text says who will review it, by name: "Ana and Ravi (SIMS Remote Coordinators) will review this."
7. **Publish.** The product appears immediately with a "Generating preview..." shimmer that's replaced when the thumbnail job finishes.
8. **Validation errors re-render the page with all input kept.** No more redirects.
9. **Edit, version and cover override** live on the product page: "Upload new version", "Change cover" (pick a different page, crop, or upload an image), plus a metadata edit.
10. **Review** happens in Slack or in the unified inbox (sections 5 and 13.6). Reject needs a reason, which is DM'd to the uploader along with a link to edit and resubmit. Approval DMs the uploader and every collaborator.

#### Wireframe: single upload

```
+--------------------------------------------------------------------------------+
| Add product to  [ 2026 Myanmar Earthquake  v ]   via assignment: Remote IM     |
+--------------------------------------------------------------------------------+
|  +--------------------------------------+   +-------------------------------+  |
|  |                                      |   |  [cover preview, page 1]      |  |
|  |   Drop files here, or paste a link   |   |                               |  |
|  |   (PDF, PNG, ZIP, PPTX, URL ...)     |   |  < page 1 of 3 >  [Crop]      |  |
|  |                                      |   |  [Use my own image instead]   |  |
|  +--------------------------------------+   +-------------------------------+  |
|  MMR_EQ_Mandalay_Affected-Townships_A3_20260402_v2.pdf   ######### 100%       |
|                                                                                |
|  Title        [ Mandalay Affected Townships (A3)        ]  auto from filename  |
|  Type         [ Map                 v ]                    auto: A3 landscape  |
|  Format       PDF                                          auto, from file     |
|  Date         [ 2026-04-02 ]                               auto from filename  |
|  Description  [ ............................................................ ] |
|               (draft from PDF text, edit freely)                               |
|  Collaborators [ @Ravi K x ] [ + add teammate ]                                |
|  Visibility   ( Members only ) (*Request public)  -> reviewed by Ana, Ravi     |
|                                                                                |
|  This looks like a new version of "Mandalay Affected Townships (A3)" (v1,      |
|  posted 2026-03-30).   [Add as version 2]  [No, it's a separate product]       |
|                                                                                |
|                                                   [ Cancel ]  [ Publish ]      |
+--------------------------------------------------------------------------------+
```

#### Wireframe: product page owner actions

```
+-------------------------------------------+------------------------------------+
| [ cover ]                                  | Mandalay Affected Townships (A3)   |
|                                            | Map . PDF . v2 . Members only      |
|                                            | By Lina M. with Ravi K.            |
|                                            | 2026 Myanmar Earthquake            |
|                                            |                                    |
|                                            | [Download v2] [Open in Dropbox]    |
|                                            | [Edit details] [Upload new version]|
|                                            | [Change cover] [Request public]    |
|                                            |                                    |
|                                            | Versions                           |
|                                            |  v2  2026-04-02  "fixed legend"    |
|                                            |  v1  2026-03-30                    |
+-------------------------------------------+------------------------------------+
```

#### Notifications

| Event | Who | Channel | Actionable |
|---|---|---|---|
| Product published | Uploader | none (shown in the UI) | n/a |
| Public sharing requested | **All active coordinators** of the emergency | Slack DM with Block Kit | Approve / Reject with reason / Open |
| Approved | Uploader and confirmed collaborators | Slack DM | "View public page" |
| Rejected | Uploader | Slack DM with the reason | "Edit and resubmit" |
| Tagged as collaborator | Tagged member | Slack DM | Confirm / Not me |
| No review after 48 h | Coordinators | Slack nudge | Same buttons |
| No review after 5 days | Admins | Admin inbox | Approve on the coordinators' behalf |
| Thumbnail failed | Uploader | In-app banner on the product | "Pick a page" / "Upload cover" |

---

## 2. Emergency creation and setup

### 2.1 How it works today

1. Any logged-in member can open `/emergency/new`. The route checks no role (`emergencies/routes.py:42-95`), and the button is on `templates/emergencies_all.html:14`.
2. The form (`emergencies/forms.py:11-21`) asks for the name, primary country, type, GLIDE, GO ID, activation details, Slack channel ID, Dropbox URL and GitHub repo.
3. The sidebar tells the user to copy the name and type from GO (`templates/create_emergency.html:9-21`). Under the form, a table shows the 11 newest GO events, as **ID and name only** (`models.py:377-391`). The user reads off the ID and types the rest themselves, even though GO's `/api/v2/event/` returns the country, type, GLIDE and dates too.
4. Countries are one-to-one: "select the most affected" (`create_emergency.html:12`).
5. If the Slack channel is left blank, a channel `YYYY_iso3_type` is created (`emergencies/utils.py:11-59`). A second emergency of the same type, in the same country, in the same year gets a name collision. On failure the function returns `None` silently, and the user only sees a "Slack modal" when it worked.
6. Coordinators aren't set as part of creation. Someone has to go to "Log New Assignment" next and add the coordinator as a separate assignment.
7. The setup checklist is assigned by an admin, from a separate admin page (`checklists/routes.py:207`).
8. The Dropbox folder and GitHub repo are made by hand outside the Portal and pasted in.
9. **Edit** has no permission check (`emergencies/routes.py:385-427`). Every field is free text, including IDs.
10. **Closeout** (`routes.py:468-486`) is admin-only, a single click. It sets `Closed` and DMs remote supporters asking for learnings. Assignments stay `Active`. If there are no remote supporters, `request_learnings` throws an IndexError (`learnings/utils.py:31`), and the admin sees "Error closing emergency" even though the status has already been saved.

### 2.2 The 2.0 flow: an activation wizard

The flow starts from where the decision actually happens:

- **From a surge alert.** IM alerts are already announced in Slack (`alerts/utils.py:386-487`), and `Alert` stores `disaster_go_id`. Each alert card on the dashboard, and each Slack alert message, gets an **"Activate SIMS for this event"** button.
- **From "New response".** A typeahead searches GO events by name, country or GLIDE through GO's API.

Steps:

```
 Activate SIMS  ---------------------------------------------------------------
 (1) Event      (2) Activation     (3) Team          (4) Workspace     (5) Done
 -----------------------------------------------------------------------------
 GO event  [ Myanmar: Earthquake - 2026-03            v ]  (search GO)
   Name     Myanmar Earthquake 2026          <- GO
   Countries Myanmar (primary), Thailand     <- GO, many-to-many
   Type     Earthquake                       <- GO
   GLIDE    EQ-2026-000041-MMR               <- GO
   GO ID    7421                             <- GO
   Linked surge alerts: 3 (IM Coordinator, Information Analyst, ...)
                                                      [Back]  [Next]
 -----------------------------------------------------------------------------
 (3) Team
   SIMS Remote Coordinator(s) [ You x ] [ + add ]
   Start date [today]  End date [today + 6 weeks]   (default, editable)
   Field IM deployed (from surge alerts that were filled): Lina M. (IMCO)  [x]
 -----------------------------------------------------------------------------
 (4) Workspace                         status
   Slack channel   #2026_mmr_earthquake       [create]   (or [link existing])
   GitHub repo     sims-mmr-eq-2026 from template  [create]
   Dropbox folder  /SIMS/2026 MMR EQ          [create + share with team]
   Checklist       "Standard SIMS activation" [assign]
 -----------------------------------------------------------------------------
 (5) Announce   [x] Post in #sims-general with a "Join this response" button
                [x] Ask members for availability now
                                                       [Activate]
```

What's automated:
- The GO fields are pulled in and refreshed nightly while the response is active. Edits made in the Portal win over GO and are marked as such.
- Coordinator assignments are created as part of the wizard.
- Slack channel creation checks for collisions (it appends `_2`) and invites the coordinators. GitHub repo from a template, Dropbox folder and checklist are each one checkbox. Each shows a status: done, failed (with a retry button), or skipped.
- The announcement post carries interactive "Join this response" and "Report availability" buttons (sections 3 and 4).
- Only admins and regional focal points (`RegionalFocalPoint`, `models.py:492`) can activate. Edit is limited to coordinators and admins.

**Closeout wizard:** (1) confirm the end date, which is applied to every open assignment; (2) list pending product reviews and let the coordinator clear them; (3) ask coordinators for an operational review, linking to section 7; (4) **schedule** learning requests instead of sending them at once, and skip assignments that already have one; (5) generate a draft response story (section 8); (6) optionally archive the Slack channel. Each step can be skipped, and the run is recorded.

---

## 3. Availability reporting

### 3.1 How it works today

1. An admin goes to Manual Refresh and runs **Request Availability Updates** (`portal_admin/routes.py:320, 354`). **It isn't scheduled** (`scheduler.py:86-90` has no availability job). It posts an `@channel` message in every active emergency channel (`availability/utils.py:26-34`).
2. The member clicks the link, logs in, and sees checkboxes for the rest of this week. There's a separate page for next week (`availability/routes.py:60-82`, `templates/assignment_availability.html:28, 41`).
3. The form posts to `/availability/result/...` (`routes.py:118-187`). Those two handlers duplicate each other, and `handle_availability_submission` (`routes.py:84-116`) never runs because the template posts elsewhere.
4. The data is stored as `str(list)` of `"Monday, May 20"` strings with **no year** (`routes.py:122-123`), keyed by a `"YYYY-W"` timeframe that **isn't zero-padded and overflows at week 52** (`routes.py:126-128, 161-164`).
5. Reading it back means `ast.literal_eval` plus a year guess (`routes.py:39-53`) and regex parsing (`emergencies/utils.py:99-105`). The emergency page builds the *current* week key **zero-padded** (`emergencies/routes.py:241-243`) while saves use the unpadded form. In weeks 1-9 the "available this week / next week" lists on the emergency page therefore come up empty. "Next week" in the last week of the year looks up week 53 of the wrong year.
6. Availability is per emergency. A member supporting two responses reports twice, and there's no "I'm away all next week" option.
7. Every submission sends a "you updated your availability" DM (`routes.py:144-149`), which is noise.

### 3.2 The 2.0 flow: one tap

**Model change:** an `availability_day` row with (user, date, emergency nullable, status available|limited|unavailable, optional hours, source web|slack|email). A null emergency means "general availability for all my responses". An emergency-specific row overrides it.

**Weekly prompt, per person, in Slack.** Each Friday at 10:00 in the *member's* time zone (`User.time_zone` exists, `models.py:223`), every member with an active assignment gets a DM:

```
+------------------------------------------------------------------+
| SIMS Portal                                                      |
| Next week (Mon 14 - Sun 20 Dec): when can you support            |
| Myanmar Earthquake 2026 and Vanuatu Cyclone?                     |
|                                                                  |
| [ Same as this week (Mon-Wed) ]  [ Weekdays ]  [ Not available ] |
| [ Pick days... ]                                                 |
|                                                                  |
| This week you said: Mon Tue Wed. Coordinators see this.          |
+------------------------------------------------------------------+
```

- One tap writes rows for every active assignment. The message then updates itself in place to "Saved: Mon-Wed for both responses. [Change]".
- **Pick days...** opens a Slack modal with day checkboxes, a per-response override and an optional "~hours/day".
- Slash command: `/sims available mon tue wed` or `/sims away until 2027-01-04`.
- **Email fallback** for members without a Slack ID: the same four buttons as signed links (itsdangerous, expiring at the end of the week). They land on a one-click confirmation page with a POST button, so link scanners can't submit on the member's behalf.
- **Web:** a single 2-week strip on the dashboard and the emergency page, toggled by clicking days, saved without a submit button.
- **Smart default:** if a member doesn't respond, nothing is assumed. A coordinator sees "not reported", not "unavailable". One reminder on Monday morning, and then no more.
- The scheduled job replaces the manual admin button and the `@channel` blast. The admin button stays as "send now".

**Coordinator view:** a heatmap of people by day, filterable by skill or profile. Cells show available, limited, unavailable or not reported, and clicking a name opens a DM in Slack.

```
 Coverage - Myanmar EQ 2026           This week | [Next week]   Skill [Geo v]
           Mon  Tue  Wed  Thu  Fri  Sat  Sun
 Ana K.    ###  ###  ###   .    .               ### available
 Ravi P.   ###  ##   ##   ###  ###              ##  limited
 Lina M.    ?    ?    ?    ?    ?               ?   not reported  [nudge]
 ...
 Total      6    5    5    3    2    0    0     <- gaps highlighted
```

---

## 4. Assignment and deployment management

### 4.1 How it works today

1. **Joining a response.** There's no self-service. A coordinator or admin opens "Log New Assignment" (`templates/emergency.html:83`) and picks the member from a dropdown of *every active member* (`assignments/forms.py:7`), one assignment per form submit. Members volunteer in Slack, and the coordinator copies them in by hand.
2. Validation errors (duplicate supporter, missing dates) **redirect and clear the form** (`assignments/routes.py:58-66`).
3. A generic `/assignment/new` route takes any emergency and has **no permission check** (`routes.py:19-35`). It doesn't DM the member.
4. After an assignment is created, the member gets a DM (`routes.py:77-84`). Adding them to the Slack channel, the GitHub repo and the Dropbox folder are separate manual tasks.
5. **Hours worked** is a free integer on the edit form (`forms.py:24`), and nobody fills it in.
6. **Remote IM Support** assignments have no end date and stay `Active` forever, including after closeout. The dashboard counts by `end_date > today` (`main/routes.py:96-98`). `check_sims_co` ignores assignment status and dates (`main/utils.py:234`), so a coordinator from two years ago still has coordinator rights.
7. **Edit** has no permission check (`assignments/routes.py:106-131`).

### 4.2 The 2.0 flow

- **"Join this response"** button on the emergency page and in the Slack activation post. It creates a `Remote IM Support` assignment in `Requested` state. Coordinators get an actionable DM ("Lina M. wants to join. Skills: Geo T3, Infodes T2. Available Mon-Wed. [Accept] [Decline]"). A per-emergency setting, "auto-accept members with an active profile", skips the step.
- **Bulk add** for coordinators: a multi-select typeahead ranked by availability and skills, or paste a list of names or Slack handles.
- **On accept, automatically:** invite to the Slack channel (`conversations.invite`), add to the GitHub repo team, share the Dropbox folder, DM a welcome with links to the assignment page, the checklist and the "Add product" action. Each integration reports success or failure on the assignment page.
- **Lifecycle:** `Requested -> Active -> Ended`. End dates default from the emergency's planned end. Closeout ends everything. A remote supporter with no products, availability or Slack activity for 30 days gets a "Still supporting? [Yes] [I'm done]" DM.
- **Hours:** optional, inferred from availability days with a "confirm hours" step in the learning survey. Not required.
- **Permissions:** coordinator rights come from `Active` coordinator assignments only.

---

## 5. Coordinator and admin review queues

### 5.1 How it works today

| Queue | Where | How you find out |
|---|---|---|
| Products awaiting public approval | `/portfolio/review/<emergency>` (one emergency per page) | DM to the latest coordinator only, banner on the emergency page (`templates/emergency.html:454`) |
| Pending members | `/admin/approve_members` | Banner on the dashboard (`templates/dashboard.html:20-29`). `new_user_slack_alert` exists but **is never called** (`users/utils.py:91-119`) |
| Operational reviews to process | `/admin/process_reviews` | Nothing |
| Acronyms | `/admin/process_acronyms` | Channel alert. Member submissions are auto-approved as "Clara Barton", user 63 (`acronym/routes.py:277`) |
| Checklist tasks | Emergency page | Nothing |
| Learning reviews to submit | Assignment page | One DM at closeout |

`admin_approve_members` and `admin_process_reviews` don't check that the viewer is an admin (`portal_admin/routes.py:180-193`).

### 5.2 The 2.0 flow: one inbox

`/inbox`, linked from the header with a count badge, lists everything waiting on *me*, filtered by role:

```
+-------------------------------------------------------------------------------+
| Inbox (7)                    [All] [Reviews 3] [Requests 2] [Tasks 2]          |
+-------------------------------------------------------------------------------+
| [thumb] Public request: "Mandalay Affected Townships"  Myanmar EQ   2d  (!)    |
|         Lina M. . Map . PDF                 [Approve] [Reject...] [Open]       |
| [thumb] Public request: "3W Dashboard"                 Myanmar EQ   5h         |
|         Ravi P. . Dashboard . URL           [Approve] [Reject...] [Open]       |
| [ ] Select all from Myanmar EQ        [Approve selected]                       |
|-------------------------------------------------------------------------------|
| Join request: Tomas R. -> Vanuatu Cyclone   Geo T2 . Avail Mon-Fri             |
|                                             [Accept] [Decline]                 |
| Checklist: "Create 3W template" overdue 3d   Myanmar EQ        [Mark done]     |
| Learning review for your Fiji assignment                       [Start (2 min)] |
+-------------------------------------------------------------------------------+
```

- Admins also see: pending members (with a Slack profile preview to check identity), reviews to process, acronym flags, failed scheduled jobs.
- Every item has a matching Slack message whose buttons do the same thing. When an item is handled in either place, it disappears from both, and the Slack message updates for every recipient ("Approved by Ana K., 14:02").
- **SLA nudges:** reviews pending for 48 h get one reminder. At 5 days they escalate to the admin inbox.
- **Rejections** need a reason (stored in `approver_message`) and send it to the uploader with an "Edit and resubmit" button.
- A **daily digest** (opt-in) replaces many small DMs for people who prefer that.

---

## 6. Learnings (post-assignment survey)

### 6.1 Today
- Requested only at **emergency closeout**, by DM to every Remote IM Support assignee (`learnings/utils.py:6-43`). Supporters who finished months earlier are asked late, and supporters on long responses are never asked until the very end.
- The link hardcodes the production domain (`learnings/utils.py:39`).
- Eight 1-5 radio questions plus a free-text box (`learnings/forms.py:6-15`, `templates/learning_assignment.html`). `IntegerField` has no 1-5 range validator.
- No reminders. Nothing tracks completion.

### 6.2 2.0
- **Trigger at assignment end** (status changes to Ended, or the end date passes), with closeout as a backstop.
- **Slack-first micro-survey:** the DM asks "How was supporting Myanmar EQ overall?" with 5 buttons. One tap saves `overall_score`, then "Two more minutes? [Answer 7 quick questions]" opens a Slack modal, or the web form pre-filled with the score.
- One reminder after 7 days, then stop. The coordinator sees "4 of 9 supporters responded", never who.
- Validate ranges. Keep the anonymity threshold (the emergency page already hides results under 3).

---

## 7. Operational reviews (coordinators)

Today (`reviews/routes.py`): coordinators add items one form at a time. Category and type selects default to a blank `' '` choice (`reviews/forms.py:7-8`). Admins process each item on a separate page. `drop_op_review` has **no permission check** (`reviews/routes.py:82-87`).

2.0: a single review board per emergency (columns Success | Improvement | Observation) with inline "add item" cards. Prompted automatically in the closeout wizard. Learning-survey aggregates appear beside the board for context. Processing becomes an admin inbox item with inline follow-up text.

---

## 8. Response stories

### 8.1 Today
- A coordinator or admin writes the whole story in a blank 500 px Markdown textarea (`stories/forms.py:5-9`), with no preview and no drafts.
- The header image must be uploaded separately (`stories/utils.py:8-48`).
- The stats are computed when the story is viewed (`stories/routes.py:46-50`), but products aren't embedded.
- The edit route allows a POST only from coordinators or **user ID 1** (`stories/routes.py:95`), not from admins in general. Other admins get the form but their save silently fails.

### 8.2 2.0
- **Auto-drafted at closeout:** headline stats (members, countries of supporters, products, approved public products, hours), a timeline from assignments and key product dates, and a gallery of the approved public products, chosen by click.
- **Header image picker** from the products' generated covers, or an upload.
- Split-pane Markdown editor with live preview and autosave. Status Draft | Published. "Share preview with coordinators".
- Embeds: `{{product:123}}` renders a product card. Only public, approved products can be embedded in the public story.

---

## 9. Profiles, onboarding and registration

### 9.1 Today
1. **Register** (`users/forms.py:24-36`, `users/routes.py:119-169`): name, email, country, **Slack member ID**, password. The member has to find their Slack ID with a how-to page (`templates/register.html:115`, `templates/slack-id-how-to.html`). The ID is checked against the full Slack user list (`users/routes.py:140`).
2. The account is created as `Pending`. **No admin is notified.** It's only logged (`users/routes.py:161`) and shown as a dashboard banner.
3. An admin approves on `/admin/approve_members`, and the member gets a DM suggesting they update their profile (`users/routes.py:712-739`).
4. **The profile edit form is one long page** (`users/forms.py:52-72`). Skills and languages are 400 px tall multi-select boxes (`forms.py:69-70`). The Slack photo is a separate button (`/user/save_slack_photo`). Location is its own two-page flow (search, then confirm on a Google map, `users/routes.py:536-606`).
5. Support profiles and tiers are assigned **by admins, one at a time** (`portal_admin/routes.py:72-122`). Members can't request one.
6. Password reset is by Slack DM (`users/forms.py:86-88`).
7. Members who don't log in for 6 months are warned and then set to inactive (`users/utils.py:600-760`). Logging in counts as the only sign of activity, even for someone actively posting in Slack.

### 9.2 2.0
- **Sign in with Slack** (OpenID Connect, which `Authlib` in `requirements.txt` supports). Registration becomes a single click: name, email, Slack ID, photo and time zone all come from Slack. The member only picks their National Society. Passwords stay as a fallback for people without SIMS Slack. "Finding your Slack ID" and most password resets go away.
- **Admins are notified in Slack** with [Approve] [Reject] [View Slack profile] buttons. Approval also invites the member to `#sims-general` and sends onboarding.
- **Onboarding checklist** on the dashboard until it's done, with a completeness meter: photo (pre-filled), location (a single typeahead with an inline map preview, so no separate confirm page; the time zone comes from Slack), skills and languages (chip typeahead), short bio, GitHub (optional). Each item is skippable. The existing auto-badges (Self Promoter, Polyglot, Autobiographer) become visible rewards on the checklist.
- **Profile tier requests:** the member clicks "Request assessment" on a role profile, and the request goes to the relevant reviewers' inbox. Admins can bulk-assign from a CSV.
- **Activity, not logins:** any Slack interaction with the Portal app, product upload or availability report counts as activity for the inactivity rules.

---

## 10. Badges

### 10.1 Today
- Coordinators give **one badge to one member per form submit** (`badges/routes.py:70-105`).
- Auto-badges run daily (`scheduler.py:87`, `main/utils.py:276-620`), so recognition arrives up to a day after the event that earned it. Some jobs (Jack of All Trades) only run from Manual Refresh.
- `create_badge` returns 403 to everyone on GET. On POST it calls `db.session.execute(badge)` instead of `add` (`badges/routes.py:54-61`). (The working path seems to be `/admin/upload_badges`.)

### 10.2 2.0
- **Recognise the team:** coordinators pick a badge, multi-select members and write one shared message, which is sent to everyone selected. The Portal suggests candidates: "Ravi P. posted 6 products on this response".
- **Peer nominations:** any member can nominate from a profile or product page. The coordinator or admin approves in their inbox.
- **Event-driven auto-badges:** checked on the event that matters (product approved, assignment created, profile saved), with the daily job kept as a backstop. The DM is sent with the badge image.

---

## 11. Member directory and search

### 11.1 Today
- A public directory (`users/routes.py:56-69`) paginated by user ID, with no filters. A members-only table (`users/routes.py:84-117`) loads everyone and filters client-side.
- `MemberSearchForm`, `EmergencySearchForm` and `ProductSearchForm` exist (`main/forms.py:16-34`) but **no route uses them**. `ProductSearchForm`'s types don't match `config.PORTFOLIO_TYPES` (`config.py:66`).
- There's no global search. Products can only be filtered by type.

### 11.2 2.0
- A **global search box with a Cmd/Ctrl-K palette** across members, emergencies, products (title, description, extracted PDF text), acronyms and documentation. Postgres full-text plus `pg_trgm` is enough at this scale.
- **"Find people" for coordinators:** facets for skill, language, profile and tier, region, time-zone overlap with the field, **available next week**, and current load (number of active assignments). Results have "Invite to response" and "DM" actions.
- Product browsing with facets (emergency, type, format, year, country, public or members-only) and thumbnail grids.

---

## 12. Documentation, acronyms and admin tasks

### 12.1 Documentation (today)
- `add_documentation` asks for the title, URL, category, author and summary of a learn-sims.org article by hand (`portfolios/forms.py:21-28`, `portfolios/routes.py:460-495`). Each addition is posted to the *error* channel through `send_error_message` (`routes.py:490`).
- `connect_documentation` reads `form.wp_id`, which `NewDocumentationForm` doesn't define, so submitting it fails (`routes.py:514`).

**2.0:** paste a URL, and the Portal fetches the WordPress REST API or OpenGraph data for the title, excerpt, author (matched to a member) and category. The admin confirms. Linking a doc from a product page is a single field on the product edit form.

### 12.2 Acronyms (today)
- Nine text fields in three languages on one page (`acronym/forms.py:6-21`). No duplicate detection. Member submissions are auto-approved under a hard-coded user 63.

**2.0:** language tabs; **live duplicate detection as you type** ("UNDAC already exists: [view] [suggest edit]"); "suggest edit" on any acronym; approvals in the admin inbox.

### 12.3 Admin tasks
Today admins work across about 12 separate pages (`templates/admin_*.html`). Availability requests are manual. Checklist assignment is manual. Profile assignment goes one at a time. Manual Slack messages go to one member at a time (`main/forms.py:11-14`).

**2.0:**
- The admin inbox (section 5).
- Schedule the remaining manual jobs (availability prompts, Jack of All Trades).
- Auto-attach the default checklist during activation.
- **Audience messaging:** "Message all active supporters of Myanmar EQ" or "everyone with Geo T2+", with preview and dry run.
- Bulk CSV for profiles and tiers.
- Logs with search and filters by user, emergency and level.

---

## 13. Design deep dives

### 13.1 Automatic thumbnail generation pipeline

**Goal:** every product gets a good cover without the member doing anything. Members can still override.

**Storage (replaces local disk + Dropbox as the primary copy):**

```
s3://sims-portal-uploads/products/<product_id>/v<n>/original.<ext>
                                             /v<n>/thumb_480.webp     (cards)
                                             /v<n>/cover_1200.webp    (product page)
                                             /v<n>/og_1200x630.jpg    (link previews, Slack unfurls)
                                             /v<n>/preview.pdf        (Office docs, optional)
```

- New table `product_asset(product_version_id, kind, s3_key, width, height, bytes, created_at)` replaces `image_file` and the `'user' in image_file` checks. Templates ask `product.cover_url(size)`, which falls back to the type placeholder.
- Dropbox becomes an optional mirror, run as an async job, for people used to browsing it. Originals live in S3 (versioned bucket, lifecycle to Infrequent Access after 180 days). The local disk under `static/assets/portfolio/` isn't kept on ECS anyway.
- Downloads are short-lived presigned URLs, issued after `can_view_product`.

**Where it runs:**
- **Recommended: a `worker` ECS service from the same Docker image**, run as `flask worker` instead of gunicorn. It takes jobs from a Postgres `job` table with `SELECT ... FOR UPDATE SKIP LOCKED`. That needs no new infrastructure, gives one codebase, uses the same deploy (`DEPLOYING.md`), and keeps heavy rendering, especially Chromium, out of web workers. Give it 2 GB of memory, 1 vCPU, and a 60 s per-job timeout.
- Alternative: S3 `ObjectCreated` sends to SQS, which triggers a container-image Lambda. It scales to zero but is a second deploy target. Worth considering if volume grows.
- If Redis is already used for `RATELIMIT_STORAGE_URI`, RQ is an option, but the Postgres queue is enough at SIMS's volume (tens of uploads a day).

**Renderers by input:**

| Input | Library | Notes |
|---|---|---|
| PDF, AI (PDF-compatible) | **pypdfium2** (Apache-2.0/BSD) first choice; PyMuPDF if the AGPL is acceptable (the repo has no LICENSE file yet, so check first); `pdf2image` needs poppler binaries in the image | Render page 1 at 150 dpi. Auto-trim white margins (Pillow `ImageChops.difference` bbox). Extract text and metadata in the same pass. Keep the page count so members can pick another page. |
| JPG, PNG, TIFF, WebP, GIF | **Pillow** | `ImageOps.exif_transpose`, `thumbnail()` (**never upscale**), convert to sRGB, **strip EXIF including GPS** before publishing |
| HEIC | `pillow-heif` | Phone screenshots |
| PSD | Pillow composite; `psd-tools` fallback | |
| SVG | `resvg` (CLI) or `cairosvg` | Rasterise at 1200 px |
| PPTX, DOCX, XLSX | LibreOffice headless, `soffice --convert-to pdf`, then the PDF path | Adds about 400 MB to the image, so a **separate optional worker image** is better. Phase 3. |
| URL (dashboards, ArcGIS, Power BI, Tableau, Kobo, websites) | **Playwright + Chromium** | 1440x900 viewport. Wait for `networkidle` plus a 3 s settle for map tiles and visuals. Dismiss common cookie banners. Full-page off. Retry once. **SSRF guard:** HTTP(S) only, resolve DNS and block private, link-local and `169.254.169.254` ranges, no redirects into blocked ranges. Re-screenshot weekly while the emergency is active, so dashboard covers stay current. |
| ZIP | `zipfile` | Look inside. Pick the best candidate by name (`final`, `map`, `print`), type (PDF > PNG > JPG) and size, and render it. Also list the contents on the product page. |
| KML, KMZ, GeoJSON, GPKG, SHP-in-ZIP | `geopandas` + `matplotlib` (or `contextily` for a basemap) | A simple footprint render. Phase 3. Until then, the type placeholder. |
| PBIX, QGZ, EXE, APK, code | none | Type placeholder. For PBIX, prompt: "Got a published link? Paste it for a live preview." For code, render the first 30 lines with Pygments (already in `requirements.txt`) as an image. |

**Flow:**

```
 browser --presigned POST--> S3 original
    |  (client-side pdf.js preview shown immediately)
    v
 POST /products (metadata)  -> product + version rows, thumbnail_status='pending'
    |                          job('derive_assets', version_id) enqueued
    v
 worker: download original -> sniff type -> renderer -> trim/crop
         -> thumb/cover/og -> S3 -> product_asset rows
         -> extract metadata/text -> suggestions saved
         -> thumbnail_status='ready' | 'failed' (+ reason)
    |
    v
 UI polls /products/<id>/status (or SSE) -> swaps shimmer for cover
```

- **Crop rules:** cards use 4:3. Portrait A4 or A3 documents keep the top 4:3 of the page (where title and map usually are). Landscape maps scale to fit with letterboxing in the brand neutral colour. The member's "Crop" control saves a crop rect, so the server re-renders from the original.
- **Failure UX:** show the type placeholder plus a banner for the owner: "We couldn't make a preview (password-protected PDF). [Pick page] [Upload cover]".
- **Backfill:** a one-off job for all products whose `image_file` is a placeholder (`'<FORMAT>.png'`), reading the existing file from local disk or Dropbox. Report the counts on the Scheduled Jobs page.
- **Security:** run renderers in the worker with no AWS write rights except the `products/` prefix. Cap pixels (Pillow `MAX_IMAGE_PIXELS`) and pages. Put a time limit on every job. Never render PDFs in the web process.

### 13.2 Bulk and drag-and-drop upload

For coordinators posting a day's outputs, and for admins backfilling archive products (`portfolios/routes.py:143-184`, which today means one form per file).

```
+--------------------------------------------------------------------------------------+
| Add products to [ Myanmar EQ 2026 v ]      Drop up to 50 files, a ZIP, or URLs       |
+--------------------------------------------------------------------------------------+
| [thumb] Mandalay_Townships_A3_v2.pdf   Map         Lina M. v  Members v  ! v2 of #812  |
| [thumb] 3W_Snapshot_20260405.pdf       Infographic Lina M. v  Public  v               |
| [thumb] kobo_rapid_assessment.xlsx     Mobile Data Lina M. v  Members v               |
| [....]  https://app.powerbi.com/...    Dashboard   Lina M. v  Public  v  rendering... |
|  - - -  Apply to all:  Author [ v ]  Visibility [ v ]  Type [ v ]                    |
|                                                       [Remove selected] [Publish 4]  |
+--------------------------------------------------------------------------------------+
```

- One row per file, as an editable grid. Each row shows its inferred fields and a live thumbnail. "Apply to all" sets a column at once.
- Uploads run in parallel, straight to S3, and can be resumed. Closing the tab keeps what's already uploaded as drafts.
- **ZIP handling:** ask "Is this one product (a package) or many products?" For many, expand into rows.
- For archive uploads by admins, Author can be "Unknown (archive)", or pick a member, which sends them a claim DM.
- Rows that look like a new version of an existing product (13.4) offer "Add as version".

### 13.3 Metadata auto-fill

Ordered by confidence. Every guess shows an "auto" chip and is never forced on the member.

| Field | Sources |
|---|---|
| Format | Magic bytes (`filetype` or `python-magic`), then extension. Removes the 35-option select. |
| Title | PDF `/Title` or XMP `dc:title` if it isn't junk (`Microsoft Word - ...`, `Untitled`); otherwise the cleaned filename: split on `_ - .`, drop dates (`20260402`, `2026-04-02`), version tokens (`v2`, `final`, `FINAL_final`), appeal codes (`MDRMM019`), ISO3 codes and paper sizes (move `A3` into a suffix), then sentence case. |
| Date | Filename date, PDF `CreationDate`, EXIF `DateTimeOriginal`, upload time |
| Emergency | Upload context (assignment, emergency page). Otherwise the member's only active assignment. Otherwise a match on appeal code, GLIDE or GO ID found in the filename or PDF text against `Emergency.emergency_glide` and `emergency_go_id`. |
| Type | Rules: A3/A2/A1 landscape PDF with 1-2 pages is a Map. URL host `app.powerbi.com`, `arcgis.com/apps/dashboards`, `public.tableau.com` is a Dashboard. XLSX with `survey` and `choices` sheets (XLSForm) is Mobile Data Collection. `.py .R .js .sql` is a Code Snippet. PDF over 6 pages is a report. Keywords in page-1 text ("Who does What Where", "3W", "Situation Map", "Snapshot", "Dashboard", "Assessment"). |
| Description | First 300 characters of page-1 text minus the title, as a draft. Optionally an LLM summary of page 1 into 2-3 sentences, shown as a suggestion only. Opt-in at the org level, because products can be members-only. |
| Collaborators | PDF `/Author` matched against member names. Suggested, never auto-added. |
| Visibility | The member's last choice, per emergency |
| Country | Emergency's countries. PDF text place-name match as a hint. |

Privacy: strip EXIF GPS and PDF author metadata from *derived* assets. Keep the original untouched.

### 13.4 Product versioning

- Model: `product` (stable identity: title, type, emergency, visibility, status) has many `product_version` rows (number, original S3 key, assets, notes, uploaded_by, created_at). `product.current_version_id` points at the latest.
- "Upload new version" on the product page, or drop a file onto a product card. During single or bulk upload, a normalised-title match (or the same base filename with a different version token) asks "Is this v3 of X?".
- **Public products:** a new version from the original author or a confirmed collaborator of an already-approved product publishes as **"Update awaiting review"**. The previous version stays public until a coordinator approves the update (one-click diff view: old cover against new cover, plus the version note). An emergency-level setting, "Trust updates from approved authors", publishes updates immediately.
- Stable links: `/p/<id>` always serves the current version. `/p/<id>/v/<n>` serves a specific one. The API (`/api/portfolio`) returns the current version.
- Version notes are optional ("fixed legend"), and the history is shown on the product page.

### 13.5 Collaborator tagging

- Replace `collaborator_ids` (CSV, `models.py:421`) with `product_contributor(product_id, user_id, role author|contributor, status pending|confirmed|declined, added_by, created_at)`.
- **The uploader tags** collaborators with a typeahead that ranks people on the same emergency, then recent co-authors. Tagged members get a Slack DM: "Lina tagged you on Mandalay Townships (Map). [Confirm] [Not me]". Pending tags show greyed out on the product.
- **Self-claim** stays ("I contributed"). It sends a confirm request to the author, or to a coordinator for archive products with no author.
- **Ownership transfer** for products posted by a coordinator on someone's behalf.
- Badges and portfolio counts use only confirmed contributors. This also removes the O(n) scan in `get_full_portfolio` (`portfolios/utils.py:116-164`).

### 13.6 One-click approvals from Slack

**Infrastructure:** enable Slack app **Interactivity** with a request URL `/slack/interactions` and **Slash commands** `/sims`. Verify `X-Slack-Signature` with the signing secret (`slack_sdk.signature.SignatureVerifier`). Map `payload.user.id` to `User.slack_id`, then run **the same permission check as the web route** (an active coordinator of the emergency, or an admin). Reply within 3 s, and do slow work as a job.

**Message (sent to every active coordinator of the emergency):**

```
+----------------------------------------------------------------+
| Public sharing request - Myanmar Earthquake 2026               |
| +----------------+  Mandalay Affected Townships (A3)            |
| | [thumbnail]    |  Map . PDF . v2 . by Lina M. (+ Ravi P.)     |
| |                |  "Townships with reported damage as of..."   |
| +----------------+                                              |
| [ Approve ]  [ Reject... ]  [ Open in Portal ]                  |
+----------------------------------------------------------------+
   after action, for all recipients:
| Approved by Ana K. at 14:02. Now public.  [View]               |
```

- **Reject...** opens a modal with a required reason (stored in `approver_message`). The reason is DM'd to the uploader with "Edit and resubmit".
- Idempotent: a second click shows "Already approved by Ana K."
- The same mechanism covers member approvals for admins, join requests, collaborator confirmations, learning micro-surveys, availability and badge nominations. Build it once as a small action registry: `action_id -> handler(user, payload)`.
- **Email fallback** for people without Slack: signed, single-use, 72 h links that open a confirmation page with a POST button. Never approve on GET.

### 13.7 Availability in one tap
See section 3.2. Summary: a per-person Friday DM in the member's local time; four buttons (same as this week | weekdays | not available | pick days); `/sims available`; signed-link email fallback; one row per day; a coordinator heatmap; one Monday reminder; the admin manual job becomes "send now".

### 13.8 Smart defaults (catalogue)

| Where | Default |
|---|---|
| Product upload: emergency | Context, otherwise the only active assignment |
| Product upload: visibility | The member's last choice for that emergency |
| Product upload: type and format | Inferred (13.3) |
| New assignment: dates | Start today; end = emergency planned end (or +6 weeks for field roles) |
| New assignment: role | Remote IM Support for self-joins; the last role used by this coordinator for bulk add |
| Emergency: coordinator | The activating user |
| Emergency: Slack, GitHub, Dropbox, checklist | Create all, checked |
| Availability prompt | Pre-select "same as this week" |
| Story header | The most-viewed public product cover |
| Badge award message | Pre-filled with the badge description, which the coordinator edits |
| Directory filters | Active members, sorted by "available next week" for coordinators |
| Learning survey | Overall score from the Slack tap; the rest optional |
| Location | Time zone from Slack; city from the browser time zone as a starting point for the typeahead |

---

## 14. Notification matrix (2.0)

| Event | Recipient | Slack | Email fallback | In-app inbox |
|---|---|---|---|---|
| New registration | Admins | Actionable | yes | yes |
| Registration approved | Member | DM + onboarding | yes | n/a |
| Response activated | #sims-general | Post with Join and Availability buttons | n/a | n/a |
| Join request | Coordinators | Actionable | yes | yes |
| Assignment accepted | Member | Welcome DM with links | yes | n/a |
| Weekly availability | Active assignees | Actionable DM | yes | dashboard strip |
| Public sharing request | All active coordinators | Actionable | yes | yes |
| Product approved or rejected | Uploader (+ collaborators on approval) | DM | yes | notification |
| Tagged as collaborator | Tagged member | Actionable | yes | yes |
| Badge awarded | Member | DM with image | no | notification |
| Assignment ended | Member | Learning micro-survey | yes | yes |
| Review overdue (48 h, 5 d) | Coordinators, then admins | Nudge | no | yes |
| Thumbnail failed | Uploader | none | no | banner |
| Scheduled job failed | Admins | Channel post | no | yes |

Rules: no "you just did X" confirmation DMs for actions taken in the web UI; the UI already shows them. Per-user settings: immediate or daily digest, and Slack or email.

---

## 15. Prioritised proposals

Impact: H/M/L for member and coordinator time saved and data quality. Effort: S (under 3 days), M (1-2 weeks), L (more than 2 weeks).

| # | Proposal | Section | Impact | Effort | Phase |
|---|---|---|---|---|---|
| 1 | Keep form input on validation errors (product, assignment, availability forms) | 1, 4 | M | S | 0 |
| 2 | Infer format from the file; remove the format select | 13.3 | M | S | 0 |
| 3 | Notify **all** active coordinators of a public request, not just the latest | 1 | H | S | 0 |
| 4 | Reject with a required reason (`approver_message`); DM the uploader on approve and reject | 1, 5 | H | S | 0 |
| 5 | Product edit page (metadata, cover override, visibility) | 1 | H | S | 0 |
| 6 | Call `new_user_slack_alert` on registration | 9 | M | S | 0 |
| 7 | Schedule the availability request; stop the confirmation DM | 3 | M | S | 0 |
| 8 | Fix availability week keys (ISO year-week, zero-padded) and the year-end overflow | 3 | M | S | 0 |
| 9 | Coordinator rights only from active assignments; permission checks on edit, new, drop and admin pages (see the appendix) | 4, 5 | H | S | 0 |
| 10 | **Auto thumbnails: PDF and image** (worker, pypdfium2/Pillow, S3 assets, backfill) | 13.1 | H | M | 1 |
| 11 | Direct-to-S3 upload with progress; asynchronous Dropbox mirror | 13.1 | H | M | 1 |
| 12 | Metadata auto-fill (title, date, emergency, type rules) | 13.3 | H | M | 1 |
| 13 | Unified inbox (coordinator and admin) with bulk approve | 5 | H | M | 1 |
| 14 | Slack interactivity endpoint plus actionable product approvals | 13.6 | H | M | 1 |
| 15 | One-tap availability via Slack DM; per-day data model; heatmap | 3, 13.7 | H | M | 2 |
| 16 | Activation wizard with GO auto-fill and "activate from surge alert" | 2 | H | M | 2 |
| 17 | "Join this response" plus auto-invite to Slack, GitHub and Dropbox | 4 | H | M | 2 |
| 18 | Sign in with Slack (OIDC); one-click registration | 9 | H | M | 2 |
| 19 | Admin approvals of members in Slack | 9, 13.6 | M | S | 2 (after 14) |
| 20 | Learning micro-survey at assignment end | 6 | M | S | 2 |
| 21 | Closeout wizard (end assignments, schedule learnings, draft story) | 2 | M | M | 2 |
| 22 | Collaborator tagging with confirm (contributor table) | 13.5 | M | M | 3 |
| 23 | Product versioning | 13.4 | M | M | 3 |
| 24 | Bulk drag-and-drop upload grid (incl. archive backfill) | 13.2 | M | M | 3 |
| 25 | URL and dashboard screenshots (Playwright, SSRF guard, weekly refresh) | 13.1 | M | M | 3 |
| 26 | Global search (Cmd-K) and "Find people" facets incl. availability | 11 | H | M | 3 |
| 27 | Response story auto-draft, live preview, product embeds | 8 | M | M | 3 |
| 28 | Onboarding checklist, chip inputs, one-step location | 9 | M | S | 3 |
| 29 | Team badge awards, peer nominations, event-driven auto-badges | 10 | L | S | 3 |
| 30 | Documentation auto-fetch from URL; acronym duplicate detection | 12 | L | S | 3 |
| 31 | Audience messaging for admins and coordinators | 12.3 | M | S | 3 |
| 32 | Office-document thumbnails (LibreOffice worker) | 13.1 | L | M | 4 |
| 33 | Geo-file footprint thumbnails (KML, GeoJSON, GPKG) | 13.1 | L | M | 4 |
| 34 | Optional LLM description draft and type suggestion | 13.3 | L | S | 4 |
| 35 | Operational review board UI | 7 | L | S | 4 |
| 36 | Daily digest and notification preferences | 14 | M | S | 4 |

**Suggested order:**
- **Phase 0, about 2 weeks of quick fixes:** items 1-9. They remove the worst friction and the trust problems without new infrastructure.
- **Phase 1, the product engine:** items 10-14. The worker, S3 assets and the Slack interactivity endpoint are platform pieces that phases 2 and 3 reuse.
- **Phase 2, response operations:** items 15-21. Availability, activation, joining and login, all built on the action registry.
- **Phase 3, depth:** items 22-31.
- **Phase 4, nice-to-have:** items 32-36.

---

## Appendix A: Defects found while walking the workflows

These turned up while tracing the flows. They're listed for the current-state audit, not designed here.

| Where | Issue |
|---|---|
| `emergencies/routes.py:42` | Any logged-in member can create an emergency |
| `emergencies/routes.py:385-427` | Emergency edit has no permission check |
| `assignments/routes.py:19-35, 106-131` | Generic new-assignment and edit-assignment routes have no permission check |
| `reviews/routes.py:82-87` | Anyone logged in can drop an operational review item |
| `portal_admin/routes.py:180-193` | Pending-member and open-review admin pages don't check for an admin |
| `main/utils.py:234` | `check_sims_co` ignores assignment status and dates, so former coordinators keep their rights |
| `stories/routes.py:95` | Story edit POST allows `current_user.id == 1` instead of any admin |
| `badges/routes.py:54-67` | `create_badge` 403s on GET and calls `db.session.execute(badge)` |
| `portfolios/routes.py:514` | `connect_documentation` reads `form.wp_id`, which doesn't exist |
| `portfolios/routes.py:490` | New documentation is announced through the error-message channel |
| `portfolios/utils.py:111-114` | A failed cover resize still saves an S3 path that doesn't exist |
| `portfolios/routes.py:441-443` | Removing the last collaborator writes the integer `0` into a string column |
| `learnings/utils.py:31` | `request_learnings` throws an IndexError when there are no remote supporters, so closeout shows an error after it has already saved |
| `availability/routes.py:92,128,164` and `emergencies/routes.py:241-243` | Week keys are inconsistent (padded and unpadded) and `week+1` overflows at year end |
| `availability/routes.py:84-116` | `handle_availability_submission` is never reached; the template posts to the duplicate `/availability/result/*` routes |
| `main/forms.py:16-34` | Search forms are defined but unused; product types don't match `config.PORTFOLIO_TYPES` |
| `users/utils.py:91-119` | `new_user_slack_alert` is never called |
