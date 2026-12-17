"""Exercise actual candidate services with temporary SQLite warehouses and a fake readonly PG pool."""
import argparse,asyncio,hashlib,json,os,sys,tempfile,unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
PARSER=argparse.ArgumentParser();PARSER.add_argument('--project',type=Path,required=True);PARSER.add_argument('--report',type=Path)
args=PARSER.parse_args();root=args.project.resolve();TEMP=tempfile.TemporaryDirectory(prefix='session-insights-check-');os.environ['WAREHOUSE_STORAGE_ROOT']=TEMP.name
sys.path.insert(0,str(root))
from backend.app.core import database, warehouse_scope as scope
from backend.app.inventory import session_insights_service as service, session_insights_api as api
from fastapi import FastAPI,HTTPException
STAMP='2026-11-13T01:00:00+00:00'
class Tests(unittest.TestCase):
 def setUp(self):
  self.wid=uuid4().hex;self.ctx=scope.warehouse_scope(self.wid);self.ctx.__enter__();self.addCleanup(self.ctx.__exit__,None,None,None)
  database.initialize_database();self.sid=uuid4().hex;self.day=uuid4().hex;self.prev=uuid4().hex
  self.docs=Path(os.fspath(service.REVIEWS));self.docs.mkdir(parents=True,exist_ok=True)
  with database.get_connection() as c:
   c.execute("INSERT INTO inventory_days(day_id,business_date,status,opened_at,closed_at) VALUES (?,?,'closed',?,?)",(self.prev,'2026-11-12',STAMP,STAMP))
   c.execute("INSERT INTO inventory_day_closing_items VALUES (?,?,?,?,?,?,?,?)",(self.prev,1,'SP-001','Item',10,0,0,10))
   c.execute("INSERT INTO inventory_days(day_id,business_date,status,opened_at) VALUES (?,?,'open',?)",(self.day,'2026-11-13',STAMP))
   c.execute("INSERT INTO inventory_day_opening_items VALUES (?,?,?,?,?)",(self.day,1,'SP-001','Item',12))
   c.execute("INSERT INTO inventory_sessions(session_id,name,status,started_at) VALUES (?,?,'open',?)",(self.sid,'Fixture',STAMP))
   c.execute('INSERT INTO inventory_day_sessions(session_id,day_id,session_order) VALUES (?,?,1)',(self.sid,self.day))
 def receipt(self,new=2,duplicate=2,legacy=False):
  rid=uuid4().hex;decisions=[{'box_id':f'n{i}','decision':'new'} for i in range(new)]+[{'box_id':f'd{i}','decision':'duplicate'} for i in range(duplicate)]
  payload={} if legacy else {'duplicate_resolution':{'decisions':decisions}}
  with database.get_connection() as c:
   c.execute('INSERT INTO inventory_review_receipts VALUES (?,?,?,?,?,?,?,?,?)',(rid,self.sid,1,STAMP,new,'/api/captures/fixture.jpg',100,100,json.dumps(payload)))
   for i in range(new):c.execute('INSERT INTO inventory_box_instances VALUES (?,?,?,?,?,?,?,?,?,?,?)',(uuid4().hex,rid,f'n{i}',1,0,0,10,10,'SP-001','Item',''))
  return rid
 def draft(self,session_id=None,human=None):
  rid=uuid4().hex;(self.docs/(rid+'.json')).write_text(json.dumps({'review_id':rid,'session_id':session_id or self.sid,'created_at':STAMP,'revision':1,'human_review':human}));return rid
 def read(self,tasks=()):return service.get_session_insights(self.sid,tasks)
 def test_open_ratio_no_final_increase(self):
  self.receipt();v=self.read();self.assertEqual(v['totals']['recorded_boxes'],2);self.assertEqual(v['previous_day']['ratio_percent'],20);self.assertEqual(v['previous_day']['reference_total'],10);self.assertIsNone(v['previous_day']['difference']);self.assertIsNone(v['previous_day']['change_percent']);self.assertEqual(v['reference']['total'],12)
 def test_finalized_difference(self):
  self.receipt(12,0)
  with database.get_connection() as c:
   c.execute("UPDATE inventory_sessions SET status='closed',ended_at=? WHERE session_id=?",(STAMP,self.sid));c.execute('UPDATE inventory_day_sessions SET finalized_at=? WHERE session_id=?',(STAMP,self.sid));c.execute('INSERT INTO inventory_session_stock VALUES (?,?,?,?,?)',(self.sid,1,'SP-001','Item',12))
  value=self.read()['previous_day'];self.assertEqual(value['ratio_percent'],120);self.assertEqual(value['change_percent'],20);self.assertEqual(value['difference'],2)
 def test_missing_calendar_day_never_uses_an_older_report(self):
  with database.get_connection() as c:c.execute("UPDATE inventory_days SET business_date='2026-11-10' WHERE day_id=?",(self.prev,))
  value=self.read()['previous_day'];self.assertEqual(value['business_date'],'2026-11-12');self.assertIsNone(value['reference_total']);self.assertIsNone(value['ratio_percent'])
 def test_zero_reference_not_division_error(self):
  with database.get_connection() as c:c.execute('UPDATE inventory_day_closing_items SET opening_quantity=0,closing_quantity=0 WHERE day_id=?',(self.prev,))
  self.receipt();v=self.read()['previous_day'];self.assertEqual(v['reference_total'],0);self.assertIsNone(v['ratio_percent']);self.assertIsNone(v['change_percent'])
 def test_duplicate_totals_whole_session_and_receipt_authoritative(self):
  r1=self.receipt(2,3);self.receipt(1,4);self.draft();(self.docs/(r1+'.json')).write_text('{broken')
  v=self.read();self.assertEqual(v['totals']['duplicate_boxes'],7);self.assertEqual(v['totals']['receipt_count'],2);self.assertEqual(v['totals']['pending_reviews'],1);self.assertEqual(v['totals']['unreadable_reviews'],0)
 def test_all_duplicate_receipt_adds_zero_new_boxes(self):
  self.receipt(0,3);v=self.read();self.assertEqual(v['totals']['recorded_boxes'],0);self.assertEqual(v['totals']['receipt_count'],1);self.assertEqual(v['totals']['duplicate_boxes'],3)
 def test_legacy_receipts_are_unknown_not_fake_zero(self):
  self.receipt(1,0,True);v=self.read();self.assertIsNone(v['totals']['duplicate_boxes']);self.assertEqual(v['totals']['unknown_receipts'],1)
 def test_active_compare_not_double_counted_and_capture_visible(self):
  rid=self.draft();self.draft(human={'boxes':[{'reviewed':True}]});self.draft(uuid4().hex)
  tasks=[{'task_id':uuid4().hex,'session_id':self.sid,'review_id':rid,'state':'running','created_at':STAMP},{'task_id':uuid4().hex,'session_id':self.sid,'state':'queued','created_at':STAMP}]
  v=self.read(tasks);self.assertEqual(v['totals']['pending_reviews'],2);self.assertEqual(v['totals']['work_count'],3);self.assertEqual(v['totals']['processing_count'],2)
 def test_unreadable_review_does_not_fabricate_complete_totals(self):
  (self.docs/(uuid4().hex+'.json')).write_text('{broken');v=self.read();self.assertIsNone(v['totals']['pending_reviews']);self.assertIsNone(v['totals']['work_count']);self.assertEqual(v['totals']['unreadable_reviews'],1)
 def test_detail_paging_ten_records(self):
  for _ in range(23):self.draft()
  v=self.read();self.assertEqual(service.insight_details(v,'pending',10)['total'],23);self.assertEqual(len(service.insight_details(v,'pending',10)['items']),10);self.assertEqual(len(service.insight_details(v,'pending',20)['items']),3)
 def test_readonly_tables_and_metadata_cache_refresh(self):
  rid=self.draft();before=(self.docs/(rid+'.json')).read_bytes()
  with database.get_connection() as c:tables_before=list(c.iterdump())
  self.read();self.read();self.assertEqual((self.docs/(rid+'.json')).read_bytes(),before)
  with database.get_connection() as c:self.assertEqual(tables_before,list(c.iterdump()))
  p=self.docs/(rid+'.json');v=json.loads(p.read_text());v['human_review']={'boxes':[{'reviewed':True}]};p.write_text(json.dumps(v));self.assertEqual(self.read()['_work'][0]['state'],'saved_draft')
 def test_other_warehouse_cannot_read_this_session(self):
  other=uuid4().hex
  with scope.warehouse_scope(other):
   database.initialize_database()
   with self.assertRaises(ValueError):service.get_session_insights(self.sid)
 def test_no_warehouse_scope_never_reads_legacy(self):
  token=scope._warehouse.set(None)
  try:
   with self.assertRaises(RuntimeError):self.read()
  finally:scope._warehouse.reset(token)
 def test_task_query_is_bound_to_user_warehouse_session(self):
  calls=[]
  class Connection:
   def execute(self,sql,params):calls.append((sql,params));return self
   def fetchall(self):return []
  class Pool:
   @contextmanager
   def connection(self):yield Connection()
  request=SimpleNamespace(state=SimpleNamespace(identity={'user_id':'owner','warehouse_id':self.wid,'role':'user'}),app=SimpleNamespace(state=SimpleNamespace(auth_store=SimpleNamespace(pool=Pool()))))
  self.assertEqual(api.active_session_tasks(request,self.sid),[]);self.assertEqual(calls[0][1],('owner',self.wid,self.sid));self.assertIn('warehouse_id=%s',calls[0][0]);self.assertIn('user_id=%s',calls[0][0])
  request.state.identity['warehouse_id']=uuid4().hex
  with self.assertRaises(HTTPException):api.active_session_tasks(request,self.sid)
 def test_new_routes_forbid_admin_and_missing_identity(self):
  for identity in [None,{'role':'admin','warehouse_id':self.wid}]:
   request=SimpleNamespace(state=SimpleNamespace(identity=identity))
   with self.assertRaises(HTTPException) as value:api.active_session_tasks(request,self.sid)
   self.assertEqual(value.exception.status_code,403)
 def test_routes_validate_inputs_and_return_no_private_metadata(self):
  from unittest.mock import patch
  app=FastAPI();app.include_router(api.router)
  async def exchange(path):
   from urllib.parse import urlsplit
   u=urlsplit(path);messages=[]
   async def receive():return {'type':'http.request','body':b'','more_body':False}
   async def send(message):messages.append(message)
   await app({'type':'http','asgi':{'version':'3.0'},'http_version':'1.1','method':'GET','scheme':'http','path':u.path,'raw_path':u.path.encode(),'query_string':u.query.encode(),'headers':[],'server':('127.0.0.1',80),'client':('127.0.0.1',1)},receive,send)
   return next(x['status'] for x in messages if x['type']=='http.response.start'),b''.join(x.get('body',b'') for x in messages)
  with patch.object(api,'active_session_tasks',return_value=[]):
   status,body=asyncio.run(exchange(f'/api/inventory/sessions/{self.sid}/insights'));self.assertEqual(status,200);data=json.loads(body);self.assertNotIn('_work',data);self.assertNotIn('_duplicate_receipts',data)
   self.assertEqual(asyncio.run(exchange(f'/api/inventory/sessions/{self.sid}/insights/details?kind=pending&offset=-1'))[0],422)
   self.assertEqual(asyncio.run(exchange(f'/api/inventory/sessions/{self.sid}/insights/details?kind=secrets'))[0],422)

if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests))
 if args.report:
  args.report.parent.mkdir(parents=True,exist_ok=True);args.report.write_text(json.dumps({'tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'success':result.wasSuccessful(),'scope':'Actual scoped SQLite services + fake readonly PG pool + new ASGI routes. No real accounts/camera/GPU/database used.'},indent=2))
 TEMP.cleanup();raise SystemExit(0 if result.wasSuccessful() else 1)
