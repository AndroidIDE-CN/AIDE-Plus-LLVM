"""Safe source extraction and reproducible single-root tar.xz creation."""

from __future__ import annotations

import hashlib
import json
import lzma
import os
import re
import tarfile
from pathlib import Path, PurePosixPath

from .upstream import CONFIG


class ArchiveError(RuntimeError):
    pass


def _safe_relative(name: str):
    path = PurePosixPath(name)
    if path.is_absolute() or not path.parts or any(part in ("", ".", "..") for part in path.parts):
        raise ArchiveError(f"unsafe archive path: {name!r}")
    if re.match(r"^[A-Za-z]:", name):
        raise ArchiveError(f"drive path in archive: {name!r}")
    return path


def _validate_internal_symlink(member_path: PurePosixPath, linkname: str, expected_root: str):
    link = PurePosixPath(linkname)
    if not linkname or link.is_absolute() or re.match(r"^[A-Za-z]:", linkname):
        raise ArchiveError(f"unsafe archive link: {member_path} -> {linkname}")
    parts = []
    for part in (*member_path.parent.parts, *link.parts):
        if part in ("", "."):
            continue
        if part == "..":
            if len(parts) <= 1:
                raise ArchiveError(f"archive link escapes root: {member_path} -> {linkname}")
            parts.pop()
        else:
            parts.append(part)
    if not parts or parts[0] != expected_root:
        raise ArchiveError(f"archive link escapes root: {member_path} -> {linkname}")


def extract_source(archive: Path, destination: Path, expected_root: str):
    destination.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:xz") as source:
        roots = set()
        members = source.getmembers()
        for member in members:
            path = _safe_relative(member.name.rstrip("/"))
            roots.add(path.parts[0])
            if member.islnk() or member.issym():
                if member.issym():
                    _validate_internal_symlink(path, member.linkname, expected_root)
                else:
                    linked = _safe_relative(member.linkname)
                    if linked.parts[0] != expected_root:
                        raise ArchiveError(f"hard link escapes root: {member.name} -> {member.linkname}")
            elif not (member.isfile() or member.isdir()):
                raise ArchiveError(f"unsupported tar entry: {member.name}")
        if roots != {expected_root}:
            raise ArchiveError(f"source archive roots {sorted(roots)}; expected only {expected_root}")
        for member in members:
            target = destination.joinpath(*_safe_relative(member.name.rstrip("/")).parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                target.chmod(member.mode & 0o777)
            elif member.issym():
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.is_symlink() and os.readlink(target) == member.linkname:
                    continue
                if target.exists() or target.is_symlink():
                    raise ArchiveError(f"refusing to replace existing path with source symlink: {target}")
                target.symlink_to(member.linkname)
            elif member.islnk():
                linked = destination.joinpath(*_safe_relative(member.linkname).parts)
                if not linked.is_file():
                    raise ArchiveError(f"hard link target is missing: {member.name} -> {member.linkname}")
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    if os.path.samefile(linked, target):
                        continue
                    raise ArchiveError(f"refusing to replace existing path with source hard link: {target}")
                os.link(linked, target)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                stream = source.extractfile(member)
                if stream is None:
                    raise ArchiveError(f"cannot read archive member: {member.name}")
                with stream, target.open("wb") as output:
                    while block := stream.read(1 << 20):
                        output.write(block)
                target.chmod(member.mode & 0o777)
    return destination / expected_root


def extract_ndk(archive: Path, destination: Path, expected_root: str):
    import zipfile

    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as source:
        roots = set()
        for item in source.infolist():
            relative = _safe_relative(item.filename.rstrip("/"))
            roots.add(relative.parts[0])
        if roots != {expected_root}:
            raise ArchiveError(f"NDK archive roots {sorted(roots)}; expected only {expected_root}")
        for item in source.infolist():
            relative = _safe_relative(item.filename.rstrip("/"))
            target = destination.joinpath(*relative.parts)
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            mode = (item.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                linkname = source.read(item).decode("utf-8")
                _validate_internal_symlink(relative, linkname, expected_root)
                if target.is_symlink() and os.readlink(target) == linkname:
                    continue
                if target.exists() or target.is_symlink():
                    raise ArchiveError(f"refusing to replace existing path with NDK symlink: {target}")
                target.symlink_to(linkname)
                continue
            with source.open(item) as stream, target.open("wb") as output:
                while block := stream.read(1 << 20):
                    output.write(block)
            permissions = (item.external_attr >> 16) & 0o777
            if permissions:
                target.chmod(permissions)
    return destination / expected_root


def expanded_size(root: Path):
    total = 0
    for path in root.rglob("*"):
        if path.is_file() and not path.is_symlink():
            total += path.stat().st_size
    return total


def create_tar_xz(source_root: Path, archive_root: str, destination: Path, epoch: int):
    if not source_root.is_dir() or not re.fullmatch(r"[A-Za-z0-9.+_-]+", archive_root):
        raise ArchiveError("invalid package root")
    destination.parent.mkdir(parents=True, exist_ok=True)
    size = expanded_size(source_root)
    if size <= 0:
        raise ArchiveError("refusing to create an empty package")
    with tarfile.open(destination, "w:xz", preset=4) as output:
        members = [source_root, *sorted(source_root.rglob("*"), key=lambda item: item.relative_to(source_root.parent).as_posix())]
        for path in members:
            relative = path.relative_to(source_root.parent)
            info = output.gettarinfo(str(path), arcname=relative.as_posix())
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mtime = int(epoch)
            if info.isdir():
                info.mode = 0o755
                output.addfile(info)
            elif info.issym():
                info.mode = 0o777
                output.addfile(info)
            elif info.isfile():
                info.mode = 0o755 if os.access(path, os.X_OK) else 0o644
                with path.open("rb") as stream:
                    output.addfile(info, stream)
            else:
                raise ArchiveError(f"unsupported package file: {path}")
    packed_size = destination.stat().st_size
    if packed_size >= CONFIG["max_asset_bytes"]:
        destination.unlink(missing_ok=True)
        raise ArchiveError(f"package reaches 2 GiB: {packed_size} bytes")
    return {"size": destination.stat().st_size, "expanded_size": size,
            "sha256": sha256_file(destination), "archive_root": archive_root}


def sha256_file(path: Path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while block := source.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def write_package_metadata(root: Path, kind: str, version: str, source: dict, build: dict):
    metadata = {
        "format": 1,
        "kind": kind,
        "version": version,
        "minApi": CONFIG["min_api"],
        "source": source,
        "build": build,
    }
    (root / "aide-package.json").write_text(json.dumps(metadata, indent=2) + "\n", "utf-8")

