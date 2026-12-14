# SIMS Portal 2.0: background jobs, file storage and notifications

Status: built on `v2/ideation` (phase 1, "Foundations", in [00-overview.md](00-overview.md)). Nothing here has been deployed and no AWS resources were created. Section 6 lists the infrastructure changes production needs, in order.

Three pieces of plumbing that the automatic covers, Slack actions, GO sync and the inbox all need:

| Piece | Code | Tables |
|---|---|---|
| Job queue and worker | `SIMS_Portal/jobs/` (`__init__.py` API, `worker.py` loop and cron, `cli.py`, `scheduled.py`) | `job` |
| File storage | `SIMS_Portal/storage.py`; product uploads in `portfolios/utils.py`, cover jobs in `portfolios/tasks.py` | `product_asset` |
| Notifications | `SIMS_Portal/notifications/` (`__init__.py` API and messages, `email.py`) | `notification_log`, `notification_preference` |

Migration `d1a7c3e9f5b2` adds the four tables. It changes nothing existing.

---

## 1. Job queue

No Redis or SQS: jobs are rows in Postgres, which the app already has. At SIMS's volume (tens of uploads and a few hundred messages a day) one worker is plenty.

```python
from SIMS_Portal.jobs import task, enqueue, PermanentError

@task('generate_cover', max_attempts=3, timeout=120, backoff_base=60)
def generate_cover(product_id, placeholder=True):
    ...                       # load what you need by id; return something JSON-friendly

enqueue('generate_cover', product_id=42)                          # now
enqueue('remind_reviewers', delay=48 * 3600, emergency_id=7)      # later
enqueue('generate_cover', idempotency_key='cover:42:upload', product_id=42)  # at most once
```

How it behaves:

- **Claiming.** A worker runs one `UPDATE job ... WHERE id = (SELECT id ... ORDER BY run_at, id LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING id`, so two workers never take the same job and never wait on each other's locks. The claim is committed before the task runs.
- **Retries.** A task that raises is retried after `backoff_base × 2^(attempt-1)` seconds (±20% jitter, capped at `backoff_max`) until it has used `max_attempts`, and is then `failed` with the traceback in `last_error`. Raise `PermanentError` to fail at once (bad input, missing record).
- **Statuses:** `queued` → `running` → `succeeded` / `failed` (or back to `queued` for a retry). `result` keeps what the task returned if it is JSON-friendly (the backfill's counts, for example).
- **Idempotency.** A second `enqueue` with a key already used returns the first job and adds nothing. Keys are permanent while the row exists, so build them from what makes the work unique (`cover:<product>:upload`, `schedule:<job>:<fire time>`).
- **Dead workers.** A job still `running` `JOBS_LOCK_TIMEOUT` seconds (default 30 min) after it was claimed is claimed again and counts as an attempt.
- **Timeouts.** The worker stops a task after its `timeout` (SIGALRM, worker main thread only).
- **Transactions.** `enqueue()` commits by default so the worker sees the job at once. `commit=False` adds the job inside the caller's transaction (it only exists if the caller commits).
- **Eager mode** (`JOBS_EAGER=1`): `enqueue()` runs a job that is due now straight away, in the same process, through the same bookkeeping. Tests and local dev (`FLASK_DEBUG=1`) use it, and so does the 2.0 preview, so no worker is needed there. Delayed jobs still wait for a worker.

Commands (all in the same image):

| Command | What it does |
|---|---|
| `flask worker` | Run jobs until SIGTERM/SIGINT, which finishes the job in hand first. `--burst` stops when nothing is due; `-q heavy` picks a queue; `--schedule/--no-schedule` overrides `SCHEDULER_IN_WORKER`. Touches `JOBS_HEARTBEAT_FILE` (default `/tmp/sims-worker.alive`) every 30 s for the health check. |
| `flask jobs status` | Counts by task and status, and the latest failures. |
| `flask jobs retry <id>` | Queue a failed job again. |
| `flask jobs prune --days 30` | Delete finished jobs older than that. |
| `flask backfill-covers [--dry-run] [--limit N]` | See section 3. |

Settings: `JOBS_EAGER` (default on with `FLASK_DEBUG=1`, off otherwise), `JOBS_LOCK_TIMEOUT` (1800), `JOBS_POLL_INTERVAL` (2 s), `SCHEDULER_IN_WORKER` (off).

### Adding a task

Put it in the module it belongs to (`portfolios/tasks.py`, `notifications/__init__.py`) and add that module to `TASK_MODULES` in `jobs/__init__.py` if it is new, so both the web process and the worker register it. Pass ids, not model objects.

## 2. Moving the scheduled jobs off the web process

**Today:** `scheduler.py` starts APScheduler inside one gunicorn worker per host (file lock), with five cron jobs (surge alerts, badges, two inactive-member jobs, GitHub sync). Each run is recorded in `job_run` and shown on the admin Scheduled Jobs page. This ties the jobs to the web container: the web service can't run two tasks without doubling them, and a deploy or crash in the middle of a run loses it silently.

**Built (behind a switch):** with `SCHEDULER_IN_WORKER=1`,

- the web process does not start APScheduler (`init_scheduler` returns early);
- `flask worker` reads the same `scheduler.JOBS` list. When a run falls due it enqueues `run_scheduled_job(job_id=...)` with the key `schedule:<job id>:<fire time UTC>`, so with two workers only one job is added. The task calls the existing `run_and_record`, so `job_run` and the Scheduled Jobs page work unchanged;
- scheduled runs get one attempt (as before; the next run retries) and an hour's timeout. A missed run while no worker is up is not caught up, as with APScheduler.

The default is off, so nothing changes until the worker service exists. The admin "Manual refresh" buttons still run inline in the web request; moving them to `enqueue('run_scheduled_job', ...)` is a small follow-up once the worker is live.

Steps: deploy the worker (section 6), set `SCHEDULER_IN_WORKER=1` on **both** services, redeploy. To go back, set it to 0 on the web service.

## 3. File storage and covers

```python
from SIMS_Portal.storage import get_storage
storage = get_storage()                        # LocalStorage or S3Storage, from STORAGE_BACKEND
storage.put(key, bytes_or_file, content_type)  # store
data, content_type = storage.read(key)         # read (NotFound if missing)
storage.exists(key), storage.size(key), storage.delete(key)
storage.url(key, filename)                     # S3: presigned GET; local: None
storage.download_response(key, filename)       # S3: 302 to a presigned URL; local: the file
```

| Setting | Default | Notes |
|---|---|---|
| `STORAGE_BACKEND` | `local` with `FLASK_DEBUG=1`, otherwise `s3` | The old `PORTFOLIO_LOCAL_STORAGE` / `SIMS_PORTFOLIO_LOCAL_STORAGE=1` switch still means local. |
| `STORAGE_LOCAL_ROOT` | `flask_app/instance/storage` (gitignored) | Tests use a temp folder. |
| `STORAGE_BUCKET` | `sims-portal-uploads` | The bucket already used for covers and profile photos. |
| `STORAGE_REGION` | the task's `AWS_REGION` | Presigned URLs are SigV4. |
| `STORAGE_PRESIGN_SECONDS` | 300 | Download links are issued per click, after the permission check, so short is fine. |
| `PRODUCT_DROPBOX_MIRROR` | on | Only acts with the S3 backend and Dropbox credentials. |

Keys:

```
products/originals/<type>-user<id>-<hex>.<ext>       product files (private; never served by /uploads)
portfolio_cover_images/<type>-user<id>-<hex>.<ext>    covers, uploaded or generated (as today)
```

The cover keys keep today's names, so every template that tells real covers from the old `'<FORMAT>.png'` placeholders keeps working. `product_asset` records each file per product (`kind` = `original` or `cover`, plus name, type, size and, for covers, width, height and whether it was uploaded or generated). 04 §13.1 sketches `products/<id>/v<n>/...` keys and a `product_version` table; those come with versioning. `product_asset.product_id` can then become a version id.

### Upload flow now

1. The member submits the form (the drag-and-drop form is unchanged: one multipart POST).
2. The web request stores the file in storage and, if the member added a cover, resizes and stores that. It creates the product and its `product_asset` rows and commits. If storing fails, nothing is saved and the form comes back with the member's input and an error.
3. With no uploaded cover, the product starts with the `'<FORMAT>.png'` placeholder (pages draw a type tile) and `generate_cover` is enqueued. The worker reads the original, renders page 1 of a PDF, the image itself, or a title card (`covers.py`, unchanged), stores it and sets `image_file`. A storage error is retried.
4. If Dropbox mirroring is on, `mirror_product_to_dropbox` uploads the file to `/SIMS Portal/Portfolio/` and saves the shared link in `dropbox_file`, as the upload used to do inside the request. The "Source files on Dropbox" button appears once that has run.
5. Notifications go out through the queue (section 4).

Downloads (`/portfolio/download/<id>`) check `can_view_product` first, as before, then redirect to a presigned S3 URL (or stream the local file), named after the product title. Products from before this change keep working: their file is looked for in the old `static/assets/portfolio/` folder, and their Dropbox link is unchanged. `/uploads/<key>` now refuses anything under `products/`, so members-only files can't be fetched through the unauthenticated proxy.

### Backfill

`flask backfill-covers --dry-run` counts products that are not removed and have no cover. `flask backfill-covers` enqueues one `backfill_covers` job, which enqueues a `generate_cover(placeholder=False)` job per product. Each one reads the file from storage, the old local folder or, failing those, the product's Dropbox shared link (Dropbox API, with the existing credentials). If there is no readable file, or only a title card could be made, the product is left alone, because pages already draw a type tile. Each run uses its own idempotency keys, so a second run retries what the first could not do. The counts are in the backfill job's `result` (`flask jobs status`).

## 4. Notifications

```python
from SIMS_Portal.notifications import notify
notify(user, 'account_approved', approver_name='K. Example')
```

- **Kinds** are message functions in `notifications/__init__.py` (`@message('kind')`), returning a subject and Slack-formatted text. Email gets a plain-text version (`<url|label>` becomes `label (url)`).
- **Delivery** runs as a `deliver_notification` job, so a slow or broken Slack no longer holds up the page, and a Slack outage or rate limit is retried (4 attempts, from 1 minute).
- **Channels**, in order: Slack DM if the member has a Slack ID, then email if `MAIL_SERVER` is set. A Slack error that retrying won't fix (`user_not_found`, `account_inactive`, a bad token...) falls through to email.
- **Preferences:** `set_preference(user_id, 'auto' | 'slack' | 'email' | 'none', kind='*')`, per kind or for everything. There is no settings page yet. The table and API are ready for one on the profile page.
- **Log:** every delivery writes a `notification_log` row: `sent` (with the channel), `skipped` (with why: no Slack ID and no email set up, turned off) or `failed` (after the last retry).
- `users/utils.py` gained `post_slack_dm()`, which raises `SlackSendError`. `send_slack_dm()` now wraps it and behaves exactly as before (returns True/False and logs to `log`), so its 15 other callers are untouched.

Wired through it so far, with the same recipients and the same wording as before:

| Spot | Kind | Who |
|---|---|---|
| Admin approves a registration (`users/routes.py approve_user`) | `account_approved` | The new member |
| Product uploaded from an assignment (`portfolios/routes.py`) | `product_uploaded` | The credited member |
| Same, when public sharing was requested | `product_review_requested` | The emergency's latest SIMS Remote Coordinator |

**Product reviews** (`portfolios/reviews.py`, migration `l3a9c5e1d7f2`): `decide_product_review(product, reviewer, outcome, reason=None, note=None, via='web')` and `resubmit_product_review(product, member, note=None)` are the only way a review decision is made, for the web pages and the Slack buttons alike. They check permissions, require a reason (from `REJECT_REASONS`, plus a note for "other") to reject, record each step in `product_review_event` (who, when, outcome, reason, how long it waited, web or Slack) and log it. The kinds `product_approved` (uploader and collaborators) and `product_rejected` (uploader, with the reason) and the coordinator message on resubmission are sent **only when `NOTIFY_PRODUCT_DECISIONS=1`**. It is off by default, because today nobody is told; turn it on when the wording has been agreed. Waiting time runs from `portfolio.review_requested_at` (a resubmission) or `created_at`, and shows on the review page, the emergency page and the admin inbox (48 h target, 5-day escalation).

**Settings page:** `/profile/notifications` (account menu, "Notifications"): a default channel and, per kind, "same as default", Slack then email, Slack only, email only or off. It also lists the member's last 10 notifications from `notification_log`. A new kind needs an entry in `KIND_LABELS` (a test checks).

**Email.** Nothing sends email today (`Flask-Mail` is in `requirements.txt` but never imported). The fallback uses the standard library's `smtplib`, set up with `MAIL_SERVER`, `MAIL_PORT` (587), `MAIL_USE_TLS` (on), `MAIL_USERNAME`, `MAIL_PASSWORD` and `MAIL_DEFAULT_SENDER`. While `MAIL_SERVER` is unset, members without Slack are logged as skipped, which matches today's behaviour. Once it is set, they start getting these messages by email.

## 5. Tests

`tests/test_jobs.py` (enqueue, eager and queued modes, idempotency, ordering and queues, backoff and final failure, permanent errors, timeouts, dead-worker recovery, **two real connections claiming with SKIP LOCKED**, worker burst, CLI, cron schedule with two workers, `SCHEDULER_IN_WORKER`), `tests/test_storage.py` (local backend, key safety, S3 through botocore's `Stubber` and offline presigning, download permissions and redirects, `/uploads` refusing product files, the cover route), `tests/test_cover_jobs.py` (cover from storage, old folder and Dropbox; skips; backfill end to end; Dropbox mirror and retry) and `tests/test_notifications.py` (Slack, email fallback, skipped, permanent and transient Slack errors, preferences, the three wired spots). No network: Slack, SMTP, S3 and Dropbox are faked. `moto` is not needed.

The test configuration sets `JOBS_EAGER`, `STORAGE_BACKEND='local'` with a temp folder, and no Slack token or mail server.

## 6. What production needs (not done; nothing was created)

Order matters: with `JOBS_EAGER` off (the production default) and no worker, covers, Dropbox links and notifications would wait in the queue.

### 6.1 Database

- `flask db upgrade` (new tables only). Each worker holds one connection (plus the web services' pools); check RDS `max_connections` has room for 1-2 more.

### 6.2 S3 (`sims-portal-uploads`)

- Block Public Access on (all four settings). Objects are read through the app (`/uploads`) or presigned URLs, never public URLs.
- Default encryption SSE-S3 (the AWS default since 2023; confirm). If you switch to SSE-KMS, the task role also needs `kms:Decrypt`/`kms:GenerateDataKey` on the key.
- Versioning on, so an overwritten or deleted product file can be recovered.
- Lifecycle rules: abort incomplete multipart uploads after 7 days; expire noncurrent versions after 90 days; optionally move `products/originals/` to Standard-IA after 180 days.
- CORS is not needed yet. It will be for direct browser-to-S3 uploads (04 §13.2): allow `PUT`/`POST` from `https://rcrcsims.org` only.

### 6.3 IAM

Both services should use an ECS **task role** (not access keys in env vars). Web task role, added to what it has today for profile photos and covers:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ProductFilesAndCovers",
      "Effect": "Allow",
      "Action": ["s3:PutObject", "s3:GetObject"],
      "Resource": [
        "arn:aws:s3:::sims-portal-uploads/products/*",
        "arn:aws:s3:::sims-portal-uploads/portfolio_cover_images/*"
      ]
    }
  ]
}
```

Worker task role: `s3:GetObject` on `products/*` and `s3:PutObject` + `s3:GetObject` on `portfolio_cover_images/*` (04 §13.1: renderers get no other write rights). `s3:GetObject` also covers `HeadObject`.

Give both roles `s3:ListBucket` on `arn:aws:s3:::sims-portal-uploads` (the bucket, not its objects; it only lets the role list key names). Without it S3 answers 403 instead of 404 for a missing key, and the code treats 403 as a real error rather than "not there" (a cover job would retry instead of moving on).

Presigned URLs are signed with the task role's temporary credentials. They stop working when those credentials rotate (hours), which is far longer than the 5-minute links.

### 6.4 ECS worker service

A second service in the same cluster, from the **same image and task definition family** as the web service:

| Setting | Value |
|---|---|
| Command override | `["flask", "worker"]` (the image already sets `FLASK_APP=run.py`) |
| Desired count | 1 (2 is safe: SKIP LOCKED plus schedule idempotency keys) |
| Load balancer, port mappings | none |
| CPU / memory | 1 vCPU / 2 GB (PDF rendering; 04 §13.1) |
| `stopTimeout` | 120 s (the longest the worker gets to finish its current job on deploy) |
| Health check | `["CMD-SHELL", "test $(( $(date +%s) - $(stat -c %Y /tmp/sims-worker.alive) )) -lt 120"]` |
| Environment and secrets | Same as web (database URL, `SECRET_KEY`, Slack bot token, Dropbox, GitHub, GO, heartbeat URLs), plus the settings below |
| Network | Same subnets and security group as web: egress to RDS on 5432 and to the internet (Slack, Dropbox, GO, GitHub) |
| Logs | Its own CloudWatch log stream prefix, e.g. `worker` |
| Deploy | In the same pipeline step as web (see `DEPLOYING.md`), after the migration |

Environment for **both** services once the worker runs: `STORAGE_BACKEND=s3` (default), `JOBS_EAGER=0` (default), `SCHEDULER_IN_WORKER=1`. Optional: `MAIL_*` from Secrets Manager.

### 6.5 Email (optional, when wanted)

Amazon SES in the same region: verify the `rcrcsims.org` domain (DKIM CNAMEs, SPF and a DMARC record), request production access (out of the sandbox), create SMTP credentials and store them in Secrets Manager as `MAIL_USERNAME` / `MAIL_PASSWORD`, then set `MAIL_SERVER=email-smtp.<region>.amazonaws.com`. Choose the sender (`MAIL_DEFAULT_SENDER`, default `SIMS Portal <no-reply@rcrcsims.org>`).

### 6.6 Rollout

1. Deploy the image with the migration; keep `JOBS_EAGER=1` on the web service for this first deploy, so jobs run inline as before while the worker doesn't exist yet.
2. Create the worker service; watch `flask jobs status` (ECS Exec or a one-off task) and its logs.
3. Set `JOBS_EAGER=0` and `SCHEDULER_IN_WORKER=1` on both services and redeploy. Check the Scheduled Jobs page after the next run of each job.
4. Run `flask backfill-covers --dry-run`, then `flask backfill-covers`, as a one-off ECS task (`run-task` with the command override), and follow it with `flask jobs status`.
5. Later: prune old jobs weekly (`flask jobs prune`, or add it to `scheduler.JOBS`), and set a CloudWatch metric filter and alarm on `failed for good` in the worker logs.

**Rollback:** `SCHEDULER_IN_WORKER=0` and `JOBS_EAGER=1` on the web service put everything back in the web process. Scale the worker to 0.

## 7. Left for later

- Direct browser-to-S3 upload with progress (presigned POST), a "Generating preview…" state, and a cover status the page can poll (04 §13.1-13.2).
- A Scheduled Jobs page section for the queue (counts, failures, a retry button) in place of the CLI.
- The remaining ~15 `send_slack_dm` callers, and Slack Block Kit buttons (04 §13.6).
- The admin Manual refresh buttons through the queue.
- Webhooks (GitHub, Slack) that verify, enqueue and return 2xx (05 §3).
- Storing old local and Dropbox originals in S3 during the backfill, so every product has an `original` asset.
