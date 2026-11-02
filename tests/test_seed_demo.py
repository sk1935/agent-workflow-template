import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from agent_workflow import Store
from agent_workflow.attention import KINDS, attention, running_runs


class SeedDemoTests(unittest.TestCase):
    def test_fictional_seed_covers_all_attention_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'demo'
            script = Path(__file__).resolve().parents[1] / 'desktop' / 'scripts' / 'seed-demo.py'
            command = [sys.executable, str(script), str(root), '--me', 'human:Test']
            first = subprocess.run(command, capture_output=True, text=True, timeout=10)
            self.assertEqual(0, first.returncode, first.stderr)
            self.assertTrue(json.loads(first.stdout)['fictional'])
            with Store.open_readonly(root) as store:
                self.assertEqual(set(KINDS), {i['kind'] for i in attention(store, me='human:Test', project='demo')})
                self.assertEqual(1, running_runs(store))
                self.assertTrue(any(t['status'] == 'delivered' for t in store.list_tasks()))
                self.assertTrue(all('虚构' in t['objective'] for t in store.list_tasks()))
                before = [store.snapshot(t['id']) for t in store.list_tasks()]
            repeated = subprocess.run(command, capture_output=True, text=True, timeout=10)
            self.assertEqual(2, repeated.returncode)
            self.assertIn('拒绝覆盖', repeated.stderr)
            with Store.open_readonly(root) as store:
                self.assertEqual(before, [store.snapshot(t['id']) for t in store.list_tasks()])
