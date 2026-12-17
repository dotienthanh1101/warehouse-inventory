export const ids={day:'c'.repeat(32),session:'b'.repeat(32),review:'a'.repeat(32),warehouse:'d'.repeat(32),user:'e'.repeat(32),task:'f'.repeat(32)};
export function createFixture(options={}) {
 const state={role:options.role||'user',user:'user_a',signedIn:options.signedIn!==false,warehouse:ids.warehouse,recorded:options.recorded||false,revision:2,pending:options.pending||false,boxCount:options.boxCount||2,sessionClosed:false,dayClosed:false,task:options.recoverTask?{kind:'capture'}:null,taskState:options.recoverTask?'running':'completed',captureReady:false,failPath:null,unknown:[],calls:[]};
 state.workItems=options.workItems||[];state.duplicateReceipts=options.duplicateReceipts||[];state.insightsOverride=null;
 const catalog=Array.from({length:30},(_,i)=>({marker_id:i+1,marker_label:String(i+1).padStart(2,'0'),product_code:'SP-'+String(i+1).padStart(3,'0'),product_name:i===0?'Điện trở':i===1?'Túi vải':'Loại hàng '+(i+1),is_active:true,catalog_revision:1}));
 const boxes=()=>Array.from({length:state.boxCount},(_,i)=>({box_id:'box-'+(i+1),bounds:[100+i%3*250,240,320+i%3*250,700],marker_id:i%30+1,reviewed:!state.pending,note:''}));
 const user=()=>({user_id:ids.user,username:state.user,display_name:state.role==='admin'?'Quản trị thử':state.user,role:state.role,email:'qa@example.invalid',is_active:true,account_version:1,must_change_password:false,warehouse_id:state.warehouse,warehouse_name:'Kho '+state.user,active_sessions:1,recent_actions:[],created_at:new Date().toISOString()});
 const profile=()=>({user:user(),warehouse:state.role==='admin'?null:{warehouse_id:state.warehouse,name:'Kho '+state.user},csrf_token:'fixture-csrf'});
 const day=()=>({day_id:ids.day,business_date:'2026-11-12',status:state.dayClosed?'closed':'open',opening_items:catalog.map(p=>({...p,quantity:0})),opening_total_boxes:0});
 const session=()=>({session_id:ids.session,name:'Phiên kiểm thử',status:state.sessionClosed?'closed':'open',day_id:ids.day,day_status:state.dayClosed?'closed':'open',finalized:state.sessionClosed,finalized_at:state.sessionClosed?'2026-11-12T10:00:00Z':null,session_order:1,receipt_count:state.recorded?1:0,total_boxes:state.recorded?state.boxCount:0,recorded_total_boxes:state.recorded?state.boxCount:0,reference_total_boxes:6,reference_type:'opening_stock',items:catalog.map(p=>({...p,reference_quantity:0,recorded_quantity:0,difference:null,increase:null,decrease:null})),message:state.sessionClosed?'Đã chốt phiên.':'Phiên đang mở. Chưa kết luận tăng hoặc giảm.'});
 const review=()=>({status:'ok',review_id:ids.review,revision:state.revision,review_status:'corrected_draft',session_id:ids.session,image_url:'/api/captures/fixture.svg',width:1920,height:1080,created_at:'2026-11-12T10:00:00Z',analysis:{markers:[],warnings:[],boxes:boxes().map(b=>({...b,status:'unresolved',marker_ids:[],suggested_marker_id:null,warnings:[]}))},evidence_images:[{frame_index:0,image_url:'/api/captures/fixture.svg'}],human_review:{boxes:state.savedBoxes||boxes(),assignments:{},excluded_regions:[]},inventory_recorded:state.recorded,receipt:state.recorded?{box_count:state.boxCount,duplicate_box_count:0}:null});
 const task=()=>({task_id:ids.task,kind:state.task?.kind||'duplicate-check',state:state.taskState,review_id:ids.review,session_id:ids.session,created_at:'2026-11-12T10:00:00Z'});
 const report=()=>({...day(),session_count:1,opening_total_boxes:0,total_increase:state.boxCount,total_decrease:0,closing_total_boxes:state.boxCount,items:catalog.map(p=>({...p,opening_quantity:0,closing_quantity:0,total_increase:0,total_decrease:0}))});
 async function fetch(input,init={}) {
  const url=new URL(typeof input==='string'?input:input.url,'http://fixture');const p=url.pathname;const method=init.method||'GET';const body=JSON.parse(init.body||'null');
  state.calls.push({path:p,method,body,warehouse:new Headers(init.headers).get('X-Warehouse-ID')});
  let status=200,data={};const headers={'content-type':'application/json'};
  if(state.failPath===p){status=409;data={detail:'Dữ liệu đã thay đổi. Hãy tải lại trước khi ghi.'};}
  else if(p==='/api/auth/me'){if(!state.signedIn){status=401;data={detail:'Chưa đăng nhập'};}else data=profile();}
  else if(p==='/api/auth/config')data={registration_open:true};
  else if(p==='/api/auth/login'){state.signedIn=true;state.user=body.username;state.warehouse=body.username==='user_b'?'9'.repeat(32):ids.warehouse;data=profile();}
  else if(p==='/api/auth/logout'){state.signedIn=false;data={status:'ok'};}
  else if(p==='/api/auth/register')data={message:'Đăng ký thành công.'};
  else if(p==='/api/storage')data={warehouse_id:state.warehouse,state:'normal',used_bytes:100,limit_bytes:1024**3,percent:.1};
  else if(p==='/api/health')data={status:'ok'};
  else if(p==='/api/camera/status')data={ready:state.captureReady,state:state.captureReady?'online':'disconnected',session:0};
  else if(p==='/api/camera/connect'){state.captureReady=true;data={ready:true,state:'online',session:1};}
  else if(p==='/api/camera/disconnect'){state.captureReady=false;data={ready:false,state:'disconnected',session:0};}
  else if(p==='/api/tasks/latest')data={task:state.task?task():null};
  else if(p==='/api/tasks'&&method==='POST'){state.task=body;data=task();}
  else if(p===`/api/tasks/${ids.task}`)data=task();
  else if(p.endsWith('/result'))data=state.task?.kind==='capture'?review():{review_id:ids.review,review_revision:state.revision,session_id:ids.session,comparison_version:'dinov2-loftr-exclusive-regions-v6:appearance-first-v5',reference_image_count:0,recorded_instance_count:0,results:boxes().map(b=>({...b,decision_state:'new',default_decision:'new',requires_human_decision:false,comparisons:[]}))};
  else if(p==='/api/inventory/days')data={days:[day()],catalog,business_date_today:'2026-11-12'};
  else if(p===`/api/inventory/days/${ids.day}`)data=day();
  else if(p===`/api/inventory/days/${ids.day}/sessions`)data={sessions:[session()]};
  else if(p===`/api/inventory/sessions/${ids.session}/reconciliation`)data=session();
  else if(p===`/api/inventory/sessions/${ids.session}/insights`){
   const current=session().recorded_total_boxes,closed=state.sessionClosed;
   data=state.insightsOverride||{warehouse_id:state.warehouse,session_id:ids.session,
    totals:{recorded_boxes:current,product_types:state.recorded?2:0,receipt_count:session().receipt_count,duplicate_boxes:state.duplicateReceipts.reduce((n,r)=>n+r.duplicate_boxes,0),unknown_receipts:0,unreadable_reviews:0,pending_reviews:state.workItems.filter(i=>i.review_id).length,work_count:state.workItems.length,processing_count:state.workItems.filter(i=>i.state==='processing').length},
    previous_day:{business_date:'2026-11-11',reference_total:10,current_total:current,ratio_percent:current*10,difference:closed?current-10:null,change_percent:closed?(current-10)*10:null,finalized:closed,state:'available'},
    reference:{type:'opening_stock',session_id:null,total:6,current_total:current,ratio_percent:current/6*100,difference:closed?current-6:null,change_percent:closed?(current-6)/6*100:null,finalized:closed}};
  }
  else if(p===`/api/inventory/sessions/${ids.session}/insights/details`){
   const kind=url.searchParams.get('kind'),offset=Number(url.searchParams.get('offset')||0),rows=kind==='duplicates'?state.duplicateReceipts:state.workItems;
   data={warehouse_id:state.warehouse,session_id:ids.session,kind,offset,limit:10,total:rows.length,complete:true,items:rows.slice(offset,offset+10)};
  }
  else if(p===`/api/reviews/${ids.review}`)data=review();
  else if(/^\/api\/reviews\/[0-9a-f]{32}$/.test(p))data={...review(),review_id:p.split('/').at(-1)};
  else if(p.endsWith('/correction')){state.revision++;state.savedBoxes=body.boxes;data=review();}
  else if(p.endsWith('/confirm')){state.recorded=true;data={receipt:{session_id:ids.session,box_count:state.boxCount,duplicate_box_count:0,new_box_count:state.boxCount,already_recorded:false}};}
  else if(p===`/api/inventory/sessions/${ids.session}/finalize`){state.sessionClosed=true;data={already_finalized:false,...session()};}
  else if(p===`/api/inventory/days/${ids.day}/report`)data=report();
  else if(p===`/api/inventory/days/${ids.day}/finalize`){state.dayClosed=true;data=report();}
  else if(p.startsWith('/api/catalog/'))data={products:catalog,active_count:30,total:30,suggested_marker_id:31,offset:0,limit:50,message:'Đã cập nhật danh mục.'};
  else if(p==='/api/admin/dashboard')data={user_count:1,warehouse_count:1,active_users:1,locked_users:0,support:{waiting:0,in_progress:0,resolved:0}};
  else if(p==='/api/admin/storage-capacity')data={free_bytes:100*1024**3,reserved_bytes:10*1024**3,available_bytes:80*1024**3,allocated_bytes:1024**3,unallocated_bytes:0,used_bytes:100,state:'normal',warehouse_count:1,allocated_limit_bytes:1024**3,unspent_quota_bytes:1024**3-100,headroom_bytes:80*1024**3,physical_used_percent:20,total_bytes:200*1024**3,capture_allowed_by_disk:true,reserve_bytes:10*1024**3};
  else if(p==='/api/admin/users')data={users:[{...user(),role:'user'}],total:1,limit:20,offset:0};
  else if(p===`/api/admin/users/${ids.user}`)data={...user(),role:'user'};
  else if(p.endsWith('/recovery-requests'))data={requests:[]};
  else if(p.endsWith('/storage'))data={warehouse_id:state.warehouse,state:'normal',used_bytes:100,limit_bytes:1024**3,percent:.1,version:1};
  else if(p.endsWith('/overview'))data={warehouse:{name:'Kho thử'},product_count:30,day_count:1,session_count:1,box_count:2};
  else if(p==='/api/support/tickets'||p==='/api/admin/support/tickets')data={tickets:[],total:0,offset:0,limit:20};
  else{state.unknown.push(p);status=404;data={detail:'Fixture does not implement '+p};}
  return new Response(JSON.stringify(data),{status,headers});
 }
 return {state,fetch,review,session,day,report,catalog};
}
