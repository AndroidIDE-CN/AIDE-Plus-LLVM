import io
import stat
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

from packager.archive import ArchiveError, create_tar_xz, extract_ndk, extract_source
from packager.verify import VerifyError, verify_archive


class ArchiveTests(unittest.TestCase):
    def test_tar_xz_is_deterministic_and_has_one_root(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "stage" / "llvm-23.1.7"
            (root / "bin").mkdir(parents=True)
            executable = root / "bin" / "clang"
            executable.write_bytes(b"test compiler\n")
            executable.chmod(0o755)
            (root / "LICENSE.TXT").write_text("license\n", encoding="utf-8")
            first = create_tar_xz(root, "llvm-23.1.7", base / "one.tar.xz", 1700000000)
            second = create_tar_xz(root, "llvm-23.1.7", base / "two.tar.xz", 1700000000)
            self.assertEqual(first["sha256"], second["sha256"])
            self.assertEqual(verify_archive(base / "one.tar.xz", "llvm-23.1.7")["expanded_size"], 22)

    def test_package_verification_accepts_safe_parent_relative_symlinks(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "stage/llvm-23.1.7"
            (root / "bin").mkdir(parents=True)
            (root / "lib").mkdir()
            (root / "lib/tool").write_text("tool", encoding="utf-8")
            (root / "bin/tool").symlink_to("../lib/tool")
            archive = base / "llvm.tar.xz"
            create_tar_xz(root, "llvm-23.1.7", archive, 1700000000)
            self.assertEqual(verify_archive(archive, "llvm-23.1.7")["archive_root"], "llvm-23.1.7")

    def test_extract_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            archive = base / "bad.tar.xz"
            with tarfile.open(archive, "w:xz") as output:
                member = tarfile.TarInfo("../escape")
                member.size = 1
                output.addfile(member, io.BytesIO(b"x"))
            with self.assertRaises(ArchiveError):
                extract_source(archive, base / "extract", "llvm-project-1.src")

    def test_ndk_extraction_preserves_internal_symlinks_and_rejects_escape(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            archive = base / "ndk.zip"
            with zipfile.ZipFile(archive, "w") as output:
                output.writestr("android-ndk-r28c/lib/tool", b"tool")
                link = zipfile.ZipInfo("android-ndk-r28c/bin/tool")
                link.create_system = 3
                link.external_attr = (stat.S_IFLNK | 0o777) << 16
                output.writestr(link, "../lib/tool")
            root = extract_ndk(archive, base / "unpacked", "android-ndk-r28c")
            self.assertTrue((root / "bin/tool").is_symlink())
            self.assertEqual((root / "bin/tool").read_bytes(), b"tool")

            unsafe = base / "unsafe.zip"
            with zipfile.ZipFile(unsafe, "w") as output:
                link = zipfile.ZipInfo("android-ndk-r28c/bin/tool")
                link.create_system = 3
                link.external_attr = (stat.S_IFLNK | 0o777) << 16
                output.writestr(link, "../../../outside")
            with self.assertRaisesRegex(ArchiveError, "escapes root"):
                extract_ndk(unsafe, base / "unsafe", "android-ndk-r28c")

    def test_verify_rejects_wrong_root(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "llvm-1.0.0"
            root.mkdir()
            (root / "file").write_text("x", encoding="utf-8")
            archive = base / "package.tar.xz"
            create_tar_xz(root, "llvm-1.0.0", archive, 1700000000)
            with self.assertRaises(VerifyError):
                verify_archive(archive, "ollvm-1.0.0")


if __name__ == "__main__":
    unittest.main()
