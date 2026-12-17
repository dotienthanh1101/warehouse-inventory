import DuplicateReview from '../review/DuplicateReview.jsx';
import {AUTO_NOTE, cleanNote, sceneReviewReason, previewPath} from '../review/reviewModel.js';
import Icon from '../../shared/ui/Icon.jsx';
import PageControls from '../../shared/ui/PageControls.jsx';
import {panel, row, input, warning} from './inventoryStyles.js';

export default function ReviewPanel({
  ask, activeTab, setActiveTab, focusImage, setFocusImage, setError, busy,
  newBoxesAccepted, setNewBoxesAccepted, duplicateCheck, boxDecisions,
  returnReviewId, confirmationUncertain, day, catalog, sessionData,
  sessionWritable, clearReview, openReferenceReview, saveLocal, saveBackend,
  checkDuplicates, patchDecision, confirmInventory, original, pending, autoCount,
  manualCount, checkCurrent, decisionsComplete, canConfirm, recordReason,
  filteredBoxes, currentBoxPage, visibleBoxes, selectionOutsideList,
  showSelectedBox, reviewActionsRef, totals, reviewState,
}) {
  const {
    boxQuery, setBoxQuery, boxFilter, setBoxFilter, setBoxPage, review, editor,
    selectedId, setSelectedId, mode, setMode, drag, setDrag, showMasks,
    setShowMasks, imageReady, setImageReady, imageVersion, unsynced, svgRef,
    recorded, boundMismatch, editLocked, selected, boxPageSize, changeEditor,
    patchBox, assignMarker, acceptClearRegions, restoreSceneRegion, deleteBox,
    point, pointerDown, pointerUp, boxIssue, markReviewed,
  } = reviewState;
  return (
          <div id="panel-review" className="tab-panel" role="tabpanel" aria-labelledby="nav-review" hidden={activeTab !== 'review'}>
            <div className="tab-intro"><div><h1>Kiểm tra ảnh</h1><p>Chỉ cần xử lý các kiện có cảnh báo.</p></div>
            <button className="secondary" onClick={() => setActiveTab('camera')}><Icon name="camera" size={17}/>Về camera</button></div>
            <div className="review-contextbar" aria-label="Tóm tắt ảnh kiểm kê">
              <strong>{sessionData?.name || 'Chưa chọn phiên'}</strong>
              <span>{day?.business_date || 'Chưa chọn ngày'}</span>
              <span className={'review-state '+(sessionWritable?'':'is-closed')}>{sessionWritable?'Đang mở':sessionData?.finalized?'Đã chốt':'Chưa sẵn sàng'}</span>
              {editor && <><i className="review-context-divider"/><span>{editor.boxes.length} kiện phát hiện</span><span>{autoCount+manualCount} đã rõ</span>{pending>0&&<span className="review-context-warning">{pending} cần kiểm tra</span>}</>}
            </div>
            <div className={`review-tab-grid ${focusImage ? 'image-expanded' : ''}`}>
              <section className="card image-card">
              <div className="card-heading"><h2>Ảnh vừa chụp</h2><button className="secondary compact" onClick={() => setFocusImage((v) => !v)}>{focusImage ? 'Hiện danh sách' : 'Phóng rộng ảnh'}</button></div>
              {review && editor ? <>
                <div className="editor-toolbar" role="group" aria-label="Công cụ chỉnh ảnh">
                  <button aria-pressed={mode === 'select'} disabled={editLocked} onClick={() => { setDrag(null); setMode('select'); }}>Chọn</button>
                  <button aria-pressed={mode === 'add'} disabled={editLocked || !imageReady} onClick={() => { setDrag(null); setMode('add'); }}>Thêm kiện</button>
                  <button aria-pressed={mode === 'redraw'} disabled={editLocked || !imageReady || !selected} onClick={() => { setDrag(null); setMode('redraw'); }}>Vẽ lại</button>
                  <button aria-pressed={mode === 'exclude'} disabled={editLocked || !imageReady} onClick={() => { setDrag(null); setMode('exclude'); setShowMasks(false); }}>Che nhãn</button>
                  <button className="danger-outline" disabled={editLocked || !selected} onClick={deleteBox}>Xóa kiện</button>
                </div>
                <p className="hint">{mode === 'select' ? 'Chọn vùng trên ảnh hoặc chọn kiện ở danh sách bên cạnh.' : mode === 'exclude' ? 'Kéo bao cả nhãn mã và viền trắng. Không thay đổi số đơn vị hàng.' : 'Kéo chuột bao trọn một đơn vị hàng rồi thả.'}</p>
                <div className="review-media">          <svg ref={svgRef} viewBox={`0 0 ${review.width} ${review.height}`}
                style={{ width: '100%', display: 'block', background: '#eee',
                  touchAction: 'none', cursor: mode === 'select' ? 'default' : 'crosshair' }}
                onPointerDown={pointerDown}
                onPointerMove={(e) => {
                  if (drag && !editLocked) {
                    const p = point(e);
                    if (p) setDrag((current) => current && ({ ...current, end: p }));
                  }
                }}
                onPointerUp={pointerUp} onPointerCancel={() => setDrag(null)}>
                <image key={`${review.review_id}-${imageVersion}`} href={review.image_url}
                  width={review.width} height={review.height}
                  onLoad={() => setImageReady(true)}
                  onError={() => { setImageReady(false); setError('Không tải được ảnh.'); }} />
                {editor.boxes.map((box, index) => {
                  const [x1, y1, x2, y2] = box.bounds;
                  const outline = previewPath(review.analysis, box);
                  const color = !box.reviewed ? '#e5a01a' : '#2165dc';
                  const markerLabel = box.marker_id === '' || box.marker_id == null ? '?' : box.marker_id;
                  const caption = `${String(index+1).padStart(2, '0')} · ID ${markerLabel}`;
                  const labelY = Math.max(0, y1 - 37);
                  return (
                    <g key={box.box_id} role="button" tabIndex={busy ? -1 : 0} aria-label={`Chọn kiện ${index+1}`} aria-pressed={box.box_id === selectedId}
                      onKeyDown={(e) => { if ((e.key === 'Enter' || e.key === ' ') && mode === 'select' && !busy) { e.preventDefault(); setSelectedId(box.box_id); } }}
                      onClick={() => {
                      if (mode === 'select' && !busy) setSelectedId(box.box_id);
                    }}>
                      <rect className="unit-outline" x={x1} y={y1} width={x2 - x1} height={y2 - y1}
                        fill={box.box_id === selectedId ? '#168cff22' : 'transparent'}
                        stroke={color} strokeWidth={box.box_id === selectedId ? 7 : 3}
                        strokeDasharray={outline ? '12 8' : undefined} />
                      {outline && <path d={outline} stroke={color} strokeWidth={4}
                        pointerEvents="none" fill="none" />}
                      <rect x={x1} y={labelY} width={Math.max(130,caption.length*13+18)} height={32} rx={4} fill={color} pointerEvents="none"/>
                      <text x={x1+8} y={labelY+24} fill="#fff" fontSize={22} fontWeight={500} pointerEvents="none">{caption}</text>
                    </g>
                  );
                })}
                {review.analysis.markers.map((m) => (
                  <polygon key={m.detection_id}
                    points={m.corners.map((p) => p.join(',')).join(' ')}
                    fill="none" stroke="#e000d5" strokeWidth={3} pointerEvents="none" />
                ))}
                {showMasks && (editor.excluded_regions || []).map((region, index) => {
                  const [x1, y1, x2, y2] = region.bounds;
                  return <g key={region.region_id} pointerEvents="none">
                    <rect x={x1} y={y1} width={x2 - x1} height={y2 - y1}
                      fill="#000" fillOpacity={0.8} stroke="#c026d3" strokeWidth={3} />
                    <text x={x1 + 5} y={y1 + 23} fill="#fff" fontSize={20}>Che {index + 1}</text>
                  </g>;
                })}
                {drag && <rect
                  x={Math.min(drag.start[0], drag.end[0])}
                  y={Math.min(drag.start[1], drag.end[1])}
                  width={Math.abs(drag.start[0] - drag.end[0])}
                  height={Math.abs(drag.start[1] - drag.end[1])}
                  fill="#168cff22" stroke="#168cff" strokeWidth={4} pointerEvents="none" />}
              </svg>
    </div>
                <div className="image-legend"><span className="good-text">● Đã rõ mã</span><span className="manual-text">● Đã kiểm tra</span><span className="warn-text">● Cần kiểm tra</span><span>● Khung tím: mã đọc được</span></div>
                {editor.boxes.some(box => previewPath(review.analysis, box)) &&
                  <p className="hint">Đường viền đa giác chỉ để tham khảo. Khung nét đứt là vùng dùng để đối chiếu.</p>}
                {!!review.analysis.scene_review?.length && <details open={review.analysis.scene_review.some(r => !editor.boxes.some(b => b.box_id === r.region_id) && !(editor.dismissed_scene_regions || []).includes(r.region_id)) || undefined}>
                  <summary>Khung nghi vấn ({review.analysis.scene_review.length})</summary>
                  <p className="hint">Chỉ thêm khung nếu đó là kiện cần kiểm kê. Khi lưu hiệu chỉnh, các khung chưa thêm sẽ tự được bỏ qua.</p>
                  {review.analysis.scene_review.map((region, index) => {
                    const included = editor.boxes.some((box) => box.box_id === region.region_id);
                    const dismissed = (editor.dismissed_scene_regions || []).includes(region.region_id);
                    return <div className="actions" key={region.region_id}>
                      <span>Khung {index + 1}: {sceneReviewReason(region.reason) || 'Cần xác minh'}</span>
                      <button type="button" className="secondary compact"
                        disabled={included || editLocked || !imageReady || editor.boxes.length >= 500}
                        onClick={() => restoreSceneRegion(region)}>
                        {included ? 'Đã thêm vào danh sách' : 'Thêm để kiểm tra'}
                      </button>
                      {!included && dismissed && <span className="hint">Đã bỏ qua khi lưu</span>}
                    </div>;
                  })}
                </details>}
                <details><summary>Vùng che nhãn ({(editor.excluded_regions || []).length})</summary>
                  <label className="check"><input type="checkbox" checked={showMasks} onChange={(e) => setShowMasks(e.target.checked)} />Hiện vùng che bổ sung</label>
                  <p className="hint">Chỉ che thêm nhãn còn thiếu. Lưu chỉnh sửa để lưu vùng che.</p>          {(editor.excluded_regions || []).map((region, index) => (
                <div key={region.region_id} style={row}>
                  <span>Vùng che {index + 1}: </span>
                  <button disabled={editLocked} onClick={() => changeEditor((current) => ({
                    ...current,
                    excluded_regions: (current.excluded_regions || []).filter(
                      (item) => item.region_id !== region.region_id
                    ),
                  }))}>Xóa vùng che {index + 1}</button>
                </div>
              ))}

                </details>
                <details><summary>Chi tiết ảnh & thao tác bổ sung</summary>
                  <p className="technical">Bản nháp: {review.review_id} · Phiên bản {review.revision}</p>
                  <p>Mỗi lần chụp lấy một ảnh để kiểm tra.</p>
                  <div className="actions"><button className="secondary" disabled={busy} onClick={saveLocal}>Lưu dự phòng</button>
                    <button className="secondary" disabled={editLocked} onClick={acceptClearRegions}>Áp dụng AI cho bản cũ</button>
                    <button className="danger-outline" disabled={busy} onClick={async () => { if (await ask('Đóng bản nháp? Thay đổi chưa lưu sẽ mất; dữ liệu đã lưu vẫn giữ.')) clearReview(); }}>Đóng bản nháp</button></div>
                            <details style={{ marginTop: 20 }}>
                <summary>Cảnh báo AI ban đầu và ảnh tham khảo</summary>
                {review.analysis.warnings.map((text, i) => <p key={i}>{text}</p>)}
                <p>Cảnh báo gốc được giữ để đối chiếu, không phải số vùng còn chờ kiểm tra.</p>
                {review.evidence_images.map((frame) => (
                  <a key={frame.frame_index} href={frame.image_url} target="_blank"
                    rel="noreferrer" style={{ marginRight: 18 }}>
                    Khung {frame.frame_index + 1}
                  </a>
                ))}
              </details>
                </details>
              </> : <div className="empty-state"><strong>Ảnh chụp sẽ hiển thị tại đây</strong><p>Chụp & phân tích hoặc mở bản nháp đã lưu.</p></div>}
            </section>
              <section id="boxes" className="card">
            <div className="card-heading"><h2>Danh sách kiện</h2>{editor && <small>{editor.boxes.length} kiện</small>}</div>
            {review && editor ? <>
              <div className="inspector-scroll">
              {(!sessionWritable || boundMismatch) && !recorded && <p className="alert">Chọn đúng phiên đang mở để sửa và ghi nhận bản nháp.</p>}
              {confirmationUncertain && <p className="alert">Chưa rõ trạng thái ghi. Mở bản nháp đã lưu → Tải bản nháp để kiểm tra.</p>}
              <div className="box-edit-grid">
                <div>
                  <div className="box-list-tools">
                    <label className="box-search"><span className="sr-only">Tìm kiện hàng</span><Icon name="search" size={17}/><input type="search" value={boxQuery} onChange={e=>{setBoxQuery(e.target.value);setBoxPage(0);}} placeholder="Tên hàng, mã SP, ID hoặc số kiện"/></label>
                    <label><span className="sr-only">Lọc trạng thái kiện</span><select value={boxFilter} onChange={e=>{setBoxFilter(e.target.value);setBoxPage(0);}}><option value="all">Tất cả</option><option value="pending">Cần kiểm tra</option><option value="reviewed">Đã kiểm tra</option></select></label>
                  </div>
                  <div className="box-list-result"><span role="status">{filteredBoxes.length?`${currentBoxPage*boxPageSize+1}–${Math.min((currentBoxPage+1)*boxPageSize,filteredBoxes.length)}`:'0'}/{filteredBoxes.length} kiện khớp · Tổng {editor.boxes.length}</span>{(boxQuery || boxFilter!=='all')&&<button type="button" className="text-button" onClick={()=>{setBoxQuery('');setBoxFilter('all');setBoxPage(0);}}>Bỏ lọc</button>}</div>
                  <div className="box-list">{visibleBoxes.map(({box, index}) => <button key={box.box_id} className={`box-item ${box.box_id === selectedId ? 'selected' : ''}`} data-reviewed={box.reviewed} disabled={busy} onClick={() => { setSelectedId(box.box_id); setMode('select'); }} aria-pressed={box.box_id === selectedId}>
                    <span className="unit-thumbnail" aria-hidden="true"><svg viewBox={`${box.bounds[0]} ${box.bounds[1]} ${box.bounds[2]-box.bounds[0]} ${box.bounds[3]-box.bounds[1]}`}><image href={review.image_url} width={review.width} height={review.height}/></svg></span>
                    <span className="unit-item-text"><strong>Kiện {String(index+1).padStart(2,'0')}</strong><small>{catalog.find((p) => String(p.marker_id) === String(box.marker_id))?.product_name || 'Chưa xác định'} · ID {box.marker_id === '' || box.marker_id == null ? '?' : box.marker_id}</small></span>
                    {box.reviewed ? <span className="unit-ready" title={box.note === AUTO_NOTE ? 'Đề xuất rõ ràng' : 'Đã kiểm tra'}><Icon name="check"/><span className="sr-only">{box.note === AUTO_NOTE ? 'Đề xuất rõ ràng' : 'Đã kiểm tra'}</span></span> : <span className="unit-pending" title="Cần kiểm tra">›<span className="sr-only">Cần kiểm tra</span></span>}
                  </button>)}</div>{!visibleBoxes.length && <p className="hint">{
                    !editor.boxes.length && review.analysis.empty_background_detected
                      ? 'Không phát hiện kiện trong ảnh.'
                      : 'Không tìm thấy kiện phù hợp. Thử đổi từ khóa hoặc bỏ bộ lọc.'
                  }</p>}
                  <PageControls label="kiện trong ảnh" total={filteredBoxes.length} page={currentBoxPage} onChange={setBoxPage} showRange={false}/>
                  {selectionOutsideList&&<div className="selection-notice"><Icon name="info" size={16}/><span>Kiện đang chọn nằm ngoài danh sách hiển thị.</span><button type="button" className="text-button" onClick={showSelectedBox}>Hiện kiện đang chọn</button></div>}
                </div><div className="selected-box" key={selectedId}>          {selected && <div style={{ ...panel, background: '#f5f8fc' }}>
                <h3>Thông tin kiện {String(editor.boxes.findIndex((b) => b.box_id === selectedId)+1).padStart(2,'0')}</h3>
                {!selected.reviewed && original?.warnings.map((text, i) => (
                  <p key={i} className="unit-warning">{text}</p>
                ))}
                <label className="unit-product-field">Loại hàng
                  <select aria-label="Loại hàng" value={selected.marker_id} disabled={editLocked} onChange={(e) => patchBox(selectedId, {marker_id:e.target.value})}>
                    <option value="">Chọn loại hàng</option>
                    {selected.marker_id !== '' && !catalog.some((p) => String(p.marker_id) === String(selected.marker_id)) && <option value={selected.marker_id}>ID {selected.marker_id} · Chưa có trong danh mục</option>}
                    {catalog.filter((p) => p.is_active !== false || String(p.marker_id) === String(selected.marker_id)).map((p) => <option key={p.marker_id} value={p.marker_id}>{p.product_name} · ID {p.marker_id}</option>)}
                  </select>
                </label>
                <label className="check reviewed-control"><input type="checkbox" checked={Boolean(selected.reviewed)} disabled={editLocked} onChange={(e) => e.target.checked ? markReviewed() : patchBox(selectedId, {})}/>Đã kiểm tra kiện này</label>
                <details className="review-notes"><summary>Ghi chú hiệu chỉnh</summary>
                  <textarea aria-label="Ghi chú / căn cứ hiệu chỉnh" style={{ ...input, display: 'block', width: '100%' }}
                    value={cleanNote(selected.note)} disabled={editLocked}
                    onChange={(e) => patchBox(selectedId, { note: e.target.value })} />
                </details>
                {selected.marker_id !== '' && boxIssue(selected) && <p style={warning}>{boxIssue(selected)}</p>}
              </div>}

                  {!selected && <p className="hint">Chọn một đơn vị hàng để xem hoặc chỉnh mã.</p>}
                  <details>          <summary>Gán mã vào đơn vị hàng</summary>
              <p>Khung tím là marker đọc được. Đổi cách gán sẽ yêu cầu kiểm tra lại vùng bị ảnh hưởng.</p>
              {review.analysis.markers.map((m) => (
                <div key={m.detection_id} style={row}>
                  <span>{m.detection_id} · ID {m.marker_id}</span>
                  <select style={input} disabled={editLocked}
                    value={editor.assignments[m.detection_id] || ''}
                    onChange={(e) => assignMarker(m, e.target.value)}>
                    <option value="">Không gán / bỏ qua</option>
                    {editor.boxes.map((box, index) => (
                      <option key={box.box_id} value={box.box_id}>Đơn vị hàng {index + 1}</option>
                    ))}
                  </select>
                </div>
              ))}
    </details>
                </div>
              </div>
              <div className="record-bar">
                {returnReviewId && returnReviewId !== review.review_id && <div className="actions"><button className="secondary" disabled={busy} onClick={() => openReferenceReview(returnReviewId, true)}>Quay lại ảnh vừa chụp</button></div>}
                <div className="counts-inline">{Object.entries(totals).map(([id, count]) => <span key={id}><strong>{catalog.find((p) => String(p.marker_id) === id)?.product_name || `ID ${id}`}</strong>: {count} đơn vị hàng</span>)}</div>
                {recorded ? <p className="alert success">Đã ghi {review.receipt?.box_count ?? editor.boxes.length} đơn vị hàng mới; {review.receipt?.duplicate_box_count ?? 0} đơn vị hàng trùng. Bản nháp khóa sửa.</p> : <>
                  <p className="hint">Lưu chỉnh sửa, kiểm tra trùng rồi ghi vào phiên.</p>
                  {checkCurrent && <DuplicateReview ask={ask} duplicateCheck={duplicateCheck} boxes={editor.boxes} selectedId={selectedId} setSelectedId={setSelectedId} busy={busy} editLocked={editLocked} boxDecisions={boxDecisions} patchDecision={patchDecision} />}

                </>}
              </div>
              </div>
            </> : <p className="hint">Danh sách kiện sẽ xuất hiện sau khi phân tích ảnh.</p>}
          </section>
            </div>
            {review && editor && <section ref={reviewActionsRef} className="review-primary-actions" aria-label="Thao tác ảnh kiểm kê">
              <div className="review-action-status">
                {!recorded && <span className="review-save-state" role="status">{unsynced ? 'Có thay đổi chưa lưu' : review.human_review ? 'Đã lưu chỉnh sửa' : 'Chưa lưu chỉnh sửa'}</span>}
                <p className="hint">{recorded ? 'Đã ghi vào phiên. Bản nháp khóa sửa.' : recordReason || 'Sẵn sàng ghi vào phiên.'}</p>
              </div>
              {!recorded && <div className="actions review-action-buttons">
                <div className="review-preparation-actions" role="group" aria-label="Lưu và kiểm tra ảnh">
                  <button className="secondary" disabled={editLocked} onClick={saveBackend}><Icon name="save" size={17}/>Lưu hiệu chỉnh</button>
                  <button className="secondary" disabled={editLocked || unsynced || !review.human_review || pending > 0} onClick={checkDuplicates}><Icon name="compare" size={17}/>Kiểm tra trùng</button>
                </div>
                <div className="review-record-actions" role="group" aria-label="Xác nhận và ghi số lượng">
                  <label className="check review-count-confirmation"><input type="checkbox" checked={newBoxesAccepted} disabled={editLocked || !decisionsComplete} onChange={(e) => setNewBoxesAccepted(e.target.checked)} />Xác nhận cách tính số lượng.</label>
                  <button disabled={!canConfirm} onClick={confirmInventory}><Icon name="check" size={17}/>Ghi vào phiên</button>
                </div>
              </div>}
            </section>}
          </div>
  );
}
