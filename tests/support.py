from pathlib import Path
import tempfile
import unittest
from agent_workflow import Store


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = Store(self.root)
        self.addCleanup(self.store.close)
        self.owner = 'owner:fictional'
        self.me = 'human:Tester'
        self.store.create_task('T', owner=self.owner, objective='Fictional task',
                               destination='folder:' + str(self.root), event_id='intake')

    def output(self, task='T', key='run', filename='result.txt'):
        run = self.store.queue_run(task, actor=self.store.task(task)['owner'], request_key=key)
        claimed = self.store.claim_run(run['id'], worker='worker:fictional')
        return self.store.complete_run(run['id'], token=claimed['token'], filename=filename,
                                       content='fictional output', handoff='Review this file.')

    def delivery(self):
        artifact = self.output()
        approval = self.store.approve('T', artifact['id'], actor=self.store.task('T')['owner'])
        delivery = self.store.prepare_delivery(approval['id'], authorized_by=self.me)
        return artifact, approval, delivery

    def question(self, key='q'):
        return self.store.ask_question('T', actor=self.store.task('T')['owner'], question='Choose?',
                                       options=['A', 'B'], request_key=key)
