"""Persist per-package retry state and reconcile one issue per LLVM version."""

import datetime as dt
import json
import os
import re
import subprocess
import sys
from pathlib import Path

from .plan import MAX_ATTEMPTS
from .upstream import CONFIG, VERSION_RE, api

REPO = CONFIG['repository']
STATE = Path('packager/failed.json')
LABEL = 'build-failure'


def reason(job):
    steps = [s['name'] for s in job.get('steps', []) if s.get('conclusion') == 'failure']
    stage = job['name'].split(' / ')[-1] + ' / ' + ', '.join(steps)
    log = subprocess.run(['gh', 'api', '--allow-escape-sequences', f"repos/{REPO}/actions/jobs/{job['id']}/logs"],
                         capture_output=True, text=True, errors='replace', timeout=90)
    lines = log.stdout.splitlines()
    failed = next((i for i, line in enumerate(lines) if 'FAILED:' in line), 0)
    for line in lines[failed:]:
        line = re.sub(r'\x1b\[[0-9;]*[a-zA-Z]', '', line)
        if re.search(r'Error: |CMake Error |undefined reference|ninja: build stopped', line, re.I):
            return stage + ' — ' + re.sub(r'^\S+Z ', '', line)[:400]
    return stage + ' — ' + job['conclusion']


def record(state, matrix, waiting, jobs, run, now):
    for version in waiting:
        if not VERSION_RE.fullmatch(version):
            raise ValueError('invalid waiting version')
        key = 'ollvm-' + version
        if state.get(key, {}).get('status') != 'waiting':
            state[key] = dict(attempts=0, status='waiting', reason='等待上游分支支持', time=now, run=run)
    for row in matrix:
        version = row['version']
        if not VERSION_RE.fullmatch(version):
            raise ValueError('invalid matrix version')
        relevant = [job for job in jobs if job['name'].endswith(' ' + version)]
        published = any(j['name'].endswith('/ publish ' + version) and j['conclusion'] == 'success'
                        for j in relevant)
        failed = next((j for j in relevant if j['conclusion'] in ('failure', 'timed_out')), None)
        if not published and not failed:
            if any(j['conclusion'] == 'cancelled' for j in relevant):
                continue
            raise RuntimeError('cannot determine job outcome for ' + version)
        for kind in row['kinds']:
            key = f'{kind}-{version}'
            if published:
                state.pop(key, None)
                continue
            previous = state.get(key, {})
            if previous.get('run') == run:
                continue
            attempts = previous.get('attempts', 0) + 1
            state[key] = dict(attempts=attempts, time=now, run=run, reason=reason(failed),
                              status='hold' if attempts >= MAX_ATTEMPTS else 'retry')
    return state


def update():
    run_id, attempt = os.environ['GITHUB_RUN_ID'], os.environ['GITHUB_RUN_ATTEMPT']
    run = f'https://github.com/{REPO}/actions/runs/{run_id}/attempts/{attempt}'
    matrix = json.loads(os.environ['BUILD_MATRIX'])
    jobs = api(f'repos/{REPO}/actions/runs/{run_id}/jobs?per_page=100&filter=latest')['jobs'] if matrix else []
    state = record(json.loads(STATE.read_text('utf-8')), matrix, json.loads(os.environ['WAITING']), jobs,
                   run, dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'))
    STATE.write_text(json.dumps(state, indent=2, sort_keys=True, ensure_ascii=False) + '\n', 'utf-8')


def gh(*args):
    subprocess.run(['gh', *args, '--repo', REPO], check=True)


def reconcile(state, issues):
    prefix = '[build-failure] LLVM '
    existing = {i['title'][len(prefix):]: i for i in issues if i['title'].startswith(prefix)
                and 'pull_request' not in i and VERSION_RE.fullmatch(i['title'][len(prefix):])}
    versions = set(existing) | {k.split('-', 1)[1] for k in state}
    for version in sorted(versions):
        issue = existing.get(version)
        records = {key: val for key, val in state.items() if key.endswith('-' + version)}
        if not records:
            if issue and issue['state'] == 'open':
                gh('issue', 'close', str(issue['number']), '--comment', '构建和发布已通过。')
            continue
        if not issue and not any(r['status'] in ('hold', 'waiting') for r in records.values()):
            continue
        body = '\n\n'.join(f"{key} ({r['status']}, {r['attempts']})\n\n    "
                           + r['reason'].replace('\n', ' ') + f"\n\n[Actions]({r['run']})"
                           for key, r in sorted(records.items()))
        if not issue:
            gh('label', 'create', LABEL, '--force', '--color', 'B60205')
            gh('issue', 'create', '--label', LABEL, '--title', prefix + version, '--body', body)
        elif issue['body'] != body:
            number = str(issue['number'])
            if issue['state'] == 'closed':
                gh('issue', 'reopen', number)
            gh('issue', 'comment', number, '--body', body)
            gh('issue', 'edit', number, '--body', body)


if __name__ == '__main__':
    if os.environ.get('GITHUB_REPOSITORY') != REPO or os.environ.get('GITHUB_REF') != 'refs/heads/main':
        raise SystemExit('main branch only')
    if sys.argv[1] == 'record':
        update()
    elif sys.argv[1] == 'issues':
        issues = []
        page = 1
        while True:
            batch = api(f'repos/{REPO}/issues?state=all&labels={LABEL}&per_page=100&page={page}')
            issues.extend(batch)
            if len(batch) < 100:
                break
            page += 1
        reconcile(json.loads(STATE.read_text('utf-8')), issues)
