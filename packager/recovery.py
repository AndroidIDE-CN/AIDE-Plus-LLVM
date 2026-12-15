"""Validate an explicit manual LLVM artifact recovery without rebuilding it."""

import re
import sys

from .upstream import CONFIG, VERSION_RE, api


def validated_run(run_id, version, kind):
    if not re.fullmatch(r'[1-9][0-9]*', run_id):
        raise ValueError('artifact_run must be a positive workflow run ID')
    if kind != 'llvm' or not VERSION_RE.fullmatch(version):
        raise ValueError('artifact recovery requires kind=llvm and one explicit version')
    repository = CONFIG['repository']
    prefix = f'repos/{repository}/actions/runs/{run_id}'
    run = api(prefix)
    if (run.get('repository', {}).get('full_name') != repository or
            run.get('head_repository', {}).get('full_name') != repository or
            run.get('head_branch') != 'main' or run.get('event') != 'workflow_dispatch' or
            run.get('path') != '.github/workflows/release.yml' or
            run.get('status') != 'completed'):
        raise ValueError('artifact source must be a completed manual release run on this repository main')
    jobs = []
    page = 1
    while True:
        batch = api(prefix + f'/jobs?filter=latest&per_page=100&page={page}')['jobs']
        jobs.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    required = [f'package ({version}, llvm) / {stage} {version}'
                for stage in ('package', 'verify ELF')]
    for name in required:
        if not any(job['name'] == name and job['conclusion'] == 'success' for job in jobs):
            raise ValueError('artifact source lacks a successful job: ' + name)
    return run


def validate(run_id, version, kind):
    run = validated_run(run_id, version, kind)
    return f'Reuse LLVM {version} artifacts from {run["html_url"]}; rerun ELF, bionic smoke and publish gates'


if __name__ == '__main__':
    try:
        print(validate(*sys.argv[1:]))
    except (RuntimeError, ValueError, OSError) as error:
        raise SystemExit(str(error))
