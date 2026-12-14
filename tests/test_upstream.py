import unittest
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from packager import upstream


class UpstreamTests(unittest.TestCase):
    def test_rejects_non_semantic_release_version(self):
        with self.assertRaisesRegex(upstream.UpstreamError, "invalid LLVM version"):
            upstream.llvm_release("r30")

    def test_resolves_signed_official_source_release(self):
        release = {
            "draft": False, "prerelease": False, "tag_name": "llvmorg-23.1.7",
            "published_at": "2026-12-02T02:35:09Z", "html_url": "https://github.com/llvm/llvm-project/releases/tag/llvmorg-23.1.7",
            "assets": [
                {"name": "llvm-project-23.1.7.src.tar.xz", "browser_download_url": "https://example/source.tar.xz",
                 "size": 100, "digest": "sha256:" + "a" * 64},
                {"name": "llvm-project-23.1.7.src.tar.xz.sig", "browser_download_url": "https://example/source.sig",
                 "size": 119},
            ],
        }
        with patch.object(upstream, "api", return_value=release):
            result = upstream.llvm_release("23.1.7")
        self.assertEqual(result["tag"], "llvmorg-23.1.7")
        self.assertEqual(result["source_sha256"], "a" * 64)
        self.assertTrue(result["signature_url"].endswith("source.sig"))

    def test_rejects_release_without_checksum_or_signature(self):
        release = {"draft": False, "prerelease": False, "tag_name": "llvmorg-23.1.7", "published_at": "now",
                   "html_url": "https://github.com/llvm/llvm-project/releases/tag/llvmorg-23.1.7",
                   "assets": [{"name": "llvm-project-23.1.7.src.tar.xz", "browser_download_url": "https://example/src",
                               "size": 1}]}
        with patch.object(upstream, "api", return_value=release), \
                self.assertRaisesRegex(upstream.UpstreamError, "neither a published SHA-256 nor a signature"):
            upstream.llvm_release("23.1.7")

    def test_resolves_signed_legacy_layouts(self):
        def release(version, assets):
            return {"draft": False, "prerelease": False, "tag_name": f"llvmorg-{version}",
                    "published_at": "2019-12-19T00:00:00Z", "html_url": "https://example/release",
                    "assets": assets}

        legacy8 = []
        for name in ("llvm-8.0.1.src.tar.xz", "cfe-8.0.1.src.tar.xz", "clang-tools-extra-8.0.1.src.tar.xz",
                     "lld-8.0.1.src.tar.xz", "polly-8.0.1.src.tar.xz"):
            legacy8.extend([{"name": name, "browser_download_url": f"https://example/{name}", "size": 10},
                            {"name": name + ".sig", "browser_download_url": f"https://example/{name}.sig", "size": 5}])
        with patch.object(upstream, "api", return_value=release("8.0.1", legacy8)):
            old8 = upstream.llvm_release("8.0.1", require_source=False)
        self.assertEqual([item[0]["name"] for item in old8["parts"]], [item["name"] for item in legacy8[::2]])
        with patch.object(upstream, "api", return_value=release("8.0.1", legacy8)), \
                self.assertRaisesRegex(upstream.UpstreamError, "component archives"):
            upstream.llvm_release("8.0.1")

        archive_name = "llvm-project-9.0.1.tar.xz"
        assets = [{"name": archive_name, "browser_download_url": f"https://example/{archive_name}", "size": 10},
                  {"name": archive_name + ".sig", "browser_download_url": f"https://example/{archive_name}.sig", "size": 5}]
        with patch.object(upstream, "api", return_value=release("9.0.1", assets)):
            old9 = upstream.llvm_release("9.0.1")
        self.assertEqual(old9["source_name"], archive_name)

    def test_historical_signer_is_accepted_only_for_in_key_validity_period(self):
        valid = f"[GNUPG:] VALIDSIG {upstream.CONFIG['historical_llvm_signing_key']} 2019-12-19 1576797441 0 4 0 1 2 00 {upstream.CONFIG['historical_llvm_signing_key']}\n"
        for timestamp, accepted in ((1576797441, True), (upstream.CONFIG["historical_llvm_signing_key_not_after"] + 1, False)):
            output = valid.replace("1576797441", str(timestamp))
            with tempfile.TemporaryDirectory() as directory, \
                    patch.object(upstream.shutil, "which", return_value="gpg"), \
                    patch.object(upstream, "_download"), \
                    patch.object(upstream.subprocess, "run", side_effect=[
                        SimpleNamespace(returncode=0, stdout="", stderr=""),
                        SimpleNamespace(returncode=0, stdout=output, stderr="")]):
                if accepted:
                    self.assertEqual(upstream._verify_signature(Path(directory) / "source", Path(directory) / "source.sig",
                                                                 Path(directory)),
                                     upstream.CONFIG["historical_llvm_signing_key"])
                else:
                    with self.assertRaisesRegex(upstream.UpstreamError, "not allowlisted"):
                        upstream._verify_signature(Path(directory) / "source", Path(directory) / "source.sig",
                                                   Path(directory))



if __name__ == "__main__":
    unittest.main()
