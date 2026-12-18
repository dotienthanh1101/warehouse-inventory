"""Real ASGI middleware/routes + SQLite. Authentication and AI are explicit fixtures."""
import asyncio
import copy
import json as jsonlib
import sys
import types
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit
from uuid import uuid4
from fastapi import HTTPException
from test_inventory_trace import TraceFixture
from backend.app.core import warehouse_scope as scopes, database


class FixtureResponse:
    def __init__(self, status, headers, body):
        self.status_code = status
        self.headers = {k.decode('latin-1'): v.decode('latin-1') for k, v in headers}
        self.text = body.decode('utf-8')

    def json(self):
        return jsonlib.loads(self.text)


class ASGIFixtureClient:
    """Only test GET/PUT/POST. No sockets, lifespan, Starlette TestClient or HTTP client packages."""
    def __init__(self, app):
        self.app = app

    def request(self, method, url, *, headers=None, json=None):
        target = urlsplit(url)
        body = b'' if json is None else jsonlib.dumps(json).encode('utf-8')
        raw_headers = [(b'host', b'testserver')]
        raw_headers.extend((k.lower().encode('ascii'), v.encode('latin-1')) for k, v in (headers or {}).items())
        if json is not None:
            raw_headers += [(b'content-type', b'application/json'), (b'content-length', str(len(body)).encode('ascii'))]
        scope = {
            'type': 'http', 'asgi': {'version': '3.0', 'spec_version': '2.4'},
            'http_version': '1.1', 'method': method, 'scheme': 'http',
            'path': unquote(target.path), 'raw_path': target.path.encode('ascii'),
            'query_string': target.query.encode('ascii'), 'root_path': '',
            'headers': raw_headers, 'server': ('testserver', 80), 'client': ('127.0.0.1', 12345),
        }

        async def run():
            response_done = asyncio.Event()
            request_sent = False
            response_start = None
            chunks = []

            async def receive():
                nonlocal request_sent
                if not request_sent:
                    request_sent = True
                    return {'type': 'http.request', 'body': body, 'more_body': False}
                await response_done.wait()
                return {'type': 'http.disconnect'}

            async def send(message):
                nonlocal response_start
                if message['type'] == 'http.response.start':
                    response_start = message
                elif message['type'] == 'http.response.body':
                    chunks.append(message.get('body', b''))
                    if not message.get('more_body', False):
                        response_done.set()

            await asyncio.wait_for(self.app(scope, receive, send), timeout=15)
            if response_start is None or not response_done.is_set():
                raise AssertionError('Incomplete ASGI response')
            return FixtureResponse(response_start['status'], response_start.get('headers', []), b''.join(chunks))

        return asyncio.run(run())

    def get(self, url, **kwargs):
        return self.request('GET', url, **kwargs)

    def put(self, url, **kwargs):
        return self.request('PUT', url, **kwargs)

    def post(self, url, **kwargs):
        return self.request('POST', url, **kwargs)


class FixtureAuthStore:
    def __init__(self,identities):
        self.identities=identities
        self.settings=SimpleNamespace(origins=('http://127.0.0.1:5173',))
    def authenticate(self,token):
        if token not in self.identities:raise HTTPException(401,'Fixture session required')
        return self.identities[token]
    def csrf_token(self,token):return 'test-csrf-'+token


class TraceHTTPTests(TraceFixture):
    @classmethod
    def setUpClass(cls):
        stub=types.ModuleType('backend.app.vision.box_analysis');stub.analyze_frame=lambda frame: {}
        previous=sys.modules.get(stub.__name__)
        sys.modules[stub.__name__]=stub
        try:
            from backend.app.daily_api import app
        finally:
            if previous is None:sys.modules.pop(stub.__name__,None)
            else:sys.modules[stub.__name__]=previous
        cls.app=app

    def setUp(self):
        super().setUp()
        other={**self.identity,'user_id':uuid4().hex,'warehouse_id':uuid4().hex,'username':'trace-fixture-b'}
        with scopes.warehouse_scope(other['warehouse_id']):database.initialize_database()
        self.app.state.auth_store=FixtureAuthStore({'test-user-a':self.identity,'test-user-b':other,
             'test-admin':{'role':'admin','warehouse_id':None,'user_id':uuid4().hex}})
        self.app.state.account_gates={}
        self.client=ASGIFixtureClient(self.app)
        self.headers={'Origin':'http://127.0.0.1:5173','Cookie':'warehouse_session=test-user-a','X-CSRF-Token':'test-csrf-test-user-a'}

    def test_open_draft_has_no_discard_action_and_does_not_block_finalizing(self):
        from backend.app.inventory.review_api import save_review
        doc, _, _ = self.prepare()
        save_review(doc)
        rid = doc['review_id']
        path = self.folder / 'data/reviews' / f'{rid}.json'
        original = path.read_bytes()
        response = self.client.post(f'/api/reviews/{rid}/discard', headers=self.headers,
                                    json=dict(session_id=self.sid, revision=2, reason='test'))
        self.assertEqual(response.status_code, 404, response.text)
        close = f'/api/inventory/sessions/{self.sid}/finalize'
        body = dict(confirm_full_coverage=True, expected_receipt_count=0, confirm_empty=True)
        response = self.client.post(close, headers=self.headers, json=body)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(path.read_bytes(), original)

    def test_previous_cancellation_stays_inactive_without_mutating_history(self):
        from backend.app.inventory.review_api import save_review, read_review
        doc, _, _ = self.prepare()
        save_review(doc)
        with database.get_connection() as c:
            self.assertNotIn('discarded_at', {row[1] for row in c.execute('PRAGMA table_info(inventory_drafts)')})
            c.execute('ALTER TABLE inventory_drafts ADD COLUMN discarded_at TEXT')
            c.execute('UPDATE inventory_drafts SET discarded_at=? WHERE review_id=?', ('legacy', doc['review_id']))
            self.assertEqual(database.session_draft_paths(c, self.folder/'data/reviews', self.sid), {})
        with self.assertRaises(HTTPException) as error:
            read_review(doc['review_id'])
        self.assertEqual(error.exception.status_code, 409)
        self.finalize(0)

    def test_catalog_uses_index_and_rechecks_changed_and_legacy_files(self):
        from backend.app.catalog import catalog_service as catalog
        from backend.app.inventory.review_api import save_review
        doc, _, _ = self.prepare()
        doc['human_review']['boxes'][0]['marker_id'] = 198
        save_review(doc)
        folder = self.folder/'data/reviews'
        with database.get_connection() as c:
            with patch.object(catalog.os, 'scandir', side_effect=AssertionError('unexpected scan')):
                self.assertTrue(catalog._used(c, 198))
            with patch.object(catalog, 'checked_file', side_effect=AssertionError('unexpected read')):
                self.assertFalse(catalog._used(c, 199))
            path = folder/(doc['review_id']+'.json')
            path.write_text('{"analysis":{"markers":[{"marker_id":199}]}}', encoding='utf8')
            self.assertTrue(catalog._used(c, 199))
            legacy = folder/(uuid4().hex+'.json')
            legacy.write_text('{"analysis":{"markers":[{"marker_id":200}]}}', encoding='utf8')
            self.assertTrue(catalog._used(c, 200))
            legacy.write_text('{', encoding='utf8')
            with self.assertRaisesRegex(ValueError, legacy.stem):
                catalog._used(c, 201)

    def test_camera_api_and_inventory_share_one_reader(self):
        from backend.app import main
        from backend.app.camera import reader, camera_api
        from backend.app.inventory import review_api
        self.assertIs(main.camera, reader.camera)
        self.assertIs(camera_api.camera, reader.camera)
        self.assertIs(review_api.camera, reader.camera)
        self.assertIs(review_api.capture_lock, reader.capture_lock)
        self.assertIs(review_api.CAPTURE_DIR, reader.CAPTURE_DIR)
        with patch.object(reader.camera, 'status', return_value={'source':'lan','ready':False}):
            response = self.client.get('/api/camera/status', headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'source':'lan','ready':False})
        self.assertEqual(response.headers['cache-control'], 'no-store')

    def test_public_operations_are_unique_and_keep_their_methods(self):
        routes = self.app.openapi()['paths']
        for path, methods in {
            '/api/inventory/days': {'get', 'post'},
            '/api/inventory/days/{day_id}/finalize': {'post'},
            '/api/inventory/sessions/{session_id}/finalize': {'post'},
            '/api/camera/status': {'get'},
            '/api/storage': {'get'},
            '/api/reviews/{review_id}/confirm': {'post'},
        }.items():
            self.assertEqual(set(routes[path]), methods)
        operations = [value['operationId'] for group in routes.values() for value in group.values()]
        self.assertEqual(len(operations), len(set(operations)))

    def test_route_auth_tenant_and_cache(self):
        self.record(self.prepare());self.finish();url=f'/api/inventory/days/{self.day}/trace?marker_id=23'
        self.assertEqual(self.client.get(url).status_code,401)
        self.assertEqual(self.client.get(url,headers={'Cookie':'warehouse_session=test-user-b'}).status_code,404)
        self.assertEqual(self.client.get(url,headers={'Cookie':'warehouse_session=test-admin'}).status_code,403)
        r=self.client.get(url,headers=self.headers);self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.headers['cache-control'],'no-store');self.assertEqual(r.json()['warehouse_id'],self.wid)

    def test_weekly_summary_only_includes_closed_days(self):
        def summary():
            result = self.client.get('/api/inventory/days',headers=self.headers)
            self.assertEqual(result.status_code,200,result.text)
            return result.json()['weekly_stock']
        self.assertEqual(summary(),{})
        self.record(self.prepare())
        self.finish()
        self.assertEqual(summary()[self.day]['total'],2)

    def test_restart_fails_interrupted_work_and_never_requeues_it(self):
        from backend.app.tasks.image_tasks import ImageTasks, SCHEMA
        from unittest.mock import MagicMock
        store = MagicMock()
        connection = store.pool.connection.return_value.__enter__.return_value
        rows = [{'task_id': uuid4().hex, 'warehouse_id': self.wid} for _ in range(3)]
        connection.execute.return_value.fetchall.return_value = rows
        tasks = ImageTasks(store)
        with patch.object(tasks, 'cleanup') as cleanup:
            tasks._interrupted()
        self.assertNotIn('attempts', SCHEMA)
        updates = [call.args[0] for call in connection.execute.call_args_list if call.args[0] != SCHEMA]
        self.assertEqual(len(updates), 1)
        self.assertIn("SET state='failed'", updates[0])
        self.assertIn("state IN ('preparing','queued','running')", updates[0])
        self.assertEqual([call.args[0] for call in cleanup.call_args_list], rows)

    def test_quota_separates_nested_inputs_and_rechecks_cached_rejection(self):
        from backend.app.storage import storage_quota as quota
        with patch.object(quota, 'STORAGE_ROOT', self.root), patch.object(quota, 'require_disk_space'):
            before = quota.usage(self.wid)
            nested = self.folder/'data/task_inputs/sub'
            nested.mkdir(parents=True, exist_ok=True)
            (nested/'sample.png').write_bytes(b'12345')
            evidence = self.folder/'captures/sample.jpg'
            evidence.write_bytes(b'abc')
            current = quota.usage(self.wid)
            self.assertEqual(current['used_bytes'], before['used_bytes'] + 3)
            self.assertEqual(current['file_count'], before['file_count'] + 1)
            self.assertEqual(current['temporary_bytes'], before['temporary_bytes'] + 5)
            evidence.unlink()
            remaining = current['remaining_bytes'] + 1
            self.assertEqual(quota.require_capture_capacity(remaining, self.wid, preview=True)
                             ['used_bytes'], before['used_bytes'])

    def test_uncertain_draft_preserves_jpeg_and_releases_capture_lock(self):
        import numpy as np
        from backend.app.inventory import review_api
        from backend.app.storage import storage_quota
        from fastapi import Response
        rid = uuid4().hex
        frame = np.zeros((100, 160, 3), dtype=np.uint8)
        with (patch.object(review_api, 'analyze_frame', return_value={'width':160,'height':100}),
              patch.object(review_api.camera, 'is_current', return_value=True),
              patch.object(review_api, 'save_review', side_effect=HTTPException(409, 'conflict')),
              patch.object(review_api, 'review_path', side_effect=PermissionError()),
              patch.object(storage_quota, 'STORAGE_ROOT', self.root),
              patch.object(storage_quota, 'require_disk_space')):
            with self.assertRaises(HTTPException) as exc:
                review_api.capture_review_work(Response(), review_api.CaptureOptions(session_id=self.sid),
                                               (frame, {'sequence':1}, 7), rid)
            self.assertEqual(exc.exception.status_code, 409)
            self.assertTrue((self.folder/'captures'/f'review_{rid}_frame1.jpg').is_file())
            self.assertTrue(review_api.capture_lock.acquire(blocking=False))
            review_api.capture_lock.release()

    def test_capture_keeps_original_warnings_and_rejects_existing_evidence(self):
        import numpy as np
        from backend.app.inventory import review_api
        from backend.app.storage import storage_quota
        from fastapi import Response
        rid = uuid4().hex
        frame = np.zeros((100,160,3), dtype=np.uint8)
        def capture():
            return review_api.capture_review_work(Response(), review_api.CaptureOptions(session_id=self.sid),
                                                  (frame, {'sequence':1}, 7), rid)
        with (patch.object(review_api, 'analyze_frame', return_value={'width':160,'height':100,'warnings':['detector']}),
              patch.object(review_api.camera, 'is_current', return_value=True),
              patch.object(storage_quota, 'STORAGE_ROOT', self.root),
              patch.object(storage_quota, 'require_disk_space')):
            doc = capture()
            self.assertEqual(doc['analysis']['warnings'], ['detector'])
            self.assertNotIn('capture_quality', doc)
            self.assertNotIn('recovered_snapshot', doc)
            with self.assertRaises(HTTPException) as error:
                capture()
            self.assertEqual(error.exception.status_code, 409)
            self.assertTrue((self.folder/'captures'/f'review_{rid}_frame1.jpg').is_file())

    def test_indexed_drafts_are_session_scoped_and_missing_files_fail_closed(self):
        from backend.app.inventory.review_api import save_review
        from backend.app.inventory.session_insights_service import get_session_insights
        from backend.app.comparison.duplicate_repository import load_session_history
        doc, _, _ = self.prepare()
        save_review(doc)
        with database.get_connection() as connection:
            other = database.session_draft_paths(connection, self.folder/'data/reviews', uuid4().hex)
            self.assertEqual(other,{})
        (self.folder/'data/reviews'/(doc['review_id']+'.json')).unlink()
        self.assertIsNone(get_session_insights(self.sid)['totals']['work_count'])
        history = load_session_history(self.sid, {'review_id':'other'})
        self.assertEqual(history['excluded_draft_count'], 1)
        self.assertEqual(history['references'], [])

    def test_real_correction_and_confirmation_capture_authenticated_actor(self):
        prepared=self.prepare();doc=copy.deepcopy(prepared[0]);boxes=doc['human_review']['boxes']
        doc.update(revision=1,human_review=None,correction_history=[],review_status='draft',inventory_recorded=False)
        rid=doc['review_id'];path=self.folder/'data/reviews'/f'{rid}.json';path.write_text(jsonlib.dumps(doc))
        r=self.client.put(f'/api/reviews/{rid}/correction',headers=self.headers,json={'revision':1,'boxes':boxes,'assignments':{},'note':''})
        self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['human_review']['reviewed_by']['user_id'],self.identity['user_id'])
        r=self.client.post(f'/api/reviews/{rid}/duplicate-check',headers=self.headers,json={'session_id':self.sid,'revision':2})
        self.assertEqual(r.status_code,409,r.text)
        # Worker invokes the shared core, HTTP clients must use the task queue.
        from backend.app.inventory.review_api import duplicate_check_review, DuplicateCheckRequest
        from fastapi import Response
        with scopes.warehouse_scope(self.wid):
            checked=duplicate_check_review(rid,DuplicateCheckRequest(session_id=self.sid,revision=2),Response())
        body={'session_id':self.sid,'revision':2,'check_id':checked['check_id'],'confirm_new_boxes':True,
              'decisions':[{'box_id':b['box_id'],'decision':'new'} for b in boxes]}
        forged={**body,'confirmed_by':{'user_id':'forged-user'}}
        self.assertEqual(self.client.post(f'/api/reviews/{rid}/confirm',headers=self.headers,json=forged).status_code,422)
        r=self.client.post(f'/api/reviews/{rid}/confirm',headers=self.headers,json=body)
        self.assertEqual(r.status_code,200,r.text)
        first=jsonlib.loads(self.sql('SELECT reviewed_payload_json FROM inventory_review_receipts')[0][0])
        self.assertEqual(first['confirmation']['confirmed_by']['user_id'],self.identity['user_id'])
        again=self.client.post(f'/api/reviews/{rid}/confirm',headers=self.headers,json=body)
        self.assertTrue(again.json()['receipt']['already_recorded'])
        self.assertEqual(jsonlib.loads(self.sql('SELECT reviewed_payload_json FROM inventory_review_receipts')[0][0]),first)
        self.finish();r=self.client.get(f'/api/inventory/days/{self.day}/trace?marker_id=23',headers=self.headers)
        self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['receipts'][0]['confirmed_by']['user_id'],self.identity['user_id'])

    def test_schema_validates_trace_query(self):
        r=self.client.get(f'/api/inventory/days/{self.day}/trace?marker_id=250',headers=self.headers)
        self.assertEqual(r.status_code,422)
        r=self.client.get(f'/api/inventory/days/{self.day}/trace?marker_id=23&limit=51',headers=self.headers)
        self.assertEqual(r.status_code,422)

    def test_origin_and_csrf_still_required_for_correction(self):
        doc,_,_=self.prepare();rid=doc['review_id']
        self.assertEqual(self.client.put(f'/api/reviews/{rid}/correction',headers={'Cookie':'warehouse_session=test-user-a'},json={}).status_code,403)
        self.assertEqual(self.client.put(f'/api/reviews/{rid}/correction',headers={**self.headers,'X-CSRF-Token':'invalid'},json={}).status_code,403)
