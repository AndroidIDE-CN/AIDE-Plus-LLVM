"""Plan initial backfill and newly published official LLVM stable releases."""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from pathlib import Path

from .upstream import CONFIG, api, llvm_release

ROOT = Path(__file__).resolve().parent.parent
AUTO_FROM = "2026-12-14T00:00:00Z"


def _version_key(value):
    return tuple(int(part) for part in value.split("."))


def _published_tags(repository):
    existing = set()
    for page in range(1, 6):
        items = api(f"repos/{repository}/releases?per_page=100&page={page}")
        for item in items:
            if not item.get('draft'):
                existing.add(item.get("tag_name", ""))
        if len(items) < 100:
            break
    return existing


def _failed_on_same_commit(repository, version, commit_sha):
    if not commit_sha:
        return False
    try:
        runs = api(f"repos/{repository}/actions/runs?branch=main&per_page=100")
        for run in runs.get("workflow_runs", []):
            if run.get("head_sha") != commit_sha or run.get("conclusion") != "failure":
                continue
            jobs = api(f"repos/{repository}/actions/runs/{run['id']}/jobs?per_page=100").get("jobs", [])
            for job in jobs:
                name = job.get("name", "")
                if job.get("conclusion") == "failure" and version in name and \
                        any(marker in name.lower() for marker in ("package", "bionic-smoke", "publish")):
                    return True
    except Exception as error:
        print(f"warning: could not check previous failed builds: {error}", file=sys.stderr)
    return False


def _latest_stable_versions():
    releases = api(f"repos/{CONFIG['upstream']}/releases?per_page=100&page=1")
    versions = []
    for release in releases:
        match = re.fullmatch(r"llvmorg-(\d+\.\d+\.\d+)", release.get("tag_name", ""))
        if match and not release.get("draft") and not release.get("prerelease"):
            versions.append(match.group(1))
    return sorted(set(versions), key=_version_key, reverse=True), releases


def _published_ollvm_commit(repository, version):
    try:
        release = api(f"repos/{repository}/releases/tags/ollvm-{version}")
        asset = next((item for item in release.get("assets", [])
                      if item.get("name") == f"ollvm-{version}.json"), None)
        if not asset:
            return ""
        request = urllib.request.Request(asset["browser_download_url"],
                                         headers={"User-Agent": "AIDE-Plus-LLVM planner"})
        with urllib.request.urlopen(request, timeout=30) as response:
            manifest = json.load(response)
        return manifest.get("source", {}).get("pluginCommit", "")
    except Exception as error:
        raise RuntimeError(f"cannot confirm current OLLVM source for {version}: {error}") from error


def plan(kind="all", version="", limit=2, repository="", commit_sha="", force=False):
    if kind not in ("all", "llvm", "ollvm"):
        raise ValueError("kind must be all, llvm, or ollvm")
    repository = repository or os.environ.get("GITHUB_REPOSITORY") or CONFIG["repository"]
    wanted_kinds = ("llvm", "ollvm") if kind == "all" else (kind,)
    published = _published_tags(repository)
    minimum_ollvm = CONFIG["ollvm"]["minimum_llvm_major"]
    if version:
        llvm_release(version, require_source=False)
        if "ollvm" in wanted_kinds and int(version.split(".", 1)[0]) < minimum_ollvm:
            if kind == "ollvm":
                raise ValueError(f"eshard/obfuscator-llvm requires LLVM {minimum_ollvm} or newer")
            wanted_kinds = ("llvm",)
        missing = [package_kind for package_kind in wanted_kinds
                   if force or f"{package_kind}-{version}" not in published]
        if kind == 'ollvm' and f'llvm-{version}' not in published:
            raise ValueError('Publish the matching LLVM first or select all')
        return [{"version": version, "kinds": missing}] if missing else []
    versions, recent = _latest_stable_versions()
    if not versions:
        raise ValueError("upstream did not report a stable LLVM release")
    latest_version = versions[0]
    initial = json.loads((ROOT / "packager/initial-versions.json").read_text("utf-8"))
    candidates = []
    for item in initial:
        if item.get("skipAutomatic"):
            print(f"skipping {item['version']}: {item.get('reason', 'marked skipAutomatic')}", file=sys.stderr)
            continue
        value = item["version"]
        candidate_kinds = [package_kind for package_kind in wanted_kinds
                           if package_kind == "llvm" or
                           (package_kind == "ollvm" and value == latest_version
                            and int(value.split(".", 1)[0]) >= minimum_ollvm)]
        missing = [package_kind for package_kind in candidate_kinds
                   if force or f"{package_kind}-{value}" not in published]
        if missing:
            candidates.append({"version": value, "kinds": missing})
    for release in recent:
        match = re.fullmatch(r"llvmorg-(\d+\.\d+\.\d+)", release.get("tag_name", ""))
        if not match or release.get("draft") or release.get("prerelease"):
            continue
        value = match.group(1)
        if release.get("published_at", "") < AUTO_FROM:
            continue
        candidate_kinds = [package_kind for package_kind in wanted_kinds
                           if package_kind == "llvm" or
                           (package_kind == "ollvm" and value == latest_version
                            and int(value.split(".", 1)[0]) >= minimum_ollvm)]
        missing = [package_kind for package_kind in candidate_kinds
                   if f"{package_kind}-{value}" not in published]
        if missing:
            candidates.append({"version": value, "kinds": missing})
    by_version = {}
    for item in candidates:
        by_version.setdefault(item["version"], set()).update(item["kinds"])
    if "ollvm" in wanted_kinds and _version_key(latest_version)[0] >= minimum_ollvm:
        current_plugin = api(f"repos/{CONFIG['ollvm']['repository']}/commits/{CONFIG['ollvm']['branch']}")["sha"]
        if force or f"ollvm-{latest_version}" not in published or \
                _published_ollvm_commit(repository, latest_version) != current_plugin:
            by_version.setdefault(latest_version, set()).add("ollvm")
    if kind == 'ollvm' and f'llvm-{latest_version}' not in published:
        by_version.pop(latest_version, None)
    candidates = [{"version": value, "kinds": sorted(missing)} for value, missing in by_version.items()]
    candidates = sorted(candidates, key=lambda item: _version_key(item["version"]), reverse=True)
    if commit_sha:
        candidates = [item for item in candidates
                      if not _failed_on_same_commit(repository, item["version"], commit_sha)]
    return candidates[:min(2, max(1, int(limit)))]

