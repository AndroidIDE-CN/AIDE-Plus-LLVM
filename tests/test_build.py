import tempfile
import unittest
from pathlib import Path

from unittest.mock import patch
from packager.build import (_prepare_ollvm_source, _build_plugin_headers, _compat_headers,
                            _cmake_configure, _use_builtin_polly, _patch_legacy_signals_header,
                            _patch_legacy_clang_shared_library, _install_llvm_tools)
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
