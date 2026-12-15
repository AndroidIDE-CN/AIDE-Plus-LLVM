import unittest
from unittest.mock import patch

from packager import outcomes


class OutcomeTests(unittest.TestCase):
    def test_waiting_issue_once_and_success_closes(self):
        with patch.object(outcomes, 'gh') as gh:
            state = outcomes.record({}, [], ['24.1.0'], [], 'link', 'time')
            outcomes.reconcile(state, [])
            args = gh.call_args.args
            self.assertEqual(args[:2], ('issue', 'create'))
            issue = dict(title=args[-3], body=args[-1], state='open', number=1)
            gh.reset_mock()
            outcomes.reconcile(state, [issue])
            gh.assert_not_called()
            outcomes.reconcile({}, [issue])
            self.assertEqual(gh.call_args.args[:3], ('issue', 'close', '1'))

    def test_build_results_are_independent_and_idempotent(self):
        jobs = [dict(name='package (14.0.6, llvm) / package 14.0.6', conclusion='failure'),
                dict(name='package (15.0.7, llvm) / publish 15.0.7', conclusion='success')]
        matrix = [dict(version=v, kinds=['llvm']) for v in ('14.0.6', '15.0.7')]
        state = {'llvm-15.0.7': {'status': 'hold'}}
        with patch.object(outcomes, 'reason', return_value='error text'), patch.object(outcomes, 'gh') as gh:
            for run in ['a', 'a', 'b']:
                outcomes.record(state, matrix, [], jobs, run, 'time')
            self.assertNotIn('llvm-15.0.7', state)
            self.assertEqual(state['llvm-14.0.6']['attempts'], 2)
            outcomes.reconcile(state, [])
            gh.assert_not_called()
            outcomes.record(state, matrix, [], jobs, 'c', 'time')
            self.assertEqual(state['llvm-14.0.6']['status'], 'hold')
            outcomes.reconcile(state, [dict(title='[build-failure] LLVM 14.0.6', state='open', number=1, body='old')])
            self.assertEqual(gh.call_args_list[0].args[:3], ('issue', 'comment', '1'))
