"""Validate one SELECT against installed auth schema; never print connection secrets."""
import argparse,ast,json,sys
from pathlib import Path
from uuid import uuid4
p=argparse.ArgumentParser();p.add_argument('--project',type=Path,required=True);p.add_argument('--candidate',type=Path,required=True);p.add_argument('--report',type=Path,required=True);a=p.parse_args()
try:
 sys.path.insert(0,str(a.project.resolve()))
 from backend.app.auth.auth_settings import load_settings
 import psycopg
 tree=ast.parse((a.candidate/'backend/app/inventory/session_insights_api.py').read_text(encoding='utf-8'))
 fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='active_session_tasks')
 query=next(n.args[0].value for n in ast.walk(fn) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='execute' and n.args and isinstance(n.args[0],ast.Constant))
 if not query.lstrip().upper().startswith('SELECT ') or ';' in query:raise ValueError('Query must be one SELECT')
 with psycopg.connect(load_settings().database_url,connect_timeout=10) as c:
  c.execute('SET TRANSACTION READ ONLY')
  rows=c.execute(query,(uuid4().hex,uuid4().hex,uuid4().hex)).fetchall()
  if rows:raise ValueError('Unexpected rows')
 a.report.write_text(json.dumps({'status':'passed','read_only':True,'rows_returned':0,'schema_modified':False},indent=2))
 print('PostgreSQL: truy van thong ke hop le; chi doc, khong lay du lieu tai khoan.')
except Exception as error:
 a.report.write_text(json.dumps({'status':'failed','error_type':type(error).__name__,'schema_modified':False},indent=2))
 print('Chua xac minh duoc truy van PostgreSQL ('+type(error).__name__+'). Kiem tra PostgreSQL va cau hinh ung dung; chua ap dung cap nhat.');raise SystemExit(1)
