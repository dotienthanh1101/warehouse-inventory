// Parse the existing authenticated MJPEG endpoint. Content-Length is authoritative.
const encoder = new TextEncoder();
const delimiter = encoder.encode('--frame\r\n');
const separator = encoder.encode('\r\n\r\n');
const MAX_HEADER = 4096;
const MAX_FRAME = 12 * 1024 * 1024;

function indexOfBytes(bytes, pattern) {
  outer: for (let i = 0; i <= bytes.length - pattern.length; i++) {
    for (let j = 0; j < pattern.length; j++) if (bytes[i + j] !== pattern[j]) continue outer;
    return i;
  }
  return -1;
}
function join(a,b) {
  if (!a.length) return b;
  const result = new Uint8Array(a.length + b.length);
  result.set(a); result.set(b,a.length);
  return result;
}

export async function readPreviewFrames(stream, receive, signal) {
  const reader = stream.getReader();
  const abort = () => reader.cancel().catch(() => {});
  signal?.addEventListener('abort',abort,{once:true});
  let buffer = new Uint8Array();
  let length = null;
  let frame = null;
  let filled = 0;
  try {
    if (signal?.aborted) return;
    while (!signal?.aborted) {
      const {value,done} = await reader.read();
      if (done || signal?.aborted) break;
      buffer = join(buffer,value);
      while (!signal?.aborted) {
        if (length === null) {
          if (buffer.length >= 2 && buffer[0]===13 && buffer[1]===10) buffer=buffer.subarray(2);
          if (buffer.length < delimiter.length) break;
          if (indexOfBytes(buffer.subarray(0,delimiter.length),delimiter)!==0) throw Error('Sai định dạng luồng camera.');
          const end=indexOfBytes(buffer,separator);
          if (end<0) {
            if (buffer.length>MAX_HEADER) throw Error('Tiêu đề hình camera quá dài.');
            break;
          }
          if (end>MAX_HEADER) throw Error('Tiêu đề hình camera quá dài.');
          const header=new TextDecoder().decode(buffer.subarray(delimiter.length,end));
          const match=header.match(/^Content-Length:\s*(\d+)\s*$/im);
          if (!match || !/^Content-Type:\s*image\/jpeg\s*$/im.test(header)) throw Error('Khung camera không hợp lệ.');
          length=Number(match[1]);
          if (!Number.isSafeInteger(length) || length<4 || length>MAX_FRAME) throw Error('Khung camera quá lớn hoặc rỗng.');
          buffer=buffer.subarray(end+separator.length);
          frame=new Uint8Array(length);
          filled=0;
        }
        const take=Math.min(buffer.length,length-filled);
        frame.set(buffer.subarray(0,take),filled);
        filled+=take;
        buffer=buffer.subarray(take);
        if (filled<length) break;
        const jpeg=frame;
        if (jpeg[0]!==255 || jpeg[1]!==216 || jpeg[jpeg.length-2]!==255 || jpeg[jpeg.length-1]!==217) throw Error('JPEG camera không đầy đủ.');
        receive(jpeg);
        frame=null;
        length=null;
      }
    }
    if (!signal?.aborted && (length!==null || buffer.length>2)) throw Error('Luồng camera bị ngắt giữa khung.');
  } finally {
    signal?.removeEventListener('abort',abort);
    await reader.cancel().catch(()=>{});
    reader.releaseLock();
  }
}

// Max one bitmap in flight and one undecoded latest frame. No growing queue.
export function latestFramePump(draw, failed) {
  let pending=null, running=false, closed=false;
  async function work() {
    running=true;
    try {
      while (pending!==null && !closed) {
        const jpeg=pending; pending=null;
        await draw(jpeg);
      }
    } catch (error) {
      closed=true; pending=null;
      failed(error);
    } finally {
      running=false;
    }
  }
  return {
    offer(jpeg) { if (!closed) {pending=jpeg;if (!running) void work();} },
    close() {closed=true;pending=null;},
  };
}
