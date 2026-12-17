"""Long-lived local ASGI + SQLite probe. Uses fixture identities and temporary warehouses."""
import argparse
import json
import os
from pathlib import Path
import sys
import time
from datetime import datetime, timezone
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds', type=int, default=86400)
    parser.add_argument('--interval', type=int, default=30)
    args = parser.parse_args()
    if not 1 <= args.interval <= args.seconds <= 259200:
        parser.error('Require 1 <= interval <= seconds <= 259200')
    for key in list(os.environ):
        if key.startswith('WAREHOUSE_'):
            del os.environ[key]
    sys.path[:0] = [str(ROOT), str(ROOT / 'tests/backend')]
    from test_trace_http import TraceHTTPTests

    out = ROOT / 'docs/test_reports' / ('soak_' + uuid4().hex[:12])
    out.mkdir(parents=True)
    print(out, flush=True)
    report = dict(scope='ASGI + SQLite, fixture auth, no GPU/camera/PostgreSQL',
                  pid=os.getpid(), status='running', target_seconds=args.seconds,
                  interval_seconds=args.interval, cycles=0, max_cycle_ms=0, max_gap_s=0)
    started = time.monotonic()

    def save():
        report['last_probe_utc'] = datetime.now(timezone.utc).isoformat()
        report['elapsed_seconds'] = round(time.monotonic() - started, 2)
        tmp = out / 'progress.tmp'
        tmp.write_text(json.dumps(report, indent=2), encoding='utf8')
        tmp.replace(out / 'progress.json')

    case = TraceHTTPTests()
    try:
        case.setUpClass()
        try:
            case.setUp()
            case.record(case.prepare())
            case.finish()
            url = f'/api/inventory/days/{case.day}/trace?marker_id=23'
            previous = started = time.monotonic()
            while True:
                now = time.monotonic()
                report['max_gap_s'] = max(report['max_gap_s'], round(now - previous, 2))
                previous = now
                if now - started > args.seconds + 2 * args.interval + 30:
                    raise TimeoutError('Probe interrupted or computer suspended')
                if report['max_gap_s'] > 2 * args.interval + 30:
                    raise TimeoutError('Missed probe interval')
                get = case.client.get
                case.assertEqual(get(url).status_code, 401)
                case.assertEqual(get(url, headers={'Cookie': 'warehouse_session=test-user-b'}).status_code, 404)
                result = get(url, headers=case.headers)
                case.assertEqual(result.status_code, 200)
                case.assertEqual(result.json()['warehouse_id'], case.wid)
                case.assertEqual(result.headers['cache-control'], 'no-store')
                days = get('/api/inventory/days', headers=case.headers)
                case.assertEqual(days.status_code, 200)
                case.assertEqual(days.json()['weekly_stock'][case.day]['total'], 2)
                report['cycles'] += 1
                report['max_cycle_ms'] = max(report['max_cycle_ms'], round(1000 * (time.monotonic() - now), 2))
                save()
                if now - started >= args.seconds:
                    break
                time.sleep(max(0, min(now + args.interval, started + args.seconds) - time.monotonic()))
        finally:
            case.tearDown()
            if not case.doCleanups():
                raise RuntimeError('Fixture cleanup failed')
            case.tearDownClass()
        report['status'] = 'passed'
    except BaseException as exc:
        report.update(status='failed', error=type(exc).__name__)
        raise
    finally:
        save()


if __name__ == '__main__':
    main()
