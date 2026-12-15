import datetime as dt
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from packager import plan, plugin, upstream


def release(tag):
    return {'tag_name': tag, 'assets': [{'name': tag + '.json', 'browser_download_url': 'https://example.org'}]}


class PlanTests(unittest.TestCase):
    def setUp(self):
        state = tempfile.TemporaryDirectory()
        self.addCleanup(state.cleanup)
        root = Path(state.name)
        (root / 'packager').mkdir()
        (root / 'packager/failed.json').write_text('{}')
        (root / 'packager/initial-versions.json').write_text('[]')
        patcher = patch.object(plan, 'ROOT', root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_paginate_stable_versions(self):
        first = [release('llvmorg-10.0.1')] * 100
        second = [release('llvmorg-' + v) for v in ['8.0.1', '9.0.1', '10.0.0', '10.0.12', '99.0.0-rc1']]
        second += [dict(release('llvmorg-11.0.0'), draft=True), dict(release('llvmorg-12.0.0'), prerelease=True)]
        with patch.object(upstream, 'api', side_effect=[first, second]):
            self.assertEqual(plan.latest_versions(), {'9.0.1', '10.0.12'})

    def test_backfill_is_newest_first_and_limited(self):
        versions = {'9.0.1', '10.0.1', '15.0.7', '23.1.12', '23.1.1'}
        with patch.object(plan, 'public_releases', return_value=[]), patch.object(plan, 'latest_versions', return_value=versions):
            self.assertEqual(plan.plan(limit=2), [dict(version='23.1.12', kinds=['llvm']),
                                                 dict(version='23.1.1', kinds=['llvm'])])
            self.assertEqual(len(plan.plan(limit=100)), 4)

    def test_manual_version_selects_only_missing_requested_packages(self):
        with patch.object(plan, 'public_releases', return_value=[release('llvm-15.0.7')]), patch.object(plan, 'llvm_release'):
            self.assertEqual(plan.plan('all', '15.0.7'), [dict(version='15.0.7', kinds=['ollvm'])])
            with self.assertRaisesRegex(ValueError, 'matching LLVM'):
                plan.plan('ollvm', '18.1.8')

    def test_older_patches_stay_eligible_for_rebuild(self):
        releases = [release(tag) for tag in ['llvm-23.1.7', 'llvm-18.1.5', 'ollvm-18.1.5', 'llvm-14.0.6']]
        with patch.object(plan, 'public_releases', return_value=releases), \
                patch.object(plan, 'latest_versions', return_value={'23.1.7', '18.1.8'}), \
                patch.object(plugin, 'heads', return_value={'main': 'a', plugin.PLUGIN['legacy_branch']: 'b'}), \
                patch.object(plan, '_download_json', return_value={'source': {'pluginCommit': 'b'}}):
            self.assertEqual(plan.plan('ollvm', limit=4), [dict(version=v, kinds=['ollvm'])
                                                         for v in ['23.1.7', '18.1.5', '14.0.6']])

    def test_supplement_changes_rebuild_plugin(self):
        src = dict(pluginRepository=plugin.PLUGIN['repository'], pluginBranch=plugin.PLUGIN['legacy_branch'],
                   pluginCommit='old', pluginAdditionalSources=[dict(repository=plugin.PLUGIN['repository'],
                                                                     branch='main', commit='original')])
        with patch.object(plan, '_download_json', return_value={'source': src}):
            heads = {plugin.PLUGIN['legacy_branch']: 'old', 'main': 'original'}
            self.assertTrue(plan._current(release('ollvm-14.0.6'), '14.0.6', heads))
            heads['main'] = 'changed'
            self.assertFalse(plan._current(release('ollvm-14.0.6'), '14.0.6', heads))

    def test_unsupported_major_waits_without_blocking_llvm(self):
        with patch.object(plan, 'latest_versions', return_value={'24.1.0', '25.1.0'}), \
                patch.object(plan, 'public_releases', return_value=[release('llvm-24.1.0')]), \
                patch.object(plugin, 'api', return_value=[]) as commits:
            waiting = []
            self.assertEqual(plan.plan(waiting=waiting), [dict(version='25.1.0', kinds=['llvm'])])
            self.assertEqual(waiting, ['24.1.0'])
            commits.return_value = [{'commit': {'message': 'upgrade: (llvm 24) support new API'}}]
            self.assertEqual(plan.plan('ollvm'), [dict(version='24.1.0', kinds=['ollvm'])])

    def test_retry_interval_and_limit(self):
        now = dt.datetime.now(dt.timezone.utc)
        for hours, attempts, expected in [(23, 1, False), (24, 1, True), (25, 2, True), (72, 3, False)]:
            record = dict(status='retry', time=(now - dt.timedelta(hours=hours)).isoformat(), attempts=attempts)
            self.assertEqual(plan.retry_due(record, now), expected)

    def test_active_runs_skip_self_and_paginate_runs_and_jobs(self):
        def api(path):
            if '/workflows/' in path:
                if 'status=in_progress&' not in path:
                    return {'workflow_runs': []}
                if path.endswith('&page=1'):
                    return {'workflow_runs': [{'id': 7}] * 99 + [{'id': 8}]}
                return {'workflow_runs': [{'id': 9}]}
            if '/runs/8/' in path:
                if path.endswith('&page=1'):
                    return {'jobs': [{'name': 'plan'}] * 99 + [
                        {'name': 'package (19.1.7, llvm) / package 19.1.7'}]}
                return {'jobs': [{'name': 'package (18.1.8, ollvm) / publish 18.1.8'}]}
            if '/runs/9/' in path:
                return {'jobs': [{'name': 'package (14.0.6, llvm, ollvm) / native generators 14.0.6'}]}
            self.fail('unexpected API request: ' + path)

        with patch.dict(os.environ, {'GITHUB_RUN_ID': '7'}), patch.object(plan, 'api', side_effect=api):
            self.assertEqual(plan.active_versions('owner/repo'), {'19.1.7', '18.1.8', '14.0.6'})

    def test_active_versions_are_excluded_before_applying_limit_even_for_manual_force(self):
        with patch.object(plan, 'active_versions', return_value={'19.1.7'}), \
                patch.object(plan, 'public_releases', return_value=[]), \
                patch.object(plan, 'latest_versions', return_value={'19.1.7', '18.1.8'}), \
                patch.object(plan, 'llvm_release'):
            self.assertEqual(plan.plan('llvm', limit=1, exclude_active=True),
                             [dict(version='18.1.8', kinds=['llvm'])])
            self.assertEqual(plan.plan('llvm', '19.1.7', force=True, exclude_active=True), [])

    def test_unresolved_active_matrix_defers_without_discovery(self):
        with patch.object(plan, 'api', side_effect=[{'workflow_runs': [{'id': 8}]},
                                                   {'jobs': [{'name': 'plan'}]}]), \
                patch.dict(os.environ, {'GITHUB_RUN_ID': '7'}), \
                patch.object(plan, 'public_releases') as releases:
            self.assertEqual(plan.plan(exclude_active=True), [])
            releases.assert_not_called()

    def test_completed_empty_plan_does_not_block_other_manual_runs(self):
        def api(path):
            if '/workflows/' in path:
                if 'status=in_progress&' in path:
                    return {'workflow_runs': [{'id': 8}]}
                return {'workflow_runs': []}
            if '/runs/8/' in path:
                return {'jobs': [{'name': 'plan', 'conclusion': 'success'},
                                 {'name': 'package', 'conclusion': 'skipped'}]}
            self.fail('unexpected API request: ' + path)

        with patch.dict(os.environ, {'GITHUB_RUN_ID': '7'}), patch.object(plan, 'api', side_effect=api):
            self.assertEqual(plan.active_versions('owner/repo'), set())
