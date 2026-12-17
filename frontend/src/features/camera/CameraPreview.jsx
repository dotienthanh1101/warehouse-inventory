import {useEffect,useRef,useState} from 'react';
import {apiFetch} from '../../shared/api/authClient.js';
import {readPreviewFrames,latestFramePump} from './previewStream.js';

export function useCameraStatus(activeTab, cameraOperation, configBusy, setCamera, setServerError) {
  useEffect(() => {
    if (!['camera', 'dashboard'].includes(activeTab)) {
      setServerError('');
      return;
    }
    let disposed = false;
    let timer;
    let controller;

    async function poll() {
      const operation = cameraOperation.current;
      const current = new AbortController();
      controller = current;
      const timeout = setTimeout(() => current.abort(), 5000);
      try {
        const response = await apiFetch('/api/camera/status', {
          cache: 'no-store', signal: current.signal,
        });
        if (!response.ok) throw new Error();
        const data = await response.json();
        if (!disposed && current === controller && !configBusy.current
            && operation === cameraOperation.current) {
          setCamera(data);
          setServerError('');
        }
      } catch {
        if (!disposed && current === controller && !configBusy.current
            && operation === cameraOperation.current) {
          setCamera(previous => previous ? {...previous, ready: false, statusUnavailable: true} : null);
          setServerError('Không liên lạc được backend.');
        }
      } finally {
        clearTimeout(timeout);
        if (!disposed && current === controller && !document.hidden) timer = setTimeout(poll, 1500);
      }
    }

    function resumePolling() {
      clearTimeout(timer);
      controller?.abort();
      controller = null;
      if (!document.hidden) poll();
    }
    document.addEventListener('visibilitychange', resumePolling);
    if (!document.hidden) poll();
    return () => {
      disposed = true;
      document.removeEventListener('visibilitychange', resumePolling);
      clearTimeout(timer);
      controller?.abort();
    };
  }, [activeTab, cameraOperation, configBusy, setCamera, setServerError]);
}

export default function CameraPreview({ session, attempt, targetFps = 30, enabled = true, metrics = null }) {
  const canvasRef = useRef(null);
  const [message, setMessage] = useState('Đang tải hình…');
  const [fps, setFps] = useState(0);

  useEffect(() => {
    if (!enabled) return;
    let active = true;
    let controller = null;
    let frameRequest = null;
    let finishDraw = null;
    let lastSequence = -1;
    let samples = [];
    let sampleStart = performance.now();
    let lastDraw = 0;
    let displayedAny = false;
    const interval = 1000 / Math.max(1, Math.min(30, targetFps || 30));
    const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
    setMessage('Đang tải hình…');
    setFps(0);
    function markDraw() {
      const now = performance.now();
      lastDraw = now;
      samples.push(now);
      if (!displayedAny) { setMessage(''); displayedAny = true; }
    }
    const fpsTimer = setInterval(() => {
      const now = performance.now();
      samples = samples.filter(t => now - t <= 4000);
      if (!lastDraw || now - lastDraw > 2000) {
        setFps(0);
        setMessage('Đang chờ khung hình mới…');
        displayedAny = false;
        samples = [];
        sampleStart = now;
      } else {
        setFps(Math.round(samples.length * 1000 / Math.max(1000, Math.min(4000, now - sampleStart))));
      }
    }, 1000);

    async function continuousPreview() {
      const streamController=new AbortController();
      controller=streamController;
      const signal=streamController.signal;
      let watchdog=null;
      let drawError=null;
      const rearm=()=> {
        clearTimeout(watchdog);
        watchdog=setTimeout(()=>streamController.abort(),5000);
      };
      rearm();
      const pump=latestFramePump(async (jpeg)=>{
        let bitmap=null;
        try {
          bitmap=await createImageBitmap(new Blob([jpeg],{type:'image/jpeg'}));
          if (!active || signal.aborted) return;
          await new Promise((resolve,reject)=>{
            finishDraw=resolve;
            frameRequest=requestAnimationFrame(()=>{
              finishDraw=null;frameRequest=null;
              try {
                const canvas=canvasRef.current;
                if (active && !signal.aborted && canvas) {
                  if (canvas.width!==bitmap.width || canvas.height!==bitmap.height) {
                    canvas.width=bitmap.width;canvas.height=bitmap.height;
                  }
                  const context=canvas.getContext('2d',{alpha:false});
                  if (!context) throw Error('Không tạo được vùng hiển thị camera.');
                  context.drawImage(bitmap,0,0);
                  markDraw();
                }
                resolve();
              } catch(error) {reject(error);}
            });
          });
        } finally {bitmap?.close();}
      },error=>{drawError=error;streamController.abort();});
      try {
        const response=await apiFetch(`/api/camera/preview?session=${session}`,{cache:'no-store',signal});
        if (!response.ok || !response.body || !/multipart\/x-mixed-replace/i.test(response.headers.get('content-type')||'')) {
          await response.body?.cancel().catch(()=>{});
          throw Error('Không mở được luồng hình liên tục.');
        }
        await readPreviewFrames(response.body,jpeg=>{rearm();pump.offer(jpeg);},signal);
        throw drawError||Error('Luồng hình liên tục đã dừng.');
      } finally {
        pump.close();
        clearTimeout(watchdog);
        streamController.abort();
        if (frameRequest!==null) cancelAnimationFrame(frameRequest);
        frameRequest=null;
        finishDraw?.();finishDraw=null;
      }
    }

    async function loop() {
      const retryAt = performance.now() + 3000;
      while (active && performance.now() < retryAt) {
        const started = performance.now();
        let bitmap = null;
        let timeout = null;
        try {
          controller = new AbortController();
          timeout = setTimeout(() => controller?.abort(), 5000);
          const response = await apiFetch(`/api/camera/preview.jpg?session=${session}&after=${lastSequence}`, {
            cache: 'no-store', signal: controller.signal,
          });
          if (response.status === 409) throw new Error('Camera đã đổi. Bấm Tải lại hình hoặc chờ cập nhật.');
          if (response.status === 404) throw new Error('Backend chưa cập nhật preview. Khởi động lại bằng daily_api.');
          if (response.status === 204) {
            clearTimeout(timeout);
            await pause(Math.max(8, interval - (performance.now() - started)));
            continue;
          }
          if (!response.ok) throw new Error('Đang chờ ảnh mới từ camera…');
          const blob = await response.blob();
          clearTimeout(timeout);
          if (!active) break;
          bitmap = await createImageBitmap(blob);
          if (!active) break;
          await new Promise((resolve, reject) => {
            finishDraw = resolve;
            frameRequest = requestAnimationFrame(() => {
              finishDraw = null;
              frameRequest = null;
              try {
                const canvas = canvasRef.current;
                if (active && canvas) {
                  if (canvas.width !== bitmap.width || canvas.height !== bitmap.height) {
                    canvas.width = bitmap.width; canvas.height = bitmap.height;
                  }
                  const context = canvas.getContext('2d', { alpha: false });
                  if (!context) throw new Error('Không tạo được vùng hiển thị camera.');
                  context.drawImage(bitmap, 0, 0);
                }
                resolve();
              } catch (error) { reject(error); }
            });
          });
          if (!active) break;
          lastSequence = Number(response.headers.get('X-Frame-Sequence') ?? -1);
          markDraw();
        } catch (err) {
          if (!active) break;
          setMessage(err.name === 'AbortError' ? 'Preview phản hồi chậm; đang thử lại…' : err.message);
          setFps(0);
          samples = []; sampleStart = performance.now(); displayedAny = false;
          await pause(250);
        } finally {
          clearTimeout(timeout);
          bitmap?.close();
        }
        if (active) await pause(Math.max(0, interval - (performance.now() - started)));
      }
    }
    async function start() {
      while (active) {
        try {
          await continuousPreview();
        } catch {
          if (active) {
            displayedAny = false;
            setMessage('Đang nối lại hình…');
            await loop();
          }
        }
      }
    }
    start();
    return () => {
      active = false;
      clearInterval(fpsTimer);
      controller?.abort();
      if (frameRequest !== null) cancelAnimationFrame(frameRequest);
      finishDraw?.();
    };
  }, [session, attempt, targetFps, enabled]);

  const w = metrics?.ready ? metrics.preview_width : null, h = metrics?.ready ? metrics.preview_height : null;
  const fullHd = (w === 1920 && h === 1080) || (w === 1080 && h === 1920);
  const ping = metrics?.ready ? metrics.ping_ms : null;
  return <div style={{ position: 'relative', width: '100%', height: '100%', minWidth: 0, minHeight: 0, overflow: 'hidden' }}>
    <canvas ref={canvasRef} width={1920} height={1080} role="img" aria-label="Hình trực tiếp từ camera"
      style={{ display: 'block', width: '100%', height: '100%', objectFit: 'contain', objectPosition: 'center', maxWidth: '100%', maxHeight: '100%' }} />
    <span role="status" style={{ position: 'absolute', bottom: 8, left: 8, right: message ? 8 : 'auto',
      padding: '4px 8px', borderRadius: 5, background: '#17263cdd', color: '#fff', fontSize: 12 }}>
      {message || <span style={{display:'inline-flex',gap:10,flexWrap:'wrap'}}>
        <span title="Độ phân giải xem trực tiếp" style={{color:fullHd?'#c7f5db':'#ffe1a0'}}>{fullHd?'1080p':w&&h?`${w}×${h}`:'—'}</span>
        <span title="FPS hiển thị thực tế, mục tiêu từ 25" style={{color:fps>=25?'#c7f5db':'#ffe1a0'}}>{fps} FPS</span>
        <span title="Ping ICMP, mục tiêu dưới 36 ms" style={{color:ping!=null&&ping<36?'#c7f5db':'#ffe1a0'}}>{ping==null?'— ms':`${ping} ms`}</span>
      </span>}
    </span>
  </div>;
}
