"""CLI for local builds, Actions planning, package smoke and index maintenance."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import build as build_module
from . import index as index_module
from . import plan as plan_module
from . import smoke as smoke_module
from . import upstream
from .archive import extract_ndk
from .upstream import CONFIG, fetch_ndk
from .verify import verify_archive, verify_package

ROOT = Path(__file__).resolve().parent.parent


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 -m packager")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan", help="print missing stable versions")
    p.add_argument("--kind", choices=("all", "llvm", "ollvm"), default="all")
    p.add_argument("--version", default="")
    p.add_argument("--limit", type=int, default=2)
    p.add_argument("--repository", default="")
    p.add_argument('--waiting', type=Path)
    p.add_argument("--force", action="store_true")
    p.add_argument('--exclude-active', action='store_true', help='exclude versions in other active release runs')
    p = sub.add_parser("build", help="build LLVM and matching OLLVM for Android")
    p.add_argument("--version", required=True)
    p.add_argument("--kinds", default="llvm,ollvm")
    p.add_argument("--out", type=Path, default=Path("out"))
    p.add_argument("--work", type=Path, default=Path(".work"))
    p = sub.add_parser("verify", help="verify package archives and Android ELF files")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--work", type=Path, default=Path(".work-verify"))
    p.add_argument("--version", required=True)
    p.add_argument("--kinds", default="llvm,ollvm")
    p = sub.add_parser("smoke", help="run binaries in Termux/bionic on native arm64")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--work", type=Path, default=Path(".work-smoke"))
    p.add_argument("--image", default="termux/termux-docker:aarch64")
    p.add_argument("--kinds", default="llvm,ollvm")
    p = sub.add_parser("index", help="generate or validate index.json")
    p.add_argument("--out", type=Path, default=Path("index.json"))
    p.add_argument("--repository", default="")
    p.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            waiting = [] if args.waiting else None
            result = plan_module.plan(args.kind, args.version, args.limit, args.repository,
                                      force=args.force, waiting=waiting, exclude_active=args.exclude_active)
            if args.waiting:
                args.waiting.write_text(json.dumps(waiting), 'utf-8')
            print(json.dumps(result, ensure_ascii=False))
        elif args.command == "build":
            kinds = tuple(filter(None, args.kinds.split(",")))
            summary = build_module.build(args.version, args.out.resolve(), args.work.resolve(), kinds)
            print(json.dumps(summary, indent=2))
        elif args.command == "verify":
            out, work = args.out.resolve(), args.work.resolve()
            kinds = tuple(filter(None, args.kinds.split(",")))
            if not kinds or set(kinds) - {"llvm", "ollvm"}:
                raise ValueError("--kinds must be llvm and/or ollvm")
            ndk_archive, _ = fetch_ndk(work)
            ndk = extract_ndk(ndk_archive, work / "ndk", "android-ndk-r28c")
            results = []
            verify_kinds = ("llvm", "ollvm") if "ollvm" in kinds else ("llvm",)
            package_roots = {}
            for kind in verify_kinds:
                root = f"{kind}-{args.version}"
                archive = out / f"{root}-aarch64-linux-android.tar.xz"
                results.append(verify_archive(archive, root))
                import tarfile
                from .archive import extract_source
                extract_source(archive, work / "verify" / kind, root)
                package_root = work / "verify" / kind / root
                dependency = package_roots.get("llvm") if kind == "ollvm" else None
                results.append(verify_package(package_root, ndk, kind, args.version, dependency))
                package_roots[kind] = package_root
            print(json.dumps(results, indent=2))
        elif args.command == "smoke":
            kinds = tuple(filter(None, args.kinds.split(",")))
            print(json.dumps(smoke_module.smoke(args.out.resolve(), ROOT, args.work.resolve(), args.image,
                                                kinds=kinds), indent=2))
        elif args.command == "index":
            if args.check:
                print(json.dumps(index_module.validate(args.out.resolve()), ensure_ascii=False, indent=2))
            else:
                print(json.dumps(index_module.write(args.out.resolve(), args.repository), ensure_ascii=False, indent=2))
    except (RuntimeError, ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
