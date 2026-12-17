import CameraPanel from './CameraPanel.jsx';
import ReviewPanel from './ReviewPanel.jsx';
import SessionPanel from './SessionPanel.jsx';
import DayReportPanel from './DayReportPanel.jsx';
import useConfirmation from '../../shared/ui/useConfirmation.jsx';
import {useReviewEditor} from '../review/useReviewEditor.js';
import {useDaySession} from './useDaySession.js';
import {useCameraStatus} from '../camera/CameraPreview.jsx';
import api from '../../shared/api/inventoryClient.js';
import {AUTO_NOTE, validId, editorFromReview} from '../review/reviewModel.js';
import {useEffect, useMemo, useRef, useState} from 'react';
import CatalogPanel from '../catalog/CatalogPanel.jsx';
import ImageTaskPanel from '../tasks/ImageTaskPanel.jsx';
import WarehouseDashboard from '../dashboard/WarehouseDashboard.jsx';
import {useSessionInsights} from '../sessions/sessionInsightsClient.js';
import {filterReviewBoxes, sessionPresentation, sessionCreationState} from '../../shared/workspaceUi.js';
import TransientNotice from '../../shared/ui/TransientNotice.jsx';
import {useImageTaskQueue} from '../tasks/imageTaskClient.js';

export default function App({ storageNamespace, activeSection, onSectionChange, profile, storageStatus, onWorkspaceContext }) {
  const [ask, confirmation] = useConfirmation();
  const STORAGE_KEY = `warehouse-review-editor-v1:${storageNamespace}`;
  const [localTab, setLocalTab] = useState('dashboard');
  const activeTab = activeSection ?? localTab;
  const setActiveTab = onSectionChange || setLocalTab;
  const [focusImage, setFocusImage] = useState(false);
  const [address, setAddress] = useState('');
  const [cameraAuth, setCameraAuth] = useState(false);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [camera, setCamera] = useState(null);
  const [serverError, setServerError] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [operationBusy, setBusy] = useState(false);
  const {imageTask, taskNoticeHidden, hideTaskNotice, taskStatusError, busy,
    queueImageWork, followImageWork, showTask} = useImageTaskQueue(
      storageNamespace, operationBusy, activeSection, setError
    );
  const [previewKey, setPreviewKey] = useState(0);

  const [newBoxesAccepted, setNewBoxesAccepted] = useState(false);
  const [duplicateCheck, setDuplicateCheck] = useState(null);
  const [boxDecisions, setBoxDecisions] = useState({});
  const [returnReviewId, setReturnReviewId] = useState('');
  const [confirmationUncertain, setConfirmationUncertain] = useState(false);

  const busyRef = useRef(false);
  const configBusy = useRef(false);
  const cameraOperation = useRef(0);
  const dayState = useDaySession({
    storageNamespace, setNewBoxesAccepted, setDuplicateCheck, setBoxDecisions,
  });
  const {
    days, dayId, day, setDay, dayReport, setDayReport, today, catalog, setCatalog,
    openingCounts, dayReady, setDayReady, coverageAccepted, emptyAccepted,
    dayCloseAccepted, setDayCloseAccepted, sessions, sessionId, setSessionId,
    sessionName, setSessionName, sessionData, setSessionData, sessionError,
    setSessionError, fetchSession, loadDay, loadDays,
  } = dayState;

  const creationState = sessionCreationState(day, dayReady, today, sessions);
  const dayWritable = dayReady && day?.day_id === dayId && day.status === 'open';
  const sessionWritable = Boolean(dayWritable && sessionData?.session_id === sessionId
    && sessionData.day_id === dayId && sessionData.status === 'open' && sessionData.day_status === 'open');

  const reviewState = useReviewEditor({
    ask,
    busy, confirmationUncertain, sessionWritable, sessionId, setNewBoxesAccepted,
    setDuplicateCheck, setBoxDecisions, setNotice, setError,
  });
  const {
    boxQuery, setBoxQuery, boxFilter, setBoxFilter, boxPage, setBoxPage, review,
    setReview, editor, setEditor, reviewId, setReviewId, selectedId, setSelectedId,
    setMode, setDrag, setShowMasks, setImageReady, setImageVersion, unsynced,
    setUnsynced, unprotectedRef, recorded, boundMismatch, editLocked, selected,
    boxPageSize, boxIssue,
  } = reviewState;

  function acceptComparison(report){
    setDuplicateCheck(report);
    setNewBoxesAccepted(false);
    setSelectedId(current => report.results.some(item => item.box_id === current) ? current : report.results[0]?.box_id || '');
    setBoxDecisions(Object.fromEntries(report.results.map(item=>[item.box_id,{
      decision:item.default_decision==='new'&&!item.requires_human_decision?'new':'',
      reference_instance_id:null,note:'',
    }])));
    setNotice(report.results.some(r=>r.requires_human_decision)
      ?'Đã tự chọn kiện mới khi đủ điều kiện. Chỉ xử lý các kiện cần kiểm tra.'
      :'Đã tự chọn hàng mới. Bấm Ghi vào phiên để lưu số lượng.');
  }

  async function followCurrentTask(){
    if(!imageTask||(unsynced && !await mayReplace()))return;
    run(async()=>{
      const result=await followImageWork(imageTask);
      if(imageTask.kind==='capture'){
        const fresh=await api(`/api/reviews/${result.review_id}`);
        installReview(fresh);await followReviewSession(fresh);
      }else{
        const fresh=await api(`/api/reviews/${result.review_id}`);
        if(fresh.inventory_recorded||fresh.revision!==result.review_revision)throw new Error('Bản nháp đã đổi hoặc đã ghi. Hãy kiểm tra trùng lại.');
        installReview(fresh);await followReviewSession({...fresh,session_id:result.session_id});
        acceptComparison(result);setActiveTab('review');
      }
    });
  }

  useCameraStatus(activeTab, cameraOperation, configBusy, setCamera, setServerError);

  async function run(task) {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await task();
    } catch (err) {
      setError(err.message || 'Thao tác thất bại.');
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  function clearReview() {
    setReview(null); setEditor(null); setReviewId(''); setSelectedId('');
    setUnsynced(false); setConfirmationUncertain(false); setNewBoxesAccepted(false);
    setDuplicateCheck(null); setBoxDecisions({});
    setDrag(null); setMode('select'); unprotectedRef.current = false;
  }

  useEffect(() => { run(() => loadDays()); }, []);

  function refreshSessions() {
    run(() => loadDays(dayId, sessionId));
  }

  async function selectDay(id) {
    if (id === dayId || (unsynced && !await mayReplace())) return;
    clearReview(); run(() => loadDay(id));
  }

  async function selectSession(id) {
    if (id === sessionId || (unsynced && !await mayReplace())) return;
    clearReview(); run(() => fetchSession(id, true));
  }

  async function createDay() {
    if (unsynced && !await mayReplace()) return;
    run(async () => {
      const body = { opening_items: null };
      if (!days.length) {
        body.opening_items = catalog.map((p) => {
          const raw = String(openingCounts[p.marker_id] ?? '');
          const quantity = Number(raw);
          if (!/^\d+$/.test(raw) || !Number.isSafeInteger(quantity)) throw new Error('Tồn đầu phải là số nguyên không âm.');
          return { marker_id: p.marker_id, quantity };
        });
        if (!body.opening_items.length) throw new Error('Chưa có danh mục loại hàng.');
      }
      if (!await ask(days.length
        ? 'Mở ngày hôm nay và kế thừa tồn của ngày đã chốt gần nhất?'
        : 'Xác nhận danh sách tồn đầu? Sau khi tạo, danh sách này là mốc kiểm kê.')) return;
      let created;
      try { created = await api('/api/inventory/days', body); }
      catch (err) { setDayReady(false); throw new Error(`${err.message} Bấm Làm mới để kiểm tra trước khi thử lại.`); }
      clearReview(); await loadDays(created.day_id);
      setNotice('Đã mở ngày kiểm kê. Có thể tạo phiên đầu tiên.');
    });
  }

  async function createSession(event) {
    event.preventDefault();
    if (unsynced && !await mayReplace()) return;
    run(async () => {
      if (!creationState.canCreate) throw new Error(creationState.message);
      let created;
      try {
        created = await api(`/api/inventory/days/${dayId}/sessions`, { name: sessionName.trim() });
      } catch (err) { setDayReady(false); throw new Error(`${err.message} Hãy làm mới ngày / phiên.`); }
      clearReview(); setSessionName('');
      await loadDays(dayId, created.session_id);
      setActiveTab('camera');
      setNotice('Đã tạo phiên. Kiểm kê lại toàn bộ tồn kho cho phiên này.');
    });
  }

  async function closeSession() {
    if (!sessionWritable || !coverageAccepted || (sessionData.total_boxes === 0 && !emptyAccepted)) return;
    if (review && !recorded) return setError('Còn bản nháp chưa ghi nhận. Ghi nhận hoặc đóng bản nháp đang xem trước khi chốt phiên.');
    if (!await ask(`Chốt tồn ${sessionData.total_boxes} đơn vị hàng? Các loại chưa ghi nhận sẽ được chốt bằng 0. Phiên sẽ khóa ghi thêm.`)) return;
    run(async () => {
      let result;
      try {
        result = await api(`/api/inventory/sessions/${sessionId}/finalize`, {
          confirm_full_coverage: true, expected_receipt_count: sessionData.receipt_count,
          confirm_empty: emptyAccepted,
        });
      } catch (err) { setDayReady(false); throw new Error(`${err.message} Hãy làm mới ngày / phiên để kiểm tra trạng thái.`); }
      await loadDays(dayId, sessionId);
      setNotice(result.already_finalized ? 'Phiên đã được chốt trước đó.' : 'Đã chốt phiên và lưu số tồn.');
    });
  }

  function previewDayReport() {
    run(async () => {
      setDayReport(null); setDayCloseAccepted(false);
      const result = await api(`/api/inventory/days/${dayId}/report`);
      setDayReport(result);
      if (result.status === 'closed') setDay((current) => ({ ...current, status: 'closed' }));
    });
  }

  async function closeDay() {
    if (!dayWritable || !dayReport || !dayCloseAccepted) return;
    if (review && !recorded) return setError('Còn bản nháp chưa ghi nhận. Xử lý hoặc đóng bản nháp đang xem trước.');
    if (!await ask(`Chốt ngày ${day.business_date}? Sau khi chốt không được tạo thêm phiên hoặc sửa số lượng ngày này.`)) return;
    run(async () => {
      let result;
      try {
        result = await api(`/api/inventory/days/${dayId}/finalize`, {
          confirm_close: true, expected_session_count: dayReport.session_count,
        });
      } catch (err) { setDayReady(false); setDayReport(null); throw new Error(`${err.message} Hãy làm mới ngày / phiên trước khi thử lại.`); }
      await loadDays(dayId, sessionId);
      setDayReport(result); setNotice('Đã chốt cuối ngày. Báo cáo được lưu cố định.');
    });
  }

  function mayReplace() {
    return ask(
      'Có dữ liệu chưa lưu về backend. Tiếp tục sẽ thay phần đang hiển thị. '
      + 'Bạn nên lưu dự phòng trước.'
    );
  }

  function installReview(data, savedEditor = null) {
    if (!data.analysis || !data.image_url) {
      throw new Error('Bản nháp không hợp lệ.');
    }

    const next = data.inventory_recorded
      ? editorFromReview(data)
      : savedEditor || editorFromReview(data);

    const generatedAuto = !data.human_review
      && next.boxes.some((b) => b.note === AUTO_NOTE && b.reviewed);

    setActiveTab('review');
    setReview(data);
    setReviewId(data.review_id);
    setEditor({ ...next, excluded_regions: next.excluded_regions || [] });
    setShowMasks(true);
    setSelectedId(
      next.boxes.find((b) => !b.reviewed)?.box_id
      || next.boxes[0]?.box_id || ''
    );
    setMode('select');
    setDrag(null);
    setImageReady(false);
    setImageVersion((n) => n + 1);
    setUnsynced(!data.inventory_recorded && (
      Boolean(savedEditor) || generatedAuto
    ));
    setNewBoxesAccepted(false);
    setDuplicateCheck(null); setBoxDecisions({});
    setConfirmationUncertain(false);
    unprotectedRef.current = false;
  }

  async function followReviewSession(data) {
    const id = data.receipt?.session_id || data.session_id;
    if (!id) return;
    try {
      const reconciliation = await api(`/api/inventory/sessions/${id}/reconciliation`);
      await loadDays(reconciliation.day_id, id);
    } catch (err) {
      setSessionId(id); setSessionData(null); setSessionError(err.message);
      setNotice('Bản nháp đã tải, nhưng phiên không thuộc luồng kiểm kê theo ngày hoặc chưa đọc được trạng thái.');
    }
  }

  function connect(shouldConnect) {
    run(async () => {
      configBusy.current = true;
      cameraOperation.current += 1;
      setCamera(null);
      try {
        const data = shouldConnect
          ? await api('/api/camera/connect', { address, ...(cameraAuth ? { username, password } : {}) })
          : await api('/api/camera/disconnect', undefined, 'POST');
        setCamera(data);
        setServerError('');
        setPreviewKey((n) => n + 1);
      } finally {
        cameraOperation.current += 1;
        configBusy.current = false;
      }
    });
  }

  async function capture() {
    if (!sessionWritable) return setError('Cần chọn phiên đang mở thuộc ngày đang mở.');
    if (unsynced && !await mayReplace()) return;
    run(async () => {
      const result=await queueImageWork('capture', { session_id: sessionId });
      installReview(await api(`/api/reviews/${result.review_id}`));
      setNotice('Vùng rõ ràng được tự chấp nhận. Kiểm tra các vùng màu cam.');
    });
  }

  async function loadReview() {
    if (unsynced && !await mayReplace()) return;
    run(async () => {
      const id = reviewId.trim();
      if (!/^[0-9a-f]{32}$/.test(id)) {
        throw new Error('Mã bản nháp cần có 32 ký tự hợp lệ.');
      }
      const data = await api(`/api/reviews/${id}`);
      installReview(data);
      await followReviewSession(data);
      setNotice(data.inventory_recorded
        ? 'Bản nháp đã ghi nhận và khóa sửa.'
        : 'Đã tải bản nháp. Chỉ xử lý các vùng còn cần kiểm tra.');
    });
  }

  async function openReferenceReview(id, returning = false) {
    if (!id || (unsynced && !await mayReplace())) return;
    const currentId = review?.review_id;
    run(async () => {
      const data = await api(`/api/reviews/${id}`);
      installReview(data);
      await followReviewSession(data);
      setReturnReviewId(returning ? '' : currentId);
      setNotice(returning ? 'Đã quay lại. Bấm Kiểm tra trùng để cập nhật.' : 'Kiểm tra và ghi ảnh này làm mốc, sau đó quay lại ảnh vừa chụp.');
    });
  }

  async function restoreLocal() {
    if (unsynced && !await mayReplace()) return;
    run(async () => {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) throw new Error('Chưa có bản lưu trên trình duyệt.');
      const saved = JSON.parse(raw);
      if (!saved.editor || !Array.isArray(saved.editor.boxes)) {
        throw new Error('Bản lưu không hợp lệ.');
      }
      const data = await api(`/api/reviews/${saved.editor.reviewId}`);
      if (!data.inventory_recorded && data.revision !== saved.revision) {
        throw new Error(`Bản lưu cũ. Hãy tải ${data.review_id} từ backend.`);
      }
      installReview(data, data.inventory_recorded ? null : saved.editor);
      await followReviewSession(data);
      setNotice(data.inventory_recorded
        ? 'Bản đã ghi nhận: hiển thị dữ liệu backend.'
        : 'Đã khôi phục. Cần lưu về backend trước khi ghi nhận.');
    });
  }

  function saveLocal() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify({
        revision: review.revision, editor,
      }));
      unprotectedRef.current = false;
      setNotice('Đã lưu dự phòng trên trình duyệt.');
    } catch {
      setError('Không lưu được trên trình duyệt. Hãy giữ trang đang mở.');
    }
  }

  function saveBackend() {
    if (editLocked) return;
    run(async () => {
      const boxes = editor.boxes.map((box, index) => {
        const empty = box.marker_id === '';
        if (!empty && !validId(box.marker_id)) {
          throw new Error(`Đơn vị hàng ${index + 1}: ID không hợp lệ.`);
        }
        if (box.reviewed && boxIssue(box)) {
          throw new Error(`Đơn vị hàng ${index + 1}: ${boxIssue(box)}`);
        }
        return {
          box_id: box.box_id, bounds: box.bounds,
          marker_id: empty ? null : Number(box.marker_id),
          reviewed: Boolean(box.reviewed), note: box.note || '',
        };
      });

      const data = await api(`/api/reviews/${review.review_id}/correction`, {
        revision: review.revision,
        boxes, assignments: editor.assignments, note: '',
        excluded_regions: editor.excluded_regions || [],
        dismissed_scene_regions: (review.analysis.scene_review || []).filter(r => !boxes.some(b => b.box_id === r.region_id)).map(r => r.region_id),
      }, 'PUT');

      const next = editorFromReview(data);
      setReview(data);
      setEditor(next);
      setUnsynced(false);
      setNewBoxesAccepted(false);
      setDuplicateCheck(null); setBoxDecisions({});
      unprotectedRef.current = false;

      let extra = '';
      try {
        localStorage.setItem(STORAGE_KEY, JSON.stringify({
          revision: data.revision, editor: next,
        }));
      } catch {
        extra = ' Không cập nhật được bản dự phòng trên trình duyệt.';
      }
      setNotice(`Đã lưu backend, phiên bản ${data.revision}. Chưa ghi kiểm kê.${extra}`);
    });
  }

  function checkDuplicates() {
    if (editLocked || unsynced || !review?.human_review || pending) return;
    run(async () => {
      setDuplicateCheck(null); setBoxDecisions({});  setNewBoxesAccepted(false);
      const report = await queueImageWork('duplicate-check', {
        session_id: sessionId, review_id:review.review_id, revision: review.revision,
      });
      acceptComparison(report);
    });
  }

  function patchDecision(boxId, patch) {
    setNewBoxesAccepted(false);
    setBoxDecisions((current) => ({
      ...current, [boxId]: { ...current[boxId], ...patch },
    }));
  }

  async function confirmInventory() {
    if (!canConfirm) return;
    const newCount = duplicateCheck.results.filter(
      (item) => boxDecisions[item.box_id]?.decision === 'new'
    ).length;
    const repeatedCount = duplicateCheck.results.length - newCount;
    if (!await ask(
      `Ghi ${newCount} đơn vị hàng mới vào phiên "${sessionData.name}"; `
      + `${repeatedCount} đơn vị hàng xác nhận đã ghi? `
      + 'Sau khi ghi, bản nháp sẽ khóa sửa.'
    )) return;

    run(async () => {
      const id = review.review_id;
      const targetSession = sessionId;
      let result;
      try {
        result = await api(`/api/reviews/${id}/confirm`, {
          session_id: targetSession,
          revision: review.revision,
          confirm_new_boxes: true,
          check_id: duplicateCheck.check_id,
          decisions: duplicateCheck.results.map((item) => ({
            box_id: item.box_id,
            decision: boxDecisions[item.box_id].decision,
            reference_instance_id: boxDecisions[item.box_id].decision === 'duplicate'
              ? boxDecisions[item.box_id].reference_instance_id : null,
            note: boxDecisions[item.box_id].note.trim(),
          })),
        });
      } catch (err) {
        setConfirmationUncertain(true);
        setNewBoxesAccepted(false);
        throw new Error(
          `${err.message} Bấm Tải bản nháp để kiểm tra trạng thái.`
        );
      }

      setReview((current) => ({
        ...current,
        inventory_recorded: true,
        review_status: 'recorded',
        session_id: result.receipt.session_id,
        receipt: result.receipt,
      }));
      setMode('select');
      setDrag(null);
      setNewBoxesAccepted(false);
      setUnsynced(false);
      unprotectedRef.current = false;

      await fetchSession(targetSession);
      setNotice(result.message + (result.warning ? ` ${result.warning}` : ''));
    });
  }

  const original = review?.analysis.boxes.find((b) => b.box_id === selectedId);
  const pending = editor?.boxes.filter((b) => !b.reviewed).length || 0;
  const autoCount = editor?.boxes.filter(
    (b) => b.reviewed && b.note === AUTO_NOTE
  ).length || 0;
  const manualCount = editor?.boxes.filter(
    (b) => b.reviewed && b.note !== AUTO_NOTE
  ).length || 0;

  const totals = {};
  for (const box of editor?.boxes || []) {
    if (box.reviewed && validId(box.marker_id)) {
      const id = Number(box.marker_id);
      totals[id] = (totals[id] || 0) + 1;
    }
  }

  const checkCurrent = Boolean(duplicateCheck
    && duplicateCheck.review_id === review?.review_id
    && duplicateCheck.review_revision === review?.revision
    && duplicateCheck.session_id === sessionId
    && duplicateCheck.comparison_version === 'dinov2-loftr-exclusive-regions-v6:appearance-first-v5');
  const decisionsComplete = checkCurrent && duplicateCheck.results.length === editor?.boxes.length
    && Number.isInteger(duplicateCheck.recorded_instance_count) && duplicateCheck.recorded_instance_count >= 0
    && duplicateCheck.results.filter(item => boxDecisions[item.box_id]?.decision === 'duplicate').length <= duplicateCheck.recorded_instance_count
    && duplicateCheck.results.every((item) => {
      const choice = boxDecisions[item.box_id];
      if (!choice || !['new','suspected'].includes(item.decision_state)) return false;
      if (choice.decision === 'new') {
        return !choice.reference_instance_id
          && (!item.requires_human_decision || Boolean(choice.note?.trim()));
      }
      return choice.decision === 'duplicate'
        && (choice.reference_instance_id == null
          ? item.decision_state === 'suspected' && item.manual_zero_allowed && !item.automatic_reference?.can_mark_duplicate
          : item.automatic_reference?.can_mark_duplicate && item.automatic_reference.reference_instance_id === choice.reference_instance_id)
        && Boolean(choice.note?.trim());
    })
    && new Set(duplicateCheck.results.filter((item) =>
      boxDecisions[item.box_id]?.decision === 'duplicate' && boxDecisions[item.box_id]?.reference_instance_id != null
    ).map((item) => boxDecisions[item.box_id].reference_instance_id)).size
      === duplicateCheck.results.filter((item) =>
        boxDecisions[item.box_id]?.decision === 'duplicate' && boxDecisions[item.box_id]?.reference_instance_id != null
      ).length;

  const canConfirm = Boolean(
    review && editor?.boxes.length && !editLocked
    && !unsynced && review.human_review
    && pending === 0 && editor.boxes.every((b) => !boxIssue(b))
    && sessionData?.session_id === sessionId
    && sessionWritable
    && (!review.session_id || review.session_id === sessionId)
    && decisionsComplete
    && newBoxesAccepted
  );

  const captureReason = busy ? 'Đang xử lý, vui lòng chờ.'
    : !camera?.ready ? 'Kết nối camera để chụp ảnh.'
    : !sessionWritable ? 'Chọn hoặc tạo phiên đang mở để chụp.' : '';
  const recordReason = recorded ? 'Đã ghi vào phiên; bản nháp khóa sửa.'
    : busy ? 'Đang xử lý, vui lòng chờ.'
    : confirmationUncertain ? 'Tải lại bản nháp để xác minh lần ghi trước.'
    : !sessionWritable || boundMismatch ? 'Cần chọn đúng phiên đang mở.'
    : !editor?.boxes.length ? 'Chưa có đơn vị hàng để ghi nhận.'
    : pending ? `Còn ${pending} đơn vị hàng cần kiểm tra.`
    : editor.boxes.some((b) => boxIssue(b)) ? 'Cần sửa mã hoặc cách gán mã.'
    : unsynced || !review?.human_review ? 'Lưu chỉnh sửa trước khi ghi vào phiên.'
    : !checkCurrent ? 'Đối chiếu với các ảnh đã ghi trong phiên.'
    : Object.values(boxDecisions).some((c) => c.decision === 'await_reference') ? 'Cần xử lý ảnh đối chiếu trước khi ghi.'
    : !decisionsComplete ? 'Chọn cách xử lý và bổ sung lý do nếu cần.'
    : !newBoxesAccepted ? 'Xác nhận các quyết định đối chiếu.' : '';
  const filteredBoxes = useMemo(() => filterReviewBoxes(editor?.boxes, catalog, boxQuery, boxFilter),
    [editor?.boxes, catalog, boxQuery, boxFilter]);
  const currentBoxPage = Math.min(boxPage, Math.max(0, Math.ceil(filteredBoxes.length / boxPageSize) - 1));
  const visibleBoxes = filteredBoxes.slice(currentBoxPage * boxPageSize, (currentBoxPage + 1) * boxPageSize);
  const selectionOutsideList = Boolean(selected && !visibleBoxes.some(({box}) => box.box_id === selectedId));
  function showSelectedBox() {
    setBoxQuery(''); setBoxFilter('all');
    const index = filterReviewBoxes(editor?.boxes, catalog).findIndex(({box}) => box.box_id === selectedId);
    setBoxPage(Math.max(0, Math.floor(index / boxPageSize)));
  }
  useEffect(() => {setBoxQuery('');setBoxFilter('all');setBoxPage(0);}, [review?.review_id]);
  useEffect(() => {
    onWorkspaceContext?.({warehouseId:storageNamespace,session:sessionPresentation(sessionData,dayReady && !sessionError),
      name:sessionData?.name || '',date:day?.business_date || '',
      pending:review?.session_id === sessionId && !recorded ? pending : null});
  }, [onWorkspaceContext,storageNamespace,sessionData?.session_id,sessionData?.status,sessionData?.finalized,
    sessionData?.finalized_at,sessionData?.day_status,sessionData?.name,day?.business_date,dayReady,sessionError,
    review?.session_id,sessionId,recorded,pending]);

  const insights=useSessionInsights(storageNamespace,sessionData,
    ['dashboard','session'].includes(activeTab)&&dayReady&&!sessionError,
    `${review?.review_id||''}:${review?.revision||''}:${recorded}:${imageTask?.task_id||''}:${imageTask?.state||''}`);
  async function openInsightReview(id) {
    if (!/^[0-9a-f]{32}$/.test(id) || (unsynced && !await mayReplace())) return;
    run(async()=>{const data=await api(`/api/reviews/${id}`);installReview(data);await followReviewSession(data);setReturnReviewId('');setNotice(data.inventory_recorded?'Ảnh đã ghi, chỉ xem dữ liệu.':'Đã mở ảnh cần xử lý của phiên.');});
  }
  function followInsightTask(id) {
    run(async () => {
      await showTask(id);
      window.scrollTo(0, 0);
    });
  }

  const [traceMarker, setTraceMarker] = useState(null);

  const reviewActionsRef = useRef(null);
  useEffect(() => {
    const bar = reviewActionsRef.current;
    const panel = bar?.closest('#panel-review');
    if (!bar || !panel || activeTab !== 'review') return;
    const cards = [...panel.querySelectorAll('.review-tab-grid > .card')];
    let layoutFrame = null;
    const resize = () => {
      if (layoutFrame !== null) return;
      layoutFrame = window.requestAnimationFrame(() => {
      layoutFrame = null;
      const height = Math.ceil(bar.getBoundingClientRect().height);
      panel.style.setProperty('--review-action-space', `${height + 24}px`);
      const header = parseFloat(getComputedStyle(panel.closest('.app-shell')).getPropertyValue('--workspace-header')) || 62;
      const available = window.innerHeight - header - height - 28;
      panel.style.setProperty('--review-available-height', `${Math.max(220, available)}px`);
      const imageCard = cards.find(card => card.classList.contains('image-card'));
      const media = imageCard?.querySelector('.review-media');
      if (imageCard && media) {
        const chrome = imageCard.getBoundingClientRect().height - media.getBoundingClientRect().height;
        panel.style.setProperty('--review-media-height', `${Math.max(160, Math.floor(available - chrome - 4))}px`);
      }
      cards.forEach(card => card.classList.toggle('review-card-pinned', card.getBoundingClientRect().height <= available));
      });
    };
    resize();
    const observer = new ResizeObserver(resize);
    observer.observe(bar);
    cards.forEach(card => observer.observe(card));
    window.addEventListener('resize', resize);
    return () => {
      observer.disconnect();
      if (layoutFrame !== null) window.cancelAnimationFrame(layoutFrame);
      window.removeEventListener('resize', resize);
      panel.style.removeProperty('--review-action-space');
      panel.style.removeProperty('--review-available-height');
      panel.style.removeProperty('--review-media-height');
      cards.forEach(card => card.classList.remove('review-card-pinned'));
    };
  }, [activeTab, Boolean(review && editor)]);

  return (
    <main className="warehouse-app" data-active-tab={activeTab}>
      {confirmation}
      <div className="current-context" hidden={['dashboard','session','review'].includes(activeTab)}>
        <span>Ngày: <strong>{day?.business_date || 'Chưa chọn'}</strong></span>
        <span>Phiên: <strong>{sessionData?.name || 'Chưa chọn'}</strong></span>
        <button className="secondary compact" onClick={() => setActiveTab('session')}>Chọn ngày / phiên</button>
        {review && !recorded && <span className="pill warn">{unsynced ? 'Ảnh có chỉnh sửa chưa lưu' : 'Có bản nháp chưa ghi'}</span>}
      </div>
      {(error || serverError) && <div className="alert error" role="alert">{error || serverError}</div>}
      {!taskNoticeHidden&&<ImageTaskPanel task={imageTask} busy={operationBusy} onFollow={followCurrentTask} onDismiss={hideTaskNotice} statusError={taskStatusError} resultShown={Boolean(imageTask?.state === 'completed' && (imageTask.kind === 'duplicate-check' ? checkCurrent && duplicateCheck.review_id === imageTask.review_id : review?.session_id === imageTask.session_id && Date.parse(review?.created_at) >= Date.parse(imageTask.created_at)))}/>}
      <TransientNotice message={notice} onDismiss={() => setNotice('')}/>
      <div id="panel-dashboard" role="tabpanel" aria-labelledby="nav-dashboard" hidden={activeTab !== 'dashboard'}>
        <WarehouseDashboard active={activeTab === 'dashboard'} profile={profile} day={day} session={sessionData} days={days} pending={pending} camera={camera} review={review} recorded={recorded} dayReady={dayReady && !sessionError} insights={insights} onNavigate={setActiveTab}/>
      </div>
      <CameraPanel {...{
        storageStatus, activeTab, setActiveTab, address, setAddress, cameraAuth,
        setCameraAuth, username, setUsername, password, setPassword, camera, operationBusy,
        imageTask, taskNoticeHidden, busy, previewKey, setPreviewKey, sessionWritable,
        review, reviewId, setReviewId, followCurrentTask, connect, capture, loadReview,
        restoreLocal, captureReason
      }} />
      <ReviewPanel {...{
        ask, activeTab, setActiveTab, focusImage, setFocusImage, setError, busy,
        newBoxesAccepted, setNewBoxesAccepted, duplicateCheck, boxDecisions, returnReviewId,
        confirmationUncertain, day, catalog, sessionData, sessionWritable, clearReview,
        openReferenceReview, saveLocal, saveBackend, checkDuplicates, patchDecision,
        confirmInventory, original, pending, autoCount, manualCount, checkCurrent,
        decisionsComplete, canConfirm, recordReason, filteredBoxes, currentBoxPage,
        visibleBoxes, selectionOutsideList, showSelectedBox, reviewActionsRef, totals,
        reviewState
      }} />
      <SessionPanel {...{
        storageNamespace, activeTab, setActiveTab, operationBusy, busy, creationState,
        sessionWritable, review, recorded, refreshSessions, selectDay, selectSession,
        createDay, createSession, closeSession, insights, openInsightReview,
        followInsightTask, dayState
      }} />
      <DayReportPanel {...{
        storageNamespace, activeTab, setActiveTab, busy, dayWritable, review, recorded,
        previewDayReport, closeDay, traceMarker, setTraceMarker, dayState
      }} />
      <div id="panel-catalog" className="tab-panel" role="tabpanel" aria-labelledby="nav-catalog" hidden={activeTab !== 'catalog'}>
        <CatalogPanel ask={ask} onChanged={async () => {
          const data = await api('/api/inventory/days');
          setCatalog(data.catalog);
        }} />
      </div>
      <footer className="app-footer">Kiểm kê bằng camera · Số liệu tăng/giảm được tính giữa các phiên đã chốt.</footer>
    </main>
  );
}
