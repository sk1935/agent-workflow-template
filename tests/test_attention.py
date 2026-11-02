from agent_workflow import Store
from agent_workflow.attention import attention, allowed, running_runs, KINDS
from support import StoreCase


class AttentionTests(StoreCase):
    def items(self):
        return attention(self.store, me=self.me, project='p')

    def actions(self, busy=False):
        return allowed(self.store, 'T', me=self.me, busy=busy)

    def test_questions_appear_disappear_and_keys_survive_reopen(self):
        q = self.question()
        item = self.items()[0]
        self.assertEqual('answer_question:p:T:' + q['id'], item['key'])
        self.assertEqual(['A', 'B'], item['detail']['options'])
        self.assertEqual([q['id']], self.actions()['answer'])
        with Store.open_readonly(self.root) as store:
            self.assertEqual(self.items(), attention(store, me=self.me, project='p'))
        self.store.answer_question(q['id'], actor=self.me, answer='A')
        self.assertEqual([], self.items())
        self.assertEqual([], self.actions()['answer'])

    def test_authorize_blocked_check_and_confirmed_transitions(self):
        artifact, approval, delivery = self.delivery()
        item = self.items()[0]
        self.assertEqual('authorize_delivery', item['kind'])
        self.assertEqual(self.owner, item['detail']['approved_by'])
        self.assertEqual(delivery['id'], item['detail']['delivery_id'])
        self.assertEqual('folder', item['detail']['channel'])
        self.assertEqual(approval['id'], self.actions()['authorize'])
        self.store.begin_send(delivery['id'])
        self.assertEqual(['check_delivery'], [i['kind'] for i in self.items()])
        self.assertEqual([delivery['id']], self.actions()['reconcile_delivery'])
        self.assertEqual([delivery['id']], self.actions()['confirm_not_sent'])
        self.store.confirm_not_sent(delivery['id'], actor=self.me, evidence='checked')
        item = self.items()[0]
        self.assertEqual('delivery_blocked', item['kind'])
        self.assertEqual(self.me + ':checked', item['detail']['evidence'])
        self.assertEqual([delivery['id']], self.actions()['retry_delivery'])
        self.store.begin_send(delivery['id'])
        self.store.record_receipt(delivery['id'], sha256=artifact['sha256'],
                                  destination=approval['destination'], evidence_id='receipt')
        self.assertEqual([], self.items())

    def test_authorize_without_delivery_and_changed_output(self):
        artifact = self.output()
        approval = self.store.approve('T', artifact['id'], actor=self.owner)
        self.assertNotIn('delivery_id', self.items()[0]['detail'])
        self.assertEqual(approval['id'], self.actions()['authorize'])
        (self.root / artifact['path']).write_text('tampered')
        self.assertFalse(self.items()[0]['detail']['intact'])
        self.assertIsNone(self.actions()['authorize'])
        self.store.db.execute("UPDATE approvals SET destination='email:unimplemented'")
        self.assertIsNone(self.items()[0]['detail']['channel'])

    def test_old_approval_unresolved_send_still_needs_check(self):
        _, _, delivery = self.delivery()
        self.store.begin_send(delivery['id'])
        self.store.record_send_result(delivery['id'], outcome='uncertain', evidence_id='unknown')
        self.store.add_requirement('T', actor=self.owner, text='new', source='s', request_key='new')
        self.assertEqual('check_delivery', self.items()[0]['kind'])
        self.assertEqual([delivery['id']], self.actions()['reconcile_delivery'])
        self.store.set_control('T', actor=self.owner, status='cancelled', reason='stop')
        self.assertEqual(['check_delivery'], [item['kind'] for item in self.items()])

    def test_review_only_for_me_and_current_completed_output(self):
        artifact = self.output()
        self.assertEqual([], self.items())
        self.store.reassign_owner('T', actor=self.me, new_owner=self.me, reason='take over')
        self.assertEqual('review_output', self.items()[0]['kind'])
        self.assertEqual([artifact['id']], self.actions()['approve'])
        self.store.add_requirement('T', actor=self.me, text='new', source='s', request_key='new')
        # Imported review state with only stale output must not offer review.
        self.store.db.execute("UPDATE tasks SET status='review' WHERE id='T'")
        self.assertEqual([], self.items())
        self.assertEqual([], self.actions()['approve'])

    def test_handle_received_input_only_by_current_owner(self):
        row = self.store.submit_input('T', actor=self.me, text='feedback', request_key='i')
        self.assertEqual([], self.items())
        self.store.reassign_owner('T', actor=self.me, new_owner=self.me, reason='take over')
        self.assertEqual('handle_input', self.items()[0]['kind'])
        self.assertEqual([row['id']], self.actions()['handle_input'])
        self.store.dismiss_input(row['id'], actor=self.me, reason='not needed')
        self.assertEqual([], self.items())
        self.assertEqual([], self.actions()['handle_input'])

    def test_waiting_suppressed_only_by_new_question_or_input(self):
        self.question('old')
        self.store.set_control('T', actor=self.owner, status='waiting_input', reason='need source')
        self.assertEqual(['answer_question', 'waiting_input'], [i['kind'] for i in self.items()])
        self.question('new')
        self.assertNotIn('waiting_input', [i['kind'] for i in self.items()])
        self.store.set_control('T', actor=self.owner, status='waiting_input', reason='new gap')
        self.assertIn('waiting_input', [i['kind'] for i in self.items()])
        self.store.submit_input('T', actor=self.me, text='feedback', request_key='i')
        self.assertNotIn('waiting_input', [i['kind'] for i in self.items()])

    def test_pause_and_resume_remove_pause_item(self):
        self.store.human_control('T', actor=self.me, status='paused', reason='wait')
        item = self.items()[0]
        self.assertEqual('paused', item['kind'])
        self.assertEqual({'reason': 'wait'}, item['detail'])
        self.assertTrue(self.actions()['resume'])
        self.store.human_control('T', actor=self.me, status='ready', reason='continue')
        self.assertEqual([], self.items())

    def test_hand_back_history_deduplicates_recent_first(self):
        for owner in ('agent:b', self.owner, 'agent:c', self.me):
            self.store.reassign_owner('T', actor=self.me, new_owner=owner, reason='change')
        self.assertEqual(['agent:c', self.owner, 'agent:b'], self.actions()['hand_back'])
        self.assertFalse(self.actions()['take_over'])
        self.assertTrue(all(not value for value in self.actions(busy=True).values()))

    def test_running_count_and_controls(self):
        self.assertEqual(0, running_runs(self.store))
        run = self.store.queue_run('T', actor=self.owner, request_key='run')
        self.store.claim_run(run['id'], worker='w')
        self.assertEqual(1, running_runs(self.store))
        actions = self.actions()
        self.assertFalse(actions['pause'])
        self.assertFalse(actions['cancel'])
        self.assertTrue(actions['take_over'])

    def test_kind_and_time_order(self):
        self.question('q1')
        self.question('q2')
        self.delivery()
        items = self.items()
        self.assertEqual(['authorize_delivery', 'answer_question', 'answer_question'], [i['kind'] for i in items])
        self.assertEqual(sorted([i['since'] for i in items[1:]]), [i['since'] for i in items[1:]])
        self.assertEqual(8, len(KINDS))
