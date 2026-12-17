// Runs only against local fixture builds. No live login, database, camera or GPU.
import fs from 'node:fs';import path from 'node:path';import http from 'node:http';
import {chromium,expect} from '@playwright/test';import AxeBuilder from '@axe-core/playwright';
import {createFixture,ids} from '../fixtures/fixture.mjs';
const [beforePath,afterPath,reportPath]=process.argv.slice(2).map(p=>path.resolve(p));
if(!beforePath||!afterPath||!reportPath)throw Error('Usage: browser_check.mjs BEFORE_DIST AFTER_DIST REPORT');
const results=[],errors=[];let browser,lastStep='starting';
function record(name,value,details){results.push({name,passed:Boolean(value),...(details?{details}: {})});persistProgress();if(!value){console.error('FAIL DETAILS · '+JSON.stringify(details||null));throw Error(name);}console.log('PASS · '+name);}
const server=http.createServer((req,res)=>{
 const url=new URL(req.url,'http://fixture');let filename;
 if(url.pathname==='/before/')filename=path.join(beforePath,'index.html');
 else if(url.pathname==='/after/')filename=path.join(afterPath,'index.html');
 else if(/^\/assets\/[a-zA-Z0-9_.-]+$/.test(url.pathname))filename=[afterPath,beforePath].map(root=>path.join(root,url.pathname.slice(1))).find(p=>fs.existsSync(p));
 if(!filename){res.writeHead(404);return res.end('Not found');}
 res.setHeader('Content-Type',filename.endsWith('.js')?'text/javascript':filename.endsWith('.css')?'text/css':'text/html');res.end(fs.readFileSync(filename));
});
const violations={};
function persistProgress(status='running'){
 fs.mkdirSync(path.dirname(reportPath),{recursive:true});
 fs.writeFileSync(reportPath,JSON.stringify({status,last_step:lastStep,runner_version:'live-logs-v2',results,errors,accessibility:violations,scope:'Local production builds + fixture APIs. No real camera/GPU/database writes. Automated axe checks are not full accessibility certification.'},null,2));
}
function step(name){lastStep=name;console.log('STEP · '+name);persistProgress();}
try{
 step('Khoi dong may chu kiem thu loopback');
 await new Promise((resolve,reject)=>{server.once('error',reject);server.listen(0,'127.0.0.1',resolve);});
 const origin='http://127.0.0.1:'+server.address().port;
 const executable=[process.env['ProgramFiles(x86)'],process.env.ProgramFiles,process.env.LOCALAPPDATA].filter(Boolean).flatMap(root=>[path.join(root,'Microsoft/Edge/Application/msedge.exe'),path.join(root,'Google/Chrome/Application/chrome.exe')]).find(p=>fs.existsSync(p));
 step('Mo trinh duyet '+(executable?(executable.toLowerCase().includes('msedge')?'Edge':'Chrome'):'Playwright Chromium'));
 browser=await chromium.launch({headless:true,...(executable?{executablePath:executable}:{})});
 async function makePage(label,options={}){
  step(label+': tai giao dien '+(options.role||'user')); 
  const fixture=createFixture(options);const context=await browser.newContext({viewport:{width:1600,height:900},locale:'vi-VN'});const page=await context.newPage();
  page.on('pageerror',e=>{errors.push(String(e));console.log('PAGE ERROR · '+String(e));persistProgress();});
  context.setDefaultTimeout(15000);context.setDefaultNavigationTimeout(20000);
  await page.route('**/api/**',async route=>{
   const request=route.request();const url=new URL(request.url());
   if(url.pathname.startsWith('/api/captures/'))return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080"><rect width="1920" height="1080" fill="#dce5ef"/><rect x="100" y="240" width="700" height="500" fill="#af9575"/></svg>'});
   const response=await fixture.fetch(request.url(),{method:request.method(),headers:request.headers(),body:request.postData()||undefined});
   await route.fulfill({status:response.status,headers:Object.fromEntries(response.headers),body:await response.text()});
  });
  await page.goto(origin+'/'+label+'/',{waitUntil:'domcontentloaded'});await page.getByRole('tab',{name:options.role==='admin'?'Tổng quan':'Camera',exact:true}).waitFor();
  return {page,context,fixture};
 }
 async function nav(page,name){const tab=page.getByRole('tab',{name,exact:true});if(!await tab.isVisible())await page.getByRole('button',{name:'Mở menu điều hướng',exact:true}).click();await tab.click();}
 async function openReview(page){step('Mo ban nhap fixture va cho thanh thao tac');await nav(page,'Camera');const detail=page.getByText('Mở bản nháp đã lưu',{exact:true});if(!await detail.evaluate(e=>e.closest('details').open))await detail.click();await page.getByRole('textbox',{name:'Mã bản nháp',exact:true}).fill(ids.review);await page.getByRole('button',{name:'Tải bản nháp',exact:true}).click();await page.getByRole('region',{name:'Thao tác ảnh kiểm kê'}).waitFor();}
 async function nested(page){return page.evaluate(()=>[...document.querySelectorAll('.portal-content *')].filter(e=>{const c=getComputedStyle(e);return e.getClientRects().length&&['auto','scroll'].includes(c.overflowY)&&e.scrollHeight>e.clientHeight+2;}).map(e=>e.className));}
 async function smoke(label){step(label+': luong luu / doi chieu / ghi nhan');const {page,context,fixture}=await makePage(label);await openReview(page);const bar=page.getByRole('region',{name:'Thao tác ảnh kiểm kê'});await bar.getByRole('button',{name:'Lưu hiệu chỉnh',exact:true}).click();await expect(bar.getByRole('button',{name:'Kiểm tra trùng',exact:true})).toBeEnabled();await bar.getByRole('button',{name:'Kiểm tra trùng',exact:true}).click();await expect(page.getByLabel('Xác nhận cách tính số lượng.',{exact:true})).toBeEnabled();await expect(bar.getByRole('button',{name:'Ghi vào phiên',exact:true})).toBeDisabled();await page.getByLabel('Xác nhận cách tính số lượng.',{exact:true}).check();await expect(bar.getByRole('button',{name:'Ghi vào phiên',exact:true})).toBeEnabled();
   const commit=bar.getByRole('button',{name:'Ghi vào phiên',exact:true});
   const dialog=page.getByRole('dialog',{name:'Xác nhận thao tác'});
   if(label==='before')page.once('dialog',d=>d.accept());
   await commit.click();
   if(label==='after'){
     await expect(dialog).toContainText('Sau khi ghi');
     const back=dialog.getByRole('button',{name:'Quay lại'});
     await expect(back).toBeFocused();
     await page.keyboard.press('Escape');
     await expect(dialog).toHaveCount(0);
     await expect(commit).toBeFocused();
     await commit.click();
     await back.click();
     await expect(dialog).toHaveCount(0);
     record('Escape and back cancel without inventory writes',!fixture.state.calls.some(c=>c.path.endsWith('/confirm')));
     await commit.click();
   }
   if(label==='after'||await dialog.count())await dialog.getByRole('button',{name:'Xác nhận',exact:true}).click();
   await expect(bar.getByRole('button')).toHaveCount(0);record(label+': one commit, then draft locked',fixture.state.calls.filter(c=>c.path.endsWith('/confirm')).length===1);await context.close();}
 await smoke('before');await smoke('after');
 const {page,context,fixture}=await makePage('after',{boxCount:101});await openReview(page);
 const footer=page.getByRole('region',{name:'Thao tác ảnh kiểm kê'});
 record('Single workflow footer and confirmation',await footer.count()===1&&await page.getByLabel('Xác nhận cách tính số lượng.',{exact:true}).count()===1);
 const reviewPageSize=await page.getByRole('navigation',{name:'Phân trang kiện trong ảnh',exact:true}).count()?10:12;
 record('Large review renders first page only',await page.locator('#boxes .box-item').count()===reviewPageSize);
 await page.getByRole('button',{name:'Sau',exact:true}).click();await expect(page.locator('#boxes .box-item').first()).toContainText('Kiện '+(reviewPageSize+1));record('Paging preserves original item numbering',true);
 await page.getByRole('searchbox',{name:'Tìm kiện hàng'}).fill('kiện 101');await expect(page.locator('#boxes .box-item')).toHaveCount(1);await expect(page.locator('#boxes .box-item')).toContainText('Kiện 101');record('Search works across all pages',true);
 await page.getByRole('button',{name:'Hiện kiện đang chọn',exact:true}).click();await expect(page.locator('#boxes .box-item[aria-pressed=true]')).toContainText('Kiện 01');record('Hidden selection can be brought back',true);
 await page.getByRole('button',{name:/Kiện 02/}).click();await expect(page.getByRole('combobox',{name:'Loại hàng',exact:true})).toHaveValue('2');record('Image and inspector follow selected item',await page.getByRole('button',{name:'Chọn kiện 2',exact:true}).getAttribute('aria-pressed')==='true');
 await page.getByText('Ghi chú hiệu chỉnh',{exact:true}).click();await page.getByRole('textbox',{name:'Ghi chú / căn cứ hiệu chỉnh'}).fill('Kiểm thử giao diện');await expect(footer.getByRole('button',{name:'Kiểm tra trùng',exact:true})).toBeDisabled();record('Edits invalidate comparison',true);
 for(const [width,height] of [[1600,900],[1024,768],[768,1024],[390,844],[360,740],[900,480]]){
  step('Kiem tra bo cuc '+width+'x'+height);
  await page.setViewportSize({width,height});await page.waitForTimeout(200);
  record(`No horizontal page overflow ${width}x${height}`,await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  record(`No nested vertical scrolling ${width}x${height}`,(await nested(page)).length===0);
  await footer.scrollIntoViewIfNeeded();const box=await footer.boundingBox();record(`Workflow fits viewport ${width}x${height}`,box.x>=0&&box.x+box.width<=width+2&&box.y>=-1&&box.y+box.height<=height+2);
  if(width<=900){await page.getByRole('button',{name:'Mở menu điều hướng',exact:true}).click();await expect(page.getByRole('dialog',{name:'Thanh điều hướng'})).toBeVisible();await page.keyboard.press('Escape');await expect(page.getByRole('dialog',{name:'Thanh điều hướng'})).toHaveCount(0);record(`Mobile menu closes with Escape ${width}x${height}`,true);}
 }
 await page.setViewportSize({width:1600,height:900});await page.emulateMedia({reducedMotion:'reduce'});record('Reduced motion is respected',await page.locator('#panel-review').evaluate(e=>parseFloat(getComputedStyle(e).animationDuration)===0));
 await context.close();
 const layout=await makePage('after');await nav(layout.page,'Phiên kiểm kê');
 for(const [width,height] of [[1600,900],[1280,720],[1080,800],[1024,768],[768,1024],[390,844],[360,740]]){
  await layout.page.setViewportSize({width,height});await layout.page.waitForTimeout(200);
  const group=layout.page.locator('.session-controls'),select=group.locator('.context-card'),close=group.locator('.session-finalize');
  const a=await select.boundingBox(),b=await close.boundingBox();
  record(`Session close follows selectors with a 16px gap ${width}x${height}`,Math.abs(b.y-a.y-a.height-16)<=1&&Math.abs(a.x-b.x)<=1&&Math.abs(a.width-b.width)<=1);
  record(`Session fits page ${width}x${height}`,await layout.page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  record(`Session has no nested vertical scrolling ${width}x${height}`,(await nested(layout.page)).length===0);
 }
 await layout.page.setViewportSize({width:1600,height:900});const details=layout.page.locator('.session-controls .day-setup');await details.locator('summary').first().click();
 let selectBox=await layout.page.locator('.session-controls .context-card').boundingBox(),closeBox=await layout.page.locator('.session-controls .session-finalize').boundingBox();
 record('Opening day details keeps closing controls immediately below selectors',Math.abs(closeBox.y-selectBox.y-selectBox.height-16)<=1);
 // A taller table must not push apart the two cards on the left.
 await layout.page.locator('#session').evaluate(e=>e.style.minHeight='1800px');
 selectBox=await layout.page.locator('.session-controls .context-card').boundingBox();closeBox=await layout.page.locator('.session-controls .session-finalize').boundingBox();
 record('Very tall reconciliation table does not stretch the left column gap',Math.abs(closeBox.y-selectBox.y-selectBox.height-16)<=1);
 await openReview(layout.page);
 const headingStyles=await layout.page.locator('.review-tab-grid>.card>.card-heading').evaluateAll(nodes=>nodes.map(e=>{const c=getComputedStyle(e);return {shadow:c.boxShadow,border:c.borderBottomWidth,style:c.borderBottomStyle,color:c.borderBottomColor,position:c.position};}));
 const standard=await layout.page.locator('.session-stock-card .card-heading').evaluate(e=>getComputedStyle(e).borderBottomColor);
 record('Both review headings use a thin standard border without shadow',headingStyles.length===2&&headingStyles.every(s=>s.shadow==='none'&&s.border==='1px'&&s.style==='solid'&&s.color===standard&&s.position==='sticky'));
 await layout.context.close();
 const insightsTest=await makePage('after',{duplicateReceipts:Array.from({length:23},(_,i)=>({review_id:String(i+1).padStart(32,'0'),duplicate_boxes:2,new_boxes:1})),workItems:[{review_id:ids.review,state:'saved_draft'}]});
 await expect(insightsTest.page.locator('#panel-dashboard .workspace-page-heading button')).toHaveCount(0);
 await expect(insightsTest.page.locator('#panel-dashboard .workspace-metric')).toHaveCount(4);
 await expect(insightsTest.page.locator('.previous-day-summary')).toContainText('Tạm tính');
 record('Overview retains four summary cards, adds provisional previous-day ratio and removes capture shortcut',true);
 await nav(insightsTest.page,'Phiên kiểm kê');
 await expect(insightsTest.page.locator('#panel-session .workspace-page-heading').getByRole('button',{name:'Chụp ảnh',exact:true})).toHaveCount(0);
 await expect(insightsTest.page.locator('#panel-session .workspace-page-heading').getByRole('button',{name:'Làm mới',exact:true})).toBeVisible();
 await expect(insightsTest.page.locator('.session-operation-metrics')).toContainText('Lượt kiện trùng đã loại');
 await expect(insightsTest.page.locator('.session-operation-metrics')).toContainText('46');
 await expect(insightsTest.page.locator('.session-operation-metrics article')).toHaveCount(4);
 await expect(insightsTest.page.locator('.session-operation-metrics button')).toHaveCount(0);
 await expect(insightsTest.page.locator('.session-detail-list')).toHaveCount(0);
 await expect(insightsTest.page.locator('.session-operation-metrics')).toContainText('1 ảnh chờ ghi · 0 đang xử lý');
 await expect(insightsTest.page.locator('.session-reference-metric')).toContainText('Tạm tính · Chưa chốt');
 record('Four concise cards show whole-session totals inline without detail buttons',insightsTest.fixture.state.calls.every(c=>c.method==='GET')&&!insightsTest.fixture.state.calls.some(c=>c.path.endsWith('/insights/details')));
 for(const [width,height] of [[1600,900],[1280,720],[1080,800],[768,1024],[390,844],[360,740]]){
  await insightsTest.page.setViewportSize({width,height});await insightsTest.page.waitForTimeout(150);
  record(`Detailed session metrics fit ${width}x${height}`,await insightsTest.page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  record(`Detailed session has no nested vertical scrolling ${width}x${height}`,(await nested(insightsTest.page)).length===0);
 }
 await insightsTest.context.close();
 // New regressions: long comparisons and creating the next session.
 const many=await makePage('after',{boxCount:7});await openReview(many.page);
 await many.page.getByRole('button',{name:'Kiểm tra trùng',exact:true}).click();
 await expect(many.page.locator('.duplicate-item')).toHaveCount(1);
 await expect(many.page.locator('.comparison-total')).toContainText('thêm 7 kiện');
 await many.page.getByRole('button',{name:'Kiện tiếp',exact:true}).click();
 await expect(many.page.locator('.duplicate-item-heading')).toContainText('Kiện 2');
 await expect(many.page.getByRole('combobox',{name:'Loại hàng',exact:true})).toHaveValue('2');
 record('Seven results show one selected comparison and whole-image totals',true);
 for(const [width,height] of [[1600,900],[1280,720],[1024,768],[768,1024],[390,844],[360,740]]){
  await many.page.setViewportSize({width,height});await many.page.waitForTimeout(250);
  record(`Compared image has no horizontal overflow ${width}x${height}`,await many.page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  record(`Compared image has no nested vertical scrolling ${width}x${height}`,(await nested(many.page)).length===0);
  if(width>=1024){
   await many.page.locator('.duplicate-item').scrollIntoViewIfNeeded();await many.page.waitForTimeout(250);
   const media=await many.page.locator('.image-card .review-media').boundingBox(),bar=await many.page.locator('.review-primary-actions').boundingBox();
   record(`Image stays visible beside comparison ${width}x${height}`,media.height>=100&&media.y>=55&&media.y+media.height<=bar.y+1,{media,bar});
  }
 }
 await many.context.close();
 const creation=await makePage('after',{recorded:true});await nav(creation.page,'Phiên kiểm kê');
 await creation.page.getByLabel(/Tôi đã kiểm kê đủ phạm vi/).check();
 await creation.page.getByRole('button',{name:'Chốt phiên',exact:true}).click();
 const closing=creation.page.getByRole('dialog',{name:'Xác nhận thao tác'});
 await expect(closing).toContainText('Chốt tồn');
 await closing.getByRole('button',{name:'Xác nhận',exact:true}).click();
 await expect(creation.page.locator('.session-create-reason')).toContainText('Phiên trước đã chốt');
 await creation.page.getByRole('textbox',{name:'Tên phiên mới',exact:true}).fill('Phiên chiều');
 await creation.page.getByRole('button',{name:'Tạo phiên 2',exact:true}).click();await nav(creation.page,'Phiên kiểm kê');
 await expect(creation.page.getByRole('combobox',{name:'Phiên kiểm kê',exact:true})).toHaveValue('2'.repeat(32));
 const options=await creation.page.getByRole('combobox',{name:'Phiên kiểm kê',exact:true}).locator('option').allTextContents();
 record('Finalize first session then create/select second; first retained',options.some(t=>t.includes('#1')&&t.includes('Đã chốt'))&&options.some(t=>t.includes('#2')&&t.includes('Phiên chiều'))&&creation.fixture.state.calls.filter(c=>c.path.endsWith('/sessions')&&c.method==='POST').length===1);
 await creation.context.close();
 const oldDay=await makePage('after',{sessionClosed:true,date:'2026-11-13',today:'2026-11-14'});await nav(oldDay.page,'Phiên kiểm kê');
 await expect(oldDay.page.locator('.session-create-reason')).toContainText('13/11/2026');await expect(oldDay.page.locator('.session-create-reason')).toContainText('14/11/2026');
 await expect(oldDay.page.getByRole('button',{name:'Tạo phiên 2',exact:true})).toBeDisabled();
 await oldDay.page.getByRole('button',{name:'Đến báo cáo ngày để chốt ngày cũ',exact:true}).click();
 record('Old day gives visible reason and route to day report; no write',await oldDay.page.getByRole('tab',{name:'Báo cáo ngày',exact:true}).getAttribute('aria-selected')==='true'&&oldDay.fixture.state.calls.every(c=>c.method==='GET'));
 await oldDay.context.close();
 const blank=await makePage('after',{noSessions:true});await nav(blank.page,'Phiên kiểm kê');
 await blank.page.getByRole('textbox',{name:'Tên phiên mới',exact:true}).fill('Phiên đầu');await blank.page.getByRole('button',{name:'Tạo phiên 1',exact:true}).click();await nav(blank.page,'Phiên kiểm kê');
 record('Day without sessions can create first session',await blank.page.getByRole('combobox',{name:'Phiên kiểm kê',exact:true}).inputValue()==='1'.repeat(32));await blank.context.close();
 const drawing=await makePage('after');await openReview(drawing.page);
 await drawing.page.getByRole('button',{name:'Thêm kiện',exact:true}).click();
 const coordinates=await drawing.page.locator('.review-media>svg').evaluate(svg=>{
  const matrix=svg.getScreenCTM();return [[1100,250],[1700,900]].map(([x,y])=>{const p=svg.createSVGPoint();p.x=x;p.y=y;const q=p.matrixTransform(matrix);return {x:q.x,y:q.y};});
 });
 await drawing.page.mouse.move(coordinates[0].x,coordinates[0].y);await drawing.page.mouse.down();await drawing.page.mouse.move(coordinates[1].x,coordinates[1].y,{steps:5});await drawing.page.mouse.up();
 await expect(drawing.page.locator('#boxes .box-item')).toHaveCount(3);
 const bounds=await drawing.page.locator('.review-media g[role=button]').last().locator('rect.unit-outline').evaluate(e=>['x','y','width','height'].map(k=>Number(e.getAttribute(k))));
 record('Viewport-fitted image preserves pointer coordinate mapping',Math.abs(bounds[0]-1100)<3&&Math.abs(bounds[1]-250)<3&&Math.abs(bounds[2]-600)<3&&Math.abs(bounds[3]-650)<3,bounds);
 await drawing.context.close();


 const stock=await makePage('after',{stockHistory:[{date:'2026-11-07',total:70},{date:'2026-11-08',total:120},{date:'2026-11-09',total:0},{date:'2026-11-10',total:999,status:'open'},{date:'2026-11-11',total:180}]});
 await expect(stock.page.locator('.weekly-stock-column')).toHaveCount(7);
 record('Seven vertical columns use calendar dates and finalized whole-warehouse stock',JSON.stringify(await stock.page.locator('.weekly-stock-date').allTextContents())===JSON.stringify(['06/11','07/11','08/11','09/11','10/11','11/11','12/11']));
 await expect(stock.page.getByRole('button',{name:'9/11/2026: 0 kiện · Đã chốt ngày',exact:true})).toBeVisible();
 await expect(stock.page.getByRole('button',{name:'10/11/2026: Chưa chốt',exact:true})).toBeVisible();
 await expect(stock.page.getByRole('button',{name:'6/11/2026: Chưa kiểm kê',exact:true})).toBeVisible();
 const high=await stock.page.getByRole('button',{name:'11/11/2026: 180 kiện · Đã chốt ngày',exact:true}).locator('.weekly-stock-bar').boundingBox();
 const low=await stock.page.getByRole('button',{name:'7/11/2026: 70 kiện · Đã chốt ngày',exact:true}).locator('.weekly-stock-bar').boundingBox();
 const barStyles=await stock.page.locator('.weekly-stock-column').evaluateAll(nodes=>nodes.map(node=>{const c=getComputedStyle(node),area=node.querySelector('.weekly-stock-bar-area'),bar=node.querySelector('.weekly-stock-bar');const a=area.getBoundingClientRect(),b=bar.getBoundingClientRect();return {display:c.display,gap:c.gap,paddingTop:c.paddingTop,paddingBottom:c.paddingBottom,background:c.backgroundColor,areaHeight:a.height,barHeight:b.height,areaBottom:a.bottom,barBottom:b.bottom};}));
 record('Chart columns retain grid geometry despite shared button styles',barStyles.every(s=>s.display==='grid'&&s.gap==='0px'&&s.paddingTop==='0px'&&s.paddingBottom==='0px'&&s.areaHeight>100),barStyles);
 record('Column heights follow quantities, zero and missing remain different',high.height>low.height&&Math.abs(high.height/low.height-180/70)<.03,{high,low,barStyles});
 record('All bars share the grid baseline',barStyles.every(s=>Math.abs(s.areaBottom-s.barBottom)<=1),barStyles);
 await stock.page.getByRole('button',{name:'11/11/2026: 180 kiện · Đã chốt ngày',exact:true}).focus();await stock.page.keyboard.press('Enter');
 await expect(stock.page.locator('.weekly-stock-detail')).toContainText('180 kiện');record('Chart columns support keyboard selection with exact values',true);
 for(const [width,height] of [[1600,900],[1280,720],[1024,768],[768,1024],[390,844],[360,740]]){
  await stock.page.setViewportSize({width,height});await stock.page.waitForTimeout(100);
  record(`Weekly chart has no page overflow ${width}x${height}`,await stock.page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  record(`Weekly chart has no nested vertical scrolling ${width}x${height}`,(await nested(stock.page)).length===0);
  const labels=await stock.page.locator('.weekly-stock-date').evaluateAll(nodes=>nodes.map(e=>{const b=e.getBoundingClientRect();return {left:b.left,right:b.right};}));
  record(`Seven date labels fit without overlap ${width}x${height}`,labels.every((b,i)=>b.left>=0&&b.right<=width+1&&(!i||b.left>=labels[i-1].right)));
  const shapes=await stock.page.locator('.weekly-stock-column.closed .weekly-stock-bar').evaluateAll(nodes=>nodes.map(n=>({height:n.getBoundingClientRect().height,value:Number(n.textContent)})));
  const a=shapes.find(s=>s.value===180),b=shapes.find(s=>s.value===70);
  record(`Chart keeps 180:70 height ratio ${width}x${height}`,a.height>b.height&&Math.abs(a.height/b.height-180/70)<.03,shapes);
  const backgrounds=await stock.page.locator('.weekly-stock-column').evaluateAll(nodes=>nodes.map(n=>getComputedStyle(n).backgroundColor));
  record(`Column buttons keep a transparent chart background ${width}x${height}`,backgrounds.every(c=>c.startsWith('rgba(')&&Number(c.match(/,\s*([\d.]+)\)$/)?.[1])<=.04),backgrounds);

 }
 await stock.page.setViewportSize({width:1600,height:900});
 const chartScan=await new AxeBuilder({page:stock.page}).include('.weekly-stock').withTags(['wcag2a','wcag2aa','wcag21aa','wcag22aa']).analyze();
 record('Weekly chart adds no automated accessibility violations',chartScan.violations.length===0,chartScan.violations.map(v=>v.id));
 record('Weekly chart never writes inventory and limits report reads to three concurrent',stock.fixture.state.calls.every(c=>c.method==='GET')&&stock.fixture.state.maxReportReads<=3);
 await nav(stock.page,'Camera');const reads=stock.fixture.state.calls.filter(c=>c.path.endsWith('/report')).length;
 await stock.page.evaluate(()=>window.dispatchEvent(new Event('focus')));await stock.page.waitForTimeout(100);
 record('Chart performs no background report reads while camera is active',reads===stock.fixture.state.calls.filter(c=>c.path.endsWith('/report')).length);
 await stock.context.close();
 const partial=await makePage('after',{stockHistory:[{date:'2026-11-11',total:8,itemTotal:9}]});
 await expect(partial.page.locator('.weekly-stock-column.error')).toHaveCount(1);
 await expect(partial.page.locator('.weekly-stock')).toContainText('1 ngày chưa đọc được');
 partial.fixture.state.stockHistory[0].itemTotal=8;
 await partial.page.getByRole('button',{name:'Làm mới biểu đồ tồn cuối ngày',exact:true}).click();
 await expect(partial.page.getByRole('button',{name:'11/11/2026: 8 kiện · Đã chốt ngày',exact:true})).toBeVisible();record('Invalid finalized total is unavailable until verified retry succeeds',true);
 await partial.context.close();


 // Spacing audit: compare real geometry, then visit every user/admin work screen.
 async function auditScreen(entry,name){
  step('Spacing audit · '+name);
  for(const [width,height] of [[1600,900],[1280,720],[1024,768],[768,1024],[390,844],[360,740]]){
   await entry.page.setViewportSize({width,height});await entry.page.evaluate(()=>window.scrollTo(0,0));await entry.page.waitForTimeout(80);
   const measurement=await entry.page.evaluate(()=>{
    const content=document.querySelector('.portal-content'),visible=e=>e.getClientRects().length>0;
    const controls=[...content.querySelectorAll('button,input,select,textarea,summary')].filter(e=>visible(e)&&!e.closest('.account-table,.catalog-table,.stock-table-wrap'));
    return {overflow:document.documentElement.scrollWidth-innerWidth,padding:getComputedStyle(content).paddingLeft,
     outliers:controls.filter(e=>{const b=e.getBoundingClientRect();return b.left<-.5||b.right>innerWidth+1;}).map(e=>({tag:e.tagName,text:(e.getAttribute('aria-label')||e.textContent||e.name).slice(0,70),x:e.getBoundingClientRect().x,width:e.getBoundingClientRect().width}))};
   });
   record(`${name}: no horizontal overflow ${width}x${height}`,measurement.overflow<=1,measurement);
   record(`${name}: no nested vertical scrolling ${width}x${height}`,(await nested(entry.page)).length===0);
   record(`${name}: controls fit within viewport ${width}x${height}`,measurement.outliers.length===0,measurement.outliers);
   record(`${name}: consistent content gutter ${width}x${height}`,Number.parseFloat(measurement.padding)===(width<=650?12:width<=1250?20:24),measurement);
  }
  await entry.page.setViewportSize({width:1600,height:900});await entry.page.evaluate(()=>window.scrollTo(0,0));
 }
 async function accountMenu(page,label){await page.locator('.profile-menu summary').click();await page.locator('.profile-dropdown').getByRole('button',{name:label,exact:true}).click();}
 const density={};
 for(const label of ['before','after']){
  const entry=await makePage(label,{stockHistory:[{date:'2026-11-11',total:8}]});await expect(entry.page.locator('.weekly-stock-column')).toHaveCount(7);
  density[label]=await entry.page.evaluate(()=>{
   const h=document.querySelector('#panel-dashboard .workspace-page-heading').getBoundingClientRect(),m=document.querySelector('#panel-dashboard .workspace-metrics').getBoundingClientRect(),plot=document.querySelector('.weekly-stock-plot').getBoundingClientRect();
   return {titleToMetrics:m.top-h.bottom,metricHeight:m.height,plotTop:plot.top,cameraInHeading:!!document.querySelector('#panel-dashboard .workspace-page-heading .workspace-camera-status')};
  });await entry.context.close();
 }
 record('Consolidation preserves overview spacing and chart geometry',Math.abs(density.after.titleToMetrics-16)<=1&&Math.abs(density.after.plotTop-density.before.plotTop)<=1&&Math.abs(density.after.metricHeight-density.before.metricHeight)<=1&&density.after.cameraInHeading,density);
 const userAudit=await makePage('after',{supportData:true,stockHistory:[{date:'2026-11-11',total:8}]});
 await expect(userAudit.page.locator('.weekly-stock-column')).toHaveCount(7);await auditScreen(userAudit,'User overview');
 await nav(userAudit.page,'Camera');await expect(userAudit.page.getByRole('textbox',{name:'Địa chỉ camera',exact:true})).toBeVisible();await auditScreen(userAudit,'User camera settings');
 await userAudit.page.getByRole('checkbox',{name:'Camera yêu cầu đăng nhập',exact:true}).check();await auditScreen(userAudit,'User camera credentials');
 await openReview(userAudit.page);await auditScreen(userAudit,'User image review');
 await userAudit.page.getByRole('region',{name:'Thao tác ảnh kiểm kê'}).getByRole('button',{name:'Kiểm tra trùng',exact:true}).click();await expect(userAudit.page.locator('.comparison-selection-nav')).toBeVisible();await auditScreen(userAudit,'User duplicate decision');
 await nav(userAudit.page,'Phiên kiểm kê');await auditScreen(userAudit,'User inventory sessions');
 await nav(userAudit.page,'Danh mục hàng');await expect(userAudit.page.getByRole('button',{name:'Thêm hàng',exact:true})).toBeVisible();await auditScreen(userAudit,'User catalog');
 await userAudit.page.getByRole('button',{name:'Sửa',exact:true}).first().click();await auditScreen(userAudit,'User catalog edit');
 await nav(userAudit.page,'Báo cáo ngày');await auditScreen(userAudit,'User daily report pending');
 await nav(userAudit.page,'Hỗ trợ');await userAudit.page.getByRole('button',{name:/Cần kiểm tra camera/}).click();await auditScreen(userAudit,'User support thread');
 await userAudit.page.getByRole('button',{name:'Tạo yêu cầu',exact:true}).click();await auditScreen(userAudit,'User support compose');
 await accountMenu(userAudit.page,'Email khôi phục');await auditScreen(userAudit,'User recovery email');
 await accountMenu(userAudit.page,'Đổi mật khẩu');await auditScreen(userAudit,'User password');
 await userAudit.context.close();
 const reportAudit=await makePage('after',{sessionClosed:true,dayClosed:true});await nav(reportAudit.page,'Báo cáo ngày');await expect(reportAudit.page.locator('.report-export')).toBeVisible();await auditScreen(reportAudit,'User finalized report export');await reportAudit.context.close();
 const adminAudit=await makePage('after',{role:'admin',supportData:true});await expect(adminAudit.page.locator('.server-storage-grid>div')).toHaveCount(3);await auditScreen(adminAudit,'Admin overview and capacity');
 await nav(adminAudit.page,'Tài khoản');await auditScreen(adminAudit,'Admin accounts list');
 await adminAudit.page.getByRole('button',{name:'Chi tiết',exact:true}).click();await expect(adminAudit.page.locator('.storage-admin')).toBeVisible();await auditScreen(adminAudit,'Admin account detail and quota');
 await adminAudit.page.getByRole('button',{name:'Khóa tài khoản',exact:true}).click();await auditScreen(adminAudit,'Admin lock confirmation');
 await adminAudit.page.getByRole('button',{name:'Cấp mật khẩu tạm',exact:true}).click();await expect(adminAudit.page.getByRole('button',{name:'Xác nhận',exact:true})).toBeDisabled();await auditScreen(adminAudit,'Admin temporary password guard');
 await nav(adminAudit.page,'Dữ liệu kho');await adminAudit.page.getByRole('button',{name:'Xem dữ liệu',exact:true}).click();await expect(adminAudit.page.locator('.admin-warehouse-metrics>div')).toHaveCount(5);await auditScreen(adminAudit,'Admin warehouse history');
 await adminAudit.page.getByRole('button',{name:'Xem ngày',exact:true}).click();await auditScreen(adminAudit,'Admin warehouse day');
 await adminAudit.page.getByRole('button',{name:'Xem phiên',exact:true}).click();await auditScreen(adminAudit,'Admin warehouse session');
 await adminAudit.page.getByRole('button',{name:'Xem ảnh & kiện',exact:true}).click();await auditScreen(adminAudit,'Admin receipt and evidence');
 await nav(adminAudit.page,'Hộp thư hỗ trợ');await adminAudit.page.getByRole('button',{name:/Cần kiểm tra camera/}).click();await auditScreen(adminAudit,'Admin support thread');
 await accountMenu(adminAudit.page,'Đổi mật khẩu');await auditScreen(adminAudit,'Admin password');
 record('All-page spacing audit calls only recognized local fixture routes',userAudit.fixture.state.unknown.length===0&&adminAudit.fixture.state.unknown.length===0,{user:userAudit.fixture.state.unknown,admin:adminAudit.fixture.state.unknown});
 await adminAudit.context.close();

 for(const label of ['before','after']){
  step(label+': kiem tra axe');
  const test=await makePage(label);await nav(test.page,'Phiên kiểm kê');
  const scan=await new AxeBuilder({page:test.page}).withTags(['wcag2a','wcag2aa','wcag21aa','wcag22aa']).analyze();violations[label]=scan.violations.map(v=>({id:v.id,impact:v.impact,nodes:v.nodes.map(n=>n.target.join(' '))}));
  await test.context.close();
 }
 const oldRules=new Set(violations.before.map(v=>v.id));const added=violations.after.filter(v=>!oldRules.has(v.id));record('No added automated accessibility rule violations versus baseline',added.length===0,added);
 const admin=await makePage('after',{role:'admin'});await nav(admin.page,'Tài khoản');await admin.page.getByRole('button',{name:'Chi tiết',exact:true}).click();await expect(admin.page.getByRole('button',{name:'Khóa tài khoản',exact:true})).toBeVisible();await expect(admin.page.getByRole('button',{name:'Thu hồi đăng nhập',exact:true})).toBeVisible();await admin.page.getByRole('button',{name:'Cấp mật khẩu tạm',exact:true}).click();await expect(admin.page.getByRole('button',{name:'Xác nhận',exact:true})).toBeDisabled();record('Admin account controls retained with reset guard',true);await admin.context.close();
 record('No JavaScript errors',errors.length===0,errors);
}catch(error){results.push({name:'Browser suite completed',passed:false,error:String(error.stack||error)});process.exitCode=1;console.error(error.stack||error);}
finally{persistProgress(results.length&&results.every(r=>r.passed)?'passed':'failed');try{await browser?.close();}finally{server.closeAllConnections();if(server.listening)await new Promise(resolve=>server.close(resolve));}}
