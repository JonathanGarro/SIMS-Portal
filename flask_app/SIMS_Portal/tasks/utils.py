from SIMS_Portal import db
from flask import current_app
from SIMS_Portal.models import Task, Log, Emergency, User
from sqlalchemy import func
from datetime import datetime
import requests

GITHUB_ORGANIZATION = 'Surge-Information-Management-Support'
GITHUB_API = 'https://api.github.com'
ISSUES_PER_PAGE = 100  # GitHub's maximum; its default is 30
MAX_PAGES = 50  # 5,000 issues: far more than any response repo, and a stop if pagination misbehaves


class GitHubSyncError(Exception):
    """Raised when an emergency's GitHub issues can't be fetched."""


def _log(message):
    db.session.add(Log(message=message, user_id=0))
    db.session.commit()


def fetch_repo_issues(repo_name):
    """
    Return every issue (open and closed) in a SIMS GitHub repository, following
    GitHub's pagination to the last page. Pull requests, which GitHub's issues
    endpoint also returns, are left out.

    Raises GitHubSyncError if any page can't be fetched, so a caller never acts on
    a partial list.
    """
    headers = {
        'Authorization': f"Bearer {current_app.config['GITHUB_TOKEN']}",
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
    }
    url = f'{GITHUB_API}/repos/{GITHUB_ORGANIZATION}/{repo_name}/issues'
    params = {'state': 'all', 'per_page': ISSUES_PER_PAGE}

    issues = []
    for _ in range(MAX_PAGES):
        try:
            response = requests.get(url, headers=headers, params=params, timeout=30)
        except requests.RequestException as e:
            _log(f'[ERROR] GitHub sync could not reach GitHub for {repo_name}: {e}')
            raise GitHubSyncError(f'Could not reach GitHub: {e}') from e

        if response.status_code != 200:
            _log(f'[ERROR] GitHub sync failed for {repo_name}. Status code: {response.status_code}. '
                 f'Response: {response.text[:500]}. URL: {url}')
            if response.status_code in (403, 429) and response.headers.get('X-RateLimit-Remaining') == '0':
                raise GitHubSyncError('GitHub rate limit reached. Try again later.')
            if response.status_code == 401:
                raise GitHubSyncError("GitHub rejected the Portal's access token (status 401). It may have expired or been revoked.")
            if response.status_code == 404:
                raise GitHubSyncError(f'GitHub repository "{repo_name}" was not found, or the Portal has no access to it.')
            raise GitHubSyncError(f'GitHub returned status {response.status_code}.')

        issues.extend(item for item in response.json() if 'pull_request' not in item)

        next_page = response.links.get('next', {}).get('url')
        if not next_page:
            return issues
        url, params = next_page, None  # the next link already carries the query string

    _log(f'[ERROR] GitHub sync for {repo_name} stopped after {MAX_PAGES} pages.')
    raise GitHubSyncError(f'Repository has more than {MAX_PAGES * ISSUES_PER_PAGE} issues; sync stopped.')


def _task_fields(issue):
    return {
        'name': issue['title'],
        'state': issue['state'],
        'created_by_gh': issue['user']['login'] if issue.get('user') else None,
        'url': issue['html_url'],
        'assignees_gh': ','.join(assignee['login'] for assignee in issue.get('assignees') or []),
        'created_at': datetime.strptime(issue['created_at'], '%Y-%m-%dT%H:%M:%SZ'),
    }


def get_issues(repo_name):
    """
    Sync an emergency's GitHub issues into the Task table: add new issues, update
    changed ones, and delete tasks whose issue no longer exists on GitHub.

    Nothing in the database changes unless every page of issues was fetched.

    Returns:
        dict: counts of tasks added, updated and deleted.

    Raises:
        GitHubSyncError: if no repo is set, GitHub is unreachable, or it returns an error.
    """
    if not repo_name:
        raise GitHubSyncError('No GitHub repository is set for this emergency.')

    issues = fetch_repo_issues(repo_name)

    existing = {task.task_id: task for task in Task.query.filter(Task.repo == repo_name)}
    added = updated = 0

    for issue in issues:
        fields = _task_fields(issue)
        task = existing.pop(issue['number'], None)
        if task is None:
            db.session.add(Task(task_id=issue['number'], repo=repo_name, **fields))
            added += 1
            continue
        changed = False
        for field, value in fields.items():
            if getattr(task, field) != value:
                setattr(task, field, value)
                changed = True
        if changed:
            task.date_modified = datetime.utcnow()
            updated += 1

    # whatever is left in `existing` was not on GitHub: the issue was deleted or transferred
    for task in existing.values():
        db.session.delete(task)
    deleted = len(existing)

    db.session.commit()
    _log(f'[INFO] GitHub sync for {repo_name} succeeded. {len(issues)} issues on GitHub. '
         f'Added: {added}. Updated: {updated}. Deleted: {deleted}.')

    return {'issues': len(issues), 'added': added, 'updated': updated, 'deleted': deleted}


def github_issues_for_repo(repo_name):
    """
    The synced issues of one repository, for display, oldest issue number first.
    Each carries `assignees`: a list of (login, User or None), so an assignee who
    isn't matched to a Portal member can still be shown by GitHub username.
    """
    if not repo_name:
        return []
    tasks = Task.query.filter(Task.repo == repo_name).order_by(Task.task_id.asc()).all()

    logins = {login.strip() for task in tasks for login in (task.assignees_gh or '').split(',') if login.strip()}
    members = {}
    if logins:
        for user in User.query.filter(func.lower(User.github).in_([login.lower() for login in logins])):
            members.setdefault(user.github.lower(), user)

    for task in tasks:
        task.assignees = [
            (login.strip(), members.get(login.strip().lower()))
            for login in (task.assignees_gh or '').split(',') if login.strip()
        ]
    return tasks


def refresh_all_active_githubs():
    """
    Sync GitHub issues for every active emergency that has a repository set.
    A failure for one emergency is logged and doesn't stop the others; once all
    have been tried, GitHubSyncError is raised naming the ones that failed.
    """
    active_emergencies = db.session.query(Emergency).filter(
        Emergency.emergency_status == 'Active',
        Emergency.github_repo.isnot(None),
        Emergency.github_repo != '',
    ).all()

    succeeded, failed = [], []
    for emergency in active_emergencies:
        try:
            get_issues(emergency.github_repo)
            succeeded.append(emergency.emergency_name)
        except Exception as e:
            db.session.rollback()
            failed.append(f'{emergency.emergency_name}: {e}')
            _log(f'[ERROR] refresh_all_active_githubs() could not sync {emergency.emergency_name}: {e}')

    _log(f'[INFO] refresh_all_active_githubs() synced {len(succeeded)} active emergencies'
         + (f'; {len(failed)} failed. {" ".join(failed)}' if failed else '.'))
    if failed:
        # the others were synced; raising marks the run as failed on the Scheduled Jobs page
        raise GitHubSyncError(f'{len(failed)} of {len(active_emergencies)} emergencies could not be synced. {" ".join(failed)}')
    return None
