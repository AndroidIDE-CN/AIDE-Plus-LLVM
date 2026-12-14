"""Run installed tools and a real C link in an arm64 Termux/bionic container."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

from .archive import extract_ndk, extract_source, sha256_file
from .upstream import fetch_ndk, check_ndk_revision, VERSION_RE


class SmokeError(RuntimeError):
    pass


def smoke(out: Path, repository: Path, work: Path, image: str = "termux/termux-docker:aarch64",
          kinds=("llvm", "ollvm")):
    if platform.machine().lower() not in ("aarch64", "arm64"):
        raise SmokeError("bionic smoke must run on a native arm64 runner")
    kinds = tuple(dict.fromkeys(kinds))
    if not kinds or set(kinds) - {"llvm", "ollvm"}:
        raise SmokeError("kinds must include llvm and/or ollvm")
    report = json.loads((out / "build.json").read_text("utf-8"))
    if "ollvm" in kinds and "ollvm" not in report:
        raise SmokeError("OLLVM smoke requested but no OLLVM package was built")
    docker = shutil.which("docker")
    if not docker:
        raise SmokeError("Docker is required for the Termux/bionic smoke environment")
    ndk_archive, _ = fetch_ndk(work)
    ndk = extract_ndk(ndk_archive, work / "ndk", "android-ndk-r28c")
    check_ndk_revision(ndk)
    ndk_prebuilt = (ndk / "toolchains/llvm/prebuilt/linux-x86_64").resolve()
    sysroot = (ndk_prebuilt / "sysroot").resolve()
    version = report["version"]
    if not VERSION_RE.fullmatch(version):
        raise SmokeError('Invalid package version')
    mounts = []
    digests = {}
    for kind in ('llvm', 'ollvm') if 'ollvm' in kinds else ('llvm',):
        root = f'{kind}-{version}'
        asset = out / f'{root}-aarch64-linux-android.tar.xz'
        digests[kind] = sha256_file(asset)
        if digests[kind] != report[kind]['sha256']:
            raise SmokeError(f'{kind}: checksum mismatch')
        installed = extract_source(asset, work / 'install', root)
        mounts += ['-v', f'{installed.resolve()}:/android-sdk/{kind}/{version}:ro']

    commands = [
        'test -x /system/bin/linker64',
        'mkdir -p "$HOME/aide-smoke/tmp"',
        f'LLVM_HOME=/android-sdk/llvm/{version}',
        "export PATH=\"$LLVM_HOME/bin:$PATH\"",
        "export TMPDIR=\"$HOME/aide-smoke/tmp\"",
        "\"$LLVM_HOME/bin/clang\" --version",
        "\"$LLVM_HOME/bin/clangd\" --version",
        "\"$LLVM_HOME/bin/clang-format\" --version",
        "\"$LLVM_HOME/bin/clang-tidy\" --version",
        "\"$LLVM_HOME/bin/ld.lld\" --version",
        "\"$LLVM_HOME/bin/opt\" --version",
        "\"$LLVM_HOME/bin/clang\" --target=aarch64-linux-android28 --sysroot=/ndk/sysroot -fuse-ld=lld "
        "/source/tools/ollvm/smoke/hello.c "
        "-o \"$HOME/aide-smoke/tmp/hello\"",
        "\"$HOME/aide-smoke/tmp/hello\"",
    ]
    if "llvm-bolt" in report.get("llvm_tools", []):
        commands.insert(10, "\"$LLVM_HOME/bin/llvm-bolt\" --version")
    if "ollvm" in kinds:
        commands.append(f'OLLVM_HOME=/android-sdk/ollvm/{version}')
        commands.extend([
            "LLVM_OBF_SCALAROPTIMIZERLATE_PASSES=flattening,bogus,substitution "
            "\"$OLLVM_HOME/bin/clang-ollvm\" --target=aarch64-linux-android28 --sysroot=/ndk/sysroot "
            "-fuse-ld=lld -O1 /source/tools/ollvm/smoke/hello.c "
            "-o \"$HOME/aide-smoke/tmp/hello-ollvm\"",
            "\"$HOME/aide-smoke/tmp/hello-ollvm\"",
        ])
    command = [
        docker, "run", "--rm", "--platform", "linux/arm64", "--network", "none",
        *mounts, "-v", f"{sysroot}:/ndk/sysroot:ro",
        "-v", f"{repository.resolve() / 'tools'}:/source/tools:ro",
        image, "sh", "-lc", "set -eu; " + "; ".join(commands),
    ]
    result = subprocess.run(command, text=True, capture_output=True, timeout=3600)
    record = {"image": image, "host_arch": platform.machine(), "command": command,
              "stdout": result.stdout, "stderr": result.stderr, "exit_status": result.returncode,
              "llvm_version": report["version"], "kinds": list(kinds), 'sha256': digests}
    (out / "smoke.json").write_text(json.dumps(record, indent=2) + "\n", "utf-8")
    print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="", file=__import__("sys").stderr)
    if result.returncode:
        raise SmokeError(f"arm64 bionic smoke failed with exit status {result.returncode}")
    expected = "AIDE LLVM smoke passed"
    if result.stdout.splitlines().count(expected) != len(digests):
        raise SmokeError(f"C executable did not print {expected!r}")
    return record
