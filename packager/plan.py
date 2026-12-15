"""Queue stable LLVM releases and plugins for all installed versions."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

from . import plugin
from .index import _download_json
from .upstream import CONFIG, llvm_release, public_releases

ROOT = Path(__file__).resolve().parent.parent
MAX_ATTEMPTS = 3


def _version_key(value):
    return tuple(map(int, value.split('.')))


def latest_versions():
    versions = {}
    for release in public_releases(CONFIG['upstream']):
        match = re.fullmatch(r'llvmorg-([0-9]+\.[0-9]+\.[0-9]+)', release['tag_name'])
        if not match or release.get('prerelease'):
            continue
        version = match[1]
        major = _version_key(version)[0]
        if major >= 9 and _version_key(version) > _version_key(versions.get(major, '0')):
            versions[major] = version
    if not versions:
        raise ValueError('upstream did not report stable releases')
    return set(versions.values())


def _current(release, version, heads):
    asset = next((a for a in release['assets'] if a['name'] == f'ollvm-{version}.json'), None)
    if not asset:
        return False
    source = _download_json(asset['browser_download_url'])['source']
    observed = [(source.get('pluginRepository'), source.get('pluginBranch'), source.get('pluginCommit'))]
    observed.extend((s['repository'], s['branch'], s['commit']) for s in source.get('pluginAdditionalSources', []))
    return observed == [(plugin.PLUGIN['repository'], b, heads[b]) for b in plugin.branches(_version_key(version)[0])]


def retry_due(record, now):
    return not record or record['status'] == 'waiting' or (
        record['attempts'] < MAX_ATTEMPTS and
        now - dt.datetime.fromisoformat(record['time']) >= dt.timedelta(days=1))


def plan(kind='all', version='', limit=2, repository='', force=False, waiting=None):
    if kind not in ('all', 'llvm', 'ollvm'):
        raise ValueError('kind must be all, llvm, or ollvm')
    repository = repository or os.environ.get('GITHUB_REPOSITORY') or CONFIG['repository']
    published = {r['tag_name']: r for r in public_releases(repository) if not r.get('prerelease')}
    installed = {tag[5:] for tag in published if re.fullmatch(r'llvm-[0-9]+\.[0-9]+\.[0-9]+', tag)}
    if version:
        llvm_release(version, require_source=False)
        if kind == 'ollvm' and version not in installed:
            raise ValueError('Publish the matching LLVM first or select all')
        wanted = {version}
    else:
        wanted = latest_versions()
    failures = json.loads((ROOT / 'packager/failed.json').read_text('utf-8'))
    skip = {i['version'] for i in json.loads((ROOT / 'packager/initial-versions.json').read_text('utf-8'))
            if i.get('skipAutomatic')}
    now = dt.datetime.now(dt.timezone.utc)
    versions = sorted(wanted if version else wanted | installed, key=_version_key, reverse=True)
    supported = plugin.supported_major(_version_key(versions[0])[0]) if kind != 'llvm' else 0
    heads = None
    queue = []
    for value in versions:
        if not version and value in skip:
            continue
        major = _version_key(value)[0]
        kinds = []
        if kind != 'ollvm' and value in wanted and (force or value not in installed):
            if version or retry_due(failures.get('llvm-' + value), now):
                kinds.append('llvm')
        # Schedule the compiler independently. The next scan picks up its plugin
        # from the real public archive, even after a newer patch supersedes it.
        if kind != 'llvm' and (value in installed or (version and kinds)):
            tag = 'ollvm-' + value
            if not plugin.branches(major) or major > supported:
                if tag not in published:
                    print(f'{tag}: 等待上游分支支持', file=sys.stderr)
                    if waiting is not None:
                        waiting.append(value)
                if version and kind == 'ollvm' and waiting is None:
                    raise ValueError('等待上游分支支持')
            elif version or retry_due(failures.get(tag), now):
                if force or tag not in published:
                    kinds.append('ollvm')
                elif not version:
                    if heads is None:
                        heads = plugin.heads()
                    if not _current(published[tag], value, heads):
                        kinds.append('ollvm')
        if kinds:
            queue.append({'version': value, 'kinds': kinds})
    return queue[:min(4, max(1, int(limit)))]
