import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from packager import plan as planner


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "packager").mkdir()
        (self.root / "packager/initial-versions.json").write_text(
            json.dumps([{"version": "22.1.8"}, {"version": "23.1.7"}]), encoding="utf-8")

    def test_skips_versions_marked_as_automatic_backfill_failures(self):
        (self.root / "packager/initial-versions.json").write_text(
            json.dumps([{"version": "8.0.1", "skipAutomatic": True, "reason": "old host incompatibility"},
                        {"version": "23.1.7"}]), encoding="utf-8")
        releases = [{"tag_name": "llvmorg-23.1.7", "published_at": "2026-12-15T00:00:00Z"}]
        with patch.object(planner, "ROOT", self.root), \
                patch.object(planner, "_published_tags", return_value=set()), \
                patch.object(planner, "_latest_stable_versions", return_value=(["23.1.7"], releases)), \
                patch.object(planner, "api", return_value={"sha": "plugin-current"}), \
                patch.object(planner, "_published_ollvm_commit", return_value=""):
            result = planner.plan("llvm", limit=5, repository="owner/repo")
        self.assertEqual([item["version"] for item in result], ["23.1.7"])

    def test_manual_version_selects_only_missing_requested_packages(self):
        with patch.object(planner, "ROOT", self.root), \
                patch.object(planner, "_published_tags", return_value={"llvm-23.1.7"}), \
                patch.object(planner, "llvm_release", return_value={"version": "23.1.7"}):
            result = planner.plan("all", "23.1.7", repository="owner/repo")
        self.assertEqual(result, [{"version": "23.1.7", "kinds": ["ollvm"]}])

    def test_backfill_is_newest_first_and_limited(self):
        releases = [
            {"tag_name": "llvmorg-23.1.7", "published_at": "2026-12-02T00:00:00Z"},
            {"tag_name": "llvmorg-24.1.0-rc1", "published_at": "2026-12-13T00:00:00Z"},
            {"tag_name": "llvmorg-24.1.0", "published_at": "2026-12-15T00:00:00Z"},
        ]
        with patch.object(planner, "ROOT", self.root), \
                patch.object(planner, "_published_tags", return_value=set()), \
                patch.object(planner, "_latest_stable_versions", return_value=(["24.1.0", "23.1.7"], releases)), \
                patch.object(planner, "api", return_value={"sha": "plugin-current"}), \
                patch.object(planner, "_published_ollvm_commit", return_value=""):
            result = planner.plan("all", limit=2, repository="owner/repo")
        self.assertEqual(result, [
            {"version": "24.1.0", "kinds": ["llvm", "ollvm"]},
            {"version": "23.1.7", "kinds": ["llvm"]},
        ])

    def test_same_commit_failures_are_not_retried_automatically(self):
        with patch.object(planner, "ROOT", self.root), \
                patch.object(planner, "_published_tags", return_value=set()), \
                patch.object(planner, "_latest_stable_versions", return_value=(["23.1.7"], [])), \
                patch.object(planner, "_failed_on_same_commit", side_effect=lambda repo, version, sha: version == "23.1.7"):
            result = planner.plan("llvm", limit=3, repository="owner/repo", commit_sha="deadbeef")
        self.assertEqual(result, [{"version": "22.1.8", "kinds": ["llvm"]}])

    def test_plugin_commit_change_rebuilds_only_latest_ollvm(self):
        with patch.object(planner, "ROOT", self.root), \
                patch.object(planner, "_published_tags", return_value={"ollvm-23.1.7", "llvm-23.1.7"}), \
                patch.object(planner, "_latest_stable_versions", return_value=(["23.1.7"], [])), \
                patch.object(planner, "api", return_value={"sha": "plugin-current"}), \
                patch.object(planner, "_published_ollvm_commit", return_value="plugin-old"):
            result = planner.plan("ollvm", repository="owner/repo")
        self.assertEqual(result, [{"version": "23.1.7", "kinds": ["ollvm"]}])


if __name__ == "__main__":
    unittest.main()
