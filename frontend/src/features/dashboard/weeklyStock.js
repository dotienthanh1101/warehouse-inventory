import {apiFetch} from '../../shared/api/authClient.js';
export function calendarWeek(today) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(today || '')) throw Error('Chưa xác minh được ngày hiện tại của máy chủ.');
  const time = Date.parse(today + 'T12:00:00Z');
  if (!Number.isFinite(time) || new Date(time).toISOString().slice(0,10) !== today)
    throw Error('Ngày máy chủ không hợp lệ.');
  return Array.from({length:7}, (_,i) => new Date(time - (6-i)*86400000).toISOString().slice(0,10));
}

async function read(path, signal, fetcher) {
  const controller = new AbortController(), abort = () => controller.abort();
  if (signal?.aborted) abort(); else signal?.addEventListener('abort',abort,{once:true});
  const timer = setTimeout(abort,15000);
  try {
    const response = await fetcher(path,{method:'GET',cache:'no-store',signal:controller.signal});
    const data = await response.json();
    if (!response.ok) throw Error('Chưa đọc được báo cáo tồn kho.');
    return data;
  } catch (error) {
    if (controller.signal.aborted && !signal?.aborted) throw Error('Đọc báo cáo quá thời gian.');
    throw error;
  } finally {
    clearTimeout(timer);signal?.removeEventListener('abort',abort);
  }
}

export function closedDayTotal(report,day) {
  if (report?.day_id !== day.day_id || report.business_date !== day.business_date || report.status !== 'closed')
    throw Error('Báo cáo không khớp ngày đã chốt.');
  if (!Array.isArray(report.items) || !report.items.length || !Number.isSafeInteger(report.closing_total_boxes) || report.closing_total_boxes < 0)
    throw Error('Thiếu số tồn cuối ngày đã chốt.');
  const ids = new Set();let sum = 0;
  for (const item of report.items) {
    if (!Number.isInteger(item.marker_id) || ids.has(item.marker_id) || !Number.isSafeInteger(item.closing_quantity) || item.closing_quantity < 0)
      throw Error('Báo cáo tồn cuối ngày không hợp lệ.');
    ids.add(item.marker_id);sum += item.closing_quantity;
  }
  if (!Number.isSafeInteger(sum) || sum !== report.closing_total_boxes)
    throw Error('Tổng tồn cuối ngày không khớp chi tiết.');
  return sum;
}

// Reads only finalized daily reports. No sum across sessions, no carry-forward on missing dates.
export async function readWeeklyStock(signal, fetcher = apiFetch) {
  const listing = await read('/api/inventory/days',signal,fetcher);
  const dates = calendarWeek(listing.business_date_today);
  if (!Array.isArray(listing.days)) throw Error('Chưa đọc được danh sách ngày kiểm kê.');
  const rows = dates.map(date => {
    const matches = listing.days.filter(day => day.business_date === date);
    const day = matches[0];
    if (matches.length > 1 || day && !['open','closed'].includes(day.status))
      return {date,state:'error',total:null};
    if (!day) return {date,state:'missing',total:null};
    if (day.status === 'open') return {date,state:'open',total:null};
    if (!/^[a-f0-9]{32}$/.test(day.day_id || '')) return {date,state:'error',total:null};
    if (listing.weekly_stock !== undefined) {
      const entry = listing.weekly_stock?.[day.day_id];
      if (entry?.business_date !== date || !Number.isSafeInteger(entry.total) || entry.total < 0)
        return {date,state:'error',total:null};
      return {date,state:'closed',total:entry.total};
    }
    return {date,state:'loading',total:null,day};
  });
  const queue = rows.filter(row => row.state === 'loading');
  await Promise.all(Array.from({length:Math.min(3,queue.length)},async () => {
    while (queue.length) {
      if (signal?.aborted) throw new DOMException('Aborted','AbortError');
      const row = queue.shift();
      try {
        const report = await read(`/api/inventory/days/${row.day.day_id}/report`,signal,fetcher);
        row.total = closedDayTotal(report,row.day);row.state = 'closed';
      } catch (error) {
        if (signal?.aborted) throw error;
        row.state = 'error';row.total = null;
      }
      delete row.day;
    }
  }));
  return {today:listing.business_date_today,rows};
}

export function stockAxis(values) {
  const largest = Math.max(0,...values.filter(Number.isFinite));
  const raw = Math.max(1,largest / 4),power = 10 ** Math.floor(Math.log10(raw));
  const step = Math.max(1,([1,2,5,10].find(n => n*power >= raw) || 10)*power);
  const max = Math.max(step,Math.ceil(largest/step)*step);
  return {max,ticks:Array.from({length:Math.round(max/step)+1},(_,i) => i*step)};
}
