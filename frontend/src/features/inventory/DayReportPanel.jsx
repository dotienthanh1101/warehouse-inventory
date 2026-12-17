import StockTable from '../../shared/ui/StockTable.jsx';
import ReportExport from '../reports/ReportExport.jsx';
import ReportTrace from '../reports/ReportTrace.jsx';
import {input} from './inventoryStyles.js';

export default function DayReportPanel({
  storageNamespace, activeTab, setActiveTab, busy, dayWritable, review, recorded,
  previewDayReport, closeDay, traceMarker, setTraceMarker, dayState,
}) {
  const {
    dayId, day, dayReport, dayReady, dayCloseAccepted, setDayCloseAccepted,
    sessions,
  } = dayState;
  return (
          <div id="panel-report" className="tab-panel report-panel" role="tabpanel" aria-labelledby="nav-report" hidden={activeTab !== 'report'}>
            <div className="tab-intro"><div><h1>Báo cáo & chốt ngày</h1><p>Đối chiếu tồn đầu, tăng, giảm và tồn cuối của ngày đang chọn.</p></div>
              <button className="secondary" onClick={() => setActiveTab('session')}>Chọn ngày / phiên</button></div>
            <section id="report" className="card"><div className="card-heading"><h2>Báo cáo ngày</h2></div>        <p>Tổng tăng/giảm là tổng chênh lệch giữa các phiên liên tiếp, không phải tổng nhập/xuất thực tế.</p>
            <button disabled={busy || !dayReady || !dayId || !sessions.length || sessions.some((s) => !s.finalized_at)} onClick={previewDayReport}>
              {day?.status === 'closed' ? 'Tải lại báo cáo' : 'Xem báo cáo'}
            </button>
            {sessions.some((s) => !s.finalized_at) && <p>Cần kết thúc phiên đang mở trước khi tổng hợp ngày.</p>}
            {dayReport && <>
              <h3>Ngày {dayReport.business_date} · {dayReport.status === 'closed' ? 'Báo cáo đã chốt' : 'Bản xem trước'}</h3>
              <StockTable key={`${storageNamespace}:day:${dayReport.day_id}`} items={dayReport.items} daily onTrace={setTraceMarker} />
              <p><strong>Tồn đầu: {dayReport.opening_total_boxes} · Tăng: {dayReport.total_increase} · Giảm: {dayReport.total_decrease} · Tồn cuối: {dayReport.closing_total_boxes}</strong></p>
              <p>{dayReport.session_count} phiên. {dayReport.closed_at && `Chốt lúc ${new Date(dayReport.closed_at).toLocaleString('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh' })}.`}</p>
              <ReportExport report={dayReport} dayId={dayId} warehouseId={storageNamespace} active={activeTab==='report'} />
              <ReportTrace key={`${dayId}:${storageNamespace}:${traceMarker}`} dayId={dayReport.day_id} markerId={traceMarker} active={activeTab==='report'} onClose={() => setTraceMarker(null)} />
              {dayWritable && dayReport.status === 'open' && <>
                <label style={{ display: 'block', margin: '16px 0' }}>
                  <input type="checkbox" checked={dayCloseAccepted} disabled={busy}
                    onChange={(e) => setDayCloseAccepted(e.target.checked)} />{' '}
                  Tôi đã kiểm tra báo cáo và đồng ý khóa ngày này, không tạo thêm phiên hoặc sửa số lượng.
                </label>
                <button disabled={busy || !dayCloseAccepted || Boolean(review && !recorded)} onClick={closeDay}>Chốt ngày</button>
              </>}
            </>}
    </section>
          </div>
  );
}
