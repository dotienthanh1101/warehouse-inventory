import {useState, useEffect, useRef} from 'react';
import {apiFetch} from '../../shared/api/authClient.js';

export function useImageTaskQueue(storageNamespace, operationBusy, activeSection, setError) {
  const [imageTask,setImageTask]=useState(null);
  const taskNoticeKey=storageNamespace?`warehouse-task-notice-hidden-v1:${storageNamespace}`:null;
  const [hiddenTaskNotice,setHiddenTaskNotice]=useState(()=>{
    if(!taskNoticeKey)return null;
    try{
      const saved=JSON.parse(localStorage.getItem(taskNoticeKey)||'null');
      return saved&&/^[0-9a-f]{32}$/.test(saved.task_id)&&['completed','failed'].includes(saved.state)?saved:null;
    }catch{return null;}
  });
  const taskNoticeHidden=!!imageTask&&['completed','failed'].includes(imageTask.state)
    &&hiddenTaskNotice?.task_id===imageTask.task_id&&hiddenTaskNotice?.state===imageTask.state;
  function hideTaskNotice(){
    if(!imageTask||!['completed','failed'].includes(imageTask.state))return;
    const saved={task_id:imageTask.task_id,state:imageTask.state};
    setHiddenTaskNotice(saved);
    if(taskNoticeKey)try{localStorage.setItem(taskNoticeKey,JSON.stringify(saved));}catch{}
  }
  const [taskStatusError,setTaskStatusError]=useState('');
  const taskActive=!!imageTask&&['preparing','queued','running'].includes(imageTask.state);
  const busy=operationBusy||taskActive;
  const taskController=useRef(null);
  const taskRequest=useRef(null);

  useEffect(()=>{
    const controller=new AbortController();
    latestImageTask(controller.signal).then(data=>{if(!controller.signal.aborted&&!taskController.current)setImageTask(data.task);})
      .catch(error=>{if(!controller.signal.aborted&&!taskController.current)setError('Chưa tải được tác vụ gần nhất. '+error.message);});
    return ()=>{controller.abort();taskController.current?.abort();};
  },[]);

  // Reload restores metadata, then keeps it current without submitting work or
  // installing an old result over the user's editor. A manual Follow owns its
  // own watcher while run() is busy; this observer pauses to avoid stale races.
  useEffect(()=>{
    if(!taskActive||operationBusy||['support','password'].includes(activeSection))return;
    const id=imageTask.task_id,controller=new AbortController();
    let timer;
    async function refresh(){
      let delay=1000;
      try{
        const current=await readImageTask(id,controller.signal);
        if(controller.signal.aborted)return;
        setTaskStatusError('');
        setImageTask(previous=>previous?.task_id===id?current:previous);
        if(['completed','failed'].includes(current.state)){
          taskRequest.current=null;
          return;
        }
      }catch(error){
        if(controller.signal.aborted)return;
        setTaskStatusError(error.message);
        delay=3000;
      }
      if(!controller.signal.aborted)timer=setTimeout(refresh,delay);
    }
    refresh();
    return ()=>{controller.abort();clearTimeout(timer);};
  },[imageTask?.task_id,taskActive,operationBusy,activeSection]);

  async function queueImageWork(kind,request){
    const signature=JSON.stringify({kind,...request});
    if(taskRequest.current?.signature!==signature)taskRequest.current={signature,id:requestId()};
    const controller=new AbortController();taskController.current=controller;setTaskStatusError('');
    const task=await submitImageTask({request_id:taskRequest.current.id,kind,...request},controller.signal);
    setImageTask(task);
    return await followImageWork(task,controller);
  }

  async function followImageWork(task, controller = new AbortController()) {
    taskController.current = controller;
    return await watchImageTask(task.task_id,current=>{
      setTaskStatusError('');
      setImageTask(current);
      if(['completed','failed'].includes(current.state))taskRequest.current=null;
    },controller.signal,task.kind==='capture');
  }

  async function showTask(id) {
    const task = await readImageTask(id);
    setImageTask(task);
    setHiddenTaskNotice(null);
    if (taskNoticeKey) {
      try { localStorage.removeItem(taskNoticeKey); } catch { /* optional */ }
    }
  }

  return {imageTask, taskNoticeHidden, hideTaskNotice, taskStatusError, busy,
    queueImageWork, followImageWork, showTask};
}

async function request(path,body,signal,waitForCapture=false){
  const controller=new AbortController(),abort=()=>controller.abort();
  if(signal?.aborted)controller.abort();else signal?.addEventListener('abort',abort,{once:true});
  const timer=setTimeout(abort,15000);
  try{
    const response=await apiFetch(path,{method:body===undefined?'GET':'POST',cache:'no-store',signal:controller.signal,
      headers:body===undefined?(waitForCapture?{Prefer:'wait=2'}:{}):{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});
    const data=await response.json();
    if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'Chưa đọc được thông tin tác vụ ảnh.');
    return data;
  }catch(error){
    if((error.name==='AbortError'&&!signal?.aborted)||error instanceof TypeError)
      throw new Error('Chưa nhận được phản hồi. Tác vụ có thể vẫn đang chạy; hãy theo dõi lại tiến độ.');
    throw error;
  }finally{clearTimeout(timer);signal?.removeEventListener('abort',abort);}
}
export function requestId(){return crypto.randomUUID().replaceAll('-','');}
export const latestImageTask=signal=>request('/api/tasks/latest',undefined,signal);
export const readImageTask=(id,signal)=>request('/api/tasks/'+id,undefined,signal);
export const submitImageTask=(payload,signal)=>request('/api/tasks',payload,signal);
function pause(signal,delay){return new Promise((resolve,reject)=>{
  const abort=()=>{clearTimeout(timer);reject(new DOMException('Aborted','AbortError'));};
  const timer=setTimeout(()=>{signal?.removeEventListener('abort',abort);resolve();},delay);
  if(signal?.aborted)abort();else signal?.addEventListener('abort',abort,{once:true});
});}
export async function watchImageTask(id,onUpdate,signal,waitForCapture=false){
  while(!signal?.aborted){
    const task=await request('/api/tasks/'+id,undefined,signal,waitForCapture);onUpdate(task);
    if(task.state==='failed')throw new Error(task.error_message||'Xử lý ảnh thất bại.');
    if(waitForCapture && task.state==='completed' && /^[0-9a-f]{32}$/.test(task.review_id)){
      return {review_id:task.review_id};
    }
    if(task.state==='completed')return await request('/api/tasks/'+id+'/result',undefined,signal);
    await pause(signal,waitForCapture && (task.state==='running'||task.queue_position===1)?150:1000);
  }
  throw new DOMException('Aborted','AbortError');
}
