"""Exercise real filesystem and SQLite reads on disposable 5,000-pair fixtures."""
import io
import json
from pathlib import Path
import statistics
import sys
import tempfile
import time
from unittest.mock import patch
from uuid import uuid4

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from backend.app.catalog import catalog_service
from backend.app.core import database, warehouse_scope
from backend.app.storage import directory_usage, storage_quota


def timed(fn, samples=15):
    times = []
    for _ in range(samples):
        started = time.perf_counter()
        result = fn()
        times.append((time.perf_counter()-started)*1000)
    return result, round(statistics.median(times), 3)


def run(folder, wid, count):
    captures = folder/wid/'captures'
    reviews = folder/wid/'data/reviews'
    for path in (captures, reviews):
        path.mkdir(parents=True)
    image = io.BytesIO()
    Image.new('RGB', (640, 480), 'white').save(image, 'JPEG')
    database.initialize_database()
    from backend.app.inventory.daily_inventory_service import create_day
    from backend.app.inventory.daily_session_service import create_daily_session
    day = create_day({i: 0 for i in range(1,31)})
    sid = create_daily_session(day['day_id'], 'Scale test')['session_id']
    with database.get_connection() as c:
        for i in range(count):
            rid = uuid4().hex
            (captures/(rid+'.jpg')).write_bytes(image.getvalue())
            path = reviews/(rid+'.json')
            doc = dict(review_id=rid, session_id=sid, revision=1,
                       analysis=dict(markers=[dict(marker_id=199)], boxes=[]))
            path.write_text(json.dumps(doc), encoding='utf8')
            info = path.stat()
            database.index_draft(c, rid, sid, 1)
            c.execute('INSERT INTO draft_product_usage VALUES (?,?,?,?)',
                      (rid, info.st_size, info.st_mtime_ns, '[199]'))

    def measure():
        return storage_quota._measure(wid)

    with patch.object(directory_usage, 'usage', return_value=None):
        reference, full = timed(measure)
    first, cold = timed(measure, 1)
    hot, warm = timed(measure)
    assert first == hot == reference and reference[2] >= 2*count
    with database.get_connection() as c:
        other = uuid4().hex
        paths, discovery = timed(lambda: database.session_draft_paths(c, reviews, other, refresh=True))
        assert not paths
        assert len(database.session_draft_paths(c, reviews, sid)) == count
        with patch.object(catalog_service, 'checked_file', side_effect=AssertionError('reread draft')):
            assert catalog_service._used(c, 199)
            assert not catalog_service._used(c, 200)
        path.write_text('{"analysis":{"markers":[{"marker_id":200}]}}', encoding='utf8')
        assert catalog_service._used(c, 200)
        older = reviews/(uuid4().hex+'.json')
        older.write_text('{}', encoding='utf8')
        assert database.session_draft_paths(c, reviews, other, refresh=True) == {older.stem: older}
    changes = []
    for i in range(20):
        new = captures/(uuid4().hex+'.jpg')
        new.write_bytes(image.getvalue())
        actual, ms = timed(measure, 1)
        changes.append(ms)
        with patch.object(directory_usage, 'usage', return_value=None):
            assert actual == measure()
        new.unlink()
    return dict(scope='Temporary SQLite warehouse, generated JPEG and JSON fixtures',
                images=count, drafts=count, physical_files=reference[2], measured_bytes=reference[0],
                full_scan_median_ms=full, first_index_ms=cold, warm_median_ms=warm,
                changed_median_ms=round(statistics.median(changes),3),
                empty_session_discovery_median_ms=discovery, verified_changes=len(changes))


if __name__ == '__main__':
    wid = uuid4().hex
    with tempfile.TemporaryDirectory(prefix='wi_scale_',dir=ROOT/'docs/test_reports') as tmp:
        with (patch.object(storage_quota,'STORAGE_ROOT',Path(tmp)),
              patch.object(warehouse_scope,'STORAGE_ROOT',Path(tmp)),
              warehouse_scope.warehouse_scope(wid)):
            try:
                result = run(Path(tmp),wid,5000)
            finally:
                directory_usage.close_all()
    out = ROOT/'docs/test_reports'/('storage_scale_'+uuid4().hex[:10]+'.json')
    with out.open('x',encoding='utf8') as f:
        json.dump(result,f,indent=2)
    print(out, result)
