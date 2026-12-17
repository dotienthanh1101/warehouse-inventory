// Presentation helpers only. Inventory decisions remain in App and the backend.
export function displayDate(value) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value || '')) return value || 'Chưa chọn ngày';
  return new Intl.DateTimeFormat('vi-VN', {timeZone:'Asia/Ho_Chi_Minh'})
    .format(new Date(value + 'T00:00:00+07:00'));
}

export function sessionPresentation(session, ready = true) {
  if (!ready) return {label:'Đang xác minh phiên', tone:'neutral'};
  if (!session) return {label:'Chưa chọn phiên', tone:'neutral'};
  if (session.finalized || session.finalized_at || session.status === 'closed')
    return {label:'Phiên đã chốt', tone:'neutral'};
  if (session.status === 'open' && session.day_status === 'open')
    return {label:'Phiên đang mở', tone:'good'};
  return {label:'Phiên chỉ đọc', tone:'neutral'};
}

export function normalizeSearch(value) {
  return String(value ?? '').normalize('NFD').replace(/\p{Diacritic}/gu, '')
    .replace(/đ/g, 'd').replace(/Đ/g, 'D').toLocaleLowerCase('vi-VN').trim();
}

export function filterReviewBoxes(boxes = [], catalog = [], query = '', status = 'all') {
  const products = new Map(catalog.map(product => [String(product.marker_id), product]));
  const normalized = normalizeSearch(query);
  const ordinal = normalized.match(/^kien\s*0*(\d+)$/);
  const marker = normalized.match(/^id\s*0*(\d+)$/);
  const tokens = normalized.split(/\s+/).filter(Boolean);
  return boxes.map((box,index) => ({box,index})).filter(({box,index}) => {
    if (status === 'pending' && box.reviewed) return false;
    if (status === 'reviewed' && !box.reviewed) return false;
    if (ordinal) return index + 1 === Number(ordinal[1]);
    if (marker) return box.marker_id !== '' && box.marker_id != null && Number(box.marker_id) === Number(marker[1]);
    const product = products.get(String(box.marker_id));
    const text = normalizeSearch([box.box_id, 'kiện', index + 1,
      String(index + 1).padStart(2,'0'), box.marker_id, 'ID',
      box.marker_id === '' || box.marker_id == null ? '' : String(box.marker_id).padStart(2,'0'),
      product?.product_code, product?.product_name].join(' '));
    return tokens.every(token => text.includes(token));
  }).sort((a,b) => Number(a.box.reviewed)-Number(b.box.reviewed) || a.index-b.index);
}

export function sessionMetrics(session, ready = true) {
  const count = key => ready && session && Number.isFinite(session[key]) ? session[key] : '—';
  return [
    {icon:'box',label:session?.finalized?'Tồn phiên đã chốt':'Đã ghi trong phiên',value:count('recorded_total_boxes'),note:'Kiện đã ghi thành công'},
    {icon:'chart',label:'Mốc đối chiếu',value:count('reference_total_boxes'),note:'Kiện tại mốc trước'},
    {icon:'image',label:'Bản nháp đã ghi',value:count('receipt_count'),note:'Lượt ghi thành công'},
  ];
}

// Match the existing server rules; keep the reason visible instead of hiding creation.
export function sessionCreationState(day, ready, today, sessions = []) {
  const nextOrder = Math.max(0, ...sessions.map(s => Number(s.session_order) || 0)) + 1;
  const base = {canCreate:false, nextOrder, openSession:null, action:null};
  if (!ready || !/^\d{4}-\d{2}-\d{2}$/.test(today || ''))
    return {...base, reason:'loading', message:'Chưa xác minh được ngày và phiên. Bấm Làm mới trước khi tạo phiên.'};
  if (!day)
    return {...base, reason:'no_day', action:'setup', message:'Chọn hoặc mở ngày kiểm kê trước khi tạo phiên.'};
  if (day.status !== 'open')
    return {...base, reason:'closed_day', message:`Ngày ${displayDate(day.business_date)} đã chốt, không thể tạo thêm phiên.`};
  if (day.business_date !== today)
    return {...base, reason:'different_day', action:'report', message:`Đang chọn ngày ${displayDate(day.business_date)}; hôm nay theo máy chủ là ${displayDate(today)}. Ngày cũ chưa chốt: hoàn tất báo cáo và chốt ngày cũ trước khi mở ngày hôm nay.`};
  const openSession = sessions.find(s => !s.finalized_at || s.status !== 'closed');
  if (openSession)
    return {...base, reason:'open_session', openSession, action:'session', message:`Còn phiên ${openSession.session_order || ''}${openSession.name ? ' · ' + openSession.name : ''} chưa chốt. Tiếp tục hoặc chốt phiên đó trước khi tạo phiên mới.`};
  return {...base, canCreate:true, reason:'available', message:nextOrder === 1
    ? 'Tạo phiên đầu tiên của ngày đang chọn.'
    : `Phiên trước đã chốt. Có thể tạo phiên ${nextOrder} trong ngày ${displayDate(day.business_date)}; mốc đối chiếu là tồn của phiên trước.`};
}
