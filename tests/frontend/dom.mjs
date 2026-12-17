import {JSDOM} from 'jsdom';import assert from 'node:assert/strict';import fs from 'node:fs';
import {createFixture,ids} from './fixtures/fixture.mjs';
const dom=new JSDOM('<!doctype html><html lang="vi"><head><title>Kiểm kê kho</title></head><body><div id="root"></div></body></html>',{url:'http://localhost:5173',pretendToBeVisual:true});
const w=dom.window;
for(const name of ['window','document','HTMLElement','HTMLInputElement','HTMLSelectElement','HTMLTextAreaElement','Event','MouseEvent','KeyboardEvent','CustomEvent','DOMException','FormData','localStorage','MutationObserver'])globalThis[name]=name==='window'?w:name==='document'?w.document:w[name];
Object.defineProperty(globalThis,'navigator',{value:w.navigator,configurable:true});
class RO {observe(){} disconnect(){}}globalThis.ResizeObserver=RO;w.ResizeObserver=RO;
globalThis.getComputedStyle=w.getComputedStyle;w.scrollTo=()=>{};w.confirm=()=>true;
globalThis.IS_REACT_ACT_ENVIRONMENT=true;
const React=await import('../../frontend/node_modules/react/index.js');
const {createRoot}=await import('../../frontend/node_modules/react-dom/client.js');
const {getByRole,getAllByRole,queryByRole,within,fireEvent}=await import('@testing-library/dom');
const build=process.env.QA_BUILD_URL||new URL('../../frontend/.qa-build/',import.meta.url);
const {default:AuthShell}=await import(process.env.QA_ENTRY||new URL('app/AuthShell.js',build));
const {act}=React;
let root,fixture;const results=[];const jsErrors=[];
w.addEventListener('error',e=>jsErrors.push(e.message));
async function flush(){await act(async()=>{await new Promise(r=>setTimeout(r,20));});}
async function mount(options={}){if(root)await act(()=>root.unmount());w.localStorage.clear();fixture=createFixture(options);globalThis.fetch=fixture.fetch;root=createRoot(document.getElementById('root'));await act(async()=>root.render(React.createElement(AuthShell)));await flush();}
const role=(r,name,container=document.body)=>getByRole(container,r,{name});
async function click(el){await act(async()=>fireEvent.click(el));await flush();}
async function type(el,value){await act(async()=>fireEvent.input(el,{target:{value}}));await flush();}
async function change(el,value){await act(async()=>fireEvent.change(el,{target:{value}}));await flush();}
async function nav(name){await click(role('tab',name));}
async function openReview(options={}){await mount(options);await nav('Camera');await type(role('textbox','Mã bản nháp'),ids.review);await click(role('button','Tải bản nháp'));}
async function check(name,fn){try{await fn();results.push({name,passed:true});console.log('PASS',name);}catch(e){results.push({name,passed:false,error:e.message});console.error('FAIL',name,e.stack);fs.writeFileSync(process.env.QA_REPORT ? process.env.QA_REPORT+'.failure.html' : new URL('./dom-failure.html',import.meta.url),document.documentElement.outerHTML);}}
await check('User navigation has exactly one primary tab set; no admin controls',async()=>{await mount();assert.equal(getAllByRole(document.body,'tablist',{name:'Điều hướng chính'}).length,1);assert.equal(queryByRole(document.body,'tab',{name:'Tài khoản'}),null);assert.ok(role('heading','Tổng quan kho'));assert.ok(document.querySelector('.workspace-session-pill.good'));});
await check('Session metrics distinguish opening reference 6 from recorded 0',async()=>{await nav('Phiên kiểm kê');const metrics=document.querySelector('#panel-session .workspace-metrics');assert.equal(metrics.querySelector('strong').textContent,'0');assert.ok(metrics.textContent.includes('So với tồn đầu ngày'));assert.equal(queryByRole(document.body,'button',{name:'Chụp ảnh',exact:true}),null);});
await check('Review controls share a footer in save/check/accept/record order',async()=>{await openReview();const bar=role('region','Thao tác ảnh kiểm kê');const text=bar.textContent;const a=['Lưu hiệu chỉnh','Kiểm tra trùng','Xác nhận cách tính số lượng.','Ghi vào phiên'].map(s=>text.indexOf(s));assert.ok(a.every((v,i)=>v>=0&&(!i||v>a[i-1])));assert.equal(document.querySelectorAll('.review-count-confirmation').length,1);assert.equal(role('checkbox','Xác nhận cách tính số lượng.').disabled,true);assert.equal(role('button','Ghi vào phiên').disabled,true);});
await check('Search is accent-insensitive; filtering does not save or change inventory',async()=>{const before=fixture.state.calls.filter(c=>c.method!=='GET').length;await type(role('searchbox','Tìm kiện hàng'),'dien tro');assert.equal(document.querySelectorAll('#boxes .box-item').length,1);assert.ok(document.querySelector('#boxes .box-item').textContent.includes('Điện trở'));assert.equal(fixture.state.calls.filter(c=>c.method!=='GET').length,before);await click(role('button','Bỏ lọc'));assert.equal(document.querySelectorAll('#boxes .box-item').length,2);});
await check('Selection stays synchronized with image and inspector',async()=>{await click(role('button',/Kiện 02/));assert.equal(document.querySelector('.box-item[aria-pressed=true] .unit-item-text strong').textContent,'Kiện 02');assert.equal(role('combobox','Loại hàng').value,'2');assert.equal(role('button','Chọn kiện 2').getAttribute('aria-pressed'),'true');});
await check('Save -> compare -> accept -> record writes once and locks draft',async()=>{await click(role('button','Lưu hiệu chỉnh'));await click(role('button','Kiểm tra trùng'));assert.equal(role('button','Ghi vào phiên').disabled,true);const accept=role('checkbox','Xác nhận cách tính số lượng.');assert.equal(accept.disabled,false);await click(accept);assert.equal(role('button','Ghi vào phiên').disabled,false);await click(role('button','Ghi vào phiên'));assert.equal(fixture.state.calls.filter(c=>c.path.endsWith('/confirm')).length,1);assert.equal(queryByRole(document.body,'button',{name:'Ghi vào phiên'}),null);assert.equal(role('checkbox','Đã kiểm tra kiện này').disabled,true);});
await check('Changing a reviewed item invalidates prior duplicate decisions',async()=>{await openReview();await click(role('button','Kiểm tra trùng'));await click(role('checkbox','Xác nhận cách tính số lượng.'));await change(role('combobox','Loại hàng'),'3');assert.equal(role('button','Kiểm tra trùng').disabled,true);assert.equal(role('checkbox','Xác nhận cách tính số lượng.').disabled,true);assert.equal(role('button','Ghi vào phiên').disabled,true);assert.equal(role('checkbox','Đã kiểm tra kiện này').checked,false);});
await check('101 items are paged in groups of 10 and keep original item numbers',async()=>{await openReview({boxCount:101});assert.equal(document.querySelectorAll('#boxes .box-item').length,10);await click(role('button','Sau'));assert.ok(document.querySelector('#boxes .box-item').textContent.includes('Kiện 11'));await type(role('searchbox','Tìm kiện hàng'),'kiện 101');assert.equal(document.querySelectorAll('#boxes .box-item').length,1);assert.ok(role('button','Hiện kiện đang chọn'));await click(role('button','Hiện kiện đang chọn'));assert.equal(document.querySelector('#boxes .box-item[aria-pressed=true] .unit-item-text strong').textContent,'Kiện 01');});
await check('Pending/reviewed filters affect list only, not global pending count',async()=>{await openReview({pending:true});await change(role('combobox','Lọc trạng thái kiện'),'reviewed');assert.equal(document.querySelectorAll('#boxes .box-item').length,0);assert.equal(role('button','Kiểm tra trùng').disabled,true);assert.equal(document.querySelector('.nav-count').textContent.includes('2'),true);await click(role('button','Bỏ lọc'));assert.equal(document.querySelectorAll('#boxes .box-item').length,2);});
await check('Stale API response rejects commit and retains unrecorded draft',async()=>{await openReview();await click(role('button','Kiểm tra trùng'));await click(role('checkbox','Xác nhận cách tính số lượng.'));fixture.state.failPath=`/api/reviews/${ids.review}/confirm`;await click(role('button','Ghi vào phiên'));assert.equal(fixture.state.recorded,false);assert.ok(document.body.textContent.includes('Dữ liệu đã thay đổi'));});
await check('Camera capture remains locked without a camera source',async()=>{await mount();await nav('Camera');assert.equal(role('button','Chụp & phân tích').disabled,true);assert.ok(role('textbox','Địa chỉ camera'));});
await check('Catalog controls remain available and auto product code follows marker',async()=>{await nav('Danh mục hàng');assert.ok(role('button','Thêm hàng'));await change(role('spinbutton','ID marker'),'23');assert.equal(role('textbox','Mã sản phẩm tự động theo ID').value,'SP-023');});
await check('Admin retains account lock, revoke and temporary password actions',async()=>{await mount({role:'admin'});assert.ok(role('heading','Tổng quan quản trị'));assert.equal(queryByRole(document.body,'tab',{name:'Camera'}),null);await nav('Tài khoản');await click(role('button','Chi tiết'));assert.ok(role('button','Khóa tài khoản'));assert.ok(role('button','Thu hồi đăng nhập'));await click(role('button','Cấp mật khẩu tạm'));assert.ok(role('combobox','Yêu cầu khôi phục khớp email'));assert.equal(role('button','Xác nhận').disabled,true);});
await check('Logout clears review content; login B uses warehouse B headers',async()=>{await openReview();await click(role('button','Lưu hiệu chỉnh'));await click(document.querySelector('.profile-menu summary'));await click(role('button','Đăng xuất'));assert.equal(document.querySelector('.review-media'),null);await type(role('textbox','Tên đăng nhập'),'user_b');await type(document.querySelector('#auth-password'),'fixture-only-pass');await act(async()=>fireEvent.submit(document.querySelector('.auth-form')));await flush();assert.ok(document.body.textContent.includes('Kho user_b'));assert.equal(document.querySelector('.review-media'),null);const call=fixture.state.calls.filter(c=>c.path==='/api/storage').at(-1);assert.equal(call.warehouse,'9'.repeat(32));});
await check('Public registration retains email and password confirmation',async()=>{await mount({signedIn:false});await click(role('tab','Đăng ký'));assert.ok(role('textbox','Email'));assert.ok(document.querySelector('input[name=confirm_password]'));assert.ok(role('button','Tạo tài khoản'));});
await check('Forgot password still opens guest support',async()=>{await click(role('tab','Đăng nhập'));await click(role('button','Quên mật khẩu?'));assert.ok(document.querySelector('.guest-support'));assert.ok(document.querySelector('input[type=email]'));});
await check('Session and day closing retain confirmations; export remains available',async()=>{await mount({recorded:true});await nav('Phiên kiểm kê');assert.equal(role('button','Chốt phiên').disabled,true);await click(role('checkbox',/Tôi đã kiểm kê đủ phạm vi/));assert.equal(role('button','Chốt phiên').disabled,false);await click(role('button','Chốt phiên'));assert.equal(fixture.state.sessionClosed,true);await nav('Báo cáo ngày');await click(role('button','Xem báo cáo'));assert.equal(role('button','Chốt ngày').disabled,true);await click(role('checkbox',/Tôi đã kiểm tra báo cáo/));await click(role('button','Chốt ngày'));assert.equal(fixture.state.dayClosed,true);assert.equal(role('button','Xuất báo cáo').disabled,false);assert.equal(role('combobox','Định dạng báo cáo').value,'xlsx');});
await check('Recovered capture completes and reopens without submitting a second task',async()=>{await mount({recoverTask:true});assert.ok(document.querySelector('.image-task-panel'));fixture.state.taskState='completed';await act(async()=>{await new Promise(r=>setTimeout(r,1100));});await flush();await click(role('button','Mở kết quả'));assert.ok(role('region','Thao tác ảnh kiểm kê'));assert.equal(fixture.state.calls.filter(c=>c.path==='/api/tasks'&&c.method==='POST').length,0);assert.equal(fixture.state.calls.filter(c=>c.path.endsWith('/confirm')).length,0);});
await check('Axe structural accessibility on session UI (layout/contrast excluded)',async()=>{await mount();await nav('Phiên kiểm kê');const axe=(await import('axe-core')).default;const report=await axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa','wcag22aa']},rules:{'color-contrast':{enabled:false}}});fs.writeFileSync(new URL('./axe-structural.json',import.meta.url),JSON.stringify({environment:'JSDOM; no visual contrast/layout validation',violations:report.violations,incomplete:report.incomplete.map(x=>({id:x.id,impact:x.impact}))},null,2));assert.equal(report.violations.length,0,report.violations.map(x=>x.id+': '+x.help).join('; '));});

await check('Selectors and finalize form share one independent column, with no duplicated controls',async()=>{await mount();await nav('Phiên kiểm kê');const column=document.querySelector('.session-controls');assert.equal(column.children.length,2);assert.ok(column.children[0].classList.contains('context-card'));assert.ok(column.children[1].classList.contains('session-finalize'));assert.equal(document.querySelectorAll('.session-finalize').length,1);assert.equal(document.querySelector('#session').parentElement,column.parentElement);});
await check('Session paging shows ten rows while metrics and finalize use full receipt count',async()=>{await mount({recorded:true});await nav('Phiên kiểm kê');const panel=document.querySelector('#panel-session');assert.equal(panel.querySelectorAll('tbody tr').length,10);const pager=role('navigation','Phân trang đối soát phiên');await click(role('button','Sau',pager));assert.ok(panel.querySelector('tbody tr').textContent.includes('ID 11'));assert.equal(fixture.state.calls.filter(c=>c.method!=='GET').length,0);assert.equal(panel.querySelector('.workspace-metric strong').textContent,'2');await click(role('checkbox',/Tôi đã kiểm kê đủ phạm vi/));await click(role('button','Chốt phiên'));assert.equal(fixture.state.calls.find(c=>c.path.endsWith('/finalize')).body.expected_receipt_count,1);assert.equal(panel.querySelectorAll('tbody tr').length,10);});
await check('Catalog pages/search/filter work over all thirty products without inventory writes',async()=>{await mount();await nav('Danh mục hàng');let pager=role('navigation','Phân trang danh mục hàng');assert.equal(document.querySelectorAll('.catalog-table tbody tr').length,10);await click(role('button','Sau',pager));assert.ok(document.querySelector('.catalog-table tbody tr').textContent.includes('SP-011'));await type(role('textbox','Tìm hàng'),'SP-030');assert.equal(document.querySelectorAll('.catalog-table tbody tr').length,1);assert.ok(document.querySelector('.catalog-table tbody tr').textContent.includes('SP-030'));assert.ok(pager.textContent.includes('Trang 1/1'));await change(role('combobox','Trạng thái loại hàng'),'inactive');assert.equal(document.querySelectorAll('.catalog-table tbody tr').length,0);assert.equal(role('button','Sau',pager).disabled,true);assert.equal(role('button','Trước',pager).disabled,true);assert.equal(fixture.state.calls.filter(c=>c.method!=='GET').length,0);});
await check('Catalog refresh clamps the last page after products disappear',async()=>{await mount();await nav('Danh mục hàng');const pager=role('navigation','Phân trang danh mục hàng');await click(role('button','Sau',pager));await click(role('button','Sau',pager));assert.ok(pager.textContent.includes('Trang 3/3'));fixture.catalog.splice(20);await click(role('button','Làm mới',document.querySelector('.catalog-workspace')));assert.ok(pager.textContent.includes('Trang 2/2'));assert.equal(document.querySelectorAll('.catalog-table tbody tr').length,10);});
await check('Catalog actions on page two address marker 11, not row number 1',async()=>{await mount();await nav('Danh mục hàng');await click(role('button','Sau',role('navigation','Phân trang danh mục hàng')));const row=document.querySelector('.catalog-table tbody tr');await click(role('button','Sửa',row));assert.equal(role('spinbutton','ID marker').value,'11');await click(role('button','Hủy sửa'));await click(role('button','Xóa',row));assert.equal(fixture.state.calls.filter(c=>c.method==='DELETE').at(-1).path,'/api/catalog/products/11');});
await check('Report paging and export request retain every product and omit pagination parameters',async()=>{await mount({recorded:true});await nav('Phiên kiểm kê');await click(role('checkbox',/Tôi đã kiểm kê đủ phạm vi/));await click(role('button','Chốt phiên'));await nav('Báo cáo ngày');await click(role('button','Xem báo cáo'));const panel=document.querySelector('#panel-report'),pager=role('navigation','Phân trang báo cáo ngày');assert.equal(panel.querySelectorAll('tbody tr').length,10);await click(role('button','Sau',pager));await click(role('button','Sau',pager));assert.ok(panel.querySelector('tbody tr').textContent.includes('ID 21'));await click(role('checkbox',/Tôi đã kiểm tra báo cáo/));await click(role('button','Chốt ngày'));const downloads=[];globalThis.URL.createObjectURL=blob=>{downloads.push(blob);return 'blob:fixture';};globalThis.URL.revokeObjectURL=()=>{};const oldClick=w.HTMLAnchorElement.prototype.click;w.HTMLAnchorElement.prototype.click=function(){};const originalFetch=globalThis.fetch;let exportUrl;globalThis.fetch=async(input,init)=>{const url=new URL(input,'http://fixture');if(url.pathname.endsWith('/export')){exportUrl=url;return new Response(['marker,quantity',...fixture.catalog.map(p=>`${p.marker_id},1`)].join('\n'),{headers:{'X-Report-Day-ID':ids.day,'X-Report-State':'closed','Content-Disposition':'attachment; filename="report.csv"'}});}return originalFetch(input,init);};await change(role('combobox','Định dạng báo cáo'),'csv');await click(role('button','Xuất báo cáo'));assert.equal(exportUrl.search,'?format=csv');assert.equal((await downloads[0].text()).split('\n').length,31);w.HTMLAnchorElement.prototype.click=oldClick;});

await check('Overview retains original four metrics and removes top capture action',async()=>{await mount();const panel=document.querySelector('#panel-dashboard');assert.equal(panel.querySelectorAll('.workspace-metric').length,4);assert.equal(panel.querySelector('.workspace-page-heading button'),null);assert.ok(panel.querySelector('[aria-label="So sánh tồn cuối ngày trước"]'));assert.ok(panel.textContent.includes('Tạm tính'));assert.equal(panel.querySelector('.comparison-change'),null);});
await check('Missing or zero previous-day baseline never produces NaN/Infinity or fake change',async()=>{await mount();fixture.state.insightsOverride={warehouse_id:ids.warehouse,session_id:ids.session,totals:{recorded_boxes:3,product_types:1,receipt_count:1,duplicate_boxes:0,pending_reviews:0,work_count:0,processing_count:0},previous_day:{business_date:'2026-11-11',reference_total:0,current_total:3,ratio_percent:null,change_percent:null,difference:null,finalized:false},reference:{type:'opening_stock',total:6,current_total:3,ratio_percent:50,change_percent:null,difference:null,finalized:false}};await act(async()=>w.dispatchEvent(new w.Event('focus')));await flush();let box=document.querySelector('.previous-day-summary');assert.ok(box.textContent.includes('Mốc bằng 0'));assert.equal(box.textContent.includes('Infinity'),false);assert.equal(box.querySelector('.comparison-change'),null);fixture.state.insightsOverride.previous_day.reference_total=null;await act(async()=>w.dispatchEvent(new w.Event('focus')));await flush();assert.ok(box.textContent.includes('Chưa có tồn cuối'));});
await check('Camera tab does not poll session insights',async()=>{await mount();await nav('Camera');const before=fixture.state.calls.filter(c=>c.path.endsWith('/insights')).length;await act(async()=>w.dispatchEvent(new w.Event('focus')));await flush();assert.equal(fixture.state.calls.filter(c=>c.path.endsWith('/insights')).length,before);});

await check('Mismatched warehouse insights are rejected and retry never displays foreign totals',async()=>{await mount();fixture.state.insightsOverride={warehouse_id:'9'.repeat(32),session_id:ids.session,totals:{recorded_boxes:999}};await act(async()=>w.dispatchEvent(new w.Event('focus')));await flush();assert.ok(document.body.textContent.includes('Thống kê không khớp kho'));assert.equal(document.querySelector('.previous-day-summary').textContent.includes('999'),false);});
await check('Late response from warehouse A cannot replace warehouse B statistics',async()=>{if(root)await act(()=>root.unmount());const {useSessionInsights}=await import(new URL('features/sessions/sessionInsightsClient.js',build));const pending=[];globalThis.fetch=(url,init)=>new Promise(resolve=>pending.push({url,init,resolve}));function Probe({namespace,session}){const view=useSessionInsights(namespace,session,true,'fixed');return React.createElement('div',{'data-testid':'insights-race'},view.data?.totals?.recorded_boxes??'loading');}root=createRoot(document.getElementById('root'));const a={session_id:'1'.repeat(32)},b={session_id:'2'.repeat(32)};await act(async()=>root.render(React.createElement(Probe,{namespace:'a'.repeat(32),session:a})));await act(async()=>root.render(React.createElement(Probe,{namespace:'b'.repeat(32),session:b})));assert.equal(pending[0].init.signal.aborted,true);await act(async()=>pending[1].resolve(new Response(JSON.stringify({warehouse_id:'b'.repeat(32),session_id:b.session_id,totals:{recorded_boxes:2}}))));await flush();await act(async()=>pending[0].resolve(new Response(JSON.stringify({warehouse_id:'a'.repeat(32),session_id:a.session_id,totals:{recorded_boxes:999}}))));await flush();assert.equal(document.querySelector('[data-testid=insights-race]').textContent,'2');});
await check('Four inline cards show full totals without detail controls or detail requests',async()=>{await mount({duplicateReceipts:Array.from({length:23},(_,i)=>({review_id:String(i+1).padStart(32,'0'),duplicate_boxes:2,new_boxes:1})),workItems:[{review_id:ids.review,state:'saved_draft'}]});await nav('Phiên kiểm kê');const metrics=document.querySelector('.session-operation-metrics');assert.equal(metrics.children.length,4);assert.equal(metrics.querySelectorAll('button').length,0);assert.ok(metrics.textContent.includes('Lượt kiện trùng đã loại46'));assert.ok(metrics.textContent.includes('1 ảnh chờ ghi · 0 đang xử lý'));assert.ok(metrics.textContent.includes('Tạm tính · Chưa chốt'));assert.equal(document.querySelector('.session-detail-list'),null);assert.equal(fixture.state.calls.filter(c=>c.path.endsWith('/insights/details')||c.method!=='GET').length,0);});
await check('Compact reference preserves finalized changes and zero/unknown baselines',async()=>{await mount();await nav('Phiên kiểm kê');const original=globalThis.fetch;const base={warehouse_id:ids.warehouse,session_id:ids.session,totals:{recorded_boxes:3,product_types:1,receipt_count:1,duplicate_boxes:null,unknown_receipts:1,pending_reviews:null,processing_count:0,work_count:null,unreadable_reviews:1},reference:{type:'opening_stock',total:10,current_total:12,ratio_percent:120,change_percent:20,difference:2,finalized:true}};fixture.state.insightsOverride=base;await act(async()=>w.dispatchEvent(new w.Event('focus')));await flush();const box=document.querySelector('.session-reference-metric');assert.ok(box.textContent.includes('120%'));assert.ok(box.textContent.includes('Tăng 20% · +2 kiện'));assert.ok(document.querySelector('.session-operation-metrics').textContent.includes('Thiếu dữ liệu đối chiếu cũ'));assert.ok(document.querySelector('.session-operation-metrics').textContent.includes('Chưa đọc đủ dữ liệu'));fixture.state.insightsOverride={...base,reference:{...base.reference,total:0,ratio_percent:null,change_percent:null,difference:12}};await act(async()=>w.dispatchEvent(new w.Event('focus')));await flush();assert.ok(box.textContent.includes('Tăng 12 kiện · Mốc bằng 0'));assert.equal(/Infinity|NaN/.test(box.textContent),false);fixture.state.insightsOverride={...base,reference:null};await act(async()=>w.dispatchEvent(new w.Event('focus')));await flush();assert.ok(box.textContent.includes('Chưa có mốc đối chiếu'));globalThis.fetch=original;});

await check('Seven comparison results render only the selected unit, with image-wide totals',async()=>{
 await openReview({boxCount:7});await click(role('button','Kiểm tra trùng'));
 assert.equal(document.querySelectorAll('.duplicate-item').length,1);
 assert.ok(document.querySelector('.duplicate-item-heading').textContent.includes('Kiện 1'));
 assert.ok(document.querySelector('.comparison-total').textContent.includes('thêm 7 kiện'));
 await click(role('button','Kiện tiếp'));
 assert.ok(document.querySelector('.duplicate-item-heading').textContent.includes('Kiện 2'));
 assert.equal(role('combobox','Loại hàng').value,'2');
 assert.equal(role('button','Chọn kiện 2').getAttribute('aria-pressed'),'true');
 await click(role('button','Kiện trước'));
 assert.ok(document.querySelector('.duplicate-item-heading').textContent.includes('Kiện 1'));
 assert.equal(fixture.state.calls.filter(c=>c.path.endsWith('/confirm')).length,0);
});
await check('Selecting unit 11 keeps its original comparison number across paged lists',async()=>{
 await openReview({boxCount:101});await click(role('button','Kiểm tra trùng'));
 await click(role('button','Sau',role('navigation','Phân trang kiện trong ảnh')));
 await click(role('button',/Kiện 11/));
 assert.equal(document.querySelectorAll('.duplicate-item').length,1);
 assert.ok(document.querySelector('.duplicate-item-heading').textContent.includes('Kiện 11'));
 assert.equal(role('combobox','Loại hàng').value,'11');
});
await check('One selected comparison cannot bypass unresolved decisions elsewhere',async()=>{
 await openReview({boxCount:2});const original=globalThis.fetch;
 globalThis.fetch=async(input,init)=>{
  const response=await original(input,init);
  if(new URL(typeof input==='string'?input:input.url,'http://fixture').pathname.endsWith('/result')){
   const d=await response.json();return new Response(JSON.stringify({...d,reference_image_count:1,image_url:'/api/captures/fixture.svg',image_width:1920,image_height:1080,results:d.results.map(x=>({...x,decision_state:'suspected',decision_reason:'Độ tương đồng thấp',automatic_reference:{reference_image_url:'/api/captures/fixture.svg',reference_width:1920,reference_height:1080,reference_bounds:x.bounds,reference_state:'draft',can_mark_duplicate:false,weak_evidence:true},manual_zero_allowed:false,requires_human_decision:true,default_decision:'pending'}))}),{headers:{'content-type':'application/json'}});
  }return response;
 };
 await click(role('button','Kiểm tra trùng'));assert.equal(role('button','Cùng kiện · +0').disabled,true);assert.ok(role('img','Ảnh mới'));assert.ok(role('img','Ảnh đối chiếu'));await click(role('button','Hàng mới · +1'));
 assert.equal(role('checkbox','Xác nhận cách tính số lượng.').disabled,true);
 await click(role('button','Kiện tiếp'));await click(role('button','Hàng mới · +1'));
 assert.equal(role('checkbox','Xác nhận cách tính số lượng.').disabled,false);
 await click(role('button','Kiện trước'));assert.equal(role('button','Hàng mới · +1').getAttribute('aria-pressed'),'true');
});
await check('Finalizing session one exposes creation of session two on the same day',async()=>{
 await mount({recorded:true});await nav('Phiên kiểm kê');
 await click(role('checkbox',/Tôi đã kiểm kê đủ phạm vi/));await click(role('button','Chốt phiên'));
 assert.ok(role('group','Tạo phiên kiểm kê').textContent.includes('Phiên trước đã chốt'));
 await type(role('textbox','Tên phiên mới'),'Buổi chiều');await click(role('button','Tạo phiên 2'));
 await nav('Phiên kiểm kê');
 const select=role('combobox','Phiên kiểm kê');assert.equal(select.options.length,3);
 assert.ok(select.textContent.includes('#1'));assert.ok(select.textContent.includes('#2 · Buổi chiều'));
 assert.equal(select.value,'2'.repeat(32));
 assert.equal(fixture.state.calls.filter(c=>c.path.endsWith('/sessions')&&c.method==='POST').length,1);
 assert.equal(fixture.listing().find(x=>x.session_order===1).status,'closed');
});
await check('Existing finalized session remains selectable and another session can be created',async()=>{
 await mount({sessionClosed:true});await nav('Phiên kiểm kê');
 assert.equal(role('combobox','Phiên kiểm kê').value,ids.session);
 await type(role('textbox','Tên phiên mới'),'Kiểm kê lại');
 assert.equal(role('button','Tạo phiên 2').disabled,false);
});
await check('Old unclosed day explains server date and links to report instead of silently hiding creation',async()=>{
 await mount({sessionClosed:true,date:'2026-11-13',today:'2026-11-14'});await nav('Phiên kiểm kê');
 const box=role('group','Tạo phiên kiểm kê');assert.ok(box.textContent.includes('13/11/2026'));assert.ok(box.textContent.includes('14/11/2026'));
 assert.equal(role('button','Tạo phiên 2').disabled,true);
 await click(role('button','Đến báo cáo ngày để chốt ngày cũ'));
 assert.equal(role('tab','Báo cáo ngày').getAttribute('aria-selected'),'true');
 assert.equal(fixture.state.calls.filter(c=>c.method==='POST').length,0);
});
await check('An open session blocks another creation and can be reselected after blank selection',async()=>{
 await mount();await nav('Phiên kiểm kê');await change(role('combobox','Phiên kiểm kê'),'');
 assert.equal(role('button','Tạo phiên 2').disabled,true);
 assert.ok(role('group','Tạo phiên kiểm kê').textContent.includes('chưa chốt'));
 await click(role('button','Mở phiên chưa chốt'));assert.equal(role('combobox','Phiên kiểm kê').value,ids.session);
 assert.equal(fixture.state.calls.filter(c=>c.method==='POST').length,0);
});
await check('Closed day displays a permanent reason and never allows another session',async()=>{
 await mount({dayClosed:true,sessionClosed:true});await nav('Phiên kiểm kê');
 assert.ok(role('group','Tạo phiên kiểm kê').textContent.includes('đã chốt, không thể tạo thêm phiên'));
 assert.equal(role('textbox','Tên phiên mới').disabled,true);assert.equal(role('button','Tạo phiên 2').disabled,true);
});
await check('First session creation remains available when the day has no sessions',async()=>{
 await mount({noSessions:true});await nav('Phiên kiểm kê');
 assert.equal(role('combobox','Phiên kiểm kê').value,'');
 await type(role('textbox','Tên phiên mới'),'Phiên sáng');await click(role('button','Tạo phiên 1'));
 await nav('Phiên kiểm kê');assert.equal(role('combobox','Phiên kiểm kê').value,'1'.repeat(32));
});
await check('Two rapid submit events create at most one new session',async()=>{
 await mount({sessionClosed:true});await nav('Phiên kiểm kê');await type(role('textbox','Tên phiên mới'),'Phiên hai');
 const form=document.querySelector('.session-create-form');
 await act(async()=>{fireEvent.submit(form);fireEvent.submit(form);});await flush();
 assert.equal(fixture.state.calls.filter(c=>c.path.endsWith('/sessions')&&c.method==='POST').length,1);
});


const stockDays=[{date:'2026-11-06',total:999},{date:'2026-11-07',total:7},{date:'2026-11-08',total:12},{date:'2026-11-09',total:0},{date:'2026-11-10',total:100,status:'open'},{date:'2026-11-11',total:18}];
await check('Weekly stock uses exactly seven calendar dates in chronological order and closed totals',async()=>{
 await mount({stockHistory:stockDays});const chart=document.querySelector('.weekly-stock');
 assert.ok(role('heading','Tồn cuối ngày · 7 ngày gần nhất'));
 const cols=[...chart.querySelectorAll('.weekly-stock-column')];assert.equal(cols.length,7);
 assert.deepEqual(cols.map(c=>c.querySelector('.weekly-stock-date').textContent),['06/11','07/11','08/11','09/11','10/11','11/11','12/11']);
 assert.equal(cols[0].querySelector('.weekly-stock-value').textContent,'999');
 assert.equal(cols[3].querySelector('.weekly-stock-value').textContent,'0');
 assert.equal(cols[4].querySelector('.weekly-stock-value').textContent,'—');
 assert.equal(cols[6].querySelector('.weekly-stock-value').textContent,'—');
 assert.equal(fixture.state.calls.filter(c=>c.method!=='GET').length,0);
 assert.ok(fixture.state.maxReportReads<=3);
});
await check('Clicking a chart column reveals exact finalized quantity and date without writes',async()=>{
 await click(role('button',/11\/11\/2026: 18 kiện/));assert.ok(document.querySelector('.weekly-stock-detail').textContent.includes('18 kiện'));
 assert.ok(document.querySelector('.weekly-stock-detail').textContent.includes('11/11/2026'));
 assert.equal(fixture.state.calls.filter(c=>c.method!=='GET').length,0);
});
await check('Missing calendar day is not silently carried forward from previous stock',async()=>{
 await mount({stockHistory:[{date:'2026-11-07',total:77}]});const c=role('button',/8\/11\/2026: Chưa kiểm kê/);
 assert.equal(c.querySelector('.weekly-stock-value').textContent,'—');await click(c);
 assert.ok(document.querySelector('.weekly-stock-detail').textContent.includes('Chưa kiểm kê'));
});
await check('Failed and inconsistent finalized reports remain unknown while valid days display',async()=>{
 await mount({stockHistory:[{date:'2026-11-07',total:7},{date:'2026-11-08',total:8,fail:true},{date:'2026-11-09',total:9,itemTotal:10}]});
 assert.ok(role('button',/7\/11\/2026: 7 kiện/));
 assert.equal(document.querySelectorAll('.weekly-stock-column.error').length,2);
 assert.ok(document.querySelector('.weekly-stock').textContent.includes('2 ngày chưa đọc được'));
});
await check('Chart retry recovers a failed report with no inventory mutation',async()=>{
 fixture.state.stockHistory[1].fail=false;fixture.state.stockHistory[2].itemTotal=9;
 await click(role('button','Làm mới biểu đồ tồn cuối ngày'));assert.equal(document.querySelectorAll('.weekly-stock-column.error').length,0);
 assert.ok(role('button',/8\/11\/2026: 8 kiện/));assert.equal(fixture.state.calls.filter(c=>c.method!=='GET').length,0);
});
await check('List read failure never keeps stale chart numbers',async()=>{
 fixture.state.stockListFailure=true;await click(role('button','Làm mới biểu đồ tồn cuối ngày'));
 assert.equal(document.querySelectorAll('.weekly-stock-column').length,0);
 assert.ok(document.querySelector('.weekly-stock').textContent.includes('Chưa tải được tồn cuối ngày'));
 fixture.state.stockListFailure=false;await click(role('button','Làm mới biểu đồ tồn cuối ngày'));assert.equal(document.querySelectorAll('.weekly-stock-column').length,7);
});
await check('Switching away from overview stops chart refresh requests while focus events fire',async()=>{
 await nav('Camera');const before=fixture.state.calls.filter(c=>c.path.endsWith('/report')).length;
 await act(async()=>w.dispatchEvent(new w.Event('focus')));await flush();
 assert.equal(fixture.state.calls.filter(c=>c.path.endsWith('/report')).length,before);
});
await check('Changing selected inventory date does not shift the last-seven-day calendar window',async()=>{
 await mount({date:'2026-11-10',today:'2026-11-12',stockHistory:[{date:'2026-11-11',total:11}]});
 assert.equal(document.querySelector('.weekly-stock-date').textContent,'06/11');assert.ok(role('button',/11\/11\/2026: 11 kiện/));
});
await check('Unfinalized today never shows a session result as closing stock',async()=>{
 await mount({recorded:true,boxCount:99});assert.equal(role('button',/12\/11\/2026: Chưa chốt/).querySelector('.weekly-stock-value').textContent,'—');
});
await check('Late response after logout cannot expose previous warehouse stock to another user',async()=>{
 await mount({stockHistory:[{date:'2026-11-11',total:888,delay:120}]});
 await click(document.querySelector('.profile-menu summary'));await click(role('button','Đăng xuất'));
 await type(role('textbox','Tên đăng nhập'),'user_b');await type(document.querySelector('#auth-password'),'fixture-only-pass');
 fixture.state.stockHistory=[];await act(async()=>fireEvent.submit(document.querySelector('.auth-form')));await flush();
 await act(async()=>{await new Promise(r=>setTimeout(r,160));});await flush();
 assert.equal(document.querySelector('.weekly-stock').textContent.includes('888'),false);
 const reports=fixture.state.calls.filter(c=>c.path.endsWith('/report'));assert.ok(reports.every(c=>c.warehouse===ids.warehouse));
});


await check('Overview camera status is grouped with title and appears once',async()=>{
 await mount();const h=document.querySelector('#panel-dashboard .workspace-page-heading');assert.equal(h.querySelectorAll('.workspace-camera-status').length,1);assert.equal(document.querySelectorAll('.workspace-camera-status').length,1);
});
await check('User support compose/reply and categories remain usable',async()=>{
 await mount({supportData:true});await nav('Hỗ trợ');await click(role('button',/Cần kiểm tra camera/));
 assert.ok(role('textbox','Nội dung trả lời'));await type(role('textbox','Nội dung trả lời'),'Đã kiểm tra nguồn camera.');await click(role('button','Gửi trả lời'));
 assert.ok(document.querySelector('.support-messages').textContent.includes('Đã kiểm tra nguồn camera.'));
 await click(role('button','Tạo yêu cầu'));assert.ok(role('textbox','Tiêu đề'));assert.ok(role('combobox','Nhóm vấn đề'));assert.ok(role('textbox','Mô tả'));assert.ok(role('button','Gửi yêu cầu'));
});
await check('User recovery-email and password screens retain fields and cancel navigation',async()=>{
 await mount();await click(document.querySelector('.profile-menu summary'));await click(role('button','Email khôi phục'));
 assert.ok(role('heading','Email khôi phục'));assert.ok(role('textbox','Email'));assert.ok(document.querySelector('input[name=current_password]'));await click(role('button','Hủy'));
 await click(document.querySelector('.profile-menu summary'));await click(role('button','Đổi mật khẩu'));
 assert.ok(role('heading','Đổi mật khẩu'));assert.equal(document.querySelectorAll('.account-card input[type=password]').length,3);await click(role('button','Quay lại'));assert.ok(role('heading','Tổng quan kho'));
});
await check('Admin overview retains account metrics and storage-capacity details',async()=>{
 await mount({role:'admin'});assert.equal(document.querySelectorAll('.metric-grid .metric-card').length,4);assert.ok(role('heading','Dung lượng hệ thống'));assert.equal(document.querySelectorAll('.server-storage-grid>div').length,3);
});
await check('Admin read-only warehouse day/session/receipt navigation remains complete',async()=>{
 await mount({role:'admin'});await nav('Dữ liệu kho');await click(role('button','Xem dữ liệu'));
 assert.ok(role('heading','Kho user_a'));assert.equal(document.querySelectorAll('.admin-warehouse-metrics>div').length,5);
 await click(role('button','Xem ngày'));assert.ok(role('table','Báo cáo ngày của kho'));await click(role('button','Xem phiên'));
 assert.ok(role('region','Chi tiết phiên kiểm kê'));await click(role('button','Xem ảnh & kiện'));
 assert.ok(role('region','Ảnh và dữ liệu đã ghi'));assert.ok(role('table','Các kiện đã ghi'));
 assert.equal(fixture.state.calls.filter(c=>c.path.startsWith('/api/admin/warehouses/')&&c.method!=='GET').length,0);
});
await check('Admin lock and revoke controls still submit the expected explicit action',async()=>{
 await mount({role:'admin'});await nav('Tài khoản');await click(role('button','Chi tiết'));await click(role('button','Khóa tài khoản'));
 await type(role('textbox','Lý do'),'Kiểm thử khóa tài khoản');await click(role('button','Xác nhận'));assert.equal(fixture.state.lastAccountAction,'lock');
 await click(role('button','Thu hồi đăng nhập'));await type(role('textbox','Lý do'),'Kiểm thử thu hồi');await click(role('button','Xác nhận'));assert.equal(fixture.state.lastAccountAction,'revoke');
});
await check('Admin support thread retains reply and state-change actions',async()=>{
 await mount({role:'admin',supportData:true});await nav('Hộp thư hỗ trợ');await click(role('button',/Cần kiểm tra camera/));
 await type(role('textbox','Nội dung trả lời'),'Đã nhận yêu cầu.');await click(role('button','Gửi trả lời'));assert.ok(document.querySelector('.support-messages').textContent.includes('Đã nhận yêu cầu.'));
 await click(role('button','Đang hỗ trợ'));assert.equal(fixture.state.ticketState,'in_progress');
});
await check('User/admin audit navigation does not introduce unhandled fixture API paths',async()=>{
 assert.deepEqual(fixture.state.unknown,[]);
});

await check('Pending drafts can be reopened without a discard action or a global close block', async()=>{
 await mount({recorded:true, workItems:[{review_id:ids.review,state:'draft'}]});
 await nav('Phiên kiểm kê');
 await click(role('checkbox',/Tôi đã kiểm kê đủ phạm vi/));
 assert.equal(role('button','Chốt phiên').disabled,false);
 await click(role('button','Xem việc cần xử lý'));
 await click(role('button',/Mở bản nháp /));
 assert.equal(document.querySelector('#panel-review').hidden,false);
 assert.equal(document.querySelector('#panel-review input[name=reason]'),null);
 assert.equal(fixture.state.calls.some(call=>call.path.endsWith('/discard')),false);
});

if(root)await act(()=>root.unmount());dom.window.close();
const report={environment:'Node + JSDOM; real React effects/handlers, fixture API. Not a browser layout or real database test.',passed:results.filter(r=>r.passed).length,failed:results.filter(r=>!r.passed).length,results,jsErrors};
fs.writeFileSync(process.env.QA_REPORT||new URL('../../docs/test_reports/dom.json',import.meta.url),JSON.stringify(report,null,2));console.log(JSON.stringify({passed:report.passed,failed:report.failed,jsErrors}));if(report.failed||jsErrors.length)process.exitCode=1;
