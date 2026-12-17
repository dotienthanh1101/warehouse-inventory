import {useCallback,useEffect,useState} from 'react';
import {apiFetch} from '../../shared/api/authClient.js';
export async function readInsightData(path,namespace,sessionId,signal){
 const controller=new AbortController(),abort=()=>controller.abort();
 if(signal?.aborted)abort();else signal?.addEventListener('abort',abort,{once:true});
 const timer=setTimeout(abort,15000);
 try{
  const response=await apiFetch(path,{cache:'no-store',signal:controller.signal});
  const value=await response.json();
  if(!response.ok)throw Error(typeof value.detail==='string'?value.detail:'Chưa đọc được thống kê phiên.');
  if(value.warehouse_id!==namespace||value.session_id!==sessionId)throw Error('Thống kê không khớp kho hoặc phiên đang chọn.');
  return value;
 }catch(error){
  if(controller.signal.aborted&&!signal?.aborted)throw Error('Đọc thống kê quá thời gian. Bấm Thử lại.');
  if(error instanceof TypeError)throw Error('Mất kết nối khi đọc thống kê phiên.');
  throw error;
 }finally{clearTimeout(timer);signal?.removeEventListener('abort',abort);}
}
export function useSessionInsights(namespace,session,active,refreshToken){
 const [epoch,setEpoch]=useState(0),[state,setState]=useState({key:'',data:null,loading:false,error:''});
 const reload=useCallback(()=>setEpoch(n=>n+1),[]),key=namespace+':'+(session?.session_id||'');
 useEffect(()=>{
  if(!active||!session?.session_id)return;
  const controller=new AbortController();
  setState(previous=>({key,data:previous.key===key?previous.data:null,loading:true,error:''}));
  readInsightData(`/api/inventory/sessions/${session.session_id}/insights`,namespace,session.session_id,controller.signal)
   .then(data=>{if(!controller.signal.aborted)setState({key,data,loading:false,error:''});})
   .catch(error=>{if(!controller.signal.aborted)setState(previous=>({key,data:previous.key===key?previous.data:null,loading:false,error:error.message||'Chưa tải được thống kê phiên.'}));});
  return()=>controller.abort();
 },[key,namespace,session,active,refreshToken,epoch]);
 useEffect(()=>{
  if(!active)return;
  window.addEventListener('focus',reload);return()=>window.removeEventListener('focus',reload);
 },[active,reload]);
 useEffect(()=>{
  if(!active||state.key!==key||state.loading||!state.data?.totals?.processing_count)return;
  const timer=setTimeout(reload,5000);return()=>clearTimeout(timer);
 },[active,key,state,reload]);
 const current=state.key===key;
 return {data:active&&current?state.data:null,loading:current?state.loading:Boolean(active&&session),error:current?state.error:'',reload};
}
