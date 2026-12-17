import {createFixture as weeklyFixture,ids} from './weekly_fixture.mjs';
export {ids};
export function createFixture(options={}){
 const f=weeklyFixture(options),ticketId='8'.repeat(32);f.state.supportMessages=[{message_id:'7'.repeat(32),author_role:'user',body:'Camera lúc có hình lúc chưa có hình.',created_at:'2026-11-12T09:00:00Z'}];
 const ticket=()=>({ticket_id:ticketId,subject:'Cần kiểm tra camera',category:'camera',state:f.state.ticketState||'open',requester_type:'user',username:f.state.user,created_at:'2026-11-12T09:00:00Z',updated_at:'2026-11-12T09:00:00Z'});
 const json=(v,status=200)=>new Response(JSON.stringify(v),{status,headers:{'content-type':'application/json'}});
 const note=(p,m,body,init)=>f.state.calls.push({path:p,method:m,body,warehouse:new Headers(init.headers).get('X-Warehouse-ID')});
 const wh={warehouse_id:ids.warehouse,name:'Kho user_a',username:'user_a',is_active:true};
 const stock=f.catalog.map(p=>({...p,quantity:p.marker_id===1?2:0}));
 const closedDay={...f.day(),status:'closed',closed_at:'2026-11-12T10:00:00Z'};
 const closedSession={...f.session(),status:'closed',finalized:true,finalized_at:'2026-11-12T09:50:00Z'};
 const fetch=async(input,init={})=>{
  const u=new URL(typeof input==='string'?input:input.url,'http://fixture'),p=u.pathname,m=init.method||'GET',body=JSON.parse(init.body||'null');
  if(p.startsWith('/api/admin/warehouses/'+ids.warehouse+'/')&&!p.endsWith('/overview')&&!p.endsWith('/storage')){
   note(p,m,body,init);const suffix=p.slice(('/api/admin/warehouses/'+ids.warehouse).length);
   if(suffix==='/records')return json({warehouse:wh,summary:{product_count:30,day_count:1,session_count:1,receipt_count:1,box_count:2}});
   if(suffix==='/days')return json({days:[closedDay],total:1,offset:0,limit:20});
   if(suffix==='/days/'+ids.day)return json({day:closedDay,report:{...f.report(),status:'closed'},opening_items:stock});
   if(suffix==='/sessions')return json({sessions:[closedSession],total:1,offset:0,limit:20});
   if(suffix==='/sessions/'+ids.session)return json({session:closedSession,finalized:true,stock_items:stock,recorded_items:stock,recorded_total_boxes:2,receipt_count:1,legacy_row_count:0,note:'Tồn của phiên đã chốt.'});
   if(suffix==='/sessions/'+ids.session+'/receipts')return json({receipts:[{review_id:ids.review,recorded_at:'2026-11-12T09:40:00Z',review_revision:2,box_count:2}],total:1,offset:0,limit:20});
   if(suffix==='/receipts/'+ids.review)return json({receipt:{review_id:ids.review,recorded_at:'2026-11-12T09:40:00Z',review_revision:2,box_count:2},duplicate_count:0,image_url:'/api/captures/fixture.svg',counts:stock.filter(p=>p.quantity),instances:[{instance_id:'6'.repeat(32),source_box_id:'box-1',product_name:'Điện trở',product_code:'SP-001',marker_id:1}],decisions:[],total:1,offset:0,limit:20});
  }
  const support=p.match(/^\/api\/(admin\/)?support\/tickets(?:\/([a-f0-9]{32})(\/messages)?)?$/);
  if(support&&options.supportData){
   note(p,m,body,init);
   if(!support[2]&&m==='GET')return json({tickets:[ticket()],total:1,offset:0,limit:20});
   if(!support[2]&&m==='POST')return json({ticket:ticket()},201);
   if(support[3]&&m==='POST'){f.state.supportMessages.push({message_id:String(f.state.supportMessages.length+10),author_role:options.role==='admin'?'admin':'user',body:body.body,created_at:'2026-11-12T10:00:00Z'});return json({message:{}});}
   if(m==='PATCH'){f.state.ticketState=body.state;return json({ticket:ticket()});}
   return json({ticket:ticket(),messages:f.state.supportMessages,total:f.state.supportMessages.length,offset:0});
  }
  if(p===`/api/admin/users/${ids.user}/actions`){note(p,m,body,init);f.state.lastAccountAction=body.action;return json({message:'Đã thực hiện thao tác thử.'});}
  return f.fetch(input,init);
 };
 return {...f,fetch};
}
