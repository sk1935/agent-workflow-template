import errno
from pathlib import Path
from unittest.mock import patch
from agent_workflow import Conflict
from agent_workflow.channels import channel_for, project_lock
from agent_workflow.channels import folder
from support import StoreCase


class FolderTests(StoreCase):
    def setUp(self):
        super().setUp()
        self.artifact, self.approval, self.delivery_row = self.delivery()
        self.did = self.delivery_row['id']
        self.source = self.root / self.artifact['path']
        _, self.primary, self.alt, self.tmp = folder.candidates(self.store, self.did)

    def test_channel_dispatch_and_project_lock_identity(self):
        self.assertIsNotNone(channel_for('folder:' + str(self.root)))
        for destination in ('local:x', 'folder:relative', 'folder:', None, 'folder:/a\0b'):
            self.assertIsNone(channel_for(destination))
        self.assertIs(project_lock(self.root), project_lock(self.root / '.'))

    def test_normal_delivery_and_receipt(self):
        row = folder.deliver(self.store, self.did)
        self.assertEqual('confirmed', row['status'])
        self.assertEqual(self.source.read_bytes(), self.primary.read_bytes())
        self.assertEqual(self.approval['destination'], row['received_destination'])
        self.assertEqual('delivered', self.store.task('T')['status'])
        self.assertFalse(self.tmp.exists())
        with self.assertRaises(Conflict):
            folder.deliver(self.store, self.did)
        with self.assertRaises(Conflict):
            folder.reconcile(self.store, self.did)

    def test_existing_same_content_not_rewritten(self):
        self.primary.write_bytes(self.source.read_bytes())
        inode = self.primary.stat().st_ino
        with patch.object(folder.os, 'link', side_effect=AssertionError('must not publish')):
            self.assertEqual('confirmed', folder.deliver(self.store, self.did)['status'])
        self.assertEqual(inode, self.primary.stat().st_ino)
        event = next(e for e in self.store.history('T') if e['kind'] == 'delivery.result')
        self.assertEqual('folder:found:' + str(self.primary), event['payload']['evidence_id'])

    def test_primary_conflict_uses_alt(self):
        self.primary.write_text('keep')
        self.assertEqual('confirmed', folder.deliver(self.store, self.did)['status'])
        self.assertEqual('keep', self.primary.read_text())
        self.assertEqual(self.source.read_bytes(), self.alt.read_bytes())

    def test_existing_alt_same_content(self):
        self.primary.write_text('keep')
        self.alt.write_bytes(self.source.read_bytes())
        self.assertEqual('confirmed', folder.deliver(self.store, self.did)['status'])
        self.assertEqual('keep', self.primary.read_text())

    def test_both_conflict_preserves_files(self):
        self.primary.write_text('keep1')
        self.alt.write_text('keep2')
        row = folder.deliver(self.store, self.did)
        self.assertEqual('not_sent', row['status'])
        self.assertEqual('folder:target-exists', row['evidence_id'])
        self.assertEqual('keep1', self.primary.read_text())
        self.assertEqual('keep2', self.alt.read_text())
        self.assertFalse(self.tmp.exists())

    def test_missing_directory(self):
        path = self.root / 'absent'
        self.store.db.execute('UPDATE approvals SET destination=?', ('folder:' + str(path),))
        row = folder.deliver(self.store, self.did)
        self.assertEqual('folder:missing-directory', row['evidence_id'])
        self.assertEqual('not_sent', row['status'])
        self.assertFalse(path.exists())

    def test_changed_before_begin_is_conflict_and_still_queued(self):
        self.source.write_text('changed')
        with self.assertRaises(Conflict):
            folder.deliver(self.store, self.did)
        self.assertEqual('queued', self.store.delivery_context(self.did)['delivery']['status'])

    def test_changed_after_begin_is_not_sent(self):
        original = self.store.begin_send
        def begin(identity):
            row = original(identity)
            self.source.write_text('changed')
            return row
        with patch.object(self.store, 'begin_send', begin):
            row = folder.deliver(self.store, self.did)
        self.assertEqual('not_sent', row['status'])
        self.assertEqual('folder:artifact-changed', row['evidence_id'])
        self.assertFalse(self.primary.exists())

    def test_prepublication_error_cleans_temp_no_fallback(self):
        with patch.object(folder.os, 'link', side_effect=OSError(errno.EXDEV, 'no hard links')):
            row = folder.deliver(self.store, self.did)
        self.assertEqual('not_sent', row['status'])
        self.assertEqual('folder:error:OSError', row['evidence_id'])
        self.assertFalse(self.tmp.exists())
        self.assertFalse(self.primary.exists())

    def test_existing_temp_is_not_overwritten_and_is_cleaned_on_failure(self):
        self.tmp.write_text('old attempt')
        row = folder.deliver(self.store, self.did)
        self.assertEqual('not_sent', row['status'])
        self.assertFalse(self.tmp.exists())
        self.assertFalse(self.primary.exists())

    def test_target_creation_race_reselects_once(self):
        link = folder.os.link
        def race(source, target):
            if target == self.primary:
                self.primary.write_text('concurrent content')
                raise FileExistsError('race')
            return link(source, target)
        with patch.object(folder.os, 'link', race):
            self.assertEqual('confirmed', folder.deliver(self.store, self.did)['status'])
        self.assertEqual('concurrent content', self.primary.read_text())
        self.assertEqual(self.source.read_bytes(), self.alt.read_bytes())
        self.assertFalse(self.tmp.exists())

    def test_postpublication_error_is_uncertain_and_reconcilable(self):
        with patch.object(folder, '_fsync_directory', side_effect=OSError('injected after link')):
            row = folder.deliver(self.store, self.did)
        self.assertEqual('uncertain', row['status'])
        self.assertEqual(self.source.read_bytes(), self.primary.read_bytes())
        self.assertEqual('confirmed', folder.reconcile(self.store, self.did)['status'])

    def test_receipt_failure_is_never_not_sent(self):
        with patch.object(self.store, 'record_receipt', side_effect=OSError('receipt persistence failed')):
            row = folder.deliver(self.store, self.did)
        self.assertEqual('uncertain', row['status'])
        self.assertEqual('confirmed', folder.reconcile(self.store, self.did)['status'])

    def test_reopened_target_hash_mismatch_stays_uncertain(self):
        original = self.store.record_send_result
        def result(*args, **kwargs):
            original(*args, **kwargs)
            self.primary.write_text('changed at receiver')
        with patch.object(self.store, 'record_send_result', result):
            row = folder.deliver(self.store, self.did)
        self.assertEqual('uncertain', row['status'])
        self.assertEqual('uncertain', folder.reconcile(self.store, self.did)['status'])

    def test_crash_after_begin_missing_target_does_not_prove_not_sent(self):
        self.store.begin_send(self.did)
        self.tmp.write_text('interrupted temporary')
        before = self.store.delivery_context(self.did)['delivery']
        self.assertEqual(before, folder.reconcile(self.store, self.did))
        self.assertFalse(self.tmp.exists())
        self.store.confirm_not_sent(self.did, actor=self.me, evidence='Independent check')
        self.assertEqual('confirmed', folder.deliver(self.store, self.did)['status'])

    def test_crash_after_begin_with_target_reconciles(self):
        self.store.begin_send(self.did)
        self.alt.write_bytes(self.source.read_bytes())
        self.assertEqual('confirmed', folder.reconcile(self.store, self.did)['status'])

    def test_failed_uncertain_persistence_after_publish_keeps_sending(self):
        with patch.object(self.store, 'record_send_result', side_effect=OSError('storage unavailable')):
            row = folder.deliver(self.store, self.did)
        self.assertEqual('sending', row['status'])
        self.assertEqual('confirmed', folder.reconcile(self.store, self.did)['status'])
