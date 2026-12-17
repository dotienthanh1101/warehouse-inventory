import assert from 'node:assert/strict';
import { watchImageTask } from '../../frontend/src/features/tasks/imageTaskClient.js';

const id = 'b'.repeat(32);
const url = '/api/tasks/' + id;
const paths = [];
let responses;
globalThis.fetch = async (path, request) => {
  paths.push([path,request.headers.get('prefer')]);
  return Response.json(responses.shift());
};
responses = [{state:'completed',review_id:id}];
assert.deepEqual(await watchImageTask(id,()=>{},undefined,true), {review_id:id});
assert.deepEqual(paths.splice(0),[[url,'wait=2']]);
responses = [{state:'completed',review_id:null},{review_id:id}];
assert.deepEqual(await watchImageTask(id,()=>{},undefined,true), {review_id:id});
assert.deepEqual(paths.splice(0),[[url,'wait=2'],[url+'/result',null]]);
responses = [{state:'completed',review_id:id},{review_revision:2}];
assert.deepEqual(await watchImageTask(id,()=>{}), {review_revision:2});
assert.deepEqual(paths.splice(0),[[url,null],[url+'/result',null]]);
responses = [{state:'failed',error_message:'failed capture'}];
await assert.rejects(watchImageTask(id,()=>{},undefined,true),/failed capture/);
console.log('PASS capture completion, legacy fallback, duplicate check, failed capture');
