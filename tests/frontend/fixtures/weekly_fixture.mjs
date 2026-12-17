import {createFixture as sessionFixture,ids} from './session_fixture.mjs';
export {ids};
export function createFixture(options={}) {
 const f=sessionFixture(options);f.state.stockHistory=(options.stockHistory||[]).map((day,i)=>({...day,day_id:(i+1).toString(16).padStart(32,'0')}));
 f.state.stockListFailure=false;f.state.reportReads=0;f.state.maxReportReads=0;
 const json=(data,status=200)=>new Response(JSON.stringify(data),{status,headers:{'content-type':'application/json'}});
 const fetch=async(input,init={})=>{
  const url=new URL(typeof input==='string'?input:input.url,'http://fixture'),p=url.pathname;
  if(p==='/api/inventory/days'&&(init.method||'GET')==='GET'){
   const response=await f.fetch(input,init),d=await response.json();
   if(f.state.stockListFailure)return json({detail:'offline'},503);
   const extra=f.state.stockHistory.map(v=>({day_id:v.day_id,business_date:v.date,status:v.status||'closed',closed_at:v.status==='open'?null:'fixture-finalized'}));
   return json({...d,days:[...d.days.filter(v=>!extra.some(x=>x.business_date===v.business_date)),...extra]});
  }
  const day=f.state.stockHistory.find(v=>p===`/api/inventory/days/${v.day_id}/report`);
  if(day){
   f.state.calls.push({path:p,method:init.method||'GET',warehouse:new Headers(init.headers).get('X-Warehouse-ID')});
   f.state.reportReads++;f.state.maxReportReads=Math.max(f.state.maxReportReads,f.state.reportReads);
   try{
    if(day.delay)await new Promise(r=>setTimeout(r,day.delay));
    if(day.fail)return json({detail:'broken report'},500);
    return json({day_id:day.day_id,business_date:day.date,status:'closed',closing_total_boxes:day.total,items:[{marker_id:1,closing_quantity:day.itemTotal??day.total}],...day.reportOverride});
   }finally{f.state.reportReads--;}
  }
  const response=await f.fetch(input,init);
  if(p===`/api/inventory/days/${ids.day}/report`){const r=await response.json();if(r.items.length)r.items[0].closing_quantity=r.closing_total_boxes;return json(r);}
  return response;
 };
 return {...f,fetch};
}
