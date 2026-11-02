from agent_workflow import Conflict
from support import StoreCase


class QuestionTests(StoreCase):
    def test_ask_retry_and_answer_after_revision_change(self):
        q = self.question()
        self.assertEqual(q, self.question())
        self.assertEqual(['A', 'B'], q['options'])
        self.store.add_requirement('T', actor=self.owner, text='new', source='source', request_key='new')
        a = self.store.answer_question(q['id'], actor=self.me, answer=' Custom answer ')
        self.assertEqual('resolved', a['state'])
        self.assertEqual('Custom answer', a['answer'])
        self.assertEqual(a, self.store.answer_question(q['id'], actor=self.me, answer='Custom answer'))
        event = self.store.history('T')[-1]
        self.assertEqual(a['answer_event_id'], event['event_key'])
        self.assertEqual({'question_id': q['id'], 'answer': 'Custom answer',
                          'question_revision': 0, 'task_revision': 1}, event['payload'])
        self.assertEqual([a], self.store.snapshot('T')['questions'])
        for actor, answer in [('owner:x', 'Custom answer'), ('human:Other', 'Custom answer'), (self.me, 'different')]:
            with self.assertRaises(Conflict):
                self.store.answer_question(q['id'], actor=actor, answer=answer)
        with self.assertRaises(Conflict):
            self.store.withdraw_question(q['id'], actor=self.owner, reason='no')

    def test_permissions_and_reused_content(self):
        q = self.question()
        for actor in (self.me, 'owner:other'):
            with self.assertRaises(Conflict):
                self.store.ask_question('T', actor=actor, question='Choose?', options=['A', 'B'], request_key='q')
            with self.assertRaises(Conflict):
                self.store.withdraw_question(q['id'], actor=actor, reason='no')
        with self.assertRaises(Conflict):
            self.store.ask_question('T', actor=self.owner, question='different', request_key='q')
        with self.assertRaises(Conflict):
            self.store.answer_question(q['id'], actor=self.owner, answer='x')

    def test_options_and_text_validation(self):
        for options in ('str', [' '], ['a', ' a '], [1], None):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.store.ask_question('T', actor=self.owner, question='Q', request_key='q', options=options)
        for text in ('', ' ', 1, 'x' * 20001):
            with self.assertRaises(ValueError):
                self.store.ask_question('T', actor=self.owner, question=text, request_key='q')
        q = self.question()
        for answer in (' ', None, 7, 'x' * 20001):
            with self.assertRaises(ValueError):
                self.store.answer_question(q['id'], actor=self.me, answer=answer)

    def test_run_ownership_and_revision(self):
        self.store.create_task('OTHER', owner=self.owner, objective='Other', destination='x', event_id='other')
        run = self.store.queue_run('OTHER', actor=self.owner, request_key='other-run')
        with self.assertRaises(Conflict):
            self.store.ask_question('T', actor=self.owner, question='q', request_key='q', run_id=run['id'])
        q = self.store.ask_question('OTHER', actor=self.owner, question='q', request_key='q', run_id=run['id'])
        self.assertEqual(run['id'], q['run_id'])

    def test_withdraw_and_cancel_keep_legal_retries(self):
        q = self.question()
        result = self.store.withdraw_question(q['id'], actor=self.owner, reason='obsolete')
        self.assertEqual(result, self.store.withdraw_question(q['id'], actor=self.owner, reason='again'))
        with self.assertRaises(Conflict):
            self.store.answer_question(q['id'], actor=self.me, answer='A')
        open_q = self.question('open')
        resolved = self.question('resolved')
        self.store.answer_question(resolved['id'], actor=self.me, answer='A')
        self.store.set_control('T', actor=self.owner, status='cancelled', reason='stop')
        self.assertEqual('superseded', self.store._row('questions', open_q['id'])['state'])
        self.assertEqual('resolved', self.store._row('questions', resolved['id'])['state'])
        self.assertEqual(result, self.question())
        with self.assertRaises(Conflict):
            self.question('new')
