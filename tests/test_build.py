import tempfile
import unittest
from pathlib import Path

from unittest.mock import patch
from packager.build import _prepare_ollvm_source, _build_plugin_headers, _compat_headers, _cmake_configure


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
            self.assertFalse(any('polly' in next(x for x in cmd if x.startswith('-DLLVM_ENABLE_PROJECTS='))
                                 for cmd in configured[:1]))
            self.assertIn('polly', next(x for x in configured[1] if x.startswith('-DLLVM_ENABLE_PROJECTS=')))

    def test_signals_header_without_standard_declarations(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            header = source / 'llvm/include/llvm/Support/Signals.h'
            header.parent.mkdir(parents=True)
            header.write_text('void CleanupOnSignal(uintptr_t);')
            self.assertEqual(_compat_headers(source).strip(), '-include cstdint')
            header.write_text('#include <cstdint>\nvoid CleanupOnSignal(uintptr_t);')
            self.assertEqual(_compat_headers(source), '')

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
