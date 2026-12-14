"""Rebuild index.json from the repository's public LLVM/OLLVM Releases."""

from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path

from .upstream import CONFIG, api


def _version_key(value):
    return tuple(int(part) for part in value.split("."))


def _download_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": "AIDE-Plus-LLVM index"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def packages(repository=None):
    repository = repository or CONFIG["repository"]
    releases = []
    for page in range(1, 20):
        current = api(f"repos/{repository}/releases?per_page=100&page={page}")
        releases.extend(current)
        if len(current) < 100:
            break
    result = []
    for release in releases:
        match = re.fullmatch(r"(llvm|ollvm)-(\d+\.\d+\.\d+)", release.get("tag_name", ""))
        if not match or release.get("draft"):
            continue
        kind, version = match.groups()
        manifest_name = f"{kind}-{version}.json"
        manifest_asset = next((asset for asset in release.get("assets", [])
                               if asset.get("name") == manifest_name), None)
        if not manifest_asset:
            raise ValueError(f"{release['tag_name']} is missing {manifest_name}")
        manifest = _download_json(manifest_asset["browser_download_url"])
        package = manifest.get("package", {})
        if package.get("kind") != kind or package.get("version") != version:
            raise ValueError(f"manifest identity does not match {release['tag_name']}")
        asset = next((item for item in release.get("assets", [])
                      if item.get("name") == package.get("asset")), None)
        if not asset:
            raise ValueError(f"{release['tag_name']} is missing package asset {package.get('asset')}")
        sha256 = (asset.get("digest") or "").removeprefix("sha256:")
        if not re.fullmatch(r"[a-f0-9]{64}", sha256):
            sha_asset = next((item for item in release.get("assets", [])
                              if item.get("name") == package.get("asset") + ".sha256"), None)
            if not sha_asset:
                raise ValueError(f"{release['tag_name']} has no package SHA-256")
            with urllib.request.urlopen(sha_asset["browser_download_url"], timeout=30) as response:
                sha256 = response.read().decode("ascii").split()[0]
        if sha256 != package.get('sha256') or asset['size'] != package.get('size'):
            raise ValueError(f"{release['tag_name']}: Release digest or size differs from manifest")
        source = manifest.get("source", {})
        build = manifest.get("build", {})
        if kind == "llvm":
            source_text = f"LLVM {version} official source release ({source.get('publishedAt', '')[:10]})"
            upstream = {"url": source.get("sourceUrl", source.get("url", "")),
                        "sha256": source.get("sourceSha256", "")}
            label = f"LLVM {version} · Clang {version.split('.')[0]}"
        else:
            source_text = (f"eshard/obfuscator-llvm@{source.get('pluginCommit', '')[:12]} "
                           f"based on LLVM {version}")
            upstream = {"url": source.get("pluginSourceUrl", ""),
                        "sha256": source.get("pluginSourceSha256", ""), "commit": source["pluginCommit"]}
            label = f"OLLVM {version} · LLVM pass plugin"
        result.append({
            "id": f"{kind}-{version}", "kind": kind, "version": version, "label": label,
            "url": asset["browser_download_url"], "sha256": sha256, "size": int(asset["size"]),
            "archiveRoot": package["archiveRoot"], "minApi": int(package["minApi"]),
            "expandedSize": int(package["expandedSize"]), "prerelease": bool(release.get("prerelease")),
            "source": source_text, "upstream": upstream,
            "build": {"packager": build.get("packager", ""), "date": build.get("date", "")},
        })
    order = {"llvm": 0, "ollvm": 1}
    return sorted(result, key=lambda item: (order[item["kind"]], tuple(-part for part in _version_key(item["version"]))))


def generate(repository=None):
    repository = repository or CONFIG["repository"]
    return {"format": 1, "repository": repository, "packages": packages(repository)}


def write(path: Path, repository=None):
    result = generate(repository)
    path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", "utf-8")
    return result


def validate(path: Path):
    data = json.loads(path.read_text("utf-8"))
    if data.get("format") != 1 or not isinstance(data.get("packages"), list):
        raise ValueError("index.json must have format=1 and a packages array")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", data.get("repository", "")):
        raise ValueError("index.json repository must be owner/name")
    seen = set()
    previous = {}
    last_sort_key = None
    for item in data["packages"]:
        required = ("id", "kind", "version", "label", "url", "sha256", "size", "archiveRoot",
                    "minApi", "expandedSize", "prerelease", "source", "upstream", "build")
        missing = [name for name in required if name not in item]
        if missing:
            raise ValueError(f"{item.get('id', '?')} missing fields: {', '.join(missing)}")
        if item["kind"] not in ("llvm", "ollvm"):
            raise ValueError(f"unsupported kind: {item['kind']}")
        if not re.fullmatch(r"\d+\.\d+\.\d+", item["version"]):
            raise ValueError(f"invalid version for {item['id']}")
        expected_id = f"{item['kind']}-{item['version']}"
        if item["id"] != expected_id:
            raise ValueError(f"package id does not match kind/version: {item['id']}")
        if item["id"] in seen:
            raise ValueError(f"duplicate id: {item['id']}")
        seen.add(item["id"])
        if not re.fullmatch(r"[a-f0-9]{64}", item["sha256"]):
            raise ValueError(f"invalid SHA-256 for {item['id']}")
        if item["size"] <= 0 or item["size"] >= 2**31:
            raise ValueError(f"invalid asset size for {item['id']}")
        if not isinstance(item["expandedSize"], int) or item["expandedSize"] <= 0:
            raise ValueError(f"invalid expandedSize for {item['id']}")
        if not isinstance(item["minApi"], int) or item["minApi"] < 1 or item["minApi"] > 28:
            raise ValueError(f"unsupported minApi for {item['id']}")
        expected_root = f"{item['kind']}-{item['version']}"
        asset_name = f"{expected_root}-aarch64-linux-android.tar.xz"
        if item["archiveRoot"] != expected_root:
            raise ValueError(f"invalid archiveRoot for {item['id']}")
        expected_url = (f"https://github.com/{data['repository']}/releases/download/{expected_root}/{asset_name}")
        if item["url"] != expected_url:
            raise ValueError(f"unexpected release URL for {item['id']}")
        if not isinstance(item["prerelease"], bool):
            raise ValueError(f"prerelease must be boolean for {item['id']}")
        upstream = item["upstream"]
        if not isinstance(upstream, dict) or not upstream.get("url") or \
                not re.fullmatch(r"[a-f0-9]{64}", upstream.get("sha256", "")):
            raise ValueError(f"invalid upstream source for {item['id']}")
        build = item["build"]
        if not isinstance(build, dict) or not build.get("packager") or \
                not re.fullmatch(r"\d{4}-\d{2}-\d{2}", build.get("date", "")):
            raise ValueError(f"invalid build metadata for {item['id']}")
        key = (item["kind"], item["version"])
        if key in previous:
            raise ValueError(f"duplicate version: {item['id']}")
        previous[key] = item["id"]
        sort_key = (0 if item["kind"] == "llvm" else 1,
                    tuple(-part for part in _version_key(item["version"])))
        if last_sort_key is not None and sort_key < last_sort_key:
            raise ValueError("packages must be ordered by kind and descending version")
        last_sort_key = sort_key
    return data

