# OLLVM pass package

`ollvm-X.Y.Z` is the EShard LLVM pass plugin built against the matching official LLVM `X.Y.Z` release. This branch currently supports LLVM 23 and later; the scheduled planner packages OLLVM for the latest stable LLVM release. Install both archives:

- LLVM compiler: `android-sdk/llvm/X.Y.Z/`
- OLLVM plugin/wrappers: `android-sdk/ollvm/X.Y.Z/`

The package has `bin/clang-ollvm` and `bin/clang++-ollvm` wrappers. They load `lib/libLLVMObfuscator.so` and call the matching LLVM Clang in `../llvm/X.Y.Z/`. The pass library uses a relative RUNPATH to the matching LLVM shared library. Do not mix plugin and compiler versions.

For an Android CMake project:

```sh
SDK="$HOME/android-sdk"
NDK="$SDK/ndk/29.0.14206865"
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

The NDK supplies headers, startup objects, and the target sysroot. OLLVM supplies the matching compiler pass. The package is a dynamic bionic PIE toolchain component and uses the Android linker64; it does not bundle an NDK or a static C++ runtime library. Use the static C++ runtime for Android targets, or package `libc++_shared.so` with the application when its build configuration explicitly selects the shared runtime.

Passes supported by the selected branch:

- `flattening`: control-flow flattening
- `bogus`: bogus control flow
- `substitution`: instruction substitution
- `split-basic-blocks`: basic-block splitting
- `string-encryption`: string encryption

Obfuscation can increase compile time and runtime cost, and can break some code patterns. Start with selected modules/functions, then test the produced Android binaries. See `README-ANDROID.txt` inside the package for the exact plugin commit and source digest.
