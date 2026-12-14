# SIMS Portal 2.0: requests

A **request** is a piece of work someone asks of the SIMS network for one emergency: "a 3W dashboard for the health cluster by Thursday", "a basemap of the three northern districts". Today these arrive by Slack DM, email and WhatsApp, or as GitHub issues in a response repository, and nobody can count them. 06-big-ideas.md (ideas 13 and 14, top-5 pick 3) calls the request "the one missing core object": it gives the operations room its board, gives field teams a front door, and gives the network its first delivery metric.

## The model

`WorkRequest` (table `work_request`; not `Request`, which would shadow Flask's `request` everywhere):

| Field | Why |
|---|---|
| `emergency_id` | Every request belongs to one response. The board lives on its operations room. |
| `title`, `details` | What is needed, in the requester's words. |
| `product_type` | The same list as product uploads (Map, Infographic, Dashboard...), so a request and the product that answers it line up. Optional: the requester often doesn't know. |
| `priority` | `urgent`, `high`, `normal` (default), `low`. Four levels; anything finer is noise during a response. |
| `due_date` | When it is needed. Optional; overdue requests are flagged. |
| `requester_name`, `requester_org_type`, `requester_org`, `requester_email` | Who asked: a National Society, IFRC, a partner, a field team, or SIMS itself. The email is only shown to coordinators and admins (it may belong to someone outside the network). |
| `requester_id` | Set when a signed-in member asked. |
| `source` | `portal` (a member's form), `intake` (the shared link), `api`. |
| `status`, `status_reason` | The lifecycle below. A reason is required to decline or to close without delivering. |
| `created_at`, `triaged_at`, `delivered_at`, `closed_at` | Timestamps for the metrics. |

Linked through tables: **assignees** (`work_request_assignee`: who, added by whom, whether they volunteered), **products** (`work_request_product`: the products that answer it) and **activity** (`work_request_event`: every status change, assignment, link and comment, with who and when). Activity rows are append-only; they are the request's history and its comment thread.

`RequestIntakeLink` holds the per-emergency link for people outside the network: an unguessable token (`secrets.token_urlsafe(24)`), who made it, when it was revoked, how often it was used.

## Lifecycle

```
           triage            assign / volunteer        start
  new ───────────────▶ triaged ──────────────▶ assigned ──────▶ in_progress
   │                     │  ▲                      │                │
   │                     │  └── last assignee ─────┘                │
   │                     │      leaves                              │ link a product
   └── decline ──────────┴──────────────┬───────────────────────────┤
       (reason)                         ▼                           ▼
                                    declined                    delivered ──close──▶ closed
                                        │                           │                  │
                                        └────── reopen (coordinator) ┴──────────────────┘
```

- **new**: just submitted. Only coordinators act on it: they triage (accept, set priority and due date) or decline with a reason.
- **triaged**: accepted, nobody on it yet. Any member can **volunteer**; coordinators assign.
- **assigned** / **in_progress**: someone owns it. The assignee (or a coordinator) moves it to in progress. When the last assignee leaves, it drops back to triaged.
- **delivered**: set by **linking a product**, never by hand, so "delivered" always points at the thing that was delivered. Linking a product to a request that is new or triaged also counts (work done before the request was formally picked up).
- **closed**: a coordinator closes a delivered request, or closes an open one with a reason ("no longer needed", "duplicate").
- **declined**: not something SIMS will do, with a reason the requester can be told.
- Coordinators can **reopen** delivered, closed and declined requests.

The transition table and its permission checks live in one function (`work_requests/service.py: change_status`), which the pages, htmx actions and `/api/v1` all call.

## Who can do what

All in `SIMS_Portal/permissions.py`:

| Action | Who |
|---|---|
| See an emergency's requests | Any member who can see the emergency (Removed emergencies: admins) |
| See the requester's email | The emergency's coordinators and admins, and the member who asked |
| Submit a request | Any member, for an emergency that is not Closed or Removed; anyone with a live intake link |
| Triage, assign, decline, close, reopen | The emergency's coordinators (with rights in force) and admins |
| Start, deliver (link a product), leave | The request's assignees, plus coordinators and admins |
| Volunteer | Any member, on a triaged request with nobody assigned, while the emergency is not closed |
| Comment | Any member who can see it |
| Make, share and revoke the intake link | Coordinators and admins |

Through `/api/v1`, a token never carries admin rights (as for every other endpoint): an admin's token acts with the rights the admin has as a member or coordinator.

## Field intake

A coordinator makes an intake link on the Requests tab and shares it with the field team. The page asks four things (what do you need, by when, who you are, how to reach you) and works on a poor connection: no JavaScript needed, one small page. It has CSRF protection, a hidden honeypot field, and a rate limit per IP (5 a minute, 20 an hour) and per link (60 a day). A revoked or unknown link and a link for a closed emergency all give the same "this link no longer works" page. Making a new link revokes the old one, so a leaked link is fixed in one click.

Each new request (from the link or from a member) notifies the emergency's active coordinators through `notify()` (kind `request_submitted`). Assignment by a coordinator notifies the assignee (`request_assigned`).

Decision for the project owner: the token is stored as is, not hashed, so coordinators can copy the link again later. It only lets someone submit a request, never read anything, so that seemed the right trade. Hashing it would mean "make a new link" every time someone loses it.

## Metrics

Per emergency, on the operations room: **received** (all requests), **delivered** (requests with a delivery time, including those since closed) and the **median time to deliver** (created to first product linked). The median, not the mean, so one request that sat for a month doesn't hide that most were done in a day. Declined requests count as received but not delivered.

## Where it shows

- **Operations room, Requests tab**: the board (open requests first, by priority then due date), with htmx actions per row and a drawer for details, activity and comments. Metrics at the top. GitHub issues stay below for teams who work there.
- **Your week** (home): requests assigned to you (overdue and due soon first), and for coordinators, new requests waiting for triage.
- **`/api/v1/requests`**: list and read, and `POST /api/v1/requests/{id}/status` to move one through the lifecycle.

## Not built yet

- Email acknowledgement and status updates back to an outside requester (the email is stored for it).
- Two-way sync with GitHub issues (06-big-ideas.md idea 13's "thin common layer").
- `request.overdue` reminders through the job queue.
- Linking a product from the upload form itself (today it is linked from the request).
