import json
import tempfile
import unittest
from pathlib import Path

from packager.index import validate, validate_data


def package(kind="llvm", version="23.1.7"):
    root = f"{kind}-{version}"
    return {
        "id": f"{kind}-{version}", "kind": kind, "version": version, "label": kind,
        "url": f"https://github.com/AndroidIDE-CN/AIDE-Plus-LLVM/releases/download/{root}/{root}-aarch64-linux-android.tar.xz",
        "sha256": "a" * 64, "size": 1024, "archiveRoot": root,
        "minApi": 28, "expandedSize": 4096, "prerelease": False, "source": "official", "companions": [],
        "upstream": {"url": "https://github.com/llvm/llvm-project", "sha256": "b" * 64},
        "build": {"packager": "deadbeef", "date": "2026-12-14"},
    }


class IndexTests(unittest.TestCase):
    def test_app_contract_for_this_repository(self):
        data = dict(format=1, repository='AndroidIDE-CN/AIDE-Plus-LLVM', packages=[package()])
        for key, value in [('format', True), ('repository', 'other/repo'), ('packages', [package('ollvm')])]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_data({**data, key: value})
        for key, value in [('id', 'llvm-X'), ('kind', 'cmake'), ('version', '21'), ('label', ' '),
                           ('source', None), ('minApi', 25), ('minApi', 29), ('size', True), ('size', 0),
                           ('expandedSize', 16 * 1024**3 + 1), ('sha256', 'F'*64), ('prerelease', 1),
                           ('archiveRoot', 'other'), ('companions', ['llvm-23.1.7']),
                           ('upstream', dict(url='http://llvm.org', sha256='a'*64)),
                           ('build', dict(packager=' ', date='2025-11-11')), ('build', dict(packager='a', date='')),
                           ('directoryName', ''), ('nestedZip', False), ('repairTextLinks', []), ('ollvm', {})]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_data({**data, 'packages': [{**package(), key: value}]})
        with self.assertRaises(ValueError):
            validate_data({**data, 'packages': [package(), dict(package('ollvm'), url=package()['url'])]})

    def test_accepts_llvm_and_ollvm_semver_entries(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "index.json"
            path.write_text(json.dumps({"format": 1, "repository": "AndroidIDE-CN/AIDE-Plus-LLVM",
                                        "packages": [package(), package("ollvm")]}), encoding="utf-8")
            self.assertEqual(len(validate(path)["packages"]), 2)

    def test_rejects_unknown_kind(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "index.json"
            item = package()
            item["kind"] = "ndk"
            path.write_text(json.dumps({"format": 1, "repository": "AndroidIDE-CN/AIDE-Plus-LLVM",
                                        "packages": [item]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unsupported kind"):
                validate(path)

    def test_rejects_duplicate_id_and_bad_hash(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "index.json"
            items = [package(), package()]
            path.write_text(json.dumps({"format": 1, "repository": "AndroidIDE-CN/AIDE-Plus-LLVM",
                                        "packages": items}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate id"):
                validate(path)
            items[1] = package("ollvm")
            items[1]["sha256"] = "xyz"
            path.write_text(json.dumps({"format": 1, "repository": "AndroidIDE-CN/AIDE-Plus-LLVM",
                                        "packages": items}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                validate(path)

    def test_rejects_non_release_url_and_wrong_sort_order(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "index.json"
            newer = package(version="23.1.7")
            older = package(version="21.1.8")
            path.write_text(json.dumps({"format": 1, "repository": "AndroidIDE-CN/AIDE-Plus-LLVM",
                                        "packages": [older, newer]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "ordered"):
                validate(path)
            newer["url"] = "https://example.invalid/package.tar.xz"
            path.write_text(json.dumps({"format": 1, "repository": "AndroidIDE-CN/AIDE-Plus-LLVM",
                                        "packages": [newer]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "release URL"):
                validate(path)


if __name__ == "__main__":
    unittest.main()
