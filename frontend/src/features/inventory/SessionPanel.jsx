import StockTable from '../../shared/ui/StockTable.jsx';
import Icon from '../../shared/ui/Icon.jsx';
import SessionInsights from '../sessions/SessionInsights.jsx';
import {displayDate} from '../../shared/workspaceUi.js';
import {row, input, warning} from './inventoryStyles.js';

export default function SessionPanel({
  storageNamespace, activeTab, setActiveTab, operationBusy, busy, creationState,
  sessionWritable, review, recorded, refreshSessions, selectDay, selectSession,
  createDay, createSession, closeSession, insights, openInsightReview,
  followInsightTask, dayState,
}) {
  const {
    days, dayId, day, today, catalog, openingCounts, setOpeningCounts, dayReady,
    coverageAccepted, setCoverageAccepted, emptyAccepted, setEmptyAccepted,
    sessions, sessionId, sessionName, setSessionName, daySetupRef, sessionData,
    sessionError,
  } = dayState;
  return (
          <div id="panel-session" className="tab-panel" role="tabpanel" aria-labelledby="nav-session" hidden={activeTab !== 'session'}>
            <div className="tab-intro workspace-page-heading"><div><h1>Phiên kiểm kê</h1><p>{sessionData?.name || 'Chọn hoặc tạo phiên'} · {displayDate(day?.business_date)}</p></div><div className="button-row"><button className="secondary" disabled={busy} onClick={refreshSessions}><Icon name="refresh" size={17}/>Làm mới</button></div></div>
            <SessionInsights session={sessionData} namespace={storageNamespace} insights={insights} active={activeTab==='session'} busy={operationBusy} onOpenReview={openInsightReview} onFollowTask={followInsightTask}/>
            <div className="session-tab-grid"><div className="session-controls"><section className="card context-card" aria-label="Chọn ngày và phiên">
            <div className="card-heading"><h2><Icon name="calendar" size={19}/>Ngày & phiên</h2></div>
            <div className="context-selectors">
              <label>Ngày kiểm kê<select value={dayId} disabled={busy || !dayReady} onChange={(e) => selectDay(e.target.value)}>
                <option value="">Chọn ngày</option>{days.map((d) => <option key={d.day_id} value={d.day_id}>{d.business_date} · {d.status === 'closed' ? 'Đã chốt' : 'Đang mở'}</option>)}
              </select></label>
              <label>Phiên kiểm kê<select value={sessionId} disabled={busy || !dayReady} onChange={(e) => selectSession(e.target.value)}>
                <option value="">Chọn phiên</option>{sessions.map((v) => <option key={v.session_id} value={v.session_id}>#{v.session_order} · {v.name} · {v.status === 'closed' ? 'Đã chốt' : 'Đang mở'}</option>)}
              </select></label>
            </div>
            <section className="session-create-block" role="group" aria-label="Tạo phiên kiểm kê">
              <h3>Phiên tiếp theo</h3>
              <p className={'session-create-reason ' + (creationState.canCreate ? 'available' : '')} role="status">{creationState.message}</p>
              <form onSubmit={createSession} className="session-create-form">
                <label>Tên phiên mới<input style={input} value={sessionName} maxLength={120} required placeholder="Ví dụ: Kiểm kê buổi chiều"
                  aria-label="Tên phiên mới" disabled={busy || !creationState.canCreate} onChange={(e) => setSessionName(e.target.value)} /></label>
                <button disabled={busy || !creationState.canCreate || !sessionName.trim()}>Tạo phiên {creationState.nextOrder}</button>
              </form>
              {creationState.action === 'session' && <button type="button" className="text-button" disabled={busy} onClick={() => selectSession(creationState.openSession.session_id)}>Mở phiên chưa chốt</button>}
              {creationState.action === 'report' && <button type="button" className="text-button" disabled={busy} onClick={() => setActiveTab('report')}>Đến báo cáo ngày để chốt ngày cũ</button>}
              {creationState.action === 'setup' && <button type="button" className="text-button" disabled={busy} onClick={() => { if (daySetupRef.current) { daySetupRef.current.open = true; daySetupRef.current.scrollIntoView({block:'center'}); } }}>Thiết lập ngày kiểm kê</button>}
            </section>

            <details ref={daySetupRef} className="day-setup" open={!day || undefined}><summary>Tồn đầu & mở ngày mới</summary>        {!dayReady && <p style={warning}>Đang tải hoặc chưa xác minh được trạng thái. Nếu có lỗi, bấm Làm mới.</p>}
            {day && <>
              <p>Ngày <strong>{day.business_date}</strong> · <strong>{day.status === 'closed' ? 'Đã chốt — chỉ xem dữ liệu' : 'Đang mở'}</strong></p>
              <p>Tồn đầu ngày: <strong>{day.opening_total_boxes} đơn vị hàng</strong></p>
              <details><summary>Danh sách tồn đầu ngày</summary>
                {day.opening_items.map((p) => <p key={p.marker_id}>{p.product_name} · ID {p.marker_id}: {p.quantity} đơn vị hàng</p>)}
              </details>
              {day.status === 'open' && day.business_date !== today && <p style={warning}>
                Đây là ngày cũ chưa chốt. Hoàn tất ngày này trước khi mở ngày hôm nay; không tạo phiên mới cho ngày cũ.
              </p>}
            </>}
            {dayReady && !days.some((d) => d.status === 'open') && !days.some((d) => d.business_date === today) && <div style={{ marginTop: 20 }}>
              <h3>Mở ngày {today}</h3>
              {!days.length ? <>
                <p>Khai báo tồn đầu cho từng loại, nhập 0 nếu không có hàng.</p>
                {catalog.map((p) => <label key={p.marker_id} style={row}>
                  {p.product_name} · ID {p.marker_id}
                  <input style={{ ...input, width: 110 }} type="number" min="0" step="1" disabled={busy}
                    value={openingCounts[p.marker_id] ?? '0'}
                    onChange={(e) => setOpeningCounts((v) => ({ ...v, [p.marker_id]: e.target.value }))} />
                </label>)}
              </> : <p>Tồn đầu tự kế thừa báo cáo ngày đã chốt gần nhất.</p>}
              <button disabled={busy} onClick={createDay}>Mở ngày mới</button>
            </div>}
            {dayReady && days.some((d) => d.business_date === today && d.status === 'closed') && <p>
              Ngày {today} đã chốt, không thể mở lại. Sang ngày mới bấm Làm mới để mở ngày mới.
            </p>}
    </details>

          </section>
              {sessionWritable && sessionData && <section className="card session-finalize" aria-label="Chốt phiên kiểm kê">
                <h3><Icon name="lock" size={17}/>Chốt phiên kiểm kê</h3>
                <p>Chốt toàn bộ tồn kho của phiên; loại chưa ghi nhận sẽ thành 0. Mỗi phiên đếm lại tồn, không cộng tồn của các phiên với nhau.</p>
                <label style={{ display: 'block', margin: '12px 0' }}>
                  <input type="checkbox" checked={coverageAccepted} disabled={busy}
                    onChange={(e) => setCoverageAccepted(e.target.checked)} />{' '}
                  Tôi đã kiểm kê đủ phạm vi kho, ghi nhận các ảnh cần thiết và kiểm tra không đếm trùng đơn vị hàng trong phiên.
                </label>
                {sessionData.total_boxes === 0 && <label style={{ display: 'block', margin: '12px 0' }}>
                  <input type="checkbox" checked={emptyAccepted} disabled={busy} onChange={(e) => setEmptyAccepted(e.target.checked)} />{' '}
                  Tôi xác nhận kho không còn hàng, chốt tồn bằng 0.
                </label>}
                {review && !recorded && <p style={warning}>Còn bản nháp đang xem chưa ghi nhận. Ghi nhận hoặc đóng bản nháp trước khi chốt phiên.</p>}
                <button disabled={busy || !coverageAccepted || (sessionData.total_boxes === 0 && !emptyAccepted) || Boolean(review && !recorded)} onClick={closeSession}>
                  Chốt phiên
                </button>
              </section>}
    </div><section id="session" className="card session-stock-card"><div className="card-heading"><div><h2><Icon name="list" size={19}/>Đối soát số lượng</h2><p className="hint">Theo từng loại hàng trong phiên đang chọn</p></div><span className="pill">{sessionData?.finalized ? 'Đã chốt' : sessionData ? 'Đang mở' : 'Chưa chọn'}</span></div>        {!sessions.length && dayReady && <p>Chưa có phiên trong ngày đang chọn.</p>}
            {sessionError && <p role="alert" style={warning}>{sessionError}</p>}
            {sessionData && <>
              <div className={'session-stock-note '+(sessionData.finalized?'is-finalized':'')}>
                <Icon name={sessionData.finalized?'check':'info'} size={18}/>
                <p>{sessionData.message}</p>
              </div>
              <p className="session-reference">Mốc đối chiếu: <strong>{sessionData.reference_type === 'opening_stock' ? 'Tồn đầu ngày' : 'Phiên đã chốt liền trước'}</strong></p>
              <StockTable key={`${storageNamespace}:session:${sessionId}`} items={sessionData.items} pending={!sessionData.finalized}/>

            </>}
    </section>

    </div>
          </div>
  );
}
