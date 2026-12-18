import BoxEvidence from './BoxEvidence.jsx';

export default function DuplicateReview({ask, duplicateCheck, boxes, selectedId, setSelectedId, busy, editLocked, boxDecisions, patchDecision}) {
  return (<div className="duplicate-review" aria-label="Đối chiếu hàng">
                <h3>Kiểm tra trùng</h3>
                {duplicateCheck.excluded_draft_count > 0 && (
                  <p className="alert" role="status">
                    Phiên này còn {duplicateCheck.excluded_draft_count} ảnh nháp khác. Ảnh nháp không được tính vào số lượng và không dùng để so sánh.
                  </p>
                )}
                <p className="hint">Đã đối chiếu với {duplicateCheck.reference_image_count ?? duplicateCheck.capture_count ?? 0} ảnh đã xác nhận trong phiên.</p>
                {!!duplicateCheck.history_issues?.length && <details><summary>Có ảnh chưa đối chiếu được</summary>
                  {duplicateCheck.history_issues.map((message, i) => <p key={i}>{message}</p>)}
                </details>}
                <div className="comparison-selection-nav" role="group" aria-label="Chọn kiện để đối chiếu">
                  <span>Chỉ hiển thị đối chiếu của kiện đang chọn.</span>
                  <button type="button" className="secondary compact" disabled={busy || boxes.findIndex(b => b.box_id === selectedId) <= 0} onClick={() => { const index = boxes.findIndex(b => b.box_id === selectedId); if (index > 0) setSelectedId(boxes[index - 1].box_id); }}>Kiện trước</button>
                  <button type="button" className="secondary compact" disabled={busy || boxes.findIndex(b => b.box_id === selectedId) >= boxes.length - 1} onClick={() => { const index = boxes.findIndex(b => b.box_id === selectedId); if (index >= 0 && index + 1 < boxes.length) setSelectedId(boxes[index + 1].box_id); }}>Kiện tiếp</button>
                </div>
                {duplicateCheck.results.filter(item => item.box_id === selectedId).map((item) => {
                  const index = boxes.findIndex(box => box.box_id === item.box_id);
                  const choice = boxDecisions[item.box_id] || {};
                  const picked = item.automatic_reference;
                  const state = item.decision_state;
                  const failure = state === 'error';
                  const alreadyDuplicate = choice.decision === 'duplicate';
                  const otherDuplicates = duplicateCheck.results.filter(r => r.box_id !== item.box_id && boxDecisions[r.box_id]?.decision === 'duplicate');
                  const limitReached = otherDuplicates.length >= duplicateCheck.recorded_instance_count;
                  const refUsed = picked?.can_mark_duplicate && otherDuplicates.some(r => boxDecisions[r.box_id]?.reference_instance_id === picked.reference_instance_id);
                  const zeroBlocked = (!picked?.can_mark_duplicate && !item.manual_zero_allowed) || limitReached || refUsed;
                  const selectNew = () => patchDecision(item.box_id, {decision:'new',reference_instance_id:null,note:'Người dùng đã kiểm tra và xác nhận kiện mới.'});
                  const selectDuplicate = async () => {
                    const ref = picked?.can_mark_duplicate ? picked.reference_instance_id : null;
                    if (!ref && !await ask('Xác nhận đây là kiện đã được tính trong phiên? Kiện này sẽ không cộng số lượng và không liên kết với một kiện cụ thể.')) return;
                    patchDecision(item.box_id, {decision:'duplicate',reference_instance_id:ref,note:ref?'Người dùng xác nhận cùng kiện đối chiếu.':'Người dùng xác nhận trùng thủ công, không có liên kết kiện cụ thể.'});
                  };
                  return <div className="duplicate-item" key={item.box_id}>
                    <div className="duplicate-item-heading">
                      <strong>Kiện {index + 1} · ID {item.marker_id}</strong>
                      <span className={`pill ${state !== 'new' ? 'warn' : ''}`}>
                        {choice.decision === 'duplicate' ? 'Cùng kiện · +0' : choice.decision === 'new' ? 'Hàng mới · +1' : failure ? 'Lỗi đối chiếu' : 'Nghi trùng'}
                      </span>
                    </div>
                    {state === 'new' ? <p className="hint">Tự động tính +1 khi ghi vào phiên.</p> : failure ? <p className="alert">Không đọc đủ lịch sử hoặc xảy ra lỗi xử lý ảnh. Kiểm tra trùng lại trước khi ghi.</p> : <>
                      {picked?.weak_evidence && <p className="hint">{item.decision_reason || 'Độ tương đồng thấp, cần xác nhận.'}</p>}
                      {(picked?.quality?.new?.weak_crop_fallback || picked?.quality?.recorded?.weak_crop_fallback) && <p className="hint">Sau khi che mã và loại phần bị khuất, một ảnh không còn bề mặt để so sánh. Hãy kiểm tra ảnh gốc trước khi xác nhận.</p>}
                      {picked?.ambiguous_reference && <p className="hint">Nhiều kiện có ngoại quan gần giống. Chỉ hiển thị ảnh tương đồng nhất.</p>}
                      <div className="duplicate-evidence-grid">
                        <BoxEvidence label="Ảnh mới" url={duplicateCheck.image_url} bounds={item.bounds} excluded={picked?.occlusion?.new?.excluded_bounds || item.occlusion?.excluded_bounds || []} width={duplicateCheck.image_width} height={duplicateCheck.image_height} />
                        {picked && <BoxEvidence label="Ảnh đối chiếu" url={picked.reference_image_url} bounds={picked.reference_bounds} excluded={picked.occlusion?.recorded?.excluded_bounds || []} width={picked.reference_width} height={picked.reference_height} />}
                      </div>
                      {!picked?.can_mark_duplicate && !item.manual_zero_allowed && <p className="hint">Chưa có kiện đã ghi phù hợp để xác nhận trùng. Ghi ảnh trước hoặc kiểm tra lại.</p>}
                      {(limitReached || refUsed) && <p className="hint">Giới hạn kiện trùng đã đạt hoặc ảnh đối chiếu đã được dùng cho kiện khác trong ảnh này. Kiểm tra lại các vùng và quyết định.</p>}
                      <div className="actions" role="group" aria-label={`Xử lý kiện ${index + 1}`}>
                        <button type="button" className={choice.decision === 'new' ? '' : 'secondary'} aria-pressed={choice.decision === 'new'} disabled={editLocked} onClick={selectNew}>Hàng mới · +1</button>
                        <button type="button" className={choice.decision === 'duplicate' ? '' : 'secondary'} aria-pressed={choice.decision === 'duplicate'} disabled={editLocked || (!alreadyDuplicate && zeroBlocked)} onClick={selectDuplicate}>Cùng kiện · +0</button>
                      </div>
                    </>}
                  </div>;
                })}
                <p className="hint comparison-total" role="status">Toàn ảnh: thêm {duplicateCheck.results.filter((item) => boxDecisions[item.box_id]?.decision === 'new').length} kiện · Trùng {duplicateCheck.results.filter((item) => boxDecisions[item.box_id]?.decision === 'duplicate').length} kiện</p>
              </div>);
}
