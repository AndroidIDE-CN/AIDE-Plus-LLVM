# AIDE-Plus-LLVM

[English](README.md)

**OLLVM 23.1.8 是 LLVM 23.1.8 的混淆插件，需要先安装同版本 LLVM 包（约 112 MB）。** 插件库约 300 KB，包装器复用已安装的 Clang，因此压缩包不到 1 MB 很正常。其他版本也必须逐位匹配，下载大小见各自 Release。

为 AIDE+ 在 arm64 Android（API 28 及以上）上提供官方 LLVM / Clang 工具链和 OLLVM 混淆 pass。包内程序面向 **Android bionic** 编译，
动态链接 `/system/bin/linker64`；不把第三方静态 LLVM 二进制改名后直接交给用户，也不要求用 PRoot 才能运行。

| kind | 上游 | Release 标签 | 安装目录（计划接入路径） |
|---|---|---|---|
| `llvm` | [llvm/llvm-project](https://github.com/llvm/llvm-project) 官方 `llvmorg-X.Y.Z` 源码发布 | `llvm-X.Y.Z` | `android-sdk/llvm/X.Y.Z` |
| `ollvm` | [eshard/obfuscator-llvm](https://github.com/eshard/obfuscator-llvm)，基于相同版本 LLVM | `ollvm-X.Y.Z` | `android-sdk/ollvm/X.Y.Z`，需要同版本的 `llvm` |

版本号沿用上游 `X.Y.Z`。从 LLVM 9 开始，每个大版本选择最新的正式补丁版。已发布的旧补丁版保留，所有已发布的 LLVM 都纳入同版本插件检查。LLVM 8.0.1 在 WSL 现代 C++11 宿主上构建时，MicrosoftDemangleNodes.h 缺少原先由其他头文件传递引入的声明，已记录为跳过。发现候选版本不代表已编译通过，实际可用包以 [index.json](index.json) 为准。

## 包内工具

LLVM 17 及更新版本按 Homu `llvm-custom` r30 的工具清单检查 62 项用户可见 `bin/` 工具，并额外提供 LLVM `opt`。LLVM 20 才在上游加入 `llvm-bolt-binary-analysis`，所以 LLVM 17～19 会在包清单中明确列出该历史缺项；其余工具按版本逐项检查。更早版本按上游实际组件提供 Clang、`clangd`、`clang-format`、`clang-tidy`、LLD 和可用的 LLVM 工具；版本中不存在或不能构建的工具和辅助路径会写入包内 `aide-package.json` 的 `source.omittedTools` 与 `source.omittedPaths`，不会伪称目录完全一致。每个包附带 LLVM `LICENSE.TXT`、NDK NOTICE、来源与构建描述；OLLVM 包另附插件的 UIUC/NCSA 许可证全文。

Homu 同类包的对照已实际下载并检查：`HomuHomu833/llvm-custom` Release `llvm-r30`，资产
`bolt+clang+clang-tools-extra+lld+polly-r30-aarch64-linux-android.tar.xz`，SHA-256
`3b076704649a2cd590f12f9b613aad30dd88401007af9a4f1f03658d0b34c42e`，160,371,240 字节；与 AIDE+ 目录中 LLVM r30 · Clang 21 对应。压缩包 SHA-256 与 AIDE+ 目录清单相符。归档共 387 个 tar 条目（含目录项），顶层为 `bin/`、`lib/`、`libexec/`、`share/`。

Homu 的 `bin/` 共 62 项：`analyze-build`、`clang`、`clang-21`、`clang-check`、`clang-cl`、`clang-cpp`、`clang-format`、`clang-scan-deps`、`clang-tidy`、`clang++`、`clangd`、`dsymutil`、`git-clang-format`、`intercept-build`、`ld`、`ld.lld`、`ld64.lld`、`lld`、`lld-link`、`llvm-addr2line`、`llvm-ar`、`llvm-as`、`llvm-bolt`、`llvm-bolt-binary-analysis`、`llvm-bolt-heatmap`、`llvm-boltdiff`、`llvm-cfi-verify`、`llvm-config`、`llvm-cov`、`llvm-cxxfilt`、`llvm-dis`、`llvm-dlltool`、`llvm-dwarfdump`、`llvm-dwp`、`llvm-ifs`、`llvm-lib`、`llvm-link`、`llvm-lipo`、`llvm-ml`、`llvm-modextract`、`llvm-nm`、`llvm-objcopy`、`llvm-objdump`、`llvm-profdata`、`llvm-ranlib`、`llvm-rc`、`llvm-readelf`、`llvm-readobj`、`llvm-size`、`llvm-strings`、`llvm-strip`、`llvm-symbolizer`、`llvm-windres`、`merge-fdata`、`perf2bolt`、`run-clang-tidy`、`sancov`、`sanstats`、`scan-build`、`scan-build-py`、`scan-view`、`wasm-ld`。LLVM 17+ 按上游实际组件逐一检查，17～19 的 `llvm-bolt-binary-analysis` 缺项写入包清单；更早版本也记录上游缺项。Clang 主版本别名随上游版本变化，并额外提供 Homu 未列出的 `opt`。

Homu 的 `lib/` 包含 `lib/clang/21/include/` 的编译器内建头文件及 `libear` / `libscanbuild` Python 辅助模块；`libexec/` 六个分析器辅助程序会保留；`share/` 包含 clang-format/tidy 脚本、scan-build/scan-view 静态资源和 man page。新包保留 `lib/clang/23/include`、`libexec/`、`share/` 中运行所需的上游资源，并额外包含动态 `libLLVM`、各组件许可证、`aide-package.json` 与 `NOTICE-ANDROID.txt`；仅用于构建树的 LLVM 头文件和 `lib/cmake` 会从运行时归档中移除。主要运行差异是 Homu 工具为静态构建，而本仓库要求 bionic 动态 PIE；OLLVM 插件单独作为 `ollvm` 包发布。

## OLLVM 选择

LLVM 19～23 使用 EShard `main`，LLVM 9～18 以 `fix-build-llvm-15-16` 为基础，补入同项目 `main` 的字符串 pass、注册入口、arm64 支持和基本块分割修复。两条分支均核对 UIUC/NCSA 许可证，详见[评估与兼容性记录](docs/ollvm-evaluation.md)。新大版本需要上游支持信号。每个插件的具体分支、完整 commit 和校验值见包内 `aide-package.json` 及 Release 说明。

`bin/clang-ollvm` 和 `bin/clang++-ollvm` 加载 `lib/libLLVMObfuscator.so`，调用 `android-sdk/llvm/X.Y.Z/bin/` 中的同版本编译器。单独重打插件时会下载已发布的 LLVM 包，核对源码和包摘要，用包内共享库链接并执行验证。NDK 提供目标 sysroot 和启动对象。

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
- LLVM 8.0.1 是旧式分组件发布，打包前分别验证 `llvm`、`cfe`、`clang-tools-extra`、`lld`、`polly` 的 `.sig` 后再组合；LLVM 9.0.1 和 10.0.1 均无 `.src` 后缀。9.0.1 官方整包名为 `llvm-project-9.0.1.tar.xz`，归档根目录为 `llvm-project-9.0.1`。用于它们的 LLVM Release Key 历史密钥只在其签名创建时间落于该密钥有效期内时接受，当前正式版的密钥仍要求在常规允许列表中。
- Android NDK r28c 只作为构建工具，不放入成品。下载大小、官方 `repository2-3.xml` SHA-1 和 `source.properties` 中的 `Pkg.Revision` 都会核验。
- Android arm64 的 `compiler-rt` builtins 从该 NDK 携带到 `lib/clang/<版本>/lib/linux`，让独立 Clang 驱动能完成 Android 链接；完整 NDK 仍由 AIDE+ 配置的 CMake toolchain 提供 sysroot 和启动对象。旧版 Clang 直接链接时请指定 `--rtlib=compiler-rt`，避免寻找新版 NDK 已移除的 `libgcc`；新构建配方和 OLLVM 包装器会选择 compiler-rt。NDK NOTICE 随包保留。
- Android 目标 LLVM 交叉编译前会用 Linux 宿主构建原生 `llvm-tblgen` 与 `clang-tblgen`，再将这两个宿主程序传给 Android 目标构建。
- 字符串 pass 嵌入的 bitcode 需要旧版 LLVM 也能读取。9～18 用校验过的 NDK r21e Linux clang 生成，19 起使用 r28c。插件本身仍用 r28c 编译为 Android arm64 共享库。20.1.8 的签名需用同一历史密钥的续期自签名，GPG 仅向官方密钥包已有密钥合并更新，按签名时间核验有效期。
- 原生 arm64 Termux/bionic 冒烟先用普通 clang 编译，再通过 `clang-ollvm` 同时启用上述四项。它检查 IR 分支增加、字符串明文消失和全局构造器出现，并实际链接运行，验证程序输出及退出码。

- 发布前逐个检查 ELF 为 AArch64、动态 PIE、解释器 `/system/bin/linker64`；`DT_NEEDED` 仅允许系统 bionic 库或包内库，且导入符号必须存在于 NDK API 28 stub 或本包库。拒绝 `libc++_shared.so`，C++ 运行库静态链接。
- `.tar.xz` 只有一个顶层目录；路径排序、uid/gid、权限和 mtime 固定。SHA-256、资产大小与展开大小进入 `index.json`，单个资产限制为 2 GiB。
- GitHub Actions 第三方 action 固定到 commit SHA；默认权限为空，发布、索引和失败记录 job 才有 `contents: write`，仅 issue 同步 job 有 `issues: write`。构建 job 只读上游，不接收发布写权限。

## `index.json`

仓库根目录的 [`index.json`](index.json) 由脚本从本仓库全部公开 Release 重新生成：

```text
https://raw.githubusercontent.com/AndroidIDE-CN/AIDE-Plus-LLVM/main/index.json
```

LLVM 条目使用 `kind: llvm`、上游版本号和 `archiveRoot: llvm-X.Y.Z`；OLLVM 使用 `kind: ollvm` 与 `archiveRoot: ollvm-X.Y.Z`。条目包含下载 URL、SHA-256、资产大小、API 下限、展开大小、上游来源与构建 commit/date。更新 push 遇到 main 并发提交时，会快进拉取最新 main、重新生成索引后再推送。

所有条目要求 `companions: []`，插件还必须存在同版本 LLVM 条目。CI、生成器和推送前的独立检查均校验仓库名、包身份、版本、字段类型、禁用字段、大小、API、HTTPS 来源、摘要、下载地址、构建信息和唯一性。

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

## 手动更新与人工重试

[release.yml](.github/workflows/release.yml) 只在手动运行时（不设定时任务）分页读取 LLVM 官方公开 Release，排除预发布版，按数字版本从新到旧选择。默认每批最多 2 个版本，并发 2，可指定 `limit`，上限 4。缺少 LLVM 时先单独发布编译器；之后由用户再次手动运行来补插件。手动运行时，已发布插件的任一来源分支有新 commit 才会重打原标签。新大版本沿用现有 LLVM 配方。插件等待 `main` 最近 100 条提交中的 `upgrade: (llvm N)` 兼容声明，或经审查更新 `confirmed_major`，期间记录“等待上游分支支持”并开 issue。

查看 [Actions](../../actions/workflows/release.yml)、[失败记录](packager/failed.json) 和 [build-failure issues](../../issues?q=label%3Abuild-failure)。手动运行工作流时，符合条件的失败包会在至少 24 小时冷却后重试，累计 3 次失败后转 `hold`。同版本复用一个 issue，发布成功清除对应记录，全部解决后在后续手动运行时自动关闭。永久跳过需要在 `packager/initial-versions.json` 写明原因。手动指定版本可绕过冷却与暂停，已发布的资产需显式指定 `rebuild=true`。

每次运行都会排除其他在途 Release run 中的版本，避免同版本重复构建。若其他 run 尚未产生版本矩阵，本次扫描延后到下一批；手动重试前应先等原 run 结束或取消。仅规划 job 增加 `actions: read` 来查询状态，本地可用 `plan --exclude-active` 执行同样检查。

```sh
gh workflow run release.yml --ref main -f kind=llvm -f version=14.0.6
gh workflow run release.yml --ref main -f kind=ollvm -f version=23.1.7 -f rebuild=true
gh run list --workflow release.yml
```

只记录暂不支持的新 OLLVM 大版本并同步 issue，不生成任何构建矩阵：

```sh
gh workflow run release.yml --ref main -f kind=all -f wait_only=true
```

如果 LLVM 已打包并通过 ELF 检查，只因冒烟脚本问题未发布，修好脚本后可显式复用原 run 的产物，省去重新编译：

```sh
gh workflow run release.yml --ref main -f kind=llvm -f version=10.0.1 -f artifact_run=49565587950 -f rebuild=true
```

`artifact_run` 只用于指定的单个 LLVM 版本，来源必须是本仓库 `main` 的已完成手动 Release run，且对应版本打包和 ELF job 成功、产物尚未过期（保存 7 天）。恢复流程核对摘要，重新执行当前 ELF、原生 arm64 bionic 冒烟和发布门禁，保留产物原有构建 commit。若失败原因已解决但该版本现已发布，再跑时同时指定 `rebuild=true`。没有后续批次自动派发；LLVM 发布后需手动运行同版 OLLVM。

仓库打包脚本采用 MIT 许可证。LLVM 与 OLLVM 上游许可全文、源码 commit、来源链接与改动说明随各自包一起提供。
