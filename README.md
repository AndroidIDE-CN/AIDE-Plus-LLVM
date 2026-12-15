# AIDE-Plus-LLVM

[简体中文](README.zh-CN.md)

**OLLVM 23.1.8 is an obfuscation plugin for LLVM 23.1.8. Install the matching LLVM package first (~112 MB).** A plugin library around 300 KB plus two wrappers can easily compress to under 1 MB because Clang comes from the LLVM package. Match all three version numbers. Each Release lists the download size.

Builds official LLVM/Clang tools and an OLLVM pass for arm64 Android (API 28+). Shipped executables target **Android bionic** and dynamically use `/system/bin/linker64`; the packages are not renamed static Linux binaries and do not require PRoot to launch.

| kind | Upstream | Release tag | Intended install directory |
|---|---|---|---|
| `llvm` | Official `llvmorg-X.Y.Z` source releases from [llvm/llvm-project](https://github.com/llvm/llvm-project) | `llvm-X.Y.Z` | `android-sdk/llvm/X.Y.Z` |
| `ollvm` | [eshard/obfuscator-llvm](https://github.com/eshard/obfuscator-llvm), built against the same LLVM version | `ollvm-X.Y.Z` | `android-sdk/ollvm/X.Y.Z`, with matching `llvm` installed |

Versions follow upstream `X.Y.Z`. Starting at LLVM 9, each major contributes its latest stable patch. Previously published patches stay available and remain eligible for matching plugin updates. The LLVM 8.0.1 host build in WSL failed because MicrosoftDemangleNodes.h relied on missing transitive standard declarations in the modern C++11 environment. The skip record is retained. See [index.json](index.json) for available packages.

## Included tools

LLVM 17 and later are checked against Homu's `llvm-custom` r30 list of 62 user-visible `bin/` tools, plus LLVM `opt`. Upstream added `llvm-bolt-binary-analysis` in LLVM 20, so LLVM 17–19 list that historical omission in package metadata; other tools are checked against each release. Earlier LLVM releases provide the Clang driver, `clangd`, `clang-format`, `clang-tidy`, LLD, and the LLVM utilities available in that upstream version. Tools and helper paths absent from or unbuildable in a historical release are listed in `source.omittedTools` and `source.omittedPaths` in `aide-package.json`. Each archive includes the LLVM license, the NDK notice, and source/build metadata; the OLLVM archive adds the complete UIUC/NCSA license for its plugin.

Homu comparison input was downloaded and inspected: `HomuHomu833/llvm-custom` release `llvm-r30`, asset
`bolt+clang+clang-tools-extra+lld+polly-r30-aarch64-linux-android.tar.xz`, SHA-256
`3b076704649a2cd590f12f9b613aad30dd88401007af9a4f1f03658d0b34c42e`, 160,371,240 bytes. The SHA-256 matches the AIDE+ catalog. This is the AIDE+ LLVM r30 · Clang 21 package. It has 387 tar entries including directory entries and four top-level directories: `bin/`, `lib/`, `libexec/`, and `share/`.

Homu's `bin/` has 62 entries: `analyze-build`, `clang`, `clang-21`, `clang-check`, `clang-cl`, `clang-cpp`, `clang-format`, `clang-scan-deps`, `clang-tidy`, `clang++`, `clangd`, `dsymutil`, `git-clang-format`, `intercept-build`, `ld`, `ld.lld`, `ld64.lld`, `lld`, `lld-link`, `llvm-addr2line`, `llvm-ar`, `llvm-as`, `llvm-bolt`, `llvm-bolt-binary-analysis`, `llvm-bolt-heatmap`, `llvm-boltdiff`, `llvm-cfi-verify`, `llvm-config`, `llvm-cov`, `llvm-cxxfilt`, `llvm-dis`, `llvm-dlltool`, `llvm-dwarfdump`, `llvm-dwp`, `llvm-ifs`, `llvm-lib`, `llvm-link`, `llvm-lipo`, `llvm-ml`, `llvm-modextract`, `llvm-nm`, `llvm-objcopy`, `llvm-objdump`, `llvm-profdata`, `llvm-ranlib`, `llvm-rc`, `llvm-readelf`, `llvm-readobj`, `llvm-size`, `llvm-strings`, `llvm-strip`, `llvm-symbolizer`, `llvm-windres`, `merge-fdata`, `perf2bolt`, `run-clang-tidy`, `sancov`, `sanstats`, `scan-build`, `scan-build-py`, `scan-view`, and `wasm-ld`. LLVM 17+ is checked against each upstream release's available commands; LLVM 17–19 omit `llvm-bolt-binary-analysis`, which entered upstream in LLVM 20. Missing upstream tools are recorded in package metadata. The Clang alias uses the upstream major version, and `opt` is added for pass use.

Homu's `lib/` contains Clang builtin headers under `lib/clang/21/include/` plus the `libear` and `libscanbuild` Python helpers. The six `libexec/` analyzer helpers are also retained. `share/` contains clang-format/tidy scripts, scan-build and scan-view assets, and man pages. The new package keeps equivalent upstream runtime resources under `lib/clang/23/include`, `libexec/`, and `share/`, and adds dynamic `libLLVM`, per-component license files, `aide-package.json`, and `NOTICE-ANDROID.txt`; build-tree-only LLVM headers and `lib/cmake` files are deliberately stripped from the runtime archive. The main runtime difference is that Homu tools are static while these packages must be dynamic bionic PIE; the OLLVM plugin is a separate `ollvm` package.

## OLLVM choice

LLVM 19–23 use EShard `main`. LLVM 9–18 use `fix-build-llvm-15-16` with the string pass, registration, arm64 support and block split fix from `main`. Both branches have the same verified UIUC/NCSA license. See the [branch evaluation](docs/ollvm-evaluation.md) for the evidence and compatibility limits. New majors require upstream confirmation. Each plugin records the branches, full commits and checksums in `aide-package.json` and the Release notes.

`bin/clang-ollvm` and `bin/clang++-ollvm` load `lib/libLLVMObfuscator.so` and invoke the corresponding driver under `android-sdk/llvm/X.Y.Z/bin/`. A plugin-only rebuild downloads the published LLVM package, checks the package and source digests, links against that shared library and tests the same archive. The NDK supplies the target sysroot and startup objects.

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
- LLVM 8.0.1 uses the legacy signed component layout; the `llvm`, `cfe`, `clang-tools-extra`, `lld`, and `polly` component signatures are verified before assembly. LLVM 9.0.1 and 10.0.1 lack the `.src` suffix. The 9.0.1 asset is named `llvm-project-9.0.1.tar.xz` and has root `llvm-project-9.0.1`. The historical LLVM Release Key is accepted only for signatures created within that key's validity period; current releases still require the normal signer allowlist.
- Android NDK r28c is only a build dependency and is not shipped. The download size, SHA-1 published by Google's official `repository2-3.xml`, and `Pkg.Revision` in `source.properties` are checked.
- The NDK's Android arm64 `compiler-rt` builtins are copied into `lib/clang/<version>/lib/linux` so the standalone Clang driver can link Android programs. The NDK remains a separate CMake toolchain dependency for its sysroot and startup objects. Pass `--rtlib=compiler-rt` when directly linking with older Clang versions to avoid the removed NDK `libgcc`; new builds and OLLVM wrappers select compiler-rt. Its NOTICE is included in the archive.
- Native Linux `llvm-tblgen` and `clang-tblgen` are built first and passed to the Android cross build, where target binaries cannot run during compilation.
- To generate readable bitcode for the string pass, LLVM 9–18 use the verified NDK r21e Linux clang and 19+ use r28c. The plugin itself is built with r28c for Android arm64. For the 20.1.8 signature, GPG merges the historical signer's renewal into the existing official keyring and checks the signature time against the renewed validity period.
- Native arm64 Termux/bionic smoke tests compare plain IR with `clang-ollvm` IR with all four passes enabled. The branch count must increase, the plaintext literal must disappear and global constructors must appear. The test also compiles, links and runs the program, checking output and exit status.

- Before publication, each ELF is checked for AArch64, dynamic PIE, `/system/bin/linker64`, and dependencies limited to bionic system libraries or libraries in the archive. Imported symbols must exist in the NDK API 28 stubs or package libraries. `libc++_shared.so` is rejected; the C++ runtime is static.
- Each `.tar.xz` has one top-level directory, sorted paths, fixed uid/gid, modes, and mtime. SHA-256, asset size, and expanded size are written to `index.json`; each asset is limited to 2 GiB.
- Third-party GitHub Actions are pinned to commit SHAs. Workflow permissions default to empty; only publication, index and outcome jobs get `contents: write`. Only the issue sync job gets `issues: write`. Build jobs have upstream read access only.

## `index.json`

The root [`index.json`](index.json) is regenerated from all public Releases in this repository:

```text
https://raw.githubusercontent.com/AndroidIDE-CN/AIDE-Plus-LLVM/main/index.json
```

LLVM entries use `kind: llvm`, the upstream version, and `archiveRoot: llvm-X.Y.Z`. OLLVM entries use `kind: ollvm` and `archiveRoot: ollvm-X.Y.Z`. Entries include the asset URL and SHA-256, download and expanded sizes, minimum API, source, and packager commit/date. If an index push races another main commit, the updater fast-forwards to current main, regenerates, and retries.

Every entry requires `companions: []`. Every plugin requires a matching LLVM entry. CI, generation and the pre-push check enforce repository identity, package and version syntax, required and forbidden fields, types, sizes, API, HTTPS provenance, digests, download URLs, build metadata and uniqueness.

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

## Updates and recovery

[release.yml](.github/workflows/release.yml) scans every page of official public LLVM Releases when run manually (there is no schedule), excludes prereleases and sorts by numeric version, newest first. A batch selects up to two versions by default with parallelism two; `limit` allows up to four. A missing compiler is published independently; the user must run the workflow again manually to publish its plugin. Manual runs rebuild existing plugin tags when any contributing branch has changed. A new major inherits the current LLVM recipe. Its plugin waits for an `upgrade: (llvm N)` subject among the last 100 commits on `main` or a reviewed `confirmed_major` update. A waiting record and issue track unsupported majors.

Check [Actions](../../actions/workflows/release.yml), [failure records](packager/failed.json) and [build-failure issues](../../issues?q=label%3Abuild-failure). When the workflow is run manually, eligible failed packages are retried after a cooldown of at least 24 hours. Three failed attempts put a package on hold. One issue per version tracks unresolved holds and waiting states. Publication clears the matching record and closes the issue once all records are resolved. Permanent skips require a reason in `packager/initial-versions.json`. Explicit version selection bypasses cooldown and holds. Use `rebuild=true` to replace published assets.

Each manual Actions run excludes versions already owned by another active release run. If another run has not produced its version matrix yet, this scan defers to a later manual run. Wait for or cancel the original run before a manual retry. The planning job uses `actions: read` for this query; local `plan --exclude-active` applies the same check.

```sh
gh workflow run release.yml --ref main -f kind=llvm -f version=14.0.6
gh workflow run release.yml --ref main -f kind=ollvm -f version=23.1.7 -f rebuild=true
gh run list --workflow release.yml
```

Record unsupported OLLVM majors and sync issues without creating a build matrix:

```sh
gh workflow run release.yml --ref main -f kind=all -f wait_only=true
```

When an LLVM build and ELF verification succeeded but a smoke script prevented publication, explicitly reuse its artifacts after fixing the script:

```sh
gh workflow run release.yml --ref main -f kind=llvm -f version=10.0.1 -f artifact_run=49565587950 -f rebuild=true
```

`artifact_run` requires one explicit LLVM version and a completed manual Release run on this repository's `main`, with successful package and ELF jobs and unexpired artifacts (retained for seven days). Recovery checks digests and reruns the current ELF, native arm64 bionic smoke and publication gates while preserving the original build commit. Add `rebuild=true` if the package was already published. No workflow dispatches another batch; run the matching OLLVM workflow manually after publishing LLVM.

Packaging scripts use the MIT license. Each archive carries the upstream licenses, source commit, source URLs, and build notes.
