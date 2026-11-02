from agent_workflow import Conflict
from support import StoreCase


class HumanControlTests(StoreCase):
    def control(self, status):
        return self.store.human_control('T', actor=self.me, status=status, reason='Human decision')

    def test_create_actor_and_reassign_preserve_approval(self):
        self.store.create_task('NEW', objective='new', owner='agent:old', destination='x', event_id='new', actor=self.me)
        created = self.store.history('NEW')[0]
        self.assertEqual(self.me, created['actor'])
        self.assertEqual('agent:old', created['payload']['owner'])
        _, approval, _ = self.delivery()
        row = self.store.reassign_owner('T', actor=self.me, new_owner=self.me, reason='take over')
        self.assertEqual('approved', row['status'])
        self.assertEqual(f'{self.me} reviews current facts and decides the next step.', row['next_action'])
        self.assertEqual('valid', self.store._row('approvals', approval['id'])['status'])
        count = len(self.store.history('T'))
        self.assertEqual(row, self.store.reassign_owner('T', actor=self.me, new_owner=self.me, reason='again'))
        self.assertEqual(count, len(self.store.history('T')))
        with self.assertRaises(Conflict):
            self.store.reassign_owner('T', actor=self.owner, new_owner=self.me, reason='again')

    def test_reassign_while_running_and_cancelled_conflict(self):
        run = self.store.queue_run('T', actor=self.owner, request_key='run')
        self.store.claim_run(run['id'], worker='w')
        self.store.reassign_owner('T', actor=self.me, new_owner=self.me, reason='take over')
        self.assertEqual('running', self.store.task('T')['status'])
        for status in ('paused', 'cancelled'):
            with self.assertRaises(Conflict):
                self.control(status)
        self.store.confirm_run_stopped(run['id'], actor=self.me, evidence='stopped', confirmed_stopped=True)
        self.control('cancelled')
        with self.assertRaises(Conflict):
            self.store.reassign_owner('T', actor=self.me, new_owner=self.owner, reason='no')

    def test_pause_preserves_queue_and_retry_has_no_event(self):
        run = self.store.queue_run('T', actor=self.owner, request_key='queued')
        paused = self.control('paused')
        self.assertEqual('queued', self.store._row('runs', run['id'])['status'])
        count = len(self.store.history('T'))
        self.assertEqual(paused, self.control('paused'))
        self.assertEqual(count, len(self.store.history('T')))
        with self.assertRaises(Conflict):
            self.store.claim_run(run['id'], worker='w')
        self.assertEqual('ready', self.control('ready')['status'])
        self.store.claim_run(run['id'], worker='w')

    def test_pause_restores_approved_and_preserves_delivery(self):
        _, approval, delivery = self.delivery()
        self.control('paused')
        self.assertEqual('valid', self.store._row('approvals', approval['id'])['status'])
        self.assertEqual('queued', self.store._row('deliveries', delivery['id'])['status'])
        with self.assertRaises(Conflict):
            self.store.begin_send(delivery['id'])
        with self.assertRaises(Conflict):
            self.store.prepare_delivery(approval['id'], authorized_by=self.me)
        self.assertEqual('approved', self.control('ready')['status'])
        count = len(self.store.history('T'))
        self.assertEqual('approved', self.control('ready')['status'])
        self.assertEqual(count, len(self.store.history('T')))
        self.store.begin_send(delivery['id'])

    def test_resume_approved_downgrades_to_review_without_approval(self):
        _, approval, _ = self.delivery()
        self.control('paused')
        self.store.db.execute("UPDATE approvals SET status='superseded' WHERE id=?", (approval['id'],))
        self.assertEqual('review', self.control('ready')['status'])
        count = len(self.store.history('T'))
        self.assertEqual('review', self.control('ready')['status'])
        self.assertEqual(count, len(self.store.history('T')))

    def test_resume_approved_downgrades_to_ready_after_new_revision(self):
        self.delivery()
        self.control('paused')
        self.store.add_requirement('T', actor=self.owner, text='new', source='s', request_key='new')
        self.assertEqual('ready', self.control('ready')['status'])

    def test_review_restores_then_downgrades_when_output_is_old(self):
        self.output()
        self.control('paused')
        self.assertEqual('review', self.control('ready')['status'])
        self.control('paused')
        self.store.add_requirement('T', actor=self.owner, text='new', source='s', request_key='new')
        self.assertEqual('ready', self.control('ready')['status'])

    def test_owner_pause_falls_back_to_ready(self):
        self.output()
        self.store.set_control('T', actor=self.owner, status='paused', reason='owner pause')
        self.assertEqual('ready', self.control('ready')['status'])

    def test_waiting_resume_owner_only_and_pause_restores_waiting(self):
        self.store.set_control('T', actor=self.owner, status='waiting_input', reason='Need source')
        with self.assertRaises(Conflict):
            self.control('ready')
        self.control('paused')
        self.assertEqual('waiting_input', self.control('ready')['status'])
        self.assertEqual('Need source', self.store.task('T')['next_action'])
        self.store.reassign_owner('T', actor=self.me, new_owner=self.me, reason='take over')
        self.assertEqual('ready', self.control('ready')['status'])

    def test_cancel_invalidates_pending_and_questions(self):
        self.output()
        approval = self.store.approve('T', self.store.snapshot('T')['artifacts'][0]['id'], actor=self.owner)
        delivery = self.store.prepare_delivery(approval['id'], authorized_by=self.me)
        q = self.question()
        self.control('cancelled')
        self.assertEqual('superseded', self.store._row('questions', q['id'])['state'])
        self.assertEqual('superseded', self.store._row('approvals', approval['id'])['status'])
        self.assertEqual('superseded', self.store._row('deliveries', delivery['id'])['status'])
        count = len(self.store.history('T'))
        self.control('cancelled')
        self.assertEqual(count, len(self.store.history('T')))
        with self.assertRaises(Conflict):
            self.control('paused')
        with self.assertRaises(Conflict):
            self.control('ready')

    def test_cancel_cancels_queued_run(self):
        run = self.store.queue_run('T', actor=self.owner, request_key='run')
        self.control('cancelled')
        self.assertEqual('cancelled', self.store._row('runs', run['id'])['status'])

    def test_nonhuman_validation_and_terminal_states(self):
        for status in ('paused', 'ready', 'cancelled'):
            with self.assertRaises(Conflict):
                self.store.human_control('T', actor=self.owner, status=status, reason='no')
        with self.assertRaises(ValueError):
            self.control('invalid')
        with self.assertRaises(ValueError):
            self.store.reassign_owner('T', actor=self.me, new_owner='', reason='no')
        artifact, _, delivery = self.delivery()
        self.store.begin_send(delivery['id'])
        self.store.record_receipt(delivery['id'], sha256=artifact['sha256'],
                                  destination=self.store.task('T')['destination'], evidence_id='receiver')
        for status in ('paused', 'ready', 'cancelled'):
            with self.assertRaises(Conflict):
                self.control(status)

    def test_confirm_not_sent_permissions_retry_states_and_send_retry(self):
        _, _, delivery = self.delivery()
        did = delivery['id']
        with self.assertRaises(Conflict):
            self.store.confirm_not_sent(did, actor=self.me, evidence='no')
        self.store.begin_send(did)
        with self.assertRaises(Conflict):
            self.store.confirm_not_sent(did, actor=self.owner, evidence='no')
        row = self.store.confirm_not_sent(did, actor=self.me, evidence='verified')
        self.assertEqual(self.me + ':verified', row['evidence_id'])
        count = len(self.store.history('T'))
        self.assertEqual(row, self.store.confirm_not_sent(did, actor=self.me, evidence='again'))
        self.assertEqual(count, len(self.store.history('T')))
        self.store.begin_send(did)
        self.store.record_send_result(did, outcome='uncertain', evidence_id='unknown')
        self.assertEqual('not_sent', self.store.confirm_not_sent(did, actor=self.me, evidence='checked')['status'])
