# AIDE-Plus-LLVM

[English](README.md)

为 AIDE+ 在 arm64 Android（API 28 及以上）上提供官方 LLVM / Clang 工具链和 OLLVM 混淆 pass。包内程序面向 **Android bionic** 编译，
动态链接 `/system/bin/linker64`；不把第三方静态 LLVM 二进制改名后直接交给用户，也不要求用 PRoot 才能运行。

| kind | 上游 | Release 标签 | 安装目录（计划接入路径） |
|---|---|---|---|
| `llvm` | [llvm/llvm-project](https://github.com/llvm/llvm-project) 官方 `llvmorg-X.Y.Z` 源码发布 | `llvm-X.Y.Z` | `android-sdk/llvm/X.Y.Z` |
| `ollvm` | [eshard/obfuscator-llvm](https://github.com/eshard/obfuscator-llvm)，基于相同版本 LLVM | `ollvm-X.Y.Z` | `android-sdk/ollvm/X.Y.Z`，需要同版本的 `llvm` |

`X.Y.Z` 是上游 LLVM 版本，不加本仓库修订号。LLVM 官方 2026-12-14 的最新正式版为 **23.1.7**。首批跟进 AIDE+ 现有 Clang 8、9、11、12、14、17、18、19、21 的每个大版本最新补丁版，再加 LLVM 22 与 23。LLVM 8.0.1 已在 WSL 现代 C++11 工具链中实际验证失败（旧版 Microsoft demangler 依赖已移除的传递头文件），因此自动回填记录原因并跳过；LLVM 9、11、12 等仍按实际 Actions 结果决定。

## 包内工具

LLVM 17 及更新版本要求与 Homu `llvm-custom` r30 包相同的 62 项用户可见 `bin/` 工具，并额外提供 LLVM `opt`。更早的 LLVM 版本按上游实际组件提供 Clang、`clangd`、`clang-format`、`clang-tidy`、LLD 和可用的 LLVM 工具；版本中不存在或不能构建的工具和辅助路径会写入包内 `aide-package.json` 的 `source.omittedTools` 与 `source.omittedPaths`，不会伪称目录完全一致。每个包附带 LLVM `LICENSE.TXT`、NDK NOTICE、来源与构建描述；OLLVM 包另附插件的 UIUC/NCSA 许可证全文。

Homu 同类包的对照已实际下载并检查：`HomuHomu833/llvm-custom` Release `llvm-r30`，资产
`bolt+clang+clang-tools-extra+lld+polly-r30-aarch64-linux-android.tar.xz`，SHA-256
`3b076704649a2cd590f12f9b613aad30dd88401007af9a4f1f03658d0b34c42e`，160,371,240 字节；与 AIDE+ 目录中 LLVM r30 · Clang 21 对应。压缩包 SHA-256 与 AIDE+ 目录清单相符。归档共 387 个 tar 条目（含目录项），顶层为 `bin/`、`lib/`、`libexec/`、`share/`。

Homu 的 `bin/` 共 62 项：`analyze-build`、`clang`、`clang-21`、`clang-check`、`clang-cl`、`clang-cpp`、`clang-format`、`clang-scan-deps`、`clang-tidy`、`clang++`、`clangd`、`dsymutil`、`git-clang-format`、`intercept-build`、`ld`、`ld.lld`、`ld64.lld`、`lld`、`lld-link`、`llvm-addr2line`、`llvm-ar`、`llvm-as`、`llvm-bolt`、`llvm-bolt-binary-analysis`、`llvm-bolt-heatmap`、`llvm-boltdiff`、`llvm-cfi-verify`、`llvm-config`、`llvm-cov`、`llvm-cxxfilt`、`llvm-dis`、`llvm-dlltool`、`llvm-dwarfdump`、`llvm-dwp`、`llvm-ifs`、`llvm-lib`、`llvm-link`、`llvm-lipo`、`llvm-ml`、`llvm-modextract`、`llvm-nm`、`llvm-objcopy`、`llvm-objdump`、`llvm-profdata`、`llvm-ranlib`、`llvm-rc`、`llvm-readelf`、`llvm-readobj`、`llvm-size`、`llvm-strings`、`llvm-strip`、`llvm-symbolizer`、`llvm-windres`、`merge-fdata`、`perf2bolt`、`run-clang-tidy`、`sancov`、`sanstats`、`scan-build`、`scan-build-py`、`scan-view`、`wasm-ld`。LLVM 17+ 逐一要求这些命令；旧版本将上游缺项记入包清单。Clang 主版本别名随上游版本变化，并额外提供 Homu 未列出的 `opt`。

Homu 的 `lib/` 包含 `lib/clang/21/include/` 的编译器内建头文件及 `libear` / `libscanbuild` Python 辅助模块；`libexec/` 六个分析器辅助程序会保留；`share/` 包含 clang-format/tidy 脚本、scan-build/scan-view 静态资源和 man page。新包保留 `lib/clang/23/include`、`libexec/`、`share/` 中运行所需的上游资源，并额外包含动态 `libLLVM`、各组件许可证、`aide-package.json` 与 `NOTICE-ANDROID.txt`；仅用于构建树的 LLVM 头文件和 `lib/cmake` 会从运行时归档中移除。主要运行差异是 Homu 工具为静态构建，而本仓库要求 bionic 动态 PIE；OLLVM 插件单独作为 `ollvm` 包发布。

## OLLVM 选择

官方 [obfuscator-llvm/obfuscator](https://github.com/obfuscator-llvm/obfuscator) 停留在 LLVM 4.0，不能作为现代 LLVM 包的直接基础。候选分支、pass、构建方式和许可证比较见[评估记录](docs/ollvm-evaluation.md)。本仓库选择 **eshard/obfuscator-llvm**：该分支在 2026 年仍提交 LLVM 23 兼容修复，已有独立 LLVM pass plugin 构建方式，包含控制流平坦化、虚假控制流、指令替换、基本块分割和字符串加密；`LICENSE-OBFUSCATOR.TXT` 明确为 UIUC/NCSA 宽松许可证，可随 LLVM 的 Apache-2.0 WITH LLVM-exception 组件一并分发。它没有正式 Release，因此包版本跟随匹配的 LLVM 版本，标签为 `ollvm-X.Y.Z`。

OLLVM 当前要求 LLVM 23 或更新版本，首发只为上游最新稳定 LLVM 构建；每日任务比较 EShard 当前 commit 与该版本已发布 manifest，只有插件来源变化时才重打相同标签。OLLVM 包只放插件和 `clang-ollvm` / `clang++-ollvm` 包装器；不重复打包整套 Clang。包装器调用同版本 `android-sdk/llvm/X.Y.Z/bin/clang`，因此安装前需有同版本 LLVM 包。构建时只对上游插件 CMake 增加 `LLVM` 共享库链接和安装规则，并为插件设置相对 SDK 的 RUNPATH；pass 实现未改动。Android NDK 仍负责目标 sysroot、Android ABI 与 API。EShard 字符串 pass 在构建期会生成目标架构 IR 头文件，打包器使用已核验的 NDK Linux 宿主 `clang` 完成该生成步骤，避免在 Ubuntu runner 上执行 Android 目标 ELF。

## 用 NDK / CMake

普通 Clang 使用 NDK 提供的 Android CMake toolchain：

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

选择 OLLVM 包装器即可启用 pass：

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

混淆会增加编译时间和运行期开销；应按项目需要选择 pass，并先验证目标代码。uProot、PRoot 和 Android linker64 都能启动动态 bionic 程序；每个工具会在 arm64 Termux/bionic 环境中验证 `--version` 和实际编译、链接、执行。

## 来源与校验

- LLVM 输入是 GitHub 上游发布页中的 `llvm-project-X.Y.Z.src.tar.xz`，必须与官方发布记录的 SHA-256 相同；上游提供 `.sig` 时还用 LLVM Release Keys 验证 GPG 签名，并限制签名密钥的完整指纹。源标签与发布页、签名者、校验值写入包内 `aide-package.json` 和 Release 说明。
- LLVM 8.0.1 是旧式分组件发布，打包前分别验证 `llvm`、`cfe`、`clang-tools-extra`、`lld`、`polly` 的 `.sig` 后再组合；LLVM 9.0.1 官方整包名为 `llvm-project-9.0.1.tar.xz`，归档根目录为 `llvm-project-9.0.1`。用于它们的 LLVM Release Key 历史密钥只在其签名创建时间落于该密钥有效期内时接受，当前正式版的密钥仍要求在常规允许列表中。
- Android NDK r28c 只作为构建工具，不放入成品。下载大小、官方 `repository2-3.xml` SHA-1 和 `source.properties` 中的 `Pkg.Revision` 都会核验。
- Android arm64 的 `compiler-rt` builtins 从该 NDK 携带到 `lib/clang/<主版本>/lib/linux`，让独立 Clang 驱动能完成 Android 链接；完整 NDK 仍由 AIDE+ 配置的 CMake toolchain 提供 sysroot 和启动对象。NDK NOTICE 随包保留。
- Android 目标 LLVM 交叉编译前会用 Linux 宿主构建原生 `llvm-tblgen` 与 `clang-tblgen`，再将这两个宿主程序传给 Android 目标构建。
- OLLVM 构建期的字符串 IR 生成同样使用已核验的 NDK Linux 宿主 `clang`；最终插件仍是 Android arm64 共享库，未修改上游 pass 实现。
- OLLVM 目前没有正式二进制 Release：构建以 GitHub `main` 当前完整 commit SHA 下载源码，记录源码包 SHA-256 与 commit；同一 LLVM 版本上游插件 commit 变化时，计划器发现来源变化后可重打该版本。
- 发布前逐个检查 ELF 为 AArch64、动态 PIE、解释器 `/system/bin/linker64`；`DT_NEEDED` 仅允许系统 bionic 库或包内库，且导入符号必须存在于 NDK API 28 stub 或本包库。拒绝 `libc++_shared.so`，C++ 运行库静态链接。
- `.tar.xz` 只有一个顶层目录；路径排序、uid/gid、权限和 mtime 固定。SHA-256、资产大小与展开大小进入 `index.json`，单个资产限制为 2 GiB。
- GitHub Actions 第三方 action 固定到 commit SHA；默认权限为空，只有发布与索引 job 可写 Release / `main`。构建 job 只读上游，不接收发布写权限。

## `index.json`

仓库根目录的 [`index.json`](index.json) 由脚本从本仓库全部公开 Release 重新生成：

```text
https://raw.githubusercontent.com/AndroidIDE-CN/AIDE-Plus-LLVM/main/index.json
```

LLVM 条目使用 `kind: llvm`、上游版本号和 `archiveRoot: llvm-X.Y.Z`；OLLVM 使用 `kind: ollvm` 与 `archiveRoot: ollvm-X.Y.Z`。条目包含下载 URL、SHA-256、资产大小、API 下限、展开大小、上游来源与构建 commit/date。更新 push 遇到 main 并发提交时，会快进拉取最新 main、重新生成索引后再推送。

**AIDE+ 当前代码尚不兼容这些新条目。** 当前 `ToolchainPackage` 只接受 LLVM 的 `rNN` 版本名，kind 列表也没有 `ollvm`。接入时需将 LLVM 版本校验扩展为上游语义版本、增加独立 OLLVM kind 与目录/安装处理、让 OLLVM 包依赖并匹配同版本 LLVM，并更新工具链目录和相关测试。主仓库在本任务中保持只读。

## 本地构建与验证

需要 Linux、Python 3.10+、CMake、Ninja、GPG、tar 和 NDK r28c 官方 Linux 包。Windows 工作区可在 WSL Ubuntu 中执行：

```sh
python3 -m unittest discover -s tests -v
python3 -m packager plan --kind all --version 23.1.7
python3 -m packager build --version 23.1.7 --out out --work .work
python3 -m packager verify --version 23.1.7 --out out --work .work
# arm64 Linux + Docker + termux/termux-docker
python3 -m packager smoke --out out --work .work-smoke
```

`release.yml` 首先手动发布单个版本；LLVM 23.1.7 与匹配的 OLLVM 23.1.7 已完成 ELF 检查、bionic 冒烟、Release 与索引验收，因此已开启每日 UTC 03:23 的上游检查。自动批次每次最多两个 LLVM 版本。一次失败会在相同打包提交上被 planner 识别并暂缓自动重试；修复提交后重新尝试，或手动指定 `version` 重跑。旧版本确实不能编译时，依据实际 Actions 日志记录原因后跳过。

仓库打包脚本采用 MIT 许可证。LLVM 与 OLLVM 上游许可全文、源码 commit、来源链接与改动说明随各自包一起提供。
