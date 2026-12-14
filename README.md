# AIDE-Plus-LLVM

[简体中文](README.zh-CN.md)

Builds official LLVM/Clang tools and an OLLVM pass for arm64 Android (API 28+). Shipped executables target **Android bionic** and dynamically use `/system/bin/linker64`; the packages are not renamed static Linux binaries and do not require PRoot to launch.

| kind | Upstream | Release tag | Intended install directory |
|---|---|---|---|
| `llvm` | Official `llvmorg-X.Y.Z` source releases from [llvm/llvm-project](https://github.com/llvm/llvm-project) | `llvm-X.Y.Z` | `android-sdk/llvm/X.Y.Z` |
| `ollvm` | [eshard/obfuscator-llvm](https://github.com/eshard/obfuscator-llvm), built against the same LLVM version | `ollvm-X.Y.Z` | `android-sdk/ollvm/X.Y.Z`, with matching `llvm` installed |

`X.Y.Z` is the upstream LLVM version, with no local revision suffix. On 2026-12-14 the latest stable LLVM release is **23.1.7**. The first batch covers the latest patch releases for the Clang 8, 9, 11, 12, 14, 17, 18, 19, and 21 versions already listed by AIDE+, plus LLVM 22 and 23. LLVM 8.0.1 was actually tested with the modern C++11 host toolchain and fails in the old Microsoft demangler because it relies on transitive standard headers that are no longer included; the automatic backfill records that reason and skips it. LLVM 9, 11, and 12 remain subject to their own build results.

## Included tools

LLVM 17 and later must provide the same 62 user-visible `bin/` tools as Homu's `llvm-custom` r30 package, plus LLVM `opt`. Earlier LLVM releases provide the Clang driver, `clangd`, `clang-format`, `clang-tidy`, LLD, and the LLVM utilities available in that upstream version. Tools and helper paths absent from or unbuildable in a historical release are listed in `source.omittedTools` and `source.omittedPaths` in `aide-package.json`. Each archive includes the LLVM license, the NDK notice, and source/build metadata; the OLLVM archive adds the complete UIUC/NCSA license for its plugin.

Homu comparison input was downloaded and inspected: `HomuHomu833/llvm-custom` release `llvm-r30`, asset
`bolt+clang+clang-tools-extra+lld+polly-r30-aarch64-linux-android.tar.xz`, SHA-256
`3b076704649a2cd590f12f9b613aad30dd88401007af9a4f1f03658d0b34c42e`, 160,371,240 bytes. The SHA-256 matches the AIDE+ catalog. This is the AIDE+ LLVM r30 · Clang 21 package. It has 387 tar entries including directory entries and four top-level directories: `bin/`, `lib/`, `libexec/`, and `share/`.

Homu's `bin/` has 62 entries: `analyze-build`, `clang`, `clang-21`, `clang-check`, `clang-cl`, `clang-cpp`, `clang-format`, `clang-scan-deps`, `clang-tidy`, `clang++`, `clangd`, `dsymutil`, `git-clang-format`, `intercept-build`, `ld`, `ld.lld`, `ld64.lld`, `lld`, `lld-link`, `llvm-addr2line`, `llvm-ar`, `llvm-as`, `llvm-bolt`, `llvm-bolt-binary-analysis`, `llvm-bolt-heatmap`, `llvm-boltdiff`, `llvm-cfi-verify`, `llvm-config`, `llvm-cov`, `llvm-cxxfilt`, `llvm-dis`, `llvm-dlltool`, `llvm-dwarfdump`, `llvm-dwp`, `llvm-ifs`, `llvm-lib`, `llvm-link`, `llvm-lipo`, `llvm-ml`, `llvm-modextract`, `llvm-nm`, `llvm-objcopy`, `llvm-objdump`, `llvm-profdata`, `llvm-ranlib`, `llvm-rc`, `llvm-readelf`, `llvm-readobj`, `llvm-size`, `llvm-strings`, `llvm-strip`, `llvm-symbolizer`, `llvm-windres`, `merge-fdata`, `perf2bolt`, `run-clang-tidy`, `sancov`, `sanstats`, `scan-build`, `scan-build-py`, `scan-view`, and `wasm-ld`. LLVM 17+ is checked against every command; missing tools in historical versions are recorded in package metadata. The Clang alias uses the upstream major version, and `opt` is added for pass use.

Homu's `lib/` contains Clang builtin headers under `lib/clang/21/include/` plus the `libear` and `libscanbuild` Python helpers. The six `libexec/` analyzer helpers are also retained. `share/` contains clang-format/tidy scripts, scan-build and scan-view assets, and man pages. The new package keeps equivalent upstream runtime resources under `lib/clang/23/include`, `libexec/`, and `share/`, and adds dynamic `libLLVM`, per-component license files, `aide-package.json`, and `NOTICE-ANDROID.txt`; build-tree-only LLVM headers and `lib/cmake` files are deliberately stripped from the runtime archive. The main runtime difference is that Homu tools are static while these packages must be dynamic bionic PIE; the OLLVM plugin is a separate `ollvm` package.

## OLLVM choice

The official [obfuscator-llvm/obfuscator](https://github.com/obfuscator-llvm/obfuscator) targets LLVM 4.0 and is not a direct fit for current LLVM releases. See the [candidate review](docs/ollvm-evaluation.md) for pass coverage, build model, maintenance, and licensing. This repository selects **eshard/obfuscator-llvm**: it received LLVM 23 compatibility work in 2026, builds as a standalone LLVM pass plugin, and provides control-flow flattening, bogus control flow, instruction substitution, basic-block splitting, and string encryption. Its `LICENSE-OBFUSCATOR.TXT` is an explicit permissive UIUC/NCSA license suitable for distribution alongside LLVM's Apache-2.0 WITH LLVM-exception components. It has no formal releases, so package versions follow matching LLVM releases and use tags `ollvm-X.Y.Z`. The current package floor is LLVM 23; the planner builds OLLVM only for the latest stable LLVM, then checks the published manifest for changes to the plugin branch.

The OLLVM archive contains only the plugin and `clang-ollvm` / `clang++-ollvm` wrappers, avoiding a duplicate Clang toolchain. The wrappers call `android-sdk/llvm/X.Y.Z/bin/clang` from the same version, so install that LLVM package first. The build adds LLVM shared-library linking and an SDK-relative RUNPATH plus an install rule to the upstream plugin's CMake file; pass implementations remain unchanged. The Android NDK still supplies the target sysroot, ABI, and API settings. EShard's string pass generates an embedded target-architecture IR header during its build; the packager uses the verified NDK Linux host `clang` for that generator so an Android target ELF is never executed on the Ubuntu runner.

## Using NDK / CMake

Use the NDK Android CMake toolchain for a regular Clang build:

```sh
SDK="$HOME/android-sdk"
NDK="$SDK/ndk/29.0.14206865"
LLVM="$SDK/llvm/23.1.7"

cmake -S . -B build \
  -DCMAKE_TOOLCHAIN_FILE="$NDK/build/cmake/android.toolchain.cmake" \
  -DANDROID_ABI=arm64-v8a -DANDROID_PLATFORM=android-28 \
  -DANDROID_STL=c++_static \
  -DCMAKE_C_COMPILER="$LLVM/bin/clang" \
  -DCMAKE_CXX_COMPILER="$LLVM/bin/clang++"
```

Choose the OLLVM wrappers to enable obfuscation passes:

```sh
OLLVM="$SDK/ollvm/23.1.7"
export LLVM_OBF_SCALAROPTIMIZERLATE_PASSES=flattening,bogus,substitution
export LLVM_OBF_OPTIMIZERLASTEP_PASSES=string-encryption

cmake -S . -B build-obfuscated \
  -DCMAKE_TOOLCHAIN_FILE="$NDK/build/cmake/android.toolchain.cmake" \
  -DANDROID_ABI=arm64-v8a -DANDROID_PLATFORM=android-28 \
  -DANDROID_STL=c++_static \
  -DCMAKE_C_COMPILER="$OLLVM/bin/clang-ollvm" \
  -DCMAKE_CXX_COMPILER="$OLLVM/bin/clang++-ollvm" \
  -DCMAKE_C_FLAGS=-O1 -DCMAKE_CXX_FLAGS=-O1
```

Obfuscation increases build time and runtime overhead. Select passes for the code that needs them and verify the resulting application. Dynamic bionic executables can run through uProot, PRoot, or Android's linker64; each package is smoke-tested on arm64 in a Termux/bionic environment with `--version` and a compile/link/execute check.

## Sources and verification

- LLVM input is the official `llvm-project-X.Y.Z.src.tar.xz` release asset. Its SHA-256 must match the upstream release record. When upstream publishes `.sig`, GPG verifies it with LLVM Release Keys and an allowlist of full key fingerprints. The source tag, release page, signer, and checksums are stored in `aide-package.json` and the Release notes.
- LLVM 8.0.1 uses the legacy signed component layout; the `llvm`, `cfe`, `clang-tools-extra`, `lld`, and `polly` component signatures are verified before assembly. LLVM 9.0.1's official combined asset is named `llvm-project-9.0.1.tar.xz` and has root `llvm-project-9.0.1`. The historical LLVM Release Key is accepted only for signatures created within that key's validity period; current releases still require the normal signer allowlist.
- Android NDK r28c is only a build dependency and is not shipped. The download size, SHA-1 published by Google's official `repository2-3.xml`, and `Pkg.Revision` in `source.properties` are checked.
- The NDK's Android arm64 `compiler-rt` builtins are copied into `lib/clang/<major>/lib/linux` so the standalone Clang driver can link Android programs. The NDK remains a separate CMake toolchain dependency for its sysroot and startup objects. Its NOTICE is included in the archive.
- Native Linux `llvm-tblgen` and `clang-tblgen` are built first and passed to the Android cross build, where target binaries cannot run during compilation.
- OLLVM's build-time string IR generator likewise uses the NDK's verified Linux host `clang`; the resulting plugin remains an Android arm64 shared library and the upstream pass source is not changed.
- OLLVM has no formal binary releases. The build downloads the exact commit SHA at GitHub `main`, records the source archive SHA-256 and commit, and the planner can rebuild the same LLVM version when the plugin commit changes.
- Before publication, each ELF is checked for AArch64, dynamic PIE, `/system/bin/linker64`, and dependencies limited to bionic system libraries or libraries in the archive. Imported symbols must exist in the NDK API 28 stubs or package libraries. `libc++_shared.so` is rejected; the C++ runtime is static.
- Each `.tar.xz` has one top-level directory, sorted paths, fixed uid/gid, modes, and mtime. SHA-256, asset size, and expanded size are written to `index.json`; each asset is limited to 2 GiB.
- Third-party GitHub Actions are pinned to commit SHAs. Workflow permissions default to empty; only Release and index jobs can write to Releases or `main`. Build jobs have upstream read access only.

## `index.json`

The root [`index.json`](index.json) is regenerated from all public Releases in this repository:

```text
https://raw.githubusercontent.com/AndroidIDE-CN/AIDE-Plus-LLVM/main/index.json
```

LLVM entries use `kind: llvm`, the upstream version, and `archiveRoot: llvm-X.Y.Z`. OLLVM entries use `kind: ollvm` and `archiveRoot: ollvm-X.Y.Z`. Entries include the asset URL and SHA-256, download and expanded sizes, minimum API, source, and packager commit/date. If an index push races another main commit, the updater fast-forwards to current main, regenerates, and retries.

**The current AIDE+ catalog code does not accept these entries yet.** `ToolchainPackage` currently accepts only `rNN` LLVM version strings and has no `ollvm` kind. Integration needs semantic LLVM version validation, a distinct OLLVM kind and install handling, same-version LLVM dependency checks, plus catalog and manager tests. The AIDE+ repository remains read-only for this task.

## Local build and verification

Requires Linux, Python 3.10+, CMake, Ninja, GPG, tar, and the official Linux NDK r28c package. From Windows, use WSL Ubuntu:

```sh
python3 -m unittest discover -s tests -v
python3 -m packager plan --kind all --version 23.1.7
python3 -m packager build --version 23.1.7 --out out --work .work
python3 -m packager verify --version 23.1.7 --out out --work .work
# native arm64 Linux + Docker + termux/termux-docker
python3 -m packager smoke --out out --work .work-smoke
```

The first `release.yml` run is manual and publishes one version. LLVM 23.1.7 and matching OLLVM 23.1.7 have passed ELF checks, bionic smoke tests, Release checks, and index validation, so the daily check is now enabled at 03:23 UTC. Each automatic run handles up to two LLVM versions. A failed version is not retried automatically on the same packager commit; a code fix changes the commit and enables a retry, while a manual version selection can retry explicitly. If an older version cannot be built, its reason is taken from the actual Actions log before it is skipped.

Packaging scripts use the MIT license. Each archive carries the upstream licenses, source commit, source URLs, and build notes.
