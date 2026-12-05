"""Retry only trusted, same-day workflows that never acquired a runner."""
import json
import os
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

WORKFLOWS = ('daily-tech-history.yml', 'daily-youtube-summary.yml', 'daily-tech-files.yml', 'daily-hot-news.yml')
MAX_ATTEMPTS = 3
ET = ZoneInfo('America/New_York')


def eligible(run, jobs, annotations, repository, now):
    if (run.get('status') != 'completed' or run.get('conclusion') != 'failure'
            or run.get('run_attempt', 1) >= MAX_ATTEMPTS
            or run.get('head_branch') != 'main'
            or run.get('event') not in {'schedule', 'workflow_dispatch'}
            or run.get('head_repository', {}).get('full_name') != repository
            or run.get('path', '').split('@')[0] not in {'.github/workflows/' + p for p in WORKFLOWS}):
        return False
    created = datetime.fromisoformat(run['created_at'].replace('Z', '+00:00'))
    if created.astimezone(ET).date() != now.astimezone(ET).date():
        return False
    # Even one started step or allocated runner could have performed side effects.
    if not jobs or any(j.get('steps') or j.get('runner_id') != 0
                       or j.get('conclusion') not in {'cancelled', 'failure'} for j in jobs):
        return False
    return all(any('not acquired by Runner' in a.get('message', '')
                   for a in annotations.get(j['id'], [])) for j in jobs)


class GitHub:
    def __init__(self, repository, token):
        self.base = 'https://api.github.com/repos/' + repository
        self.token = token

    def request(self, path, method='GET', **query):
        url = self.base + path + ('?' + urlencode(query) if query else '')
        req = Request(url, method=method, headers={
            'Authorization': 'Bearer ' + self.token,
            'Accept': 'application/vnd.github+json',
            'X-GitHub-Api-Version': '2022-11-28',
            'User-Agent': 'Cronisphere-runner-recovery'})
        with urlopen(req, timeout=30) as response:
            data = response.read()
            return json.loads(data) if data else {}

    def pages(self, path, key=None, **query):
        result = []
        for page in range(1, 11):
            data = self.request(path, per_page=100, page=page, **query)
            items = data[key] if key else data
            result.extend(items)
            if len(items) < 100:
                return result
        raise RuntimeError('Refusing recovery with incomplete paginated evidence')


def recover(api, repository, now, trigger_id=None):
    since = (now - timedelta(days=1)).astimezone(timezone.utc).isoformat()
    retried = []
    for workflow in WORKFLOWS:
        runs = api.pages('/actions/workflows/' + workflow + '/runs', 'workflow_runs', created='>=' + since)
        candidates = [r for r in runs if r.get('conclusion') == 'failure'
                      and (trigger_id is None or r['id'] == trigger_id)]
        # At most one recovery per workflow per sweep; preserve the most recent slot.
        for candidate in sorted(candidates, key=lambda r: r['created_at'], reverse=True):
            run = api.request('/actions/runs/' + str(candidate['id']))
            if any(r['id'] != run['id'] and (r['status'] != 'completed' or
                   (r['created_at'] > run['created_at'] and r['event'] == 'schedule'
                    and r.get('conclusion') == 'success')) for r in runs):
                continue
            if run.get('run_attempt', 1) >= MAX_ATTEMPTS or run['status'] != 'completed':
                continue
            jobs = api.pages(f"/actions/runs/{run['id']}/attempts/{run.get('run_attempt', 1)}/jobs", 'jobs')
            annotations = {j['id']: api.pages(f"/check-runs/{j['id']}/annotations") for j in jobs
                           if not j.get('steps') and j.get('runner_id') == 0}
            if not eligible(run, jobs, annotations, repository, now):
                continue
            # Re-read immediately before mutation so an intervening rerun wins.
            latest = api.request('/actions/runs/' + str(run['id']))
            if latest['status'] != 'completed' or latest.get('run_attempt', 1) != run.get('run_attempt', 1):
                continue
            api.request(f"/actions/runs/{run['id']}/rerun", method='POST')
            print(f"Retried {workflow} run {run['id']}: attempt {run.get('run_attempt', 1) + 1}/{MAX_ATTEMPTS}")
            retried.append(run['id'])
            break
    return retried


def main():
    repository = os.environ['GITHUB_REPOSITORY']
    event = json.loads(open(os.environ['GITHUB_EVENT_PATH']).read())
    trigger_id = event.get('workflow_run', {}).get('id') if os.environ['GITHUB_EVENT_NAME'] == 'workflow_run' else None
    api = GitHub(repository, os.environ['GITHUB_TOKEN'])
    retried = recover(api, repository, datetime.now(timezone.utc), trigger_id)
    if not retried:
        print('No eligible unstarted, same-day runner failures. Nothing rerun.')


if __name__ == '__main__':
    main()
