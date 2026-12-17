"""Scoped readonly dashboard/session insights; existing authentication remains authoritative."""
from typing import Annotated, Literal
from fastapi import APIRouter, HTTPException, Path, Query, Request, Response
from backend.app.inventory.session_insights_service import get_session_insights, public_insights, insight_details
from backend.app.core.warehouse_scope import current_warehouse_id

router=APIRouter(prefix='/api/inventory/sessions',tags=['Session insights'])
SessionId=Annotated[str,Path(pattern='^[0-9a-f]{32}$')]

def active_session_tasks(request,session_id):
    identity=getattr(request.state,'identity',None)
    if not identity or identity.get('role')!='user':raise HTTPException(403,'Cần tài khoản user của kho.')
    if current_warehouse_id()!=identity.get('warehouse_id'):raise HTTPException(403,'Ngữ cảnh kho không hợp lệ.')
    with request.app.state.auth_store.pool.connection() as c:
        rows=c.execute('''SELECT task_id,kind,state,created_at,
            payload->'request'->>'review_id' AS review_id,
            payload->'request'->>'session_id' AS session_id
            FROM auth_image_tasks WHERE user_id=%s AND warehouse_id=%s
            AND state IN ('preparing','queued','running')
            AND payload->'request'->>'session_id'=%s''',
            (identity['user_id'],identity['warehouse_id'],session_id)).fetchall()
    return [{**dict(row),'created_at':row['created_at'].isoformat() if hasattr(row['created_at'],'isoformat') else row['created_at']} for row in rows]

def read_value(request,session_id):
    tasks=active_session_tasks(request,session_id)
    try:return get_session_insights(session_id,tasks)
    except LookupError as error:raise HTTPException(404,str(error)) from error
    except ValueError as error:raise HTTPException(409,str(error)) from error

@router.get('/{session_id}/insights')
def session_insights(session_id:SessionId,request:Request,response:Response):
    value=read_value(request,session_id)
    response.headers['Cache-Control']='no-store'
    return public_insights(value)

@router.get('/{session_id}/insights/details')
def session_insight_details(session_id:SessionId,request:Request,response:Response,
                           kind:Literal['duplicates','pending'],offset:Annotated[int,Query(ge=0)]=0):
    value=read_value(request,session_id)
    response.headers['Cache-Control']='no-store'
    return insight_details(value,kind,offset)
