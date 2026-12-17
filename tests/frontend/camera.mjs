// Actual CameraPreview effects with controlled frames; no native camera/decoder claim.
import fs from 'node:fs';import assert from 'node:assert/strict';import {JSDOM} from 'jsdom';
const dom=new JSDOM('<!doctype html><div id="root"></div>',{url:'http://127.0.0.1:5173',pretendToBeVisual:true});
const w=dom.window;for(const k of ['window','document','HTMLElement','HTMLCanvasElement','Event','DOMException'])globalThis[k]=k==='window'?w:k==='document'?w.document:w[k];
Object.defineProperty(globalThis,'navigator',{value:w.navigator,configurable:true});globalThis.IS_REACT_ACT_ENVIRONMENT=true;
globalThis.requestAnimationFrame=fn=>setTimeout(fn,0);globalThis.cancelAnimationFrame=clearTimeout;
let draws=0,closed=0,calls=[],signals=[];w.HTMLCanvasElement.prototype.getContext=()=>({drawImage(){draws++}});
globalThis.createImageBitmap=async()=>({width:1920,height:1080,close(){closed++}});
const React=await import('../../frontend/node_modules/react/index.js');const {createRoot}=await import('../../frontend/node_modules/react-dom/client.js');const {act}=React;
const build=process.env.QA_BUILD_URL||new URL('../../frontend/.qa-build/',import.meta.url);
const {default:Camera}=await import(new URL('features/camera/CameraPreview.js',build));
let root;const results=[];
async function mount(props){if(root)await act(()=>root.unmount());root=createRoot(document.getElementById('root'));await act(()=>root.render(React.createElement(Camera,props)))}
async function pause(ms=100){await act(()=>new Promise(r=>setTimeout(r,ms)))}
async function test(name,fn){try{await fn();results.push({name,passed:true})}catch(e){results.push({name,passed:false,error:e.stack});console.error(name,e)}}
function reset(){draws=0;closed=0;calls=[];signals=[]}
function responseFetch(){let frame=0;globalThis.fetch=async(path,opts)=>{calls.push(path);signals.push(opts.signal);if(path.includes('/api/camera/preview?'))return new Response(null,{status:503});if(++frame<=2)return new Response(new Uint8Array([1]),{headers:{'X-Frame-Sequence':String(frame)}});return new Response(null,{status:204})}}
await test('Disabled camera starts no preview request',async()=>{reset();responseFetch();await mount({session:1,attempt:0,enabled:false});await pause(40);assert.equal(calls.length,0)});
await test('Fresh frames are drawn and closed once; after sequence advances',async()=>{reset();responseFetch();await mount({session:1,attempt:1});await pause(160);assert.equal(draws,2);assert.equal(closed,2);assert.ok(calls[0].includes('/api/camera/preview?'));assert.ok(calls.some(s=>s.includes('after=-1')));assert.ok(calls.some(s=>s.includes('after=1')));assert.ok(calls.some(s=>s.includes('after=2')));assert.equal(document.querySelector('canvas').width,1920);assert.equal(document.querySelector('canvas').height,1080)});
await test('Session replacement aborts prior request and restarts sequence',async()=>{const old=signals.at(-1);calls=[];await act(()=>root.render(React.createElement(Camera,{session:2,attempt:0})));await pause(45);assert.equal(old.aborted,true);assert.ok(calls[0].includes('session=2'));assert.ok(calls.some(s=>s.includes('session=2&after=-1')))});
await test('Unmount aborts pending fetch and stops drawing',async()=>{let aborted=false;globalThis.fetch=(path,opts)=>new Promise((resolve,reject)=>{opts.signal.addEventListener('abort',()=>{aborted=true;reject(new DOMException('Aborted','AbortError'))})});await mount({session:3,attempt:0});const count=draws;await act(()=>root.unmount());root=null;await pause(40);assert.equal(aborted,true);assert.equal(draws,count)});
await test('Bitmap resolving after unmount is closed without drawing stale image',async()=>{let resolve;reset();globalThis.createImageBitmap=()=>new Promise(r=>resolve=r);globalThis.fetch=async(path)=>path.includes('/api/camera/preview?')?new Response(null,{status:503}):new Response(new Uint8Array([1]),{headers:{'X-Frame-Sequence':'1'}});await mount({session:4,attempt:0});await pause(5);await act(()=>root.unmount());root=null;await act(()=>resolve({width:1920,height:1080,close(){closed++}}));assert.equal(draws,0);assert.equal(closed,1)});
await test('Continuous JPEG stream draws and aborts when camera changes',async()=>{
 reset();globalThis.createImageBitmap=async()=>({width:1920,height:1080,close(){closed++}});
 let abortSeen=false;
 globalThis.fetch=async(path,opts)=>{
  calls.push(path);
  if(!path.includes('/api/camera/preview?'))return new Response(null,{status:204});
  const bytes=new TextEncoder().encode('--frame\r\nContent-Type: image/jpeg\r\nContent-Length: 4\r\n\r\n');
  const packet=new Uint8Array(bytes.length+6);packet.set(bytes);packet.set([255,216,255,217,13,10],bytes.length);
  return new Response(new ReadableStream({start(c){c.enqueue(packet);},cancel(){abortSeen=true;}}),
                      {headers:{'Content-Type':'multipart/x-mixed-replace; boundary=frame'}});
 };
 await mount({session:5,attempt:0});await pause(45);
 assert.equal(draws,1);assert.equal(closed,1);assert.equal(calls.length,1);
 await act(()=>root.unmount());root=null;await pause(10);
 assert.equal(abortSeen,true);
});
if(root)await act(()=>root.unmount());dom.window.close();
const report={scope:'Real React camera effect; mocked fetch/bitmap/canvas; no FPS or physical camera acceptance',results,passed:results.filter(r=>r.passed).length,failed:results.filter(r=>!r.passed).length};
if(process.env.QA_REPORT)fs.writeFileSync(process.env.QA_REPORT,JSON.stringify(report,null,2));console.log(JSON.stringify(report));if(report.failed)process.exitCode=1;
