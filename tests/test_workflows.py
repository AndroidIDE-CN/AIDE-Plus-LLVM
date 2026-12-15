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

    def test_release_workflows_never_start_or_chain_batches_automatically(self):
        expected = {'release.yml': {'workflow_dispatch'}, 'package.yml': {'workflow_call'},
                    'ci.yml': {'pull_request', 'workflow_dispatch'}}
        for name, triggers in expected.items():
            text = (ROOT / '.github/workflows' / name).read_text('utf-8')
            event_block = re.search(r'(?ms)^on:\n(.*?)(?=^\S)', text)[1]
            self.assertEqual(set(re.findall(r'(?m)^  ([a-z_]+):', event_block)), triggers, name)
            self.assertNotRegex(text, r'gh\s+(workflow\s+run|api\s+[^\n]*dispatches)', name)
        release = (ROOT / '.github/workflows/release.yml').read_text('utf-8')
        self.assertIn('wait_only:', release)
        self.assertIn("matrix='[]'", release)
        self.assertIn('wait_only requires kind=all with no version or artifact_run', release)


if __name__ == "__main__":
    unittest.main()
