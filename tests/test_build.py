import tempfile
import unittest
from pathlib import Path

from unittest.mock import patch
from packager.build import (_prepare_ollvm_source, _build_plugin_headers, _compat_headers,
                            _cmake_configure, _use_builtin_polly, _patch_legacy_signals_header,
                            _patch_legacy_clang_shared_library, _patch_android_llvm_shared_library,
                            _patch_legacy_polly_header, _patch_legacy_hello_plugin, _install_llvm_tools)
from packager.plugin import adapt
from packager.upstream import CONFIG


class OllvmBuildIntegrationTests(unittest.TestCase):
    def test_legacy_polly_is_skipped_and_newer_versions_keep_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source'
            (source / 'llvm').mkdir(parents=True)
            (source / 'polly').mkdir()
            (source / 'clang').mkdir()
            (source / 'clang-tools-extra').mkdir()
            (source / 'lld').mkdir()
            ndk = root / 'ndk'
            (ndk / 'build/cmake').mkdir(parents=True)
            with patch('packager.build._run') as run:
                _cmake_configure(source, root / 'build9', root / 'prefix9', ndk, '9.0.1', 0,
                                 tablegens=None)
                _cmake_configure(source, root / 'build11', root / 'prefix11', ndk, '11.1.0', 0,
                                 tablegens=None)
            configured = [call.args[0] for call in run.call_args_list]
            projects = [next(str(x) for x in cmd if str(x).startswith('-DLLVM_ENABLE_PROJECTS='))
                        for cmd in configured]
            self.assertNotIn('polly', projects[0])
            self.assertIn('polly', projects[1])

    def test_signals_header_without_standard_declarations(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            header = source / 'llvm/include/llvm/Support/Signals.h'
            header.parent.mkdir(parents=True)
            header.write_text('void CleanupOnSignal(uintptr_t);')
            self.assertEqual(_compat_headers(source).strip(), '-include cstdint')
            header.write_text('#include <cstdint>\nvoid CleanupOnSignal(uintptr_t);')
            self.assertEqual(_compat_headers(source), '')
            header.write_text('void CleanupOnSignal(uintptr_t);')
            self.assertTrue(_patch_legacy_signals_header(source))
            self.assertIn('#include <cstdint>', header.read_text())
            self.assertFalse(_patch_legacy_signals_header(source))

    def test_historical_polly_guards_support_llvm_14_cmake_shape(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cmake = root / 'polly/lib/CMakeLists.txt'
            cmake.parent.mkdir(parents=True)
            cmake.write_text('if (WIN32 OR NOT LLVM_ENABLE_PIC)\n  add_custom_target(LLVMPolly)\n'
                             'else()\n  add_polly_loadable_module(LLVMPolly Plugin/Polly.cpp)\nendif()\n')
            exports = root / 'polly/cmake/CMakeLists.txt'
            exports.parent.mkdir(parents=True)
            exports.write_text('if (NOT WIN32 AND LLVM_ENABLE_PIC)\n'
                               '  list(APPEND POLLY_CONFIG_EXPORTED_TARGETS LLVMPolly)\nendif()\n')
            self.assertTrue(_use_builtin_polly(root))
            self.assertIn('OR (ANDROID AND LLVM_POLLY_LINK_INTO_TOOLS)', cmake.read_text())
            self.assertIn('AND NOT (ANDROID AND LLVM_POLLY_LINK_INTO_TOOLS)', exports.read_text())

    def test_llvm_11_polly_uses_msvc_guard(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            cmake = root / 'polly/lib/CMakeLists.txt'
            cmake.parent.mkdir(parents=True)
            cmake.write_text('if (MSVC_IDE OR XCODE)\n  setup_sources()\nendif()\n'
                             'if (MSVC)\n  # Windows dummy\n  add_custom_target(LLVMPolly)\n'
                             'else()\n  add_polly_loadable_module(LLVMPolly Polly.cpp)\nendif()\n')
            exports = root / 'polly/cmake/CMakeLists.txt'
            exports.parent.mkdir(parents=True)
            exports.write_text('if (NOT MSVC)\n  # Windows dummy\n'
                               '  list(APPEND POLLY_CONFIG_EXPORTED_TARGETS LLVMPolly)\nendif()\n')
            self.assertTrue(_use_builtin_polly(root))
            self.assertIn('if (MSVC OR (ANDROID AND LLVM_POLLY_LINK_INTO_TOOLS))', cmake.read_text())
            self.assertIn('if (NOT MSVC AND NOT (ANDROID AND LLVM_POLLY_LINK_INTO_TOOLS))', exports.read_text())

    def test_historical_clang_shared_library_links_llvm_once(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            cmake = source / 'clang/tools/clang-shlib/CMakeLists.txt'
            cmake.parent.mkdir(parents=True)
            cmake.write_text('add_clang_library(clang-cpp SHARED)\n')
            self.assertTrue(_patch_legacy_clang_shared_library(source))
            self.assertIn('target_link_libraries(clang-cpp PRIVATE LLVM)', cmake.read_text())
            self.assertIn('if (LLVM_LINK_LLVM_DYLIB)', cmake.read_text())
            self.assertNotIn('TARGET LLVM', cmake.read_text())
            self.assertFalse(_patch_legacy_clang_shared_library(source))

    def test_absent_historical_bolt_tool_is_recorded_not_required(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            prefix, source = root / 'llvm-18.1.8', root / 'source'
            (prefix / 'bin').mkdir(parents=True)
            (source / 'bolt/tools').mkdir(parents=True)
            for name in CONFIG['required_tools']:
                if name != 'llvm-bolt-binary-analysis':
                    (prefix / 'bin' / name).touch()
            (prefix / 'bin/clang-18').touch()
            for name in CONFIG['required_libexec']:
                path = prefix / 'libexec' / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            for name in CONFIG['required_share']:
                path = prefix / 'share' / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            for name in CONFIG['required_directories']:
                (prefix / name).mkdir(parents=True)
            (prefix / 'lib/clang/18.1.8/include').mkdir(parents=True)
            self.assertEqual(_install_llvm_tools(prefix, source)['tools'], ['llvm-bolt-binary-analysis'])
            (source / 'bolt/tools/binary-analysis/CMakeLists.txt').parent.mkdir(parents=True)
            (source / 'bolt/tools/binary-analysis/CMakeLists.txt').touch()
            with self.assertRaisesRegex(Exception, 'llvm-bolt-binary-analysis'):
                _install_llvm_tools(prefix, source)

    def test_historical_android_llvm_includes_entire_static_archives(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            cmake = source / 'llvm/tools/llvm-shlib/CMakeLists.txt'
            cmake.parent.mkdir(parents=True)
            cmake.write_text('if(("${CMAKE_SYSTEM_NAME}" STREQUAL "Linux") OR (MINGW))\n'
                             '  set(LIB_NAMES -Wl,--whole-archive ${LIB_NAMES} -Wl,--no-whole-archive)\n'
                             'endif()\n')
            self.assertTrue(_patch_android_llvm_shared_library(source))
            self.assertIn('OR ("${CMAKE_SYSTEM_NAME}" STREQUAL "Android")', cmake.read_text())
            self.assertFalse(_patch_android_llvm_shared_library(source))
            modern = 'set(LIB_NAMES -Wl,--whole-archive ${LIB_NAMES} -Wl,--no-whole-archive)\n'
            cmake.write_text(modern)
            self.assertFalse(_patch_android_llvm_shared_library(source))
            self.assertEqual(cmake.read_text(), modern)

    def test_historical_polly_includes_isl_id_declarations_once(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            header = source / 'polly/lib/External/ppcg/print.c'
            header.parent.mkdir(parents=True)
            header.write_text('#include <isl/ast_build.h>\n'
                              'void f() { isl_id_alloc(ctx, name, NULL); }\n')
            self.assertTrue(_patch_legacy_polly_header(source))
            self.assertIn('#include <isl/id.h>', header.read_text())
            self.assertFalse(_patch_legacy_polly_header(source))

    def test_historical_hello_example_module_is_skipped_only_on_android(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            cmake = source / 'llvm/lib/Transforms/Hello/CMakeLists.txt'
            cmake.parent.mkdir(parents=True)
            target = ('add_llvm_library( LLVMHello MODULE BUILDTREE_ONLY\n'
                      '  Hello.cpp\n\n  DEPENDS\n  intrinsics_gen\n  PLUGIN_TOOL\n  opt\n  )')
            cmake.write_text('# example-only target\n' + target + '\n')
            self.assertTrue(_patch_legacy_hello_plugin(source))
            text = cmake.read_text()
            self.assertIn('if (NOT ANDROID)\n' + target + '\nendif()', text)
            self.assertFalse(_patch_legacy_hello_plugin(source))

    def test_historical_lto_map_defers_disassembler_symbols_to_libllvm(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            exports = source / 'llvm/tools/lto/lto.exports'
            exports.parent.mkdir(parents=True)
            symbols = ('lto_get_version\nLLVMCreateDisasm\nLLVMCreateDisasmCPU\n'
                       'LLVMDisasmDispose\nLLVMDisasmInstruction\nLLVMSetDisasmOptions\n'
                       'LLVMCreateDisasmCPUFeatures\n')
            exports.write_text(symbols)
            from packager.build import _patch_legacy_lto_exports
            self.assertTrue(_patch_legacy_lto_exports(source))
            self.assertEqual(exports.read_text(), 'lto_get_version\n')
            self.assertFalse(_patch_legacy_lto_exports(source))

    def test_android_remarks_library_keeps_symbols_listed_only_in_export_map(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            cmake = source / 'llvm/tools/remarks-shlib/CMakeLists.txt'
            cmake.parent.mkdir(parents=True)
            original = ('set(LLVM_LINK_COMPONENTS Remarks)\n'
                        'set(LLVM_EXPORTED_SYMBOL_FILE ${CMAKE_CURRENT_SOURCE_DIR}/Remarks.exports)\n'
                        'add_llvm_library(Remarks SHARED INSTALL_WITH_TOOLCHAIN ${SOURCES})\n')
            cmake.write_text(original)
            from packager.build import _patch_android_remarks_whole_archive
            self.assertTrue(_patch_android_remarks_whole_archive(source))
            patched = cmake.read_text()
            self.assertIn('if (ANDROID)\n  target_link_libraries(Remarks PRIVATE "$<LINK_LIBRARY:WHOLE_ARCHIVE,LLVMRemarks>")\nendif()', patched)
            self.assertFalse(_patch_android_remarks_whole_archive(source))

    def test_legacy_android_bolt_links_private_target_description_libraries(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            cmake = source / 'bolt/tools/driver/CMakeLists.txt'
            cmake.parent.mkdir(parents=True)
            for target in ('X86', 'AArch64'):
                target_cmake = source / f'bolt/lib/Target/{target}/CMakeLists.txt'
                target_cmake.parent.mkdir(parents=True)
                target_cmake.write_text('set(LLVM_LINK_COMPONENTS ' + target + 'Desc)\n')
            cmake.write_text('set(LLVM_LINK_COMPONENTS X86 AArch64)\n'
                             'add_bolt_tool(llvm-bolt llvm-bolt.cpp)\n'
                             'target_link_libraries(llvm-bolt PRIVATE LLVMBOLTProfile)\n'
                             'set(_targets X86Desc AArch64Desc)\n')
            from packager.build import _patch_legacy_android_bolt_target_libraries
            self.assertTrue(_patch_legacy_android_bolt_target_libraries(source))
            patched = cmake.read_text()
            self.assertIn('foreach(_aide_bolt_arch_library LLVMX86Desc LLVMAArch64Desc)', patched)
            self.assertIn('target_link_libraries(llvm-bolt PRIVATE ${_aide_bolt_arch_library})', patched)
            self.assertFalse(_patch_legacy_android_bolt_target_libraries(source))

    def test_llvm_9_plugin_uses_legacy_lower_switch_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, supplement = root / 'source', root / 'main'
            for name in ('source/utils', 'source/split'):
                (root / name).mkdir(parents=True)
            for name in ('Plugin.cpp', 'CMakeLists.txt', 'utils/CryptoUtils.h',
                         'split/SplitBasicBlocks.cpp', 'string/CMakeLists.txt'):
                path = supplement / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('')
            (supplement / 'string/Plugin.cpp').touch()
            plugin = supplement / 'Plugin.cpp'
            plugin.write_text('#include "llvm/Passes/OptimizationLevel.h"\n'
                              'namespace llvm {\n'
                              ' SmallVector<StringRef> passes;\n'
                              ' addPassesFromEnvVar(MPM, EnvVarPrefix + "PIPELINESTART_PASSES");\n')
            flatten = source / 'flattening/Flattening.cpp'
            flatten.parent.mkdir(parents=True)
            flatten.write_text('#include "llvm/IR/PassManager.h"\n'
                               '#include "llvm/Transforms/Utils/LowerSwitch.h"\n'
                               'analysis.intersect(LowerSwitchPass().run(F, AM));\n')
            with patch('packager.plugin.verify_license'):
                adapt(source, 9, supplement)
            adapted_plugin = (source / 'Plugin.cpp').read_text()
            adapted_flatten = flatten.read_text()
            self.assertIn('createLowerSwitchPass()', adapted_flatten)
            self.assertIn('legacy::FunctionPassManager lower(F.getParent());', adapted_flatten)
            self.assertIn('AM.invalidate(F, PreservedAnalyses::none());', adapted_flatten)
            self.assertIn('Utils.h', adapted_flatten)
            self.assertIn('OPTIMIZERLASTEP_PASSES', adapted_plugin)

    def test_public_header_generators_are_discovered(self):
        targets = ('include/llvm/CodeGen/GenVT.inc: CUSTOM_COMMAND\n'
                   'include/llvm/Analysis/TargetLibraryInfo.inc: CUSTOM_COMMAND\n'
                   'tools/clang/foo.inc: CUSTOM_COMMAND\nlib/libLLVM.so: SYMLINK\n')
        with patch('packager.build.subprocess.check_output', return_value=targets), patch('packager.build._run') as run:
            _build_plugin_headers(Path('build'), {})
        command = run.call_args.args[0]
        self.assertIn('include/llvm/CodeGen/GenVT.inc', command)
        self.assertIn('include/llvm/Analysis/TargetLibraryInfo.inc', command)
        self.assertNotIn('tools/clang/foo.inc', command)

    def test_string_ir_generator_uses_verified_ndk_host_clang(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            ndk = root / "ndk"
            (source / "string").mkdir(parents=True)
            (source / "CMakeLists.txt").write_text(
                "cmake_minimum_required(VERSION 3.13)\n"
                "add_library(LLVMObfuscator SHARED Plugin.cpp)\n", "utf-8")
            (source / "string/CMakeLists.txt").write_text(
                'set(CLANG "${LLVM_TOOLS_BINARY_DIR}/clang")\n', "utf-8")
            host_clang = ndk / "toolchains/llvm/prebuilt/linux-x86_64/bin/clang"
            sysroot = ndk / "toolchains/llvm/prebuilt/linux-x86_64/sysroot"
            host_clang.parent.mkdir(parents=True)
            host_clang.write_text("host clang", "utf-8")
            sysroot.mkdir(parents=True)

            _prepare_ollvm_source(source, ndk)

            plugin = (source / "CMakeLists.txt").read_text("utf-8")
            string = (source / "string/CMakeLists.txt").read_text("utf-8")
            expected_host = str(source / ".aide-host-clang")
            self.assertIn("target_link_libraries(LLVMObfuscator PRIVATE LLVM)", plugin)
            self.assertIn("install(TARGETS LLVMObfuscator LIBRARY DESTINATION lib)", plugin)
            self.assertIn(f'set(CLANG "{expected_host}")', string)
            self.assertNotIn("${LLVM_TOOLS_BINARY_DIR}/clang", string)
            wrapper = (source / ".aide-host-clang").read_text("utf-8")
            self.assertIn("--target=aarch64-linux-android28", wrapper)
            self.assertIn(f"--sysroot={sysroot}", wrapper)

            _prepare_ollvm_source(source, ndk)
            self.assertEqual(plugin, (source / "CMakeLists.txt").read_text("utf-8"))
            self.assertEqual(string, (source / "string/CMakeLists.txt").read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()
