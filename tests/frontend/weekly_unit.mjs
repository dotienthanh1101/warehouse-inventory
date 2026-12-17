import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';import {pathToFileURL} from 'node:url';
const {calendarWeek,closedDayTotal,readWeeklyStock,stockAxis}=await import(pathToFileURL(path.resolve(process.argv[2],'weeklyStock.js')));
const results=[];async function test(name,fn){try{await fn();results.push({name,passed:true});console.log('PASS',name);}catch(e){results.push({name,passed:false,error:e.stack});console.error('FAIL',name,e);}}
const day={day_id:'a'.repeat(32),business_date:'2026-11-12',status:'closed'};
const report={...day,closing_total_boxes:12,items:[{marker_id:1,closing_quantity:5},{marker_id:2,closing_quantity:7}],session_count:2,total_increase:99};
const respond=(data,status=200)=>new Response(JSON.stringify(data),{status,headers:{'content-type':'application/json'}});
function client(list,custom=()=>report){const calls=[];let active=0,max=0;return {calls,get max(){return max;},fetch:async(path,opts)=>{calls.push({path,opts});if(path==='/api/inventory/days')return respond(list);active++;max=Math.max(max,active);try{await new Promise(r=>setTimeout(r,5));return respond(custom(path));}finally{active--;}}};}
await test('Seven calendar days include today and handle year/month boundaries',()=>assert.deepEqual(calendarWeek('2027-01-03'),['2026-12-28','2026-12-29','2026-12-30','2026-12-31','2027-01-01','2027-01-02','2027-01-03']));
await test('Leap day is preserved and timezone-independent',()=>assert.deepEqual(calendarWeek('2028-03-02').slice(-3),['2028-02-29','2028-03-01','2028-03-02']));
await test('Invalid or unknown server date cannot fall back to client clock',()=>{for(const v of ['',null,'2026-02-30','2026-13-01','12/11/2026'])assert.throws(()=>calendarWeek(v));});
await test('Weekly summary needs one call and distinguishes zero from a missing snapshot',async()=>{
 for (const total of [12,0,null]) {
  const c=client({business_date_today:day.business_date,days:[day],
   weekly_stock:{[day.day_id]:{business_date:day.business_date,total}}});
  const value=await readWeeklyStock(undefined,c.fetch);
  assert.equal(c.calls.length,1);
  assert.equal(value.rows.at(-1).state,total===null?'error':'closed');
  assert.equal(value.rows.at(-1).total,total);
 }
});
await test('Finalized daily closing stock is not sum of sessions or daily flow',()=>assert.equal(closedDayTotal(report,day),12));
await test('Actual finalized zero stock remains 0',()=>assert.equal(closedDayTotal({...report,closing_total_boxes:0,items:[{marker_id:1,closing_quantity:0}]},day),0));
await test('Mismatched day ID/date or provisional report is refused',()=>{for(const patch of [{day_id:'b'.repeat(32)},{business_date:'2026-11-11'},{status:'open'}])assert.throws(()=>closedDayTotal({...report,...patch},day));});
await test('Total must equal report item sum, with nonempty validated stock rows',()=>{for(const patch of [{closing_total_boxes:13},{items:[]},{items:null},{items:[{marker_id:1,closing_quantity:12},{marker_id:1,closing_quantity:0}]}])assert.throws(()=>closedDayTotal({...report,...patch},day));});
await test('Negative/string/fractional/unsafe quantities are never accepted as zero',()=>{for(const v of [-1,'12',12.5,NaN,Infinity,Number.MAX_SAFE_INTEGER+1])assert.throws(()=>closedDayTotal({...report,closing_total_boxes:v,items:[{marker_id:1,closing_quantity:v}]},day));});
await test('All missing dates generate seven unknown rows and no report requests',async()=>{const c=client({business_date_today:'2026-11-12',days:[]}),v=await readWeeklyStock(undefined,c.fetch);assert.equal(v.rows.length,7);assert.ok(v.rows.every(r=>r.state==='missing'&&r.total===null));assert.equal(c.calls.length,1);});
await test('Open date never triggers a provisional report read',async()=>{const c=client({business_date_today:'2026-11-12',days:[{...day,status:'open'}]}),v=await readWeeklyStock(undefined,c.fetch);assert.equal(v.rows.at(-1).state,'open');assert.equal(c.calls.length,1);});
await test('Only closed dates inside last seven days are queried, sorted chronologically',async()=>{const rows=['2026-11-01','2026-11-12','2026-11-08','2026-11-13'].map((d,i)=>({...day,business_date:d,day_id:String(i+1).repeat(32)}));const c=client({business_date_today:'2026-11-12',days:rows},path=>{const d=rows.find(d=>path.includes(d.day_id));return {...report,...d};}),v=await readWeeklyStock(undefined,c.fetch);assert.equal(c.calls.length,3);assert.deepEqual(v.rows.filter(r=>r.state==='closed').map(r=>r.date),['2026-11-08','2026-11-12']);});
await test('Reports read with GET/no-store and at most three concurrent requests',async()=>{const rows=calendarWeek('2026-11-12').map((d,i)=>({...day,business_date:d,day_id:String(i+1).repeat(32)}));const c=client({business_date_today:'2026-11-12',days:rows},path=>({...report,...rows.find(d=>path.includes(d.day_id))}));const v=await readWeeklyStock(undefined,c.fetch);assert.equal(v.rows.filter(r=>r.state==='closed').length,7);assert.equal(c.max,3);assert.ok(c.calls.every(c=>c.opts.method==='GET'&&c.opts.cache==='no-store'));});
await test('A bad report marks only its own day unavailable',async()=>{const c=client({business_date_today:'2026-11-12',days:[day]},()=>({...report,closing_total_boxes:999})),v=await readWeeklyStock(undefined,c.fetch);assert.equal(v.rows.at(-1).state,'error');assert.equal(v.rows.at(-1).total,null);});
await test('Duplicate dates or malformed day IDs never request arbitrary report paths',async()=>{const c=client({business_date_today:'2026-11-12',days:[{...day,day_id:'../../other'},{...day,day_id:'../../other'}]}),v=await readWeeklyStock(undefined,c.fetch);assert.equal(c.calls.length,1);assert.equal(v.rows.at(-1).state,'error');});
await test('Failed day listing is surfaced rather than rendering seven zeroes',async()=>{await assert.rejects(()=>readWeeklyStock(undefined,async()=>respond({},503)));});
await test('Aborted request does not continue to fetch more daily reports',async()=>{const ac=new AbortController();const c=client({business_date_today:'2026-11-12',days:[day]});ac.abort();await assert.rejects(()=>readWeeklyStock(ac.signal,c.fetch));assert.equal(c.calls.length,1);});
await test('Zero/small chart counts always use an integer nonzero axis',()=>{for(const values of [[],[0],[1],[2],[3],[0,9]]){const axis=stockAxis(values);assert.ok(axis.max>=Math.max(1,...values));assert.ok(axis.ticks.every(Number.isInteger));assert.equal(axis.ticks[0],0);assert.equal(axis.ticks.at(-1),axis.max);}});
await test('Large counts fit a bounded readable axis without clipping the maximum',()=>{for(const n of [10,19,101,250,1700,999999]){const a=stockAxis([n]);assert.ok(a.max>=n);assert.ok(a.ticks.length<=6);assert.equal(a.ticks.at(-1),a.max);}});
fs.writeFileSync(path.resolve(process.argv[3]),JSON.stringify({results,passed:results.filter(r=>r.passed).length,failed:results.filter(r=>!r.passed).length},null,2));if(results.some(r=>!r.passed))process.exitCode=1;
