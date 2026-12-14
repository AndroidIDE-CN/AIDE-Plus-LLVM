import unittest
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


if __name__ == "__main__":
    unittest.main()
