import tempfile
import unittest
from pathlib import Path

from packager.build import _prepare_ollvm_source


class OllvmBuildIntegrationTests(unittest.TestCase):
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
