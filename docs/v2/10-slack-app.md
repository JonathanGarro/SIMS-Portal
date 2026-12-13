# SIMS Portal 2.0: the Slack app (Slack as a front door)

Status: built on `v2/ideation` (phase 2 of the roadmap, workstream G). **No Slack app was created or changed.** This page is what an admin of the SIMS Slack workspace needs to set one up, and what the code expects. The workflow design is in [04-workflows.md](04-workflows.md) §3.2, §9.2 and §13.6.

| Feature | Code | Switched on by |
|---|---|---|
| Sign in with Slack (OpenID Connect) | `SIMS_Portal/slack/signin.py`, button in `templates/login.html` (2.0 only) | `SLACK_CLIENT_ID`, `SLACK_CLIENT_SECRET`, `SLACK_TEAM_ID` |
| Buttons in Slack DMs: product reviews, member approvals | `slack/actions.py`, `slack/blocks.py`, `slack/routes.py` (`POST /slack/interactions`) | `SLACK_SIGNING_SECRET` + the existing bot token `SIMS_PORTAL_SLACK_BOT` |
| Weekly availability question | `slack/tasks.py` (`send_availability_prompts`), `scheduler.JOBS` (`run_slack_availability_prompts`, Fridays 10:00 New York) | the two above; `SLACK_AVAILABILITY_PROMPTS=0` turns it off |

With none of these set, nothing changes: the sign-in button is hidden, `/login/slack*` and `/slack/interactions` answer 404, and notifications go out as plain text, as before.

Migration `g3s1a7c4b2e9` adds one table, `slack_message` (where each message with buttons was sent, and its outcome once settled).

---

## 1. Creating the app (by hand, once)

Use one Slack app for the bot and sign-in, or keep the existing bot app and add these settings to it. Keep **separate apps for production and dev/preview** so a dev server never receives production clicks.

### 1.1 Basic information

- Copy the **Signing Secret** into `SLACK_SIGNING_SECRET` (Secrets Manager, both web and worker services).
- Copy the **Client ID** and **Client Secret** into `SLACK_CLIENT_ID` and `SLACK_CLIENT_SECRET`.
- Find the workspace id (`T…`, in the workspace's URL or `auth.test`) and set `SLACK_TEAM_ID`. Sign-ins and clicks from any other workspace are refused.

### 1.2 OAuth & Permissions

**Redirect URLs** (Sign in with Slack):

| Environment | Redirect URL |
|---|---|
| Production | `https://rcrcsims.org/login/slack/callback` |
| Local / preview | `http://localhost:5000/login/slack/callback` (dev app only) |

If the public URL differs from what Flask sees behind the load balancer, set `SLACK_OIDC_REDIRECT_URI` to the exact URL registered here (or set `PROXY_FIX_HOPS` so the scheme and host are right).

**User token scopes** (OpenID Connect; the Portal never stores the user token): `openid`, `email`, `profile`.

**Bot token scopes**, existing and new:

| Scope | Why | New? |
|---|---|---|
| `chat:write` | DMs, channel posts, `chat.update` (updating every copy of a review request) | existing |
| `im:write` | Opening DMs with members | check it is there |
| `users:read` | Registration's Slack ID check (`users.list`) | existing |
| `users.profile:read` | Profile photos | existing |
| `channels:manage`, `channels:read` | Creating response channels | existing |

`views.open` (the "Reject…" modal) and `response_url` replies need no extra scope.

### 1.3 Interactivity & Shortcuts

- **Interactivity: On.**
- **Request URL:** `https://rcrcsims.org/slack/interactions`
- No shortcuts or select-menu options URL are used yet.

### 1.4 Event subscriptions and slash commands

None yet. The `/sims available mon tue` slash command and the Events API (`/slack/events`) in 04 §3.2 / 05 §2.9 are not built; they would reuse `slack/signature.py` and the action registry.

### 1.5 App Home

Turn on the **Messages tab** so members can receive DMs from the app (it is how the bot DMs today).

---

## 2. Sign in with Slack

1. `/login/slack` stores a random `state` and `nonce` in the session and redirects to `https://slack.com/openid/connect/authorize` with `scope=openid email profile` and `team=SLACK_TEAM_ID`.
2. `/login/slack/callback` requires the same `state` (single use, 10 minutes), exchanges the code at `https://slack.com/api/openid.connect.token` (server to server, TLS) and checks the ID token's `iss` (`https://slack.com`), `aud` (our client id), `exp`, `nonce` and `https://slack.com/team_id`. The token's signature is not checked against Slack's keys: it comes straight from the token endpoint over TLS, which OpenID Connect Core 3.1.3.7 allows.
3. Matching, in order:
   - an account whose `slack_id` is the Slack user id;
   - otherwise an account with the same email address **only if Slack marks it verified**; its empty `slack_id` is then filled in. An account already linked to a different Slack user is refused.
4. **Nobody is created.** An unknown Slack user is sent to `/register` with first name, last name, verified email and Slack ID filled in; an admin approves them as before (and now gets a Slack DM with an Approve button).
5. Pending and Removed accounts are refused with the same messages as the password login. Inactive accounts are reactivated. The log line is `User N logged in with Slack.`, which the inactivity jobs count as a login. The 16-character password policy still applies to the account (a non-compliant member is sent to change it, as with a password login).

## 3. Interactive messages

`POST /slack/interactions` (CSRF-exempt; Slack signs instead):

1. **Signature**: `X-Slack-Signature` must equal `v0=` + HMAC-SHA256(signing secret, `v0:<X-Slack-Request-Timestamp>:<raw body>`), compared with `hmac.compare_digest`, and the timestamp must be within 5 minutes of now (replays of captured requests fail). Failures answer 401 and are logged.
2. **Workspace**: `team.id` must be `SLACK_TEAM_ID` (403 otherwise).
3. **Who**: `user.id` is mapped to exactly one Portal account by `User.slack_id`; Pending, Removed, unknown or duplicated IDs get a private "isn't linked" note.
4. **Permission**: the same `permissions.py` rule as the web route: `can_review_products` (coordinators with rights in force, and admins) for products, `can_approve_members` (admins) for registrations. Refusals are a private note; nothing changes.
5. **Idempotency**: product decisions go through `portfolios.reviews.decide_product_review(..., via='slack')`, the same function as the website (row lock, `ProductReviewEvent`, log, notifications); member approvals lock the user row. A decision is only taken if the record is still waiting. A second click, by anyone, replaces the message with the outcome and says privately "Already done: Approved by K. Example on 13 Dec at 14:02 UTC."
6. **Updating in place**: every copy of a request shares a `ref` (`product_review:<id>`, `member_approval:<id>`) recorded in `slack_message` when sent. On a decision, the clicked copy is replaced through its `response_url` and every other copy is updated with `chat.update` (job `slack_update_copies`).

Slack wants an answer within 3 seconds, so Slack calls are queue jobs (`slack_respond`, `slack_update_copies`). The one exception is `views.open` for the "Reject…" modal, which must use the click's `trigger_id` within 3 seconds and is called in the request (2.5 s timeout; on failure the member gets a link to the Portal's review page).

| Message | Sent to | Buttons |
|---|---|---|
| Public sharing request (`product_review_requested`) | **every** coordinator of the emergency with rights in force (was: only the latest) | Approve · Reject… (modal: a reason from `portfolios.reviews.REJECT_REASONS` plus a note, required for "Another reason") · Open in Portal |
| New registration (`member_registered`, new) | every active admin | Approve · Open in Portal |
| Availability (`availability_request`, new) | members on open responses, weekly | Weekdays (Mon–Fri) · Same as this week (when reported) · Not available · Pick days… (Portal) |
| `product_approved` / `product_rejected` (from the reviews workstream, only with `NOTIFY_PRODUCT_DECISIONS=1`) | the uploader (and collaborators on approval) | View product |
| `account_approved`, `product_uploaded` | as before | Open the Portal / View product |

Buttons are only sent when `SLACK_SIGNING_SECRET` is set; email always gets the plain-text version.

## 4. Weekly availability

- `run_slack_availability_prompts` (Fridays 10:00 America/New_York) enqueues `send_availability_prompts`, which asks every **Active** member with an assignment (not Removed, running into next week) on an emergency that is not Closed or Removed. One message per member covers all their responses; the idempotency key `availability_request:<user>:<monday>` stops a second run sending it twice.
- It goes through `notify()`, so preferences apply: `none` for `availability_request` (or `*`) turns it off; `email` sends links instead.
- One tap writes `Availability` rows exactly as the website does (`availability/store.py`: `timeframe` = ISO `YYYY-W` of that week's Monday, `dates` = the readable-day list), one per response, replacing what was there. The message then shows "Saved for Mon 14 – Sun 20 Dec: Mon–Fri for …" with the buttons still there to change it.
- Clicks for a week that is over, for responses that have closed or that the member is no longer on, save nothing and say why.

## 5. Settings

| Setting | Default | |
|---|---|---|
| `SLACK_TEAM_ID` | unset | Required for sign-in; checked on clicks when set |
| `SLACK_CLIENT_ID`, `SLACK_CLIENT_SECRET` | unset | Sign in with Slack |
| `SLACK_OIDC_REDIRECT_URI` | `<site>/login/slack/callback` | Override behind proxies |
| `SLACK_SIGNING_SECRET` | unset | Buttons and `/slack/interactions` |
| `SLACK_AVAILABILITY_PROMPTS` | `1` | `0` stops the weekly question |
| `ROOT_URL` | `https://rcrcsims.org` | Links in messages |

## 6. Tests

`tests/test_slack.py`: Slack's documented signature example; forged, tampered, stale, future and malformed signatures (function and endpoint); other workspaces; the permission matrix (coordinator, admin, uploader, expired coordinator, unknown, pending, removed, duplicated Slack ID); second clicks and replayed requests; every copy updated; the reject modal (reason required, permission rechecked on submit, already-done); member approvals; availability storage read back by the site's readers, the weekly job, opt-out, closed emergencies, one-tap buttons and refusals; Sign in with Slack (hidden until configured, state, nonce, audience, issuer, expiry, workspace, verified vs unverified email, no account creation, account statuses). All Slack HTTP is faked.

## 7. Left for later

- Prompts at 10:00 in each member's own time zone (`User.time_zone`) instead of New York; the Monday reminder; "Pick days…" as a Slack modal.
- `/sims` slash command and Events API.
- Email fallback with signed one-click links (04 §13.6) instead of plain links.
- Decisions taken on the website don't update the Slack copies yet: the web routes could call `slack.tasks.mark_resolved` + enqueue `slack_update_copies` after `decide_product_review` / `approve_user`. Member approval on the web (`users/routes.py approve_user`) and in Slack (`slack.actions.decide_member`) are still two code paths.
- SLA nudges (48 h) and escalation to the admin inbox.
