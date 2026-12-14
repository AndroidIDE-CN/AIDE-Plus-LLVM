#!/usr/bin/env bash
set -euo pipefail

out=${1:?artifact directory required}
version=${2:?LLVM version required}
kinds=${3:?package kinds required}
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]

for kind in ${kinds//,/ }; do
  [[ "$kind" == llvm || "$kind" == ollvm ]]
  tag="$kind-$version"
  asset="$out/$kind-$version-aarch64-linux-android.tar.xz"
  checksum="$asset.sha256"
  manifest="$out/$kind-$version.json"
  [[ -s "$asset" && -s "$checksum" && -s "$manifest" ]]
  notes="$out/$kind-$version-release-notes.md"
  python3 - "$kind" "$version" "$out/build.json" "$out/smoke.json" "$notes" <<'PY'
import json
import pathlib
import sys

kind, version, build_path, smoke_path, notes_path = sys.argv[1:]
build = json.loads(pathlib.Path(build_path).read_text("utf-8"))
smoke = json.loads(pathlib.Path(smoke_path).read_text("utf-8"))
source = build["source"] if kind == "llvm" else build["plugin"]
package = build[kind]
upstream = source.get("url", source.get("release_url", ""))
commit = source.get("commit", source.get("pluginCommit", ""))
lines = [
    f"# {kind.upper()} {version} for Android arm64",
    "",
    "Unofficial, dynamically linked Android bionic build (API 28+; /system/bin/linker64).",
    f"- Archive: `{package['asset']}`",
    f"- SHA-256: `{package['sha256']}`",
    f"- Size: {package['size']} bytes; expanded: {package['expanded_size']} bytes",
    f"- Source: {upstream}",
    f"- Source commit/tag: `{commit or source.get('tag', '')}`",
    f"- Packager commit/date: `{build['build']['packager']}` / {build['build']['date']}",
    f"- Arm64 Termux/bionic smoke: exit {smoke['exit_status']}",
]
if kind == "ollvm":
    lines += ["- Requires matching `llvm-" + version + "` under `android-sdk/llvm/" + version + "."]
pathlib.Path(notes_path).write_text("\n".join(lines) + "\n", "utf-8")
PY
  if gh release view "$tag" --repo "$GITHUB_REPOSITORY" >/dev/null 2>&1; then
    gh release upload "$tag" "$asset" "$checksum" "$manifest" --repo "$GITHUB_REPOSITORY" --clobber
    gh release edit "$tag" --repo "$GITHUB_REPOSITORY" --title "$kind $version for Android arm64" --notes-file "$notes"
    is_draft=$(gh release view "$tag" --repo "$GITHUB_REPOSITORY" --json isDraft --jq .isDraft)
    if [[ "$is_draft" == "true" ]]; then
      gh release edit "$tag" --repo "$GITHUB_REPOSITORY" --draft=false
    fi
  else
    gh release create "$tag" --repo "$GITHUB_REPOSITORY" --title "$kind $version for Android arm64" \
      --notes-file "$notes" --draft
    gh release upload "$tag" "$asset" "$checksum" "$manifest" --repo "$GITHUB_REPOSITORY"
    gh release edit "$tag" --repo "$GITHUB_REPOSITORY" --draft=false
  fi
  gh release view "$tag" --repo "$GITHUB_REPOSITORY" --json url,isDraft,assets \
    --jq '{url,isDraft,assets:[.assets[]|{name,size,digest}]}'
done
