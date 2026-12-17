"""Compare local camera preview with/without UI effects; no runtime source edits."""
from pathlib import Path
import argparse,hashlib,json,os,shutil,subprocess,sys,tempfile
from datetime import datetime
from uuid import uuid4

NODE = r'''
import fs from 'node:fs';import path from 'node:path';import {pathToFileURL} from 'node:url';import {createInterface} from 'node:readline/promises';
const [moduleFile,reportFile,origin]=process.argv.slice(2);
const {chromium}=await import(pathToFileURL(moduleFile));
let browser,context,page,current=null;const phases=[],requestPhases=new WeakMap();
const percentile=(a,p)=>a.length?[...a].sort((x,y)=>x-y)[Math.min(a.length-1,Math.ceil(a.length*p)-1)]:null;
const mean=a=>a.length?a.reduce((x,y)=>x+y,0)/a.length:null;
const round=x=>x===null?null:Math.round(x*100)/100;
async function cameraStatus(){return page.evaluate(async()=>{try{const profile=await fetch('/api/auth/me',{cache:'no-store'}).then(r=>r.ok?r.json():null);if(!profile)return {available:false};const response=await fetch('/api/camera/status',{cache:'no-store',headers:profile.warehouse?.warehouse_id?{'X-Warehouse-ID':profile.warehouse.warehouse_id}:{}});if(!response.ok)return {http_status:response.status};const value=await response.json();const result={};for(const key of ['state','ready','session','source_fps_reported','received_fps','preview_fps','preview_encode_ms','preview_age_seconds','frame_age_seconds','preview_width','preview_height'])if(key in value)result[key]=value[key];return result;}catch{return {available:false};}});}
try{
 const executable=[process.env['ProgramFiles(x86)'],process.env.ProgramFiles,process.env.LOCALAPPDATA].filter(Boolean).flatMap(root=>[path.join(root,'Microsoft/Edge/Application/msedge.exe'),path.join(root,'Google/Chrome/Application/chrome.exe')]).find(p=>fs.existsSync(p));
 if(!executable)throw Error('Can Edge hoac Chrome da cai tren Windows.');
 browser=await chromium.launch({headless:false,executablePath:executable});context=await browser.newContext({viewport:{width:1440,height:900},locale:'vi-VN'});
 await context.addInitScript(()=>{
  const probe={draws:[],decodes:[]};window.__cameraUiProbe=probe;
  const draw=CanvasRenderingContext2D.prototype.drawImage;
  CanvasRenderingContext2D.prototype.drawImage=function(...args){const value=draw.apply(this,args);if(this.canvas?.getAttribute('aria-label')==='Hình trực tiếp từ camera'){probe.draws.push(performance.now());if(probe.draws.length>10000)probe.draws.shift();}return value;};
  const decode=window.createImageBitmap;
  if(decode)window.createImageBitmap=function(...args){const start=performance.now();return decode.apply(window,args).then(value=>{probe.decodes.push(performance.now()-start);if(probe.decodes.length>10000)probe.decodes.shift();return value;});};
 });
 page=await context.newPage();page.setDefaultTimeout(15000);
 page.on('request',request=>{if(new URL(request.url()).pathname==='/api/camera/preview.jpg')requestPhases.set(request,current);});
 page.on('requestfinished',async request=>{const phase=requestPhases.get(request);if(!phase||phase!==current)return;try{const response=await request.response();if(!response||phase!==current)return;phase.http[response.status()]=(phase.http[response.status()]||0)+1;const timing=request.timing();if(timing.responseEnd>=0)phase.request_ms.push(timing.responseEnd);const sequence=response.headers()['x-frame-sequence'];if(sequence!==undefined)phase.sequences.add(sequence);}catch{phase.observer_errors++;}});
 page.on('requestfailed',request=>{const phase=requestPhases.get(request);if(phase&&phase===current)phase.failed_requests++;});
 await page.goto(origin,{waitUntil:'domcontentloaded',timeout:20000});
 console.log('Trong cua so Edge vua mo: dang nhap tai khoan USER co camera, vao tab Camera.');
 console.log('Dung cung camera dang bi lag. Khong bam chup hoac phan tich trong luc do.');
 console.log('Co toi da 3 phut de dang nhap va mo camera.');
 await page.waitForFunction(()=>{const canvas=document.querySelector('canvas[aria-label="Hình trực tiếp từ camera"]');return canvas?.getClientRects().length&&window.__cameraUiProbe?.draws.length>=5;},{},{timeout:180000});
 console.log('Da nhan duoc hinh. Chuyen cac tab camera cu sang tab khac hoac dong chung.');
 const terminal=createInterface({input:process.stdin,output:process.stdout});try{await terminal.question('Nhan Enter khi chi con cua so Edge thu nghiem dang xem camera: ');}finally{terminal.close();}
 await page.bringToFront();
 console.log('Giu cua so Edge thu nghiem o phia truoc den khi ket thuc.');
 await page.waitForTimeout(3000);
 for(let index=0;index<4;index++){
  const effectsOff=index%2===1;
  await page.evaluate(off=>{document.getElementById('camera-ui-audit-effects')?.remove();if(off){const style=document.createElement('style');style.id='camera-ui-audit-effects';style.textContent='.app-shell *, .app-shell *::before, .app-shell *::after {backdrop-filter:none!important;-webkit-backdrop-filter:none!important;filter:none!important;animation:none!important;transition:none!important;box-shadow:none!important;}';document.head.appendChild(style);}window.__cameraUiProbe.draws=[];window.__cameraUiProbe.decodes=[];},effectsOff);
  await page.waitForTimeout(1500);
  const sourceBefore=await cameraStatus();
  await page.evaluate(()=>{window.__cameraUiProbe.draws=[];window.__cameraUiProbe.decodes=[];});
  current={mode:effectsOff?'effects_off':'current_ui',round:index+1,request_ms:[],sequences:new Set(),http:{},failed_requests:0,observer_errors:0};
  console.log(`${index+1}/4 - ${effectsOff?'Tam tat hieu ung':'Giao dien hien tai'}: do 10 giay...`);
  const started=Date.now();await page.waitForTimeout(10000);const seconds=(Date.now()-started)/1000;
  const data=await page.evaluate(()=>({draws:window.__cameraUiProbe.draws,decodes:window.__cameraUiProbe.decodes,visible:document.visibilityState==='visible',blur:getComputedStyle(document.querySelector('.portal-topbar')).backdropFilter}));
  const phase=current;current=null;const gaps=data.draws.slice(1).map((time,i)=>time-data.draws[i]);
  const item={mode:phase.mode,round:index+1,seconds:round(seconds),drawn_frames:data.draws.length,draw_fps:round(data.draws.length/seconds),frame_gap_p95_ms:round(percentile(gaps,.95)),decode_p95_ms:round(percentile(data.decodes,.95)),preview_request_p50_ms:round(percentile(phase.request_ms,.5)),preview_request_p95_ms:round(percentile(phase.request_ms,.95)),unique_server_sequences:phase.sequences.size,http:phase.http,failed_requests:phase.failed_requests,observer_errors:phase.observer_errors,page_visible:data.visible,topbar_backdrop_filter:data.blur,camera_before:sourceBefore,camera_after:await cameraStatus()};
  phases.push(item);fs.writeFileSync(reportFile,JSON.stringify({status:'running',phases},null,2));
  console.log(`  Ve canvas: ${item.draw_fps} FPS | cho khung p95: ${item.frame_gap_p95_ms} ms | preview p95: ${item.preview_request_p95_ms} ms`);
 }
 const on=mean(phases.filter(p=>p.mode==='current_ui').map(p=>p.draw_fps));const off=mean(phases.filter(p=>p.mode==='effects_off').map(p=>p.draw_fps));
 const summary={current_ui_fps:round(on),effects_off_fps:round(off),effects_off_relative_gain_percent:on?round((off/on-1)*100):null};
 fs.writeFileSync(reportFile,JSON.stringify({status:'completed',scope:'Fresh local browser, real preview, alternating two UI states; no source/database/inventory edits. Draw FPS measures canvas writes, not camera sensor FPS or guaranteed physical display FPS. Conditions are not fully controlled; repeat before attributing cause.',summary,phases},null,2));
 console.log('KET QUA: '+JSON.stringify(summary));
}catch(error){fs.writeFileSync(reportFile,JSON.stringify({status:'incomplete',reason:error?.name||'Error',phases},null,2));console.error('Chua do xong. Kiem tra frontend local dang chay va camera cua tai khoan user. Ma nguon giu nguyen.');process.exitCode=1;}
finally{
 current=null;
 try{if(page&&!page.isClosed()){await page.evaluate(()=>document.getElementById('camera-ui-audit-effects')?.remove()).catch(()=>{});const menu=page.locator('.profile-menu summary');if(await menu.count()){await menu.click();const logout=page.getByRole('button',{name:'Đăng xuất',exact:true});if(await logout.isVisible())await logout.click();}}}catch{}
 await context?.close().catch(()=>{});await browser?.close().catch(()=>{});
}
'''

def discover_module(root):
    base=root.parent/(root.name+'_backups')
    candidates=[]
    for name in ('ui_refine_validation','ui_refresh_validation'):
        folder=base/name
        if folder.is_dir():
            for run in folder.iterdir():
                candidate=run/'qa/node_modules/playwright-core/index.mjs'
                if candidate.is_file():candidates.append(candidate)
    direct=root/'tests/frontend/browser/node_modules/playwright-core/index.mjs'
    if direct.is_file():candidates.append(direct)
    if not candidates:raise ValueError('Chua tim thay Playwright tu lan kiem thu giao dien. Khong tu cai them thu vien.')
    return max(candidates,key=lambda p:p.stat().st_mtime)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project',type=Path,default=Path(__file__).resolve().parents[1])
    args=parser.parse_args();root=args.project.resolve()
    if not (root/'frontend/src/features/camera/CameraPreview.jsx').is_file():raise ValueError('Can chay trong du an warehouse_inventory.')
    node=shutil.which('node')
    if not node:raise ValueError('Chua tim thay Node.js.')
    module=discover_module(root)
    folder=root/'docs';folder.mkdir(exist_ok=True)
    report=folder/('camera_ui_perf_'+datetime.now().strftime('%Y%m%d_%H%M%S')+'_'+uuid4().hex[:8]+'.json')
    print('CHI DO CAMERA LOCAL. Khong sua frontend/backend, khong chup hay ghi kiem ke.',flush=True)
    print('Giu backend va frontend dang chay. Khong nhap mat khau vao terminal.',flush=True)
    with tempfile.TemporaryDirectory(prefix='warehouse_camera_ui_') as temporary:
        script=Path(temporary)/'measure.mjs';script.write_text(NODE,encoding='utf-8')
        result=subprocess.run([node,str(script),str(module),str(report),'http://127.0.0.1:5173'])
    if report.exists():
        data=json.loads(report.read_text(encoding='utf-8'))
        source=root/'frontend/src/features/camera/CameraPreview.jsx';theme=root/'frontend/src/styles/application.css'
        app=source.read_text(encoding='utf-8-sig');start=app.find('function CameraPreview(');end=len(app)
        data['source']={'camera_preview_sha256':hashlib.sha256(app[start:end].replace('\r\n','\n').encode()).hexdigest() if start>=0 and end>start else None,'theme_sha256':hashlib.sha256(theme.read_bytes().replace(b'\r\n',b'\n')).hexdigest() if theme.is_file() else None}
        report.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print('GUI LAI:',report,flush=True)
    return result.returncode

if __name__=='__main__':
    try:raise SystemExit(main())
    except (OSError,ValueError) as error:print(str(error));raise SystemExit(1)
    except KeyboardInterrupt:print('Da dung phep do. Ma nguon khong thay doi.');raise SystemExit(1)
