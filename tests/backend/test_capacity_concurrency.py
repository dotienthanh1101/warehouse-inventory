"""Verify which operations may continue during a slow warehouse scan."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from backend.app.storage import server_capacity as capacity, storage_quota as quota


class CapacityTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.a, self.b = 'a'*32, 'b'*32
        for wid in (self.a, self.b):
            (self.root/wid/'data').mkdir(parents=True)
        self.enterContext(patch.object(quota, 'STORAGE_ROOT', self.root))
        self.enterContext(patch.object(quota, '_snapshots', quota.OrderedDict()))
        self.enterContext(patch.object(capacity, 'STORAGE_ROOT', self.root))
        self.store = MagicMock()
        connection = self.store.pool.connection.return_value.__enter__.return_value
        connection.execute.return_value.fetchall.return_value = [{'warehouse_id': self.a}]

    def check_scan(self, preview):
        entered, release = Event(), Event()
        measure = quota._measure

        def slow_scan(wid):
            if wid == self.a:
                entered.set()
                if not release.wait(10):
                    raise TimeoutError('scan was not released')
            return measure(wid)

        with patch.object(quota, '_measure', slow_scan), ThreadPoolExecutor(2) as pool:
            scan = pool.submit(capacity.capacity_status, self.store, allow_cached=preview)
            try:
                self.assertTrue(entered.wait(5))
                lock = quota._warehouse_lock(self.a)
                if lock.acquire(blocking=False):
                    lock.release()
                    self.fail('same warehouse was not protected')
                if preview:
                    other = pool.submit(quota.usage, self.b)
                    self.assertEqual(other.result(timeout=3)['file_count'], 0)
                elif capacity.capacity_lock.acquire(blocking=False):
                    capacity.capacity_lock.release()
                    self.fail('allocation lost its global lock')
            finally:
                release.set()
            self.assertEqual(scan.result(timeout=5)['warehouse_count'], 1)

    def test_admin_preview_allows_other_warehouse(self):
        self.check_scan(True)

    def test_allocation_remains_serialized(self):
        self.check_scan(False)

    def test_cached_preview_cannot_authorize_write_after_external_change(self):
        with patch.object(quota, '_measure', wraps=quota._measure) as measure:
            first = quota.usage(self.a, allow_cached=True)
            (self.root/self.a/'evidence.jpg').write_bytes(b'123')
            self.assertEqual(quota.usage(self.a, allow_cached=True), first)
            self.assertEqual(measure.call_count, 1)
            with self.assertRaises(HTTPException) as denied:
                quota.require_capture_capacity(first['remaining_bytes'], self.a)
            self.assertEqual(denied.exception.status_code, 507)
            self.assertEqual(measure.call_count, 2)
