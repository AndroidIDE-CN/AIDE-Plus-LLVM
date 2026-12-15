"""Check archive layout and that every shipped ELF targets Android bionic API 28."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from .archive import ArchiveError, _safe_relative, _validate_internal_symlink
from .upstream import CONFIG


class VerifyError(RuntimeError):
    pass


def _readelf(tool: Path, *args):
    result = subprocess.run([str(tool), *args], text=True, capture_output=True)
    if result.returncode:
        raise VerifyError(result.stderr.strip() or f"readelf exited {result.returncode}")
    return result.stdout


def _symbols(tool: Path, path: Path, *, undefined: bool):
    output = _readelf(tool, "--dyn-syms", "--wide", path)
    result = set()
    for line in output.splitlines():
        fields = line.split()
        if len(fields) < 8 or not fields[0].rstrip(':').isdigit():
            continue
        if undefined and (fields[6] != "UND" or fields[4] == 'WEAK'):
            continue
        if not undefined and fields[6] in ("UND", "ABS"):
            continue
        name = fields[7].replace('@@', '@')
        if name:
            result.add(name)
            if not undefined and '@@' in fields[7]:
                result.add(name.split('@')[0])
    return result


def _elf_info(readelf: Path, path: Path):
    header = _readelf(readelf, "-h", path)
    if "ELF64" not in header or "AArch64" not in header:
        raise VerifyError(f"not a 64-bit AArch64 ELF: {path}")
    type_line = next((line for line in header.splitlines() if "Type:" in line), "")
    program = _readelf(readelf, "-l", path)
    dynamic = _readelf(readelf, "-d", path)
    needed = re.findall(r"\(NEEDED\).*?\[([^]]+)\]", dynamic)
    runpath = re.findall(r"\(RUNPATH\).*?\[([^]]*)\]", dynamic)
    interpreter = re.findall(r"Requesting program interpreter:\s*([^]]+)", program)
    return type_line, bool(interpreter), interpreter[0] if interpreter else "", needed, runpath


def _required_llvm_tools(version, source):
    major = int(version.split('.', 1)[0])
    if major < CONFIG['full_tool_parity_major']:
        return CONFIG['core_tools']
    tools = CONFIG['required_tools']
    # Upstream first adds bolt/tools/binary-analysis in LLVM 20. Arbitrary
    # omittedTools entries must never disable other required tool checks.
    if major < 20 and 'llvm-bolt-binary-analysis' in source.get('omittedTools', []):
        return [name for name in tools if name != 'llvm-bolt-binary-analysis']
    return tools


def verify_package(package_root: Path, ndk_root: Path, expected_kind: str, expected_version: str,
                   dependency_root: Path | None = None):
    readelf = ndk_root / "toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-readelf"
    if not readelf.is_file():
        readelf = Path(shutil.which("readelf") or "")
    if not readelf.is_file():
        raise VerifyError("llvm-readelf from the verified NDK or system readelf is required")
    metadata = package_root / "aide-package.json"
    if not metadata.is_file():
        raise VerifyError(f"missing package metadata: {metadata}")
    import json
    data = json.loads(metadata.read_text("utf-8"))
    if data.get("kind") != expected_kind or data.get("version") != expected_version:
        raise VerifyError(f"package metadata identity mismatch: {data.get('kind')} {data.get('version')}")
    if data.get("minApi") != CONFIG["min_api"]:
        raise VerifyError(f"minApi must be {CONFIG['min_api']}")
    if expected_kind == 'ollvm':
        from .plugin import verify_license
        verify_license(package_root)
        for name in ('clang-ollvm', 'clang++-ollvm'):
            wrapper = package_root / 'bin' / name
            if not wrapper.is_file() or not wrapper.stat().st_mode & 0o111:
                raise VerifyError(f'missing executable {name}')

    elfs = []
    for path in sorted(package_root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            with path.open("rb") as stream:
                if stream.read(4) == b"\x7fELF":
                    elfs.append(path)
    if not elfs:
        raise VerifyError("package contains no ELF files")
    libraries = {}
    for root in (package_root, dependency_root):
        if not root:
            continue
        for entry in (root / 'lib').glob('*.so*'):
            if not entry.is_file() or not entry.resolve().is_relative_to(root.resolve()):
                raise VerifyError(f'broken shared library alias: {entry}')
            libraries[entry.name] = entry.resolve()
    package_libs = set(libraries)
    system = set(CONFIG["system_libraries"])
    api_dir = ndk_root / "toolchains/llvm/prebuilt/linux-x86_64/sysroot/usr/lib/aarch64-linux-android/28"
    stubs = {name: api_dir / name for name in system if (api_dir / name).is_file()}
    missing_stubs = system - set(stubs)
    if missing_stubs:
        raise VerifyError("NDK API 28 sysroot is missing stubs: " + ", ".join(sorted(missing_stubs)))
    stub_symbols = {name: _symbols(readelf, path, undefined=False) for name, path in stubs.items()}
    exports = {path: _symbols(readelf, path, undefined=False) for path in set(libraries.values())}
    package_symbols = {name: exports[path] for name, path in libraries.items()}
    issues = []
    for path in elfs:
        type_line, has_interpreter, interpreter, needed, runpaths = _elf_info(readelf, path)
        relative = path.relative_to(package_root)
        executable = relative.parts[0] in ('bin', 'libexec') or '.so' not in path.name
        if 'DYN' not in type_line or not needed:
            issues.append(f'{relative} is not a dynamically linked ELF')
        if executable:
            if "DYN" not in type_line or not has_interpreter or interpreter != "/system/bin/linker64":
                issues.append(f"{path.relative_to(package_root)} is not a dynamic PIE for linker64")
            if not path.stat().st_mode & 0o111:
                issues.append(f'{relative} lacks execute permissions')
        elif has_interpreter:
            issues.append(f"shared library has PT_INTERP: {path.relative_to(package_root)}")
        unknown = [item for item in needed if item not in system and item not in package_libs]
        if unknown:
            issues.append(f"{path.relative_to(package_root)} needs unbundled libraries: {', '.join(unknown)}")
        if "libc++_shared.so" in needed:
            issues.append(f"{path.relative_to(package_root)} unexpectedly needs libc++_shared.so")
        expected = (f'$ORIGIN/../../../llvm/{expected_version}/lib' if expected_kind == 'ollvm'
                    else '$ORIGIN/../lib')
        if any(item in package_libs for item in needed) and runpaths != [expected]:
            issues.append(f'{relative} needs RUNPATH {expected}, got {runpaths}')
        available = set().union(*(stub_symbols[name] for name in needed if name in stub_symbols))
        available.update(*(package_symbols[name] for name in needed if name in package_symbols))
        unresolved = sorted(_symbols(readelf, path, undefined=True) - available)
        if unresolved:
            issues.append(f"{path.relative_to(package_root)} has imports absent from API 28/package libraries: "
                          + ", ".join(unresolved[:12]))
    if issues:
        raise VerifyError("\n".join(issues))
    if expected_kind == "llvm":
        tools = _required_llvm_tools(expected_version, data.get('source', {}))
        missing = [name for name in tools if not (package_root / "bin" / name).exists()]
        if missing:
            raise VerifyError("missing required tools: " + ", ".join(missing))
    return {"kind": expected_kind, "version": expected_version, "elf_count": len(elfs),
            "system_libraries": sorted(system), "min_api": CONFIG["min_api"], "result": "passed"}


def verify_archive(archive: Path, expected_root: str):
    import tarfile

    roots = set()
    expanded = 0
    with tarfile.open(archive, "r:xz") as source:
        for item in source.getmembers():
            try:
                relative = _safe_relative(item.name.rstrip("/"))
            except ArchiveError as error:
                raise VerifyError(str(error)) from error
            roots.add(relative.parts[0])
            if item.isfile():
                expanded += item.size
            elif item.issym():
                try:
                    _validate_internal_symlink(relative, item.linkname, expected_root)
                except ArchiveError as error:
                    raise VerifyError(str(error)) from error
            elif not item.isdir():
                raise VerifyError(f"unsupported tar member: {item.name}")
    if roots != {expected_root}:
        raise VerifyError(f"archive roots {sorted(roots)}; expected {expected_root}")
    if archive.stat().st_size > CONFIG["max_asset_bytes"]:
        raise VerifyError("package archive exceeds 2 GiB")
    return {"archive_root": expected_root, "size": archive.stat().st_size, "expanded_size": expanded}

