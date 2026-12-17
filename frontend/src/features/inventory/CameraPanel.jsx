import CameraPreview from '../camera/CameraPreview.jsx';
import Icon from '../../shared/ui/Icon.jsx';
import {row, input} from './inventoryStyles.js';

export default function CameraPanel({
  storageStatus, activeTab, setActiveTab, address, setAddress, cameraAuth,
  setCameraAuth, username, setUsername, password, setPassword, camera,
  operationBusy, imageTask, taskNoticeHidden, busy, previewKey, setPreviewKey,
  sessionWritable, review, reviewId, setReviewId, followCurrentTask, connect,
  capture, loadReview, restoreLocal, captureReason,
}) {
  return (
          <div id="panel-camera" className="tab-panel camera-panel" role="tabpanel" aria-labelledby="nav-camera" hidden={activeTab !== 'camera'}>
            <div className="tab-intro"><div><h1>Camera</h1><p>Kết nối nguồn ảnh và căn góc trước khi chụp.</p></div></div>
            <section className="card camera-card">
              <div className="card-heading"><h2>Camera</h2><span className={`pill ${camera?.ready ? 'good' : ''}`}>{camera?.ready?'Có tín hiệu':'Chưa có tín hiệu'}</span></div>
              <details className="camera-settings" open={!camera?.ready || undefined}><summary>Cấu hình camera</summary>
                <form autoComplete="off" onSubmit={(e) => { e.preventDefault(); connect(true); }}>
                  <label>Địa chỉ camera<input name="camera-stream-address" value={address} required disabled={busy} placeholder="Nhập địa chỉ camera của bạn" autoComplete="off" onChange={(e) => setAddress(e.target.value)} /></label>
                  <label className="camera-auth-toggle"><input type="checkbox" checked={cameraAuth} disabled={busy} onChange={(e) => { setCameraAuth(e.target.checked); setUsername(''); setPassword(''); }} />Camera yêu cầu đăng nhập</label>
                  {cameraAuth && <div className="camera-auth-fields"><p>Nhập tài khoản do ứng dụng hoặc thiết bị camera cung cấp.</p>
                    <div className="credentials"><label>Tài khoản camera<input name="camera-device-user" value={username} required disabled={busy} onChange={(e) => setUsername(e.target.value)} autoComplete="off" autoCapitalize="none" spellCheck={false} data-1p-ignore data-lpignore="true" /></label>
                    <label>Mật khẩu camera<input name="camera-device-secret" value={password} type="password" disabled={busy} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" data-1p-ignore data-lpignore="true" /></label></div></div>}
                  <div className="actions"><button disabled={busy}>Kết nối</button><button type="button" className="secondary" disabled={busy} onClick={() => connect(false)}>Ngắt</button></div>
                </form>
              </details>
              <div className="camera-media">
                {(camera?.ready || (camera?.statusUnavailable && camera?.address) || camera?.state === 'stale' || camera?.state === 'connecting') ? <CameraPreview key={camera.session} session={camera.session} attempt={previewKey} targetFps={30} metrics={camera} enabled={activeTab === 'camera'} />
                : <div className="empty-state"><strong>Chưa có hình camera</strong><p>Mở Cấu hình camera để nhập địa chỉ và kết nối.</p></div>}
              </div>
              {camera?.ready && <details><summary>Chi tiết camera</summary>
                <p className="hint">Nhận: {camera.received_fps ?? "—"} FPS · Mã hóa: {camera.preview_fps ?? "—"} FPS</p>
                <p className="hint">Nguồn: {camera.source_width || "—"} × {camera.source_height || "—"} · Preview: {camera.preview_width || "—"} × {camera.preview_height || "—"}</p>
                <p className="hint">JPEG: {camera.preview_encode_ms ?? "—"} ms · Ping ICMP: {camera.ping_ms == null ? "Không đo được" : `${camera.ping_ms} ms`}</p>
                {camera.preview_width > 0 && !((camera.preview_width === 1920 && camera.preview_height === 1080) || (camera.preview_width === 1080 && camera.preview_height === 1920)) && <p className="hint">Nguồn chưa đạt Full HD đúng tỷ lệ 16:9 hoặc 9:16.</p>}
              </details>}
              {storageStatus?.state==='full'&&<p role="alert" className="hint">Kho đã đầy. Liên hệ admin tăng hạn mức để chụp ảnh mới; dữ liệu đã lưu vẫn dùng được.</p>}
              <div className="actions"><button disabled={Boolean(captureReason)||storageStatus?.state==='full'} onClick={capture}><Icon name="camera" size={18}/>{busy ? 'Đang xử lý…' : 'Chụp & phân tích'}</button>
                <button className="secondary" disabled={busy || !camera?.ready} onClick={() => setPreviewKey((n) => n + 1)}>Tải lại hình</button></div>
              <p className="hint">{captureReason || 'Chụp xong sẽ chuyển sang tab Kiểm tra ảnh; chưa cộng số lượng.'}</p>
              {!sessionWritable && <button className="secondary" onClick={() => setActiveTab('session')}>Chọn phiên để chụp</button>}
              {review && <button className="secondary" onClick={() => setActiveTab('review')}>Tiếp tục kiểm tra ảnh</button>}
              <details><summary>Mở bản nháp đã lưu</summary>
              {taskNoticeHidden&&imageTask?.state==='completed'&&<button type="button" className="secondary" disabled={operationBusy} onClick={followCurrentTask}>Mở kết quả gần nhất</button>}
              <div style={row}>
              <input style={{ ...input, width: 350 }} value={reviewId}
                placeholder="Dán review_id" aria-label="Mã bản nháp"
                disabled={busy} onChange={(e) => setReviewId(e.target.value)} />
              <button disabled={busy} onClick={loadReview}>Tải bản nháp</button>
              <button disabled={busy} onClick={restoreLocal}>
                Khôi phục dự phòng
              </button>
            </div>
    </details>
            </section>
          </div>
  );
}
