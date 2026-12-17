import {createFixture as baseFixture,ids} from './base_fixture.mjs';
export {ids};
export function createFixture(options={}) {
 const f=baseFixture(options);f.state.sessionClosed=Boolean(options.sessionClosed);f.state.dayClosed=Boolean(options.dayClosed);
 const date=options.date||'2026-11-12',today=options.today||'2026-11-12';
 const sessions=options.noSessions?[]:[f.session()];
 const day=()=>({...f.day(),business_date:date});
 const listing=()=>sessions.map((s)=>s.session_id===ids.session?{...f.session(),business_date:date}:s);
 const json=(data,status=200)=>new Response(JSON.stringify(data),{status,headers:{'content-type':'application/json'}});
 const note=(p,method,body,init)=>f.state.calls.push({path:p,method,body,warehouse:new Headers(init.headers).get('X-Warehouse-ID')});
 const fetch=async(input,init={})=>{
  const url=new URL(typeof input==='string'?input:input.url,'http://fixture');const p=url.pathname,method=init.method||'GET',body=JSON.parse(init.body||'null');
  if(p===`/api/inventory/days/${ids.day}/sessions`){
   note(p,method,body,init);
   if(method==='GET')return json({day_id:ids.day,sessions:listing()});
   if(f.state.dayClosed||date!==today||listing().some(s=>!s.finalized_at||s.status!=='closed'))return json({detail:'Ngày hoặc phiên chưa đủ điều kiện tạo phiên mới.'},409);
   const order=sessions.length+1,id=String(order).repeat(32);
   const prior=listing().at(-1);const created={...f.session(),session_id:id,name:body.name,session_order:order,status:'open',finalized:false,finalized_at:null,receipt_count:0,total_boxes:0,recorded_total_boxes:0,reference_type:prior?'previous_session':'opening_stock',reference_session_id:prior?.session_id||null,reference_total_boxes:prior?.recorded_total_boxes||0};
   sessions.push(created);return json(created,201);
  }
  if(p===`/api/inventory/days/${ids.day}`){note(p,method,body,init);return json(day());}
  if(p==='/api/inventory/days'){
   const r=await f.fetch(input,init);const d=await r.json();return json({...d,days:[day()],business_date_today:today});
  }
  const match=p.match(/^\/api\/inventory\/sessions\/([0-9a-f]{32})\/(reconciliation|insights)$/);
  if(match&&match[1]!==ids.session){
   note(p,method,body,init);const row=listing().find(s=>s.session_id===match[1]);if(!row)return json({detail:'Không tìm thấy phiên'},404);
   if(match[2]==='reconciliation')return json(row);
   return json({warehouse_id:f.state.warehouse,session_id:row.session_id,totals:{recorded_boxes:0,product_types:0,receipt_count:0,duplicate_boxes:0,pending_reviews:0,work_count:0,processing_count:0},reference:{type:row.reference_type,total:row.reference_total_boxes,current_total:0,ratio_percent:0,finalized:false},previous_day:{reference_total:null,current_total:0,finalized:false}});
  }
  const r=await f.fetch(input,init);
  if(p===`/api/inventory/sessions/${ids.session}/reconciliation`){const d=await r.json();return json({...d,business_date:date});}
  return r;
 };
 return {...f,fetch,day,listing};
}
