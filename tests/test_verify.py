import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from packager import verify
from packager.build import _exclude_ssaf_example, _use_builtin_polly
from packager.upstream import CONFIG


class VerifyTests(unittest.TestCase):
    def test_historical_omission_cannot_hide_required_compiler_or_modern_tool(self):
        omissions = {'omittedTools': ['llvm-bolt-binary-analysis', 'clang', 'opt']}
        self.assertIn('llvm-bolt-binary-analysis', verify._required_llvm_tools('19.1.7', {}))
        self.assertNotIn('llvm-bolt-binary-analysis', verify._required_llvm_tools('19.1.7', omissions))
        self.assertIn('clang', verify._required_llvm_tools('19.1.7', omissions))
        self.assertIn('opt', verify._required_llvm_tools('19.1.7', omissions))
        self.assertIn('llvm-bolt-binary-analysis', verify._required_llvm_tools('20.1.8', omissions))

    def test_polly_module_is_optional_only_for_android_with_builtin_polly(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self.assertFalse(_use_builtin_polly(root))
            path = root / 'polly/lib/CMakeLists.txt'
            path.parent.mkdir(parents=True)
            path.write_text('add_llvm_pass_plugin(Polly)\nif (WIN32 OR CYGWIN OR NOT LLVM_ENABLE_PIC)\n'
                            'add_custom_target(LLVMPolly)\nelse()\nadd_polly_loadable_module(LLVMPolly)\nendif()')
            exports = root / 'polly/cmake/CMakeLists.txt'
            exports.parent.mkdir()
            exports.write_text('if (NOT (WIN32 OR CYGWIN) AND LLVM_ENABLE_PIC)\n'
                               'list(APPEND POLLY_CONFIG_EXPORTED_TARGETS LLVMPolly)\nendif()')
            for _ in range(2):
                self.assertTrue(_use_builtin_polly(root))
                self.assertIn('add_llvm_pass_plugin(Polly)', path.read_text())
                self.assertEqual(path.read_text().count('ANDROID AND LLVM_POLLY_LINK_INTO_TOOLS'), 1)
                self.assertEqual(exports.read_text().count('ANDROID AND LLVM_POLLY_LINK_INTO_TOOLS'), 1)

    def test_ssaf_example_only_excluded_from_default_build(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            self.assertFalse(_exclude_ssaf_example(source))
            path = source / 'clang/lib/ScalableStaticAnalysis/Plugins/CMakeLists.txt'
            path.parent.mkdir(parents=True)
            original = 'if(CLANG_PLUGIN_SUPPORT)\n  add_subdirectory(ExamplePlugin)\nendif()\nadd_subdirectory(Core)\n'
            path.write_text(original, 'utf-8')
            for _ in range(2):
                self.assertTrue(_exclude_ssaf_example(source))
                self.assertEqual(path.read_text('utf-8'), original.replace('ExamplePlugin)', 'ExamplePlugin EXCLUDE_FROM_ALL)'))

    def test_executable_mode_shared_library_is_not_misclassified_as_pie(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            package = base / "ollvm-23.1.7"
            library = package / "lib/libLLVMObfuscator.so"
            library.parent.mkdir(parents=True)
            library.write_bytes(b"\x7fELF" + b"\0" * 64)
            library.chmod(0o755)
            (package / "aide-package.json").write_text(json.dumps({
                "kind": "ollvm", "version": "23.1.7", "minApi": 28,
            }), encoding="utf-8")

            ndk = base / "ndk"
            readelf = ndk / "toolchains/llvm/prebuilt/linux-x86_64/bin/llvm-readelf"
            readelf.parent.mkdir(parents=True)
            readelf.touch()
            api_dir = ndk / "toolchains/llvm/prebuilt/linux-x86_64/sysroot/usr/lib/aarch64-linux-android/28"
            api_dir.mkdir(parents=True)
            for name in CONFIG["system_libraries"]:
                (api_dir / name).touch()

            def fake_readelf(_tool, *args):
                if args[0] == "-h":
                    return "Class: ELF64\nMachine: AArch64\nType: DYN (Shared object file)\n"
                if args[0] == "-l":
                    return "Program Headers:\n"
                if args[0] == "-d":
                    return "0x0000000000000001 (NEEDED) Shared library: [libc.so]\n"
                if args[0] == "--dyn-syms":
                    return "Symbol table '.dynsym' contains 0 entries:\n"
                raise AssertionError(args)

            (package / 'bin').mkdir(exist_ok=True)
            for name in ('clang-ollvm', 'clang++-ollvm'):
                wrapper = package / 'bin' / name
                wrapper.write_bytes(b'#!/system/bin/sh\n')
                wrapper.chmod(0o755)
            with patch('packager.plugin.verify_license'), patch.object(verify, "_readelf", side_effect=fake_readelf):
                result = verify.verify_package(package, ndk, "ollvm", "23.1.7")
            self.assertEqual(result["result"], "passed")
            self.assertEqual(result["elf_count"], 1)

    def test_import_versions_are_not_discarded(self):
        table = '''
  1: 00000 0 FUNC GLOBAL DEFAULT UND puts@LIBC (2)
  2: 00000 0 FUNC WEAK DEFAULT UND optional
  3: 00001 0 FUNC GLOBAL DEFAULT 12 puts@@LIBC
'''
        with patch.object(verify, '_readelf', return_value=table):
            self.assertEqual(verify._symbols(None, None, undefined=True), {'puts@LIBC'})
            self.assertEqual(verify._symbols(None, None, undefined=False), {'puts', 'puts@LIBC'})


if __name__ == "__main__":
    unittest.main()
