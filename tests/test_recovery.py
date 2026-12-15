import json
import os
from pathlib import Path
import sys
import tempfile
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


class PublishRecoveryTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parent.parent
        temporary = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(temporary.cleanup)
        self.out = Path(temporary.name)
        self.notes = self.out / 'notes.md'
        script = (root / '.github/scripts/publish.sh').read_text('utf-8')
        self.code = script.split("<<'PY'\n", 1)[1].split('\nPY\n', 1)[0]
        asset = 'llvm-10.0.1-aarch64-linux-android.tar.xz'
        digest = 'a' * 64
        (self.out / asset).write_bytes(b'fixture')
        (self.out / (asset + '.sha256')).write_text(f'{digest}  {asset}\n')
        package = dict(kind='llvm', version='10.0.1', asset=asset, archiveRoot='llvm-10.0.1',
                       size=7, sha256=digest, minApi=28, expanded_size=9)
        build_meta = dict(packager='original-commit', date='2026-12-15')
        self.build = dict(version='10.0.1', source={}, build=build_meta, llvm=package)
        self.manifest = dict(package=package, build=build_meta)
        self.smoke = dict(exit_status=0, llvm_version='10.0.1', kinds=['llvm'], sha256={'llvm': digest})

    def publish_notes(self, recovery_run='123', source_commit='original-commit'):
        for name, data in [('build.json', self.build), ('smoke.json', self.smoke),
                           ('llvm-10.0.1.json', self.manifest)]:
            (self.out / name).write_text(json.dumps(data))
        args = ['publish', 'llvm', '10.0.1', str(self.out / 'build.json'),
                str(self.out / 'smoke.json'), str(self.notes)]
        env = dict(GITHUB_SHA='verification-commit', PACKAGE_ARTIFACT_RUN=recovery_run,
                   GITHUB_REPOSITORY=recovery.CONFIG['repository'], GITHUB_RUN_ID='456')
        with patch.object(sys, 'argv', args), patch.dict(os.environ, env), \
                patch.object(recovery, 'validated_run', return_value=dict(
                    head_sha=source_commit, html_url='https://github.com/example/run/123')):
            exec(compile(self.code, 'publish.sh embedded Python', 'exec'), {})

    def test_preserve_original_build_commit_and_record_current_verification(self):
        self.publish_notes()
        notes = self.notes.read_text()
        self.assertIn('Packager commit/date: `original-commit`', notes)
        self.assertIn('Verification workflow commit: `verification-commit`', notes)

    def test_ordinary_publish_still_requires_current_commit(self):
        with self.assertRaisesRegex(SystemExit, 'inputs do not agree'):
            self.publish_notes(recovery_run='')

    def test_recovery_rejects_commit_mismatch(self):
        with self.assertRaisesRegex(SystemExit, 'inputs do not agree'):
            self.publish_notes(source_commit='different-source-commit')

    def test_recovery_rejects_failed_smoke_and_changed_digest(self):
        with patch.dict(self.smoke, exit_status=1):
            with self.assertRaisesRegex(SystemExit, 'inputs do not agree'):
                self.publish_notes()
        self.smoke['sha256']['llvm'] = 'b' * 64
        with self.assertRaisesRegex(SystemExit, 'inputs do not agree'):
            self.publish_notes()
