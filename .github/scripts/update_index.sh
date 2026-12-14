#!/usr/bin/env bash
set -euo pipefail

git config --global user.name "github-actions[bot]"
git config --global user.email "41898282+github-actions[bot]@users.noreply.github.com"
gh auth setup-git --hostname github.com

temporary_root=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/llvm-index.XXXXXX")
worktree="$temporary_root/worktree"
cleanup() {
  if [[ -d "$worktree" ]]; then
    git worktree remove --force "$worktree"
  fi
  if [[ -d "$temporary_root" ]]; then
    rm -rf -- "$temporary_root"
  fi
}
trap cleanup EXIT

for attempt in 1 2 3 4 5; do
  git fetch --quiet origin main
  git worktree add --quiet --detach "$worktree" origin/main
  git -C "$worktree" config user.name "github-actions[bot]"
  git -C "$worktree" config user.email "41898282+github-actions[bot]@users.noreply.github.com"
  if ! (cd "$worktree" && python3 -m packager index --out index.json && \
        python3 -m packager index --check --out index.json >/dev/null); then
    exit 1
  fi
  git -C "$worktree" add index.json
  if git -C "$worktree" diff --cached --quiet; then
    echo "index.json already matches public Releases"
    exit 0
  fi
  git -C "$worktree" commit --quiet -m "chore: 更新 LLVM 工具链索引"
  if git -C "$worktree" push --quiet origin HEAD:main; then
    exit 0
  fi
  git worktree remove --force "$worktree"
  git fetch --quiet origin main
  sleep $((attempt * 5))
done

echo "推送 index.json 失败：已重算 5 次仍无法快进" >&2
exit 1
