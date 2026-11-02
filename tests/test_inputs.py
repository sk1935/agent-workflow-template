from unittest.mock import patch
from agent_workflow import Conflict
from support import StoreCase


class InputTests(StoreCase):
    def submit(self, key='i', text=' New feedback '):
        return self.store.submit_input('T', actor=self.me, text=text, request_key=key)

    def test_receive_register_retry_and_events(self):
        row = self.submit()
        self.assertEqual('received', row['status'])
        self.assertEqual('studio:i', row['source'])
        self.assertEqual(row, self.submit())
        req = self.store.register_input(row['id'], actor=self.owner, request_key='r')
        self.assertEqual('New feedback', req['text'])
        self.assertEqual('input:' + row['id'], req['source'])
        self.assertEqual(req, self.store.register_input(row['id'], actor=self.owner, request_key='r', text='ignored retry'))
        updated = self.store.snapshot('T')['inputs'][0]
        self.assertEqual('registered', updated['status'])
        self.assertEqual(req['id'], updated['requirement_id'])
        self.assertEqual(self.owner, updated['resolved_by'])
        self.assertIsNotNone(updated['resolved_at'])
        self.assertEqual(['task.created', 'input.received', 'requirement.added', 'input.registered'],
                         [e['kind'] for e in self.store.history('T')])
        with self.assertRaises(Conflict):
            self.store.register_input(row['id'], actor=self.owner, request_key='different')
        with self.assertRaises(Conflict):
            self.store.dismiss_input(row['id'], actor=self.owner, reason='no')

    def test_human_owner_auto_registers_in_one_transaction(self):
        self.store.db.execute('UPDATE tasks SET owner=?', (self.me,))
        row = self.submit()
        self.assertEqual('registered', row['status'])
        req = self.store._row('requirements', row['requirement_id'])
        self.assertEqual('input:' + row['id'], req['request_key'])
        self.assertEqual('input:' + row['id'], req['source'])
        self.assertEqual(row, self.submit())
        self.assertEqual(1, self.store.task('T')['revision'])
        before = self.store.snapshot('T')
        record = self.store._event
        def fail_last(task_id, kind, *args, **kwargs):
            if kind == 'input.registered':
                raise RuntimeError('injected after requirement insertion')
            return record(task_id, kind, *args, **kwargs)
        with patch.object(self.store, '_event', side_effect=fail_last):
            with self.assertRaises(RuntimeError):
                self.submit('fail')
        self.assertEqual(before, self.store.snapshot('T'))

    def test_permissions_precede_retry(self):
        row = self.submit()
        self.store.register_input(row['id'], actor=self.owner, request_key='r')
        with self.assertRaises(Conflict):
            self.store.submit_input('T', actor=self.owner, text='New feedback', request_key='i')
        for actor in (self.me, 'other'):
            with self.assertRaises(Conflict):
                self.store.register_input(row['id'], actor=actor, request_key='r')
            with self.assertRaises(Conflict):
                self.store.dismiss_input(row['id'], actor=actor, reason='no')
        with self.assertRaises(Conflict):
            self.store.submit_input('T', actor='human:other', text='New feedback', request_key='i')
        with self.assertRaises(Conflict):
            self.submit(text='different')

    def test_dismiss_retry_and_register_conflict(self):
        row = self.submit()
        dismissed = self.store.dismiss_input(row['id'], actor=self.owner, reason=' Not relevant ')
        self.assertEqual('dismissed', dismissed['status'])
        self.assertEqual('Not relevant', dismissed['note'])
        self.assertEqual(dismissed, self.store.dismiss_input(row['id'], actor=self.owner, reason='again'))
        with self.assertRaises(Conflict):
            self.store.register_input(row['id'], actor=self.owner, request_key='r')

    def test_register_replacement_and_lock(self):
        old = self.store.add_requirement('T', actor=self.owner, text='old', source='s', request_key='old', locked=True)
        row = self.submit()
        with self.assertRaises(Conflict):
            self.store.register_input(row['id'], actor=self.owner, request_key='r', replaces=old['id'])
        self.assertEqual('received', self.store._row('inputs', row['id'])['status'])
        self.store.unlock_requirement(old['id'], actor=self.owner)
        req = self.store.register_input(row['id'], actor=self.owner, request_key='r',
                                        text='rewritten', replaces=old['id'], locked=True)
        self.assertEqual('locked', req['status'])
        self.assertEqual('rewritten', req['text'])

    def test_cancelled_task_rejects_new_input_but_preserves_retry(self):
        row = self.submit()
        registered = self.submit('registered')
        req = self.store.register_input(registered['id'], actor=self.owner, request_key='r')
        self.store.set_control('T', actor=self.owner, status='cancelled', reason='stop')
        self.assertEqual(row, self.submit())
        self.assertEqual(req, self.store.register_input(registered['id'], actor=self.owner, request_key='r'))
        with self.assertRaises(Conflict):
            self.submit('new')
        with self.assertRaises(Conflict):
            self.store.register_input(row['id'], actor=self.owner, request_key='new')

    def test_invalid_parameters_do_not_mutate(self):
        for value in ('', 1, None, 'x' * 20001):
            with self.assertRaises(ValueError):
                self.submit(text=value)
        row = self.submit()
        with self.assertRaises(ValueError):
            self.store.register_input(row['id'], actor=self.owner, request_key='r', locked='false')
        with self.assertRaises(ValueError):
            self.store.dismiss_input(row['id'], actor=self.owner, reason=' ')
