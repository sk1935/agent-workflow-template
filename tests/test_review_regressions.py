"""Regression cases from the independent M1 acceptance review (items 2, 4, 5)."""
from agent_workflow import Conflict
from agent_workflow.attention import allowed, attention
from agent_workflow.channels import folder
from support import StoreCase


class ReviewedControlTests(StoreCase):
    def control(self, status, actor=None):
        return self.store.human_control('T', actor=actor or self.me, status=status, reason='review regression')

    def test_unresolved_send_blocks_pause_and_cancel_before_any_mutation(self):
        artifact, _, delivery = self.delivery()
        self.store.begin_send(delivery['id'])
        for state in ('sending', 'uncertain'):
            if state == 'uncertain':
                self.store.record_send_result(delivery['id'], outcome=state, evidence_id='unknown')
            for status in ('paused', 'cancelled'):
                with self.subTest(send_state=state, action=status):
                    before = self.store.snapshot('T')
                    with self.assertRaisesRegex(Conflict, '^A send is unresolved; reconcile it or confirm it was not sent first.$'):
                        self.control(status)
                    self.assertEqual(before, self.store.snapshot('T'))
                    actions = allowed(self.store, 'T', me=self.me)
                    self.assertFalse(actions['pause'])
                    self.assertFalse(actions['cancel'])
        (self.root / 'result.txt').write_bytes((self.root / artifact['path']).read_bytes())
        self.assertEqual('confirmed', folder.reconcile(self.store, delivery['id'])['status'])
        self.assertEqual('delivered', self.store.task('T')['status'])

    def test_confirm_not_sent_unblocks_pause_then_cancel(self):
        _, _, delivery = self.delivery()
        self.store.begin_send(delivery['id'])
        self.store.confirm_not_sent(delivery['id'], actor=self.me, evidence='checked')
        self.assertTrue(allowed(self.store, 'T', me=self.me)['pause'])
        self.assertEqual('paused', self.control('paused')['status'])
        self.assertEqual('cancelled', self.control('cancelled')['status'])

    def test_owner_cancel_preserves_only_unresolved_delivery_attention(self):
        _, _, delivery = self.delivery()
        self.store.begin_send(delivery['id'])
        self.question()
        self.store.submit_input('T', actor=self.me, text='pending', request_key='input')
        self.store.reassign_owner('T', actor=self.me, new_owner=self.me, reason='take over')
        # set_control intentionally retains its prior behavior.
        self.store.set_control('T', actor=self.me, status='cancelled', reason='owner decision')
        items = attention(self.store, me=self.me, project='p')
        self.assertEqual(['check_delivery'], [i['kind'] for i in items])
        self.assertEqual(delivery['id'], items[0]['object_id'])
        self.assertEqual('cancelled', items[0]['task_status'])
        self.store.confirm_not_sent(delivery['id'], actor=self.me, evidence='checked')
        self.assertEqual([], attention(self.store, me=self.me, project='p'))

    def test_old_unresolved_approval_still_blocks_controls_and_same_status_retry(self):
        _, _, delivery = self.delivery()
        self.store.begin_send(delivery['id'])
        self.store.add_requirement('T', actor=self.owner, text='new', source='s', request_key='new')
        self.store.set_control('T', actor=self.owner, status='paused', reason='owner pause')
        for status in ('paused', 'cancelled'):
            with self.assertRaisesRegex(Conflict, 'A send is unresolved'):
                self.control(status)
        self.assertFalse(allowed(self.store, 'T', me=self.me)['cancel'])

    def test_owner_resume_from_paused_waiting_goes_directly_ready(self):
        self.store.reassign_owner('T', actor=self.me, new_owner=self.me, reason='take over')
        self.store.set_control('T', actor=self.me, status='waiting_input', reason='gap')
        self.control('paused')
        resumed = self.control('ready')
        self.assertEqual('ready', resumed['status'])
        history = self.store.history('T')
        self.assertEqual('paused', history[-1]['payload']['from'])
        self.assertEqual(resumed, self.control('ready'))
        self.assertEqual(history, self.store.history('T'))

    def test_nonowner_resume_waiting_is_idempotent_only_for_immediate_same_actor(self):
        self.store.set_control('T', actor=self.owner, status='waiting_input', reason='gap')
        self.control('paused')
        resumed = self.control('ready')
        self.assertEqual('waiting_input', resumed['status'])
        history = self.store.history('T')
        self.assertEqual(resumed, self.control('ready'))
        self.assertEqual(history, self.store.history('T'))
        with self.assertRaises(Conflict):
            self.control('ready', actor='human:Other')
        self.question()  # Any intervening fact invalidates the resume retry shortcut.
        before = self.store.snapshot('T')
        with self.assertRaises(Conflict):
            self.control('ready')
        self.assertEqual(before, self.store.snapshot('T'))

    def test_approved_resume_retry_requires_latest_event_and_actor(self):
        self.delivery()
        self.control('paused')
        resumed = self.control('ready')
        self.assertEqual('approved', resumed['status'])
        history = self.store.history('T')
        self.assertEqual(resumed, self.control('ready'))
        self.assertEqual(history, self.store.history('T'))
        with self.assertRaises(Conflict):
            self.control('ready', actor='human:Other')
        self.question()
        with self.assertRaises(Conflict):
            self.control('ready')

    def test_retry_and_blocked_attention_require_approved_and_retry_requires_intact(self):
        artifact, _, delivery = self.delivery()
        self.store.begin_send(delivery['id'])
        self.store.record_send_result(delivery['id'], outcome='not_sent', evidence_id='checked')
        self.assertEqual([delivery['id']], allowed(self.store, 'T', me=self.me)['retry_delivery'])
        self.assertEqual(['delivery_blocked'], [i['kind'] for i in attention(self.store, me=self.me, project='p')])
        self.control('paused')
        self.assertEqual([], allowed(self.store, 'T', me=self.me)['retry_delivery'])
        self.assertEqual(['paused'], [i['kind'] for i in attention(self.store, me=self.me, project='p')])
        self.control('ready')
        self.assertEqual([delivery['id']], allowed(self.store, 'T', me=self.me)['retry_delivery'])
        path = self.root / artifact['path']
        path.write_text('changed')
        self.assertEqual([], allowed(self.store, 'T', me=self.me)['retry_delivery'])
        # The blocked item still reports the problem while the task is approved.
        self.assertEqual(['delivery_blocked'], [i['kind'] for i in attention(self.store, me=self.me, project='p')])
        path.unlink()
        self.assertEqual([], allowed(self.store, 'T', me=self.me)['retry_delivery'])
        self.store.add_requirement('T', actor=self.owner, text='new', source='s', request_key='new')
        self.assertEqual([], attention(self.store, me=self.me, project='p'))
