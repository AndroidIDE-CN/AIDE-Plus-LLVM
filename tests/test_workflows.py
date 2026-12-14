import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class WorkflowTests(unittest.TestCase):
    def test_all_external_actions_are_pinned_to_commit_shas(self):
        for workflow in (ROOT / ".github/workflows").glob("*.yml"):
            for line in workflow.read_text("utf-8").splitlines():
                if "uses:" not in line or "./.github/" in line:
                    continue
                action = line.split("uses:", 1)[1].strip()
                self.assertRegex(action, r"^[^@]+@[0-9a-f]{40}(\s+# .+)?$", f"{workflow}: {line}")

    def test_workflows_default_to_no_token_permissions(self):
        for workflow in (ROOT / ".github/workflows").glob("*.yml"):
            text = workflow.read_text("utf-8")
            self.assertRegex(text, r"(?m)^permissions:\s*\{\}\s*$", str(workflow))

    def test_no_workflow_checks_out_the_private_aide_repository(self):
        for workflow in (ROOT / ".github/workflows").glob("*.yml"):
            self.assertNotIn("AIDE-Plus-Private", workflow.read_text("utf-8"))


if __name__ == "__main__":
    unittest.main()
