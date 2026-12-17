from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch

from backend.app.storage import directory_usage as index, storage_quota as quota


class DirectoryUsageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(index.close_all)
        self.wid = 'c'*32
        self.root = Path(tmp.name)
        self.folder = self.root/self.wid/'captures'
        self.folder.mkdir(parents=True)
        self.enterContext(patch.object(quota, 'STORAGE_ROOT', self.root))
        for i in range(150):
            (self.folder/f'{i}.jpg').write_bytes(b'abc')

    def test_fallback_includes_nested_directories_and_excludes_queue(self):
        self.assertEqual(quota._measure(self.wid), (450, 0, 150))
        nested = self.folder/'old'
        nested.mkdir()
        (nested/'file.jpg').write_bytes(b'aa')
        queue = self.folder.parent/'data/task_inputs'
        queue.mkdir(parents=True)
        (queue/'input.png').write_bytes(b'abc')
        self.assertEqual(quota._measure(self.wid), (452, 3, 151))
        with patch.object(index, 'usage', return_value=None):
            self.assertEqual(quota._measure(self.wid), (452, 3, 151))

    @unittest.skipUnless(os.name == 'nt', 'Windows filesystem notifications')
    def test_changes_and_replacements_do_not_rescan(self):
        initial = index.usage(self.folder, include_entries=True)
        self.assertEqual(initial[:2], (450, 150))
        with patch.object(index, '_start', side_effect=AssertionError('unexpected rescan')):
            new = self.folder/'new.jpg'
            new.write_bytes(b'1234567')
            self.assertEqual(quota._measure(self.wid), (457, 0, 151))
            new.replace(self.folder/'1.jpg')
            self.assertEqual(quota._measure(self.wid), (454, 0, 150))
            (self.folder/'0.jpg').unlink()
            (self.folder/'2.jpg').write_bytes(b'x')
            self.assertEqual(quota._measure(self.wid), (449, 0, 149))
            updated = dict(index.usage(self.folder, include_entries=True)[2])
            self.assertEqual(updated['2.jpg'][0], 1)
            self.assertNotIn('0.jpg', updated)
            self.assertEqual(len(initial[2]), 150)

    @unittest.skipUnless(os.name == 'nt', 'Windows filesystem notifications')
    def test_rename_changing_only_case_never_counts_twice(self):
        self.assertEqual(quota._measure(self.wid), (450, 0, 150))
        (self.folder/'1.jpg').rename(self.folder/'1.JPG')
        self.assertEqual(quota._measure(self.wid), (450, 0, 150))
        (self.folder/'1.JPG').unlink()
        self.assertEqual(quota._measure(self.wid), (447, 0, 149))

    @unittest.skipUnless(os.name == 'nt', 'Windows filesystem notifications')
    def test_notification_loss_triggers_full_scan(self):
        self.assertEqual(quota._measure(self.wid), (450, 0, 150))
        (self.folder/'extra').write_bytes(b'12345')
        with patch.object(index._Watch, 'changes', side_effect=OSError('overflow')):
            self.assertEqual(quota._measure(self.wid), (455, 0, 151))
        self.assertNotIn(self.folder, index._cache)
