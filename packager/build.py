"""Build LLVM and its matching OLLVM pass from authenticated upstream sources."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

from . import plugin
from .archive import create_tar_xz, extract_ndk, extract_source, write_package_metadata, expanded_size
from .upstream import CONFIG, ROOT, _download, api, check_ndk_revision, fetch_llvm_source, fetch_ndk, llvm_release


class BuildError(RuntimeError):
    pass


def _run(command, *, cwd=None, env=None):
    print("+ " + " ".join(map(str, command)), flush=True)
    result = subprocess.run(list(map(str, command)), cwd=cwd, env=env)
    if result.returncode:
        raise BuildError(f"command exited {result.returncode}: {' '.join(map(str, command))}")


def _source_epoch(release):
    return int(dt.datetime.fromisoformat(release["published_at"].replace("Z", "+00:00")).timestamp())


def _fetch_ollvm(work: Path, branch, commit):
    repository = CONFIG["ollvm"]["repository"]
    if not re.fullmatch('[0-9a-f]{40}', commit):
        raise BuildError('invalid plugin revision')
    archive_url = f"https://codeload.github.com/{repository}/tar.gz/{commit}"
    archive = work / "downloads" / f"ollvm-{commit}.tar.gz"
    data = _download(archive_url, archive)
    source = extract_source_tarball(archive, work / "sources" / "ollvm", f"{repository.split('/')[1]}-{commit}")
    return source, {"repository": repository, "branch": branch, "commit": commit,
                    "url": archive_url, "sha256": data["sha256"], "size": data["size"]}


def _prepare_ollvm_source(source: Path, ndk_root: Path, major=23, dependency=None):
    """Patch only build integration; string IR generation must run on the host."""
    cmake_lists = source / "CMakeLists.txt"
    text = cmake_lists.read_text("utf-8")
    anchor = "add_library(LLVMObfuscator SHARED Plugin.cpp)"
    standard = 20 if major >= 21 else (17 if major >= 16 else 14)
    library = f'"{dependency / "lib/libLLVM.so"}"' if dependency else 'LLVM'
    link = f'target_link_libraries(LLVMObfuscator PRIVATE {library})'
    addition = (anchor + f"\ntarget_compile_features(LLVMObfuscator PRIVATE cxx_std_{standard})\n"
                f"{link}\n"
                "install(TARGETS LLVMObfuscator LIBRARY DESTINATION lib)")
    if link not in text and anchor in text:
        cmake_lists.write_text(text.replace(anchor, addition, 1), "utf-8")
    elif link not in text:
        raise BuildError("OLLVM upstream CMakeLists.txt no longer has the expected plugin target")

    string_cmake = source / "string/CMakeLists.txt"
    text = string_cmake.read_text("utf-8")
    target_clang = 'set(CLANG "${LLVM_TOOLS_BINARY_DIR}/clang")'
    host_clang = ndk_root / "toolchains/llvm/prebuilt/linux-x86_64/bin/clang"
    sysroot = ndk_root / "toolchains/llvm/prebuilt/linux-x86_64/sysroot"
    if not host_clang.is_file() or not sysroot.is_dir():
        raise BuildError("verified NDK is missing its Linux host clang or Android sysroot")
    wrapper = source / ".aide-host-clang"
    wrapper.write_text(
        "#!/usr/bin/env bash\nset -eu\nexec " + shlex.quote(str(host_clang))
        + " --target=aarch64-linux-android28 --sysroot=" + shlex.quote(str(sysroot))
        + ' "$@"\n', "utf-8")
    wrapper.chmod(0o755)
    replacement = f'set(CLANG "{wrapper}")'
    if target_clang in text:
        text = text.replace(target_clang, replacement, 1)
        string_cmake.write_text(text, "utf-8")
    elif replacement not in text:
        raise BuildError("OLLVM string pass CMakeLists.txt no longer has the expected clang generator")


def extract_source_tarball(archive: Path, destination: Path, root: str):
    import gzip
    import tarfile

    destination.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "r:gz") as source:
        members = source.getmembers()
        roots = set()
        for member in members:
            parts = Path(member.name).parts
            if not parts or Path(member.name).is_absolute() or ".." in parts:
                raise BuildError(f"unsafe OLLVM source archive path: {member.name}")
            roots.add(parts[0])
            if not (member.isfile() or member.isdir() or member.issym()):
                raise BuildError(f"unsupported OLLVM source archive entry: {member.name}")
        if roots != {root}:
            raise BuildError(f"OLLVM source roots {sorted(roots)}; expected {root}")
        for member in members:
            target = destination.joinpath(*Path(member.name).parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.issym():
                link = Path(member.linkname)
                if link.is_absolute() or ".." in link.parts:
                    raise BuildError(f"unsafe OLLVM symlink: {member.name}")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.symlink_to(member.linkname)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                stream = source.extractfile(member)
                if stream is None:
                    raise BuildError(f"cannot read OLLVM source file: {member.name}")
                with stream, target.open("wb") as output:
                    shutil.copyfileobj(stream, output, 1 << 20)
                target.chmod(member.mode & 0o777)
    return destination / root


def _compat_headers(source):
    signals = source / 'llvm/include/llvm/Support/Signals.h'
    if signals.is_file():
        text = signals.read_text('utf-8')
        if 'uintptr_t' in text and not re.search(r'#include\s*<(cstdint|stdint.h)>', text):
            return ' -include cstdint'
    return ''


def _patch_legacy_signals_header(source: Path):
    """Make the historical public Signals.h header self-contained."""
    header = source / 'llvm/include/llvm/Support/Signals.h'
    if not header.is_file():
        return False
    text = header.read_text('utf-8')
    if 'uintptr_t' not in text or re.search(r'#include\s*<(cstdint|stdint.h)>', text):
        return False
    include = '#include <cstdint>\n'
    insertion = re.search(r'(#include\s*<[^>]+>\s*\n)', text)
    updated = text[:insertion.end()] + include + text[insertion.end():] if insertion else include + text
    header.write_text(updated, 'utf-8')
    return True


def _patch_legacy_clang_shared_library(source: Path):
    """Link historical clang-cpp against the LLVM shared library."""
    cmake = source / 'clang/tools/clang-shlib/CMakeLists.txt'
    if not cmake.is_file():
        return False
    text = cmake.read_text('utf-8')
    marker = 'AIDE: resolve LLVM references'
    if marker in text:
        return False
    cmake.write_text(text + (
        '\n# AIDE: resolve LLVM references through the shared LLVM library.\n'
        'if (LLVM_LINK_LLVM_DYLIB)\n'
        '  target_link_libraries(clang-cpp PRIVATE LLVM)\n'
        'endif()\n'), 'utf-8')
    return True


def _patch_android_llvm_shared_library(source: Path):
    """Old ELF platform lists omit Android and produce an empty libLLVM."""
    cmake = source / 'llvm/tools/llvm-shlib/CMakeLists.txt'
    if not cmake.is_file():
        return False
    text = cmake.read_text('utf-8')
    anchor = '("${CMAKE_SYSTEM_NAME}" STREQUAL "Linux")'
    # Newer releases already name Android, or apply whole-archive in else().
    if '"Android"' in text or anchor not in text or '--whole-archive' not in text:
        return False
    if text.count(anchor) != 1:
        raise BuildError('unsupported historical llvm-shlib ELF platform guard')
    cmake.write_text(text.replace(anchor, anchor + ' OR ("${CMAKE_SYSTEM_NAME}" STREQUAL "Android")', 1), 'utf-8')
    return True


def _patch_legacy_polly_header(source: Path):
    """Backport the explicit ISL ID declarations added upstream in LLVM 12."""
    header = source / 'polly/lib/External/ppcg/print.c'
    if not header.is_file():
        return False
    text = header.read_text('utf-8')
    if '#include <isl/id.h>' in text or 'isl_id_alloc(' not in text:
        return False
    anchor = '#include <isl/ast_build.h>'
    if text.count(anchor) != 1:
        raise BuildError('unsupported historical Polly PPCG include layout')
    header.write_text(text.replace(anchor, anchor + '\n#include <isl/id.h>', 1), 'utf-8')
    return True


def _patch_legacy_hello_plugin(source: Path):
    """Skip an obsolete build-tree example pass that fails Android no-undefined links."""
    cmake = source / 'llvm/lib/Transforms/Hello/CMakeLists.txt'
    if not cmake.is_file():
        return False
    text = cmake.read_text('utf-8')
    marker = '# AIDE: omit the host-symbol-only Hello example on Android'
    if marker in text:
        return False
    match = re.search(r'(?ms)^add_llvm_library\( LLVMHello MODULE BUILDTREE_ONLY\n.*?^[ \t]*\)', text)
    if not match or text.count('add_llvm_library( LLVMHello MODULE BUILDTREE_ONLY') != 1:
        raise BuildError('unsupported historical LLVMHello CMake target layout')
    replacement = (marker + '\nif (NOT ANDROID)\n' + match.group(0) + '\nendif()')
    cmake.write_text(text[:match.start()] + replacement + text[match.end():], 'utf-8')
    return True


def _patch_legacy_bugpoint_plugin_link(source: Path):
    """Resolve BugpointPasses LLVM symbols through the shared library."""
    cmake = source / 'llvm/tools/bugpoint-passes/CMakeLists.txt'
    if not cmake.is_file():
        return False
    text = cmake.read_text('utf-8')
    marker = '# AIDE: link BugpointPasses to the shared LLVM library'
    if marker in text:
        return False
    pattern = r'(?ms)^add_llvm_library\(\s*BugpointPasses MODULE BUILDTREE_ONLY\n.*?^[ \t]*\)'
    match = re.search(pattern, text)
    if not match:
        raise BuildError('unsupported historical BugpointPasses CMake target layout')
    addition = (match.group(0) + '\n\n' + marker + '\n'
                'if (LLVM_LINK_LLVM_DYLIB)\n'
                '  target_link_libraries(BugpointPasses PRIVATE LLVM)\n'
                'endif()')
    cmake.write_text(text[:match.start()] + addition + text[match.end():], 'utf-8')
    return True


def _patch_legacy_lto_exports(source: Path):
    """Keep LLVM C disassembler symbols out of LTO's map when libLLVM owns them."""
    exports = source / 'llvm/tools/lto/lto.exports'
    if not exports.is_file():
        return False
    text = exports.read_text('utf-8')
    disassembler_symbols = {
        'LLVMCreateDisasm', 'LLVMCreateDisasmCPU', 'LLVMDisasmDispose',
        'LLVMDisasmInstruction', 'LLVMSetDisasmOptions', 'LLVMCreateDisasmCPUFeatures',
    }
    present = disassembler_symbols.intersection(line.strip() for line in text.splitlines())
    if not present:
        return False
    lines = text.splitlines(keepends=True)
    exports.write_text(''.join(line for line in lines if line.strip() not in present), 'utf-8')
    return True


def _patch_android_remarks_whole_archive(source: Path):
    """Retain the C API symbols named only by remarks-shlib's export map."""
    cmake = source / 'llvm/tools/remarks-shlib/CMakeLists.txt'
    if not cmake.is_file():
        return False
    text = cmake.read_text('utf-8')
    marker = '# AIDE: retain all LLVMRemarks C API symbols on Android'
    if marker in text:
        return False
    if not re.search(r'\bRemarks\b', text) or 'Remarks.exports' not in text:
        return False
    anchor = 'add_llvm_library(Remarks SHARED INSTALL_WITH_TOOLCHAIN ${SOURCES})'
    if text.count(anchor) != 1:
        raise BuildError('unsupported remarks-shlib CMake target layout')
    addition = (
        anchor + '\n\n' + marker + '\n'
        'if (ANDROID)\n'
        '  target_link_libraries(Remarks PRIVATE "-Wl,--whole-archive" LLVMRemarks "-Wl,--no-whole-archive")\n'
        'endif()'
    )
    cmake.write_text(text.replace(anchor, addition, 1), 'utf-8')
    return True


def _build_host_tablegens(source: Path, work: Path):
    """Build native generators that the Android cross build cannot execute."""
    build = work / "build/host-tablegen"
    if os.environ.get('AIDE_HOST_TOOLS'):
        native = Path(os.environ['AIDE_HOST_TOOLS']).resolve()
        paths = {'LLVM_TABLEGEN': native / 'llvm-tblgen', 'CLANG_TABLEGEN': native / 'clang-tblgen'}
        for path in paths.values():
            _run([path, '--version'])
        return paths
    _run([
        "cmake", "-S", source / "llvm", "-B", build, "-G", "Ninja",
        "-DLLVM_ENABLE_PROJECTS=clang", "-DLLVM_TARGETS_TO_BUILD=X86",
        "-DLLVM_INCLUDE_TESTS=OFF", "-DLLVM_INCLUDE_EXAMPLES=OFF",
        "-DLLVM_INCLUDE_BENCHMARKS=OFF", "-DCMAKE_BUILD_TYPE=Release",
        f'-DCMAKE_CXX_FLAGS={_compat_headers(source).strip()}',
    ])
    _run(["cmake", "--build", build, "--target", "llvm-tblgen", "clang-tblgen",
          "--parallel", str(max(2, min(os.cpu_count() or 2, 8)))])
    result = {"LLVM_TABLEGEN": build / "bin/llvm-tblgen", "CLANG_TABLEGEN": build / "bin/clang-tblgen"}
    missing = [str(path) for path in result.values() if not path.is_file()]
    if missing:
        raise BuildError("native TableGen build did not produce: " + ", ".join(missing))
    return result


def _exclude_ssaf_example(source: Path):
    # This build-tree-only example intentionally relies on undefined host symbols.
    path = source / 'clang/lib/ScalableStaticAnalysis/Plugins/CMakeLists.txt'
    if not path.is_file():
        return False
    text = path.read_text('utf-8')
    anchor = 'add_subdirectory(ExamplePlugin)'
    excluded = 'add_subdirectory(ExamplePlugin EXCLUDE_FROM_ALL)'
    if anchor in text:
        path.write_text(text.replace(anchor, excluded, 1), 'utf-8')
        return True
    return excluded in text


def _use_builtin_polly(source: Path):
    """Use Polly in LLVM tools without its redundant host-symbol-only module."""
    path = source / 'polly/lib/CMakeLists.txt'
    if not path.is_file():
        return False
    text = path.read_text('utf-8')
    condition = re.compile(r'(?m)^if\s*\(([^\n]*)\)\n'
                           r'(?=(?:[ \t]*#[^\n]*\n)*[ \t]*add_custom_target\(LLVMPolly\))')
    guards = list(condition.finditer(text))
    if 'add_polly_loadable_module(LLVMPolly' not in text or len(guards) != 1:
        return False
    exports = source / 'polly/cmake/CMakeLists.txt'
    marker = 'ANDROID AND LLVM_POLLY_LINK_INTO_TOOLS'
    if marker not in text:
        start, end = guards[0].span(1)
        text = text[:end] + f' OR ({marker})' + text[end:]
        path.write_text(text, 'utf-8')
    if exports.is_file():
        config = exports.read_text('utf-8')
        export_condition = re.compile(r'(?m)^if\s*\(([^\n]*)\)\n'
                                      r'(?=(?:[ \t]*#[^\n]*\n)*[ \t]*list\(APPEND POLLY_CONFIG_EXPORTED_TARGETS LLVMPolly\))')
        export_guards = list(export_condition.finditer(config))
        if len(export_guards) == 1 and marker not in config:
            start, end = export_guards[0].span(1)
            config = config[:end] + f' AND NOT ({marker})' + config[end:]
            exports.write_text(config, 'utf-8')
    return True


def _cmake_configure(source: Path, build: Path, prefix: Path, ndk: Path, version: str,
                     source_date_epoch: int, *, ollvm: bool = False, llvm_dir: Path | None = None,
                     tablegens: dict | None = None):
    toolchain = ndk / "build/cmake/android.toolchain.cmake"
    flags = f"-g0 -ffile-prefix-map={source}=/src/llvm -ffile-prefix-map={build}=/build/llvm"
    env = os.environ.copy()
    env["SOURCE_DATE_EPOCH"] = str(source_date_epoch)
    # Android CMake suppresses INSTALL_RPATH. Pass the literal $ORIGIN to LLD
    # via a response file so neither Ninja nor the shell expands it.
    build.mkdir(parents=True, exist_ok=True)
    runpath = f"$ORIGIN/../../../llvm/{version}/lib" if ollvm else "$ORIGIN/../lib"
    linker_options = build / 'android-runpath.rsp'
    linker_options.write_text(f'--enable-new-dtags -rpath {runpath}\n', 'ascii')
    if not ollvm:
        if _exclude_ssaf_example(source):
            print('Excluded SSAFExamplePlugin from the default Android build', flush=True)
        if _use_builtin_polly(source):
            print('Using Polly inside LLVM tools, omitting standalone LLVMPolly.so', flush=True)
        projects = ["clang", "clang-tools-extra", "lld"]
        for optional in ("bolt", "polly"):
            if ((source / optional).is_dir()
                    and not (optional == 'polly' and int(version.split('.')[0]) <= 10)
                    and not (optional == 'bolt' and int(version.split('.')[0]) <= 15)):
                projects.append(optional)
        command = [
            "cmake", "-S", source / "llvm", "-B", build, "-G", "Ninja",
            f"-DCMAKE_TOOLCHAIN_FILE={toolchain}", f"-DCMAKE_ANDROID_NDK={ndk}",
            "-DCMAKE_SYSTEM_NAME=Android", "-DCMAKE_SYSTEM_VERSION=28", "-DANDROID_PLATFORM=android-28",
            "-DCMAKE_ANDROID_ARCH_ABI=arm64-v8a", "-DCMAKE_ANDROID_STL_TYPE=c++_static",
            f"-DCMAKE_INSTALL_PREFIX={prefix}", "-DCMAKE_BUILD_TYPE=Release",
            "-DCMAKE_INSTALL_RPATH=$ORIGIN/../lib", "-DCMAKE_BUILD_WITH_INSTALL_RPATH=ON",
            "-DCMAKE_POSITION_INDEPENDENT_CODE=ON", f"-DCMAKE_C_FLAGS={flags}",
            f"-DCMAKE_CXX_FLAGS={flags}", f"-DLLVM_ENABLE_PROJECTS={';'.join(projects)}",
            "-DLLVM_TARGETS_TO_BUILD=AArch64;ARM;BPF;WebAssembly;X86;RISCV",
            "-DLLVM_HOST_TRIPLE=aarch64-linux-android28", "-DLLVM_PARALLEL_LINK_JOBS=1",
            "-DBOLT_ENABLE_RUNTIME=OFF", "-DCLANG_LINK_CLANG_DYLIB=ON", "-DLLVM_POLLY_LINK_INTO_TOOLS=ON",
            "-DLLVM_ENABLE_BINDINGS=OFF", "-DLLVM_ENABLE_OCAMLDOC=OFF",
            "-DCMAKE_CXX_FLAGS_RELEASE=-O2 -DNDEBUG", "-DLLVM_ENABLE_PLUGINS=ON",
            "-DLLVM_BUILD_LLVM_DYLIB=ON", "-DLLVM_LINK_LLVM_DYLIB=ON",
            "-DLLVM_ENABLE_LTO=OFF", "-DLLVM_ENABLE_ASSERTIONS=OFF", "-DLLVM_ENABLE_RTTI=ON",
            "-DLLVM_ENABLE_EH=ON", "-DLLVM_ENABLE_ZLIB=OFF", "-DLLVM_ENABLE_ZSTD=OFF",
            "-DLLVM_ENABLE_TERMINFO=OFF", "-DLLVM_ENABLE_LIBXML2=OFF", "-DLLVM_INCLUDE_TESTS=OFF",
            "-DLLVM_INCLUDE_EXAMPLES=OFF", "-DLLVM_INCLUDE_BENCHMARKS=OFF",
            "-DCLANG_ENABLE_STATIC_ANALYZER=ON", "-DCLANG_ENABLE_ARCMT=OFF",
            "-DCLANG_TOOLS_EXTRA_INCLUDE_DOCS=OFF", "-DCLANG_DEFAULT_LINKER=lld",
            "-DCLANG_DEFAULT_RTLIB=compiler-rt",
            "-DLLVM_APPEND_VC_REV=OFF", f"-DLLVM_DEFAULT_TARGET_TRIPLE=aarch64-linux-android28",
        ]
        if tablegens:
            command.extend(f"-D{name}={path}" for name, path in tablegens.items())
            command.append(f"-DLLVM_NATIVE_TOOL_DIR={tablegens['LLVM_TABLEGEN'].parent}")
    else:
        command = [
            "cmake", "-S", source, "-B", build, "-G", "Ninja",
            f"-DCMAKE_TOOLCHAIN_FILE={toolchain}", f"-DCMAKE_ANDROID_NDK={ndk}",
            "-DCMAKE_SYSTEM_NAME=Android", "-DCMAKE_SYSTEM_VERSION=28", "-DANDROID_PLATFORM=android-28",
            "-DCMAKE_ANDROID_ARCH_ABI=arm64-v8a", "-DCMAKE_ANDROID_STL_TYPE=c++_static",
            f"-DCMAKE_INSTALL_PREFIX={prefix}", "-DCMAKE_BUILD_TYPE=Release",
            "-DCMAKE_BUILD_WITH_INSTALL_RPATH=ON", f"-DLLVM_DIR={llvm_dir / 'lib/cmake/llvm'}",
            f"-DCMAKE_INSTALL_RPATH=$ORIGIN/../../../llvm/{version}/lib",
            f"-DCMAKE_CXX_FLAGS={flags}",
        ]
    command.extend(['-DANDROID_ABI=arm64-v8a', '-DANDROID_STL=c++_static',
                    '-DANDROID_SUPPORT_FLEXIBLE_PAGE_SIZES=ON', '-DCMAKE_SKIP_RPATH=OFF'])
    command.extend(f'-DCMAKE_{kind}_LINKER_FLAGS=-Wl,@"{linker_options}"'
                   for kind in ('EXE', 'SHARED', 'MODULE'))
    _run(command, env=env)
    return env


def _install_llvm_tools(prefix: Path, source: Path):
    major = prefix.name.split("-")[1].split(".")[0]
    expected = list(CONFIG["required_tools"])
    has_bolt = (source / "bolt").is_dir()
    if not has_bolt:
        expected = [tool for tool in expected if tool not in CONFIG["bolt_tools"]]
    expected.append(f"clang-{major}")
    missing = [tool for tool in expected if not (prefix / "bin" / tool).exists()]
    bolt_sources = {
        'llvm-bolt-binary-analysis': source / 'bolt/tools/binary-analysis/CMakeLists.txt',
    }
    absent_upstream = [tool for tool in missing if tool in bolt_sources
                       and not bolt_sources[tool].is_file()]
    missing = [tool for tool in missing if tool not in absent_upstream]
    if not has_bolt:
        missing.extend(tool for tool in CONFIG["bolt_tools"] if tool not in missing)
    omitted_paths = []
    if int(major) >= CONFIG["full_tool_parity_major"]:
        if missing:
            raise BuildError("required LLVM tools are missing: " + ", ".join(missing))
        for name in CONFIG["required_libexec"]:
            if not (prefix / "libexec" / name).is_file():
                raise BuildError(f"required LLVM helper is missing: libexec/{name}")
        for name in CONFIG["required_share"]:
            if not (prefix / "share" / name).is_file():
                raise BuildError(f"required LLVM support file is missing: share/{name}")
        for name in CONFIG["required_directories"]:
            if not (prefix / name).is_dir():
                raise BuildError(f"required LLVM support directory is missing: {name}")
    else:
        core_missing = [tool for tool in CONFIG["core_tools"] if not (prefix / "bin" / tool).exists()]
        if core_missing:
            raise BuildError("historical LLVM release is missing required compiler tools: " + ", ".join(core_missing))
        omitted_paths.extend(name for name in CONFIG["required_libexec"]
                             if not (prefix / "libexec" / name).is_file())
        omitted_paths.extend(name for name in CONFIG["required_share"]
                             if not (prefix / "share" / name).is_file())
        omitted_paths.extend(name for name in CONFIG["required_directories"] if not (prefix / name).is_dir())
    if not list((prefix / 'lib/clang').glob(major + '*/include')):
        raise BuildError(f"Clang {major} builtin headers are missing")
    return {"tools": sorted(set(missing + absent_upstream)), "paths": sorted(set(omitted_paths))}


def _install_ndk_builtins(prefix: Path, ndk_root: Path, major: str):
    prebuilt = ndk_root / "toolchains/llvm/prebuilt/linux-x86_64"
    candidates = sorted((prebuilt / "lib/clang").glob("*/lib/linux/libclang_rt.builtins-aarch64-android.a"))
    if not candidates:
        raise BuildError("verified NDK has no Android arm64 compiler-rt builtins archive")
    runtime = candidates[-1]
    resource = next((prefix / 'lib/clang').glob(major + '*/include')).parent
    destination = resource / "lib/linux/libclang_rt.builtins-aarch64-android.a"
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(runtime, destination)
    unwind = runtime.parent / 'aarch64/libunwind.a'
    (destination.parent / 'aarch64').mkdir(exist_ok=True)
    shutil.copyfile(unwind, destination.parent / 'aarch64/libunwind.a')
    return {"source": runtime.relative_to(ndk_root).as_posix(), "destination": destination.relative_to(prefix).as_posix(),
            "unwind": unwind.relative_to(ndk_root).as_posix()}


def _build_plugin_headers(llvm_build, env):
    # llvm-headers omits some generated public headers, e.g. GenVT.inc and
    # TargetLibraryInfo.inc. Ask Ninja for actual outputs across LLVM versions.
    targets = subprocess.check_output(['ninja', '-C', str(llvm_build), '-t', 'targets', 'all'], text=True)
    outputs = sorted({line.split(':', 1)[0] for line in targets.splitlines()
                      if re.match(r'include/llvm/[^:]+\.(inc|def|gen|h): CUSTOM_COMMAND', line)})
    _run(['cmake', '--build', llvm_build, '--target', 'llvm-headers', *outputs, '--parallel', '4'], env=env)


def _published_llvm(version, out, work, source_digest):
    from .index import _download_json
    root = f'llvm-{version}'
    release = api(f"repos/{CONFIG['repository']}/releases/tags/{root}")
    if release.get('draft') or release.get('prerelease') or release['tag_name'] != root:
        raise BuildError('expected a stable published LLVM dependency')
    assets = {item['name']: item for item in release['assets']}
    manifest = _download_json(assets[root + '.json']['browser_download_url'])
    package = manifest['package']
    name = root + '-aarch64-linux-android.tar.xz'
    asset = assets[name]
    if (package['kind'] != 'llvm' or package['version'] != version or package['asset'] != name
            or manifest['source']['sourceSha256'] != source_digest['sha256']
            or not re.fullmatch('[0-9a-f]{64}', package['sha256'])
            or asset['size'] != package['size'] or asset['digest'] != 'sha256:' + package['sha256']):
        raise BuildError('published LLVM does not match release or authenticated sources')
    _download(asset['browser_download_url'], out / name, package['size'], package['sha256'])
    (out / (name + '.sha256')).write_text(f"{package['sha256']}  {name}\n", 'ascii')
    prefix = extract_source(out / name, work / 'published', root)
    if not (prefix / 'lib/libLLVM.so').is_file() or expanded_size(prefix) != package['expandedSize']:
        raise BuildError('published LLVM shared library missing or expanded size incorrect')
    return prefix, manifest['source'], {'asset': name, 'sha256': package['sha256'], 'size': package['size'],
                                        'expanded_size': package['expandedSize'], 'archive_root': root}


def build(version: str, out: Path, work: Path, kinds=("llvm", "ollvm")):
    kinds = tuple(dict.fromkeys(kinds))
    if not kinds or set(kinds) - {"llvm", "ollvm"}:
        raise BuildError("kinds must include llvm and/or ollvm")
    release = llvm_release(version, require_source=False)
    major = int(version.split('.')[0])
    if 'ollvm' in kinds and (not plugin.branches(major) or major > plugin.supported_major(major)):
        raise BuildError('等待上游分支支持')
    source_archive, source_digest = fetch_llvm_source(release, work)
    if source_archive.is_dir():
        source = source_archive
    else:
        expected_root = release['source_name'].removesuffix('.tar.xz')
        source = extract_source(source_archive, work / "sources", expected_root)
    signals_patched = _patch_legacy_signals_header(source)
    if signals_patched:
        print('Added missing <cstdint> to historical llvm/Support/Signals.h', flush=True)
    build_patches = []
    if signals_patched:
        build_patches.append('llvm/include/llvm/Support/Signals.h: include <cstdint> for uintptr_t')
    if _patch_android_llvm_shared_library(source):
        build_patches.append('llvm/tools/llvm-shlib/CMakeLists.txt: use ELF whole-archive for Android')
    if _patch_legacy_polly_header(source):
        build_patches.append('polly/lib/External/ppcg/print.c: include <isl/id.h> for ISL ID declarations')
    if _patch_legacy_hello_plugin(source):
        build_patches.append('llvm/lib/Transforms/Hello/CMakeLists.txt: skip build-tree Hello plugin on Android')
    if _patch_legacy_bugpoint_plugin_link(source):
        build_patches.append('llvm/tools/bugpoint-passes/CMakeLists.txt: link BugpointPasses to shared LLVM')
    if _patch_legacy_lto_exports(source):
        build_patches.append('llvm/tools/lto/lto.exports: use libLLVM exports for disassembler C API')
    if _patch_android_remarks_whole_archive(source):
        build_patches.append('llvm/tools/remarks-shlib/CMakeLists.txt: retain LLVMRemarks C API symbols on Android')
    if major <= 17:
        if _patch_legacy_clang_shared_library(source):
            build_patches.append('clang/tools/clang-shlib/CMakeLists.txt: link clang-cpp to LLVM')
    ndk_archive, ndk_digest = fetch_ndk(work)
    ndk_root = extract_ndk(ndk_archive, work / "ndk", "android-ndk-r28c")
    check_ndk_revision(ndk_root)
    epoch = _source_epoch(release)
    llvm_root_name = f"llvm-{version}"
    llvm_prefix = out / "stage/llvm" / llvm_root_name
    llvm_build = work / "build/llvm"
    llvm_prefix.mkdir(parents=True, exist_ok=True)
    tablegens = _build_host_tablegens(source, work)
    env = _cmake_configure(source, llvm_build, llvm_prefix, ndk_root, version, epoch, tablegens=tablegens)
    build_meta = {"packager": os.environ.get("GITHUB_SHA", "local"),
                  "date": dt.datetime.now(dt.timezone.utc).date().isoformat()}
    if 'llvm' not in kinds:
        _build_plugin_headers(llvm_build, env)
        llvm_prefix, llvm_manifest_source, info = _published_llvm(version, out, work, source_digest)
        summary = {'version': version, 'llvm': info, 'source': llvm_manifest_source,
                   'llvm_tools': sorted(path.name for path in (llvm_prefix / 'bin').iterdir()),
                   'build': build_meta, 'requestedKinds': list(kinds)}
        return _build_plugin(out, work, ndk_root, llvm_prefix, summary, epoch)
    _run(["cmake", "--build", llvm_build, "--target", "install/strip", "--parallel",
          str(max(2, min(os.cpu_count() or 2, 8)))], env=env)
    if not (llvm_prefix / 'bin/ld').exists():
        (llvm_prefix / 'bin/ld').symlink_to('ld.lld')
    for name in ('llvm', 'clang', 'clang-tools-extra', 'lld', 'bolt', 'polly', 'compiler-rt', 'libunwind', 'libcxx', 'libcxxabi'):
        license_file = source / name / 'LICENSE.TXT'
        if license_file.is_file():
            shutil.copyfile(license_file, llvm_prefix / f'LICENSE-{name}.TXT')
    omitted_tools = _install_llvm_tools(llvm_prefix, source)
    if int(version.split('.')[0]) <= 10 and (source / 'polly').is_dir():
        omitted_tools['paths'].append('polly (not built: legacy ISL API incompatibility)')
    bundled_runtime = _install_ndk_builtins(llvm_prefix, ndk_root, version.split(".", 1)[0])
    llvm_manifest_source = {
        "repository": CONFIG["upstream"], "tag": release["tag"], "url": release["release_url"],
        "sourceUrl": release.get("source_url") or release["release_url"], "sourceSha256": source_digest["sha256"],
        "signer": source_digest["signer"], "publishedAt": release["published_at"],
        "bootstrapNdk": CONFIG["ndk"]["revision"], "bootstrapNdkSha1": ndk_digest["sha1"],
        "omittedTools": omitted_tools["tools"], "omittedPaths": omitted_tools["paths"],
        "bundledCompilerRt": bundled_runtime,
        "sourceComponents": source_digest.get("components", []),
        "buildPatches": build_patches,
    }
    write_package_metadata(llvm_prefix, "llvm", version, llvm_manifest_source, build_meta)
    license_file = source / 'LICENSE.TXT'
    shutil.copyfile(license_file if license_file.is_file() else source / 'llvm/LICENSE.TXT', llvm_prefix / 'LICENSE.TXT')
    ndk_notice = ndk_root / "NOTICE"
    if not ndk_notice.is_file():
        raise BuildError("verified NDK archive is missing its NOTICE file")
    shutil.copyfile(ndk_notice, llvm_prefix / "NOTICE-NDK.txt")
    (llvm_prefix / "NOTICE-ANDROID.txt").write_text(
        f"LLVM {version} built for Android arm64 (bionic), minimum API 28.\n"
        f"Official source: {release['release_url']}\n"
        f"Source SHA-256: {source_digest['sha256']}\n"
        f"LLVM release signer: {source_digest['signer'] or 'GitHub official asset SHA-256'}\n"
        f"Bootstrap NDK: r28c ({CONFIG['ndk']['revision']}); official SHA-1 {ndk_digest['sha1']}\n"
        f"Bundled Android arm64 compiler-rt builtins: {bundled_runtime['source']}\n"
        "Build adjustment: exclude the build-only SSAFExamplePlugin from the default Android build where present.\n"
        "Use built-in Polly without the redundant standalone LLVMPolly module on Android.\n"
        "Executable ELF files are dynamic PIE with /system/bin/linker64 and use bionic system libraries.\n",
        "utf-8")
    # Keep the build tree for plugin compilation, not the static SDK in the distribution.
    for name in ('include', 'lib/cmake'):
        directory = llvm_prefix / name
        if directory.is_dir():
            shutil.rmtree(directory)
    for library in (llvm_prefix / 'lib').glob('*.a'):
        library.unlink()
    llvm_asset = out / f"llvm-{version}-aarch64-linux-android.tar.xz"
    llvm_info = create_tar_xz(llvm_prefix, llvm_root_name, llvm_asset, epoch)
    (out / (llvm_asset.name + ".sha256")).write_text(f"{llvm_info['sha256']}  {llvm_asset.name}\n", "ascii")
    llvm_package = {
        "package": {"kind": "llvm", "version": version, "label": f"LLVM {version} · Clang {version.split('.')[0]}",
                    "asset": llvm_asset.name, "sha256": llvm_info["sha256"], "size": llvm_info["size"],
                    "archiveRoot": llvm_root_name, "minApi": CONFIG["min_api"],
                    "expandedSize": llvm_info["expanded_size"]},
        "source": llvm_manifest_source, "build": build_meta,
    }
    (out / f"llvm-{version}.json").write_text(json.dumps(llvm_package, indent=2) + "\n", "utf-8")

    summary = {"version": version, "llvm": {"asset": llvm_asset.name, **llvm_info},
               "llvm_tools": sorted(path.name for path in (llvm_prefix / "bin").iterdir()),
               "source": llvm_manifest_source,
               "ndk": {"version": CONFIG["ndk"]["revision"], **ndk_digest},
               "build": build_meta, "requestedKinds": list(kinds)}
    if "ollvm" not in kinds:
        (out / "build.json").write_text(json.dumps(summary, indent=2) + "\n", "utf-8")
        return summary

    return _build_plugin(out, work, ndk_root, llvm_prefix, summary, epoch)


def _build_plugin(out, work, ndk_root, llvm_prefix, summary, epoch):
    version, build_meta = summary['version'], summary['build']
    major = int(version.split('.')[0])
    heads = plugin.heads()
    sources = [_fetch_ollvm(work, branch, heads[branch]) for branch in plugin.branches(major)]
    ollvm_source, ollvm_meta = sources[0]
    plugin.adapt(ollvm_source, major, sources[1][0] if len(sources) > 1 else None)
    ollvm_meta['additionalSources'] = [meta for _, meta in sources[1:]]
    generator = plugin.generator_ndk(major, work, ndk_root)
    _prepare_ollvm_source(ollvm_source, generator, major, llvm_prefix)
    ollvm_root_name = f"ollvm-{version}"
    ollvm_prefix = out / "stage/ollvm" / ollvm_root_name
    ollvm_build = work / "build/ollvm"
    ollvm_prefix.mkdir(parents=True, exist_ok=True)
    env = _cmake_configure(ollvm_source, ollvm_build, ollvm_prefix, ndk_root, version, epoch,
                           ollvm=True, llvm_dir=work / 'build/llvm')
    _run(["cmake", "--build", ollvm_build, "--parallel", str(os.cpu_count() or 2)], env=env)
    _run(["cmake", "--install", ollvm_build], env=env)
    plugin_candidates = list(ollvm_prefix.rglob("libLLVMObfuscator.so"))
    if len(plugin_candidates) != 1:
        raise BuildError("OLLVM did not install exactly one libLLVMObfuscator.so")
    (ollvm_prefix / "bin").mkdir(exist_ok=True)
    new_pm = '-fexperimental-new-pass-manager ' if major < 13 else ''
    wrapper = ("#!/system/bin/sh\n"
               "set -eu\n"
               "HERE=$(CDPATH= cd -- \"$(dirname -- \"$0\")\" && pwd)\n"
               f"LLVM=\"$HERE/../../../llvm/{version}/bin/clang\"\n"
               f"exec \"$LLVM\" {new_pm}--rtlib=compiler-rt -fpass-plugin=\"$HERE/../lib/libLLVMObfuscator.so\" \"$@\"\n")
    (ollvm_prefix / "bin/clang-ollvm").write_text(wrapper, "utf-8")
    (ollvm_prefix / "bin/clang++-ollvm").write_text(wrapper.replace("bin/clang\"", "bin/clang++\""), "utf-8")
    for path in (ollvm_prefix / "bin").iterdir():
        path.chmod(0o755)
    plugin_license = ollvm_source / "LICENSE-OBFUSCATOR.TXT"
    if not plugin_license.is_file():
        raise BuildError("OLLVM license file is missing")
    shutil.copyfile(plugin_license, ollvm_prefix / "LICENSE-OBFUSCATOR.TXT")
    shutil.copyfile(llvm_prefix / 'LICENSE.TXT', ollvm_prefix / 'LLVM-LICENSE.TXT')
    shutil.copyfile(ndk_root / 'NOTICE', ollvm_prefix / 'NOTICE-NDK.txt')
    ollvm_source_meta = {**summary['source'], "pluginRepository": ollvm_meta["repository"],
                         'pluginBranch': ollvm_meta['branch'], 'pluginAdditionalSources': ollvm_meta['additionalSources'],
                         'pluginLicense': plugin.PLUGIN['license'], 'generatorNdk': generator.name,
                         'llvmPackageSha256': summary['llvm']['sha256'],
                         "pluginCommit": ollvm_meta["commit"], "pluginSourceUrl": ollvm_meta["url"],
                         "pluginSourceSha256": ollvm_meta["sha256"]}
    write_package_metadata(ollvm_prefix, "ollvm", version, ollvm_source_meta, build_meta)
    (ollvm_prefix / "NOTICE-ANDROID.txt").write_text(
        f"LLVM obfuscation pass plugin {version} for Android arm64.\n"
        f"Based on LLVM {version}: {summary['source']['url']}\n"
        f"Plugin branches and revisions: {json.dumps([meta for _, meta in sources])}\n"
        f"Plugin source: https://github.com/{ollvm_meta['repository']}/tree/{ollvm_meta['commit']}\n"
        f"Plugin source SHA-256: {ollvm_meta['sha256']}\n"
        "Local build change: link LLVMObfuscator against the matching shared libLLVM and set an SDK-relative RUNPATH.\n"
        "For LLVM 9-18: use main's registration, arm64 support, split fix and string pass with legacy function passes.\n"
        "Requires the matching llvm-" + version + " package under android-sdk/llvm/" + version + ".\n",
        "utf-8")
    shutil.copyfile(ROOT / "tools/ollvm/README.md", ollvm_prefix / "README-ANDROID.txt")
    ollvm_asset = out / f"ollvm-{version}-aarch64-linux-android.tar.xz"
    ollvm_info = create_tar_xz(ollvm_prefix, ollvm_root_name, ollvm_asset, epoch)
    (out / (ollvm_asset.name + ".sha256")).write_text(f"{ollvm_info['sha256']}  {ollvm_asset.name}\n", "ascii")
    ollvm_package = {
        "package": {"kind": "ollvm", "version": version, "label": f"OLLVM {version} · LLVM pass plugin",
                    "asset": ollvm_asset.name, "sha256": ollvm_info["sha256"], "size": ollvm_info["size"],
                    "archiveRoot": ollvm_root_name, "minApi": CONFIG["min_api"],
                    "expandedSize": ollvm_info["expanded_size"]},
        "source": ollvm_source_meta, "build": build_meta,
    }
    (out / f"ollvm-{version}.json").write_text(json.dumps(ollvm_package, indent=2) + "\n", "utf-8")
    summary["ollvm"] = {"asset": ollvm_asset.name, **ollvm_info}
    summary["plugin"] = ollvm_meta
    (out / "build.json").write_text(json.dumps(summary, indent=2) + "\n", "utf-8")
    return summary

