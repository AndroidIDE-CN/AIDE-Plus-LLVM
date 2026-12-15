#!/usr/bin/env bash
set -euo pipefail
[[ "${GITHUB_REPOSITORY:-}" == AndroidIDE-CN/AIDE-Plus-LLVM && "${GITHUB_REF:-}" == refs/heads/main ]]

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
import os
import pathlib
import sys

kind, version, build_path, smoke_path, notes_path = sys.argv[1:]
build = json.loads(pathlib.Path(build_path).read_text("utf-8"))
smoke = json.loads(pathlib.Path(smoke_path).read_text("utf-8"))
source = build["source"] if kind == "llvm" else build["plugin"]
package = build[kind]
out = pathlib.Path(build_path).parent
manifest = json.loads((out / f'{kind}-{version}.json').read_text())
asset = f'{kind}-{version}-aarch64-linux-android.tar.xz'
expected = {'kind': kind, 'version': version, 'asset': asset, 'archiveRoot': f'{kind}-{version}',
            'size': (out / asset).stat().st_size, 'sha256': smoke['sha256'][kind], 'minApi': 28}
expected_commit = os.environ['GITHUB_SHA']
artifact_run = os.environ.get('PACKAGE_ARTIFACT_RUN', '')
if artifact_run:
    from packager.recovery import validated_run
    original_run = validated_run(artifact_run, version, kind)
    expected_commit = original_run['head_sha']
if (smoke['exit_status'] != 0 or smoke['llvm_version'] != version or kind not in smoke['kinds']
        or build['version'] != version or build['build']['packager'] != expected_commit
        or manifest['build'] != build['build'] or package['sha256'] != expected['sha256']
        or not expected.items() <= manifest['package'].items()
        or (out / (asset + '.sha256')).read_text().split() != [expected['sha256'], asset]):
    raise SystemExit('Build, smoke and Release inputs do not agree')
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
    f"- Source SHA-256: `{source.get('sourceSha256') or source.get('sha256')}`",
    f"- Actions: https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}",
    f"- Source commit/tag: `{commit or source.get('tag', '')}`",
    f"- Packager commit/date: `{build['build']['packager']}` / {build['build']['date']}",
    f"- Arm64 Termux/bionic smoke: exit {smoke['exit_status']}",
]
if artifact_run:
    lines.extend([f"- Original artifact run: {original_run['html_url']}",
                  f"- Verification workflow commit: `{os.environ['GITHUB_SHA']}`"])
if kind == "ollvm":
    if (smoke['sha256']['llvm'] != manifest['source']['llvmPackageSha256'] or
            'IR branches: ' not in smoke['stdout'] or manifest['source']['pluginCommit'] != commit):
        raise SystemExit('Missing OLLVM smoke or dependency evidence')
    mb = round(build['llvm']['size'] / 1_000_000)
    lines[:0] = [f'这是 LLVM {version} 的混淆插件，需要先安装同版本 LLVM 包（约 {mb} MB）。',
                 f'Install LLVM {version} first (~{mb} MB). This small archive contains the plugin and wrappers.', '']
    for part in [source, *source['additionalSources']]:
        lines.append(f"- Plugin: `{part['repository']}:{part['branch']}@{part['commit']}` (SHA-256 `{part['sha256']}`)")
    lines.append(f"- Requires matching `llvm-{version}` under `android-sdk/llvm/{version}`.")
    lines.extend('- ' + line for line in smoke['stdout'].splitlines() if line.startswith('IR branches: '))
else:
    if source.get('omittedTools'):
        lines.append('- Historical upstream tool omissions: ' + ', '.join(f'`{name}`' for name in source['omittedTools']))
    if source.get('omittedPaths'):
        lines.append('- Historical component/helper omissions: ' + ', '.join(f'`{name}`' for name in source['omittedPaths']))
    for adjustment in source.get('buildPatches', []):
        lines.append('- Build compatibility patch: ' + adjustment)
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
    # This job is main-only. A long build can finish after main advances; the
    # Actions token rejects creating a Release against that stale GITHUB_SHA.
    # Keep the package commit in the manifest/notes, but resolve the tag from
    # the current main branch so publishing remains reliable.
    gh release create "$tag" --repo "$GITHUB_REPOSITORY" --title "$kind $version for Android arm64" \
      --notes-file "$notes" --draft --target main
    gh release upload "$tag" "$asset" "$checksum" "$manifest" --repo "$GITHUB_REPOSITORY"
    gh release edit "$tag" --repo "$GITHUB_REPOSITORY" --draft=false
  fi
  gh release view "$tag" --repo "$GITHUB_REPOSITORY" --json url,isDraft,assets \
    --jq '{url,isDraft,assets:[.assets[]|{name,size,digest}]}'
done
