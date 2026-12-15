import unittest
from unittest.mock import patch

from packager import recovery


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        repo = {'full_name': recovery.CONFIG['repository']}
        self.run = dict(repository=repo, head_repository=repo, head_branch='main',
                        event='workflow_dispatch', path='.github/workflows/release.yml',
                        status='completed', html_url='https://github.com/example/run/123')
        self.jobs = [dict(name=f'package (10.0.1, llvm) / {stage} 10.0.1', conclusion=result)
                     for stage, result in [('package', 'success'), ('verify ELF', 'success'),
                                           ('bionic-smoke', 'failure')]]

    def validate(self):
        with patch.object(recovery, 'api', side_effect=[self.run, {'jobs': self.jobs}]):
            return recovery.validate('123', '10.0.1', 'llvm')

    def test_reuse_verified_build_after_smoke_failure(self):
        self.assertIn('rerun ELF, bionic smoke and publish gates', self.validate())

    def test_reject_untrusted_or_unfinished_run(self):
        for field, value in [('head_branch', 'feature'), ('event', 'pull_request'),
                             ('status', 'in_progress'), ('path', '.github/workflows/ci.yml'),
                             ('head_repository', {'full_name': 'other/repository'})]:
            with self.subTest(field=field), patch.dict(self.run, {field: value}):
                with self.assertRaisesRegex(ValueError, 'completed manual release'):
                    self.validate()

    def test_reject_failed_or_missing_package_and_elf_results(self):
        for index in (0, 1):
            with self.subTest(stage=index), patch.dict(self.jobs[index], conclusion='failure'):
                with self.assertRaisesRegex(ValueError, 'lacks a successful job'):
                    self.validate()
        self.jobs.clear()
        with self.assertRaisesRegex(ValueError, 'lacks a successful job'):
            self.validate()

    def test_reject_implicit_or_invalid_inputs_before_querying(self):
        for run, version, kind in [('123', '', 'llvm'), ('123', '10.0.1', 'all'),
                                   ('123', '10.0.1', 'ollvm'), ('0', '10.0.1', 'llvm'),
                                   ('../1', '10.0.1', 'llvm')]:
            with self.subTest(run=run, version=version, kind=kind), patch.object(recovery, 'api') as api:
                with self.assertRaises(ValueError):
                    recovery.validate(run, version, kind)
                api.assert_not_called()
