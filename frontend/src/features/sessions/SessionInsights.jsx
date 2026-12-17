import {useEffect, useState} from 'react';
import {readInsightData} from './sessionInsightsClient.js';
import Icon from '../../shared/ui/Icon.jsx';
import {displayDate} from '../../shared/workspaceUi.js';

const number=value=>typeof value==='number'?new Intl.NumberFormat('vi-VN',{maximumFractionDigits:2}).format(value):'—';
export function ComparisonValue({comparison,caption,compact=false}){
 if(!comparison)return <div className="comparison-metric"><span>{caption}</span><strong>—</strong><small>{compact?'Chưa có mốc đối chiếu':'Chưa có dữ liệu đối chiếu.'}</small></div>;
 const {reference_total,total,current_total,ratio_percent,change_percent,difference,finalized}=comparison;
 const before=reference_total??total;
 const percent=Number.isFinite(ratio_percent)?`${number(ratio_percent)}%`:'—';
 if(compact)return <div className="comparison-metric comparison-metric-compact"><strong>{percent}</strong>
  <small>{Number.isFinite(before)?`${number(current_total)} / ${number(before)} kiện · ${caption}`:'Chưa có mốc đối chiếu'}</small>
  <small className={!finalized?'comparison-provisional':difference>0?'comparison-change up':difference<0?'comparison-change down':''}>
   {!Number.isFinite(before)?'Chưa đủ dữ liệu':!finalized?'Tạm tính · Chưa chốt':difference===null?'Chưa đủ dữ liệu':difference===0?'Không đổi':`${difference>0?'Tăng':'Giảm'} ${change_percent==null?`${number(Math.abs(difference))} kiện`:`${number(Math.abs(change_percent))}% · ${difference>0?'+':'−'}${number(Math.abs(difference))} kiện`}`}
   {before===0?' · Mốc bằng 0':''}
  </small>
 </div>;
 return <div className="comparison-metric"><span>{caption}</span><strong>{percent}</strong>
  <small>{Number.isFinite(before)?`${number(current_total)} / ${number(before)} kiện`:`${number(current_total)} kiện của phiên`}</small>
  {!Number.isFinite(before)?<small>Chưa có tồn cuối ngày trước đã chốt.</small>:!finalized?<small className="comparison-provisional">Tạm tính · Phiên đang mở, chưa kết luận tăng/giảm.</small>
   :difference===null?<small>Chưa có báo cáo đã chốt để so sánh.</small>
   :difference===0?<small>Không đổi · 0 kiện</small>
   :<small className={'comparison-change '+(difference>0?'up':'down')}><Icon name="arrow" size={14}/>{difference>0?'Tăng':'Giảm'} {change_percent===null?`${number(Math.abs(difference))} kiện`:`${number(Math.abs(change_percent))}% · ${difference>0?'+':'−'}${number(Math.abs(difference))} kiện`}</small>}
  {before===0&&<small>Mốc bằng 0, không tính tỷ lệ phần trăm.</small>}
 </div>;
}
export function PreviousDayComparison({insights}){
 const value=insights.data?.previous_day;
 return <div className="previous-day-summary" aria-label="So sánh tồn cuối ngày trước">
  <ComparisonValue comparison={value} caption={`Toàn kho · So với tồn cuối ${value?displayDate(value.business_date):'ngày trước'}`}/>
  {insights.loading&&<small role="status">Đang cập nhật số liệu…</small>}
  {insights.error&&<p role="alert">Chưa tải được tỷ lệ. <button type="button" className="text-button" onClick={insights.reload}>Thử lại</button></p>}
 </div>;
}
function PendingWork({namespace, sessionId, insights, busy, onOpenReview, onFollowTask}) {
 const [expanded, setExpanded] = useState(false);
 const [offset, setOffset] = useState(0);
 const [page, setPage] = useState(null);
 const [error, setError] = useState('');
 useEffect(() => {
  if (!expanded) return;
  const controller = new AbortController();
  setPage(null);
  setError('');
  readInsightData(`/api/inventory/sessions/${sessionId}/insights/details?kind=pending&offset=${offset}`,
   namespace, sessionId, controller.signal).then(value => {
    if (controller.signal.aborted) return;
    if (!value.items.length && offset) setOffset(0);
    else setPage(value);
   }).catch(err => { if (!controller.signal.aborted) setError(err.message); });
  return () => controller.abort();
 }, [expanded, namespace, sessionId, offset, insights.data]);
 if (!expanded) return <button className="secondary" onClick={() => setExpanded(true)}>Xem việc cần xử lý</button>;
 if (error) return <p role="alert">{error} <button onClick={insights.reload}>Thử lại</button></p>;
 if (!page) return <p role="status">Đang tải công việc còn lại…</p>;
 return <section className="card" aria-label="Công việc còn lại">
  <h3>Việc cần xử lý trong phiên</h3>
  <button className="secondary" onClick={() => setExpanded(false)}>Thu gọn</button>
  {page.items.map(item => <div className="actions" key={item.task_id || item.review_id}>
   <span>{item.created_at ? new Date(item.created_at).toLocaleString('vi-VN') : 'Chưa rõ thời gian'}</span>
   {item.task_id
    ? <button disabled={busy} onClick={() => onFollowTask(item.task_id)}>Theo dõi tác vụ</button>
    : <button disabled={busy} onClick={() => onOpenReview(item.review_id)}>Mở bản nháp {item.review_id.slice(0,8)}</button>}
  </div>)}
  {page.total > page.limit && <div className="actions">
   <button disabled={!offset} onClick={() => setOffset(offset-page.limit)}>Trang trước</button>
   <button disabled={offset+page.limit >= page.total} onClick={() => setOffset(offset+page.limit)}>Trang sau</button>
  </div>}
 </section>;
}

export default function SessionInsights({insights, active, session, ...actions}){
 const totals=insights.data?.totals;
 const reference=insights.data?.reference;
 return <section className="session-insights" aria-label="Chi tiết vận hành phiên">
  <div className="workspace-metrics session-operation-metrics">
   <article className="surface workspace-metric metric-box"><span className="workspace-metric-icon"><Icon name="box" size={19}/></span><span className="workspace-metric-label">Đã ghi trong phiên</span><strong>{number(totals?.recorded_boxes)}</strong><small>{number(totals?.product_types)} loại hàng · {number(totals?.receipt_count)} lượt ghi</small></article>
   <article className="surface workspace-metric metric-image"><span className="workspace-metric-icon"><Icon name="compare" size={19}/></span><span className="workspace-metric-label">Lượt kiện trùng đã loại</span><strong>{number(totals?.duplicate_boxes)}</strong><small>{totals?.unknown_receipts>0?'Thiếu dữ liệu đối chiếu cũ':'Không cộng vào phiên'}</small></article>
   <article className="surface workspace-metric metric-scan"><span className="workspace-metric-icon"><Icon name="image" size={19}/></span><span className="workspace-metric-label">Cần xử lý</span><strong>{number(totals?.work_count)}</strong><small>{number(totals?.pending_reviews)} ảnh chờ ghi · {number(totals?.processing_count)} đang xử lý</small>{totals?.unreadable_reviews>0&&<small>Chưa đọc đủ dữ liệu</small>}</article>
   <article className="surface session-reference-metric"><div className="session-reference-heading"><span>Đối soát phiên</span><Icon name="chart" size={19}/></div><ComparisonValue compact comparison={reference} caption={reference?.type==='previous_session'?'So với phiên trước':'So với tồn đầu ngày'}/></article>
  </div>
  {active && session && !session.finalized && totals?.work_count > 0 &&
   <PendingWork key={session.session_id} sessionId={session.session_id} insights={insights} {...actions}/>}
  {insights.loading&&<p className="hint" role="status">Đang cập nhật thống kê toàn phiên…</p>}
  {insights.error&&<p role="alert" className="insight-error">{insights.error} <button type="button" className="secondary" onClick={insights.reload}>Thử lại thống kê</button></p>}
 </section>;
}
