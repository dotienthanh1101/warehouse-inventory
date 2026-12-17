import {useEffect, useRef, useState} from 'react';
import {PAGE_SIZE} from '../../shared/pagination.js';
import {AUTO_NOTE, validId, cleanNote, eligibleForAuto, sceneReviewBox} from './reviewModel.js';

export function useReviewEditor({
    ask, busy, confirmationUncertain, sessionWritable, sessionId, setNewBoxesAccepted,
    setDuplicateCheck, setBoxDecisions, setNotice, setError,
}) {
  const [boxQuery, setBoxQuery] = useState('');
  const [boxFilter, setBoxFilter] = useState('all');
  const [boxPage, setBoxPage] = useState(0);
  const [review, setReview] = useState(null);
  const [editor, setEditor] = useState(null);
  const [reviewId, setReviewId] = useState('');
  const [selectedId, setSelectedId] = useState('');
  const [mode, setMode] = useState('select');
  const [drag, setDrag] = useState(null);
  const [showMasks, setShowMasks] = useState(true);
  const [imageReady, setImageReady] = useState(false);
  const [imageVersion, setImageVersion] = useState(0);
  const [unsynced, setUnsynced] = useState(false);

  const svgRef = useRef(null);
  const unprotectedRef = useRef(false);


  useEffect(() => {
    const handler = (event) => {
      if (unprotectedRef.current) {
        event.preventDefault();
        event.returnValue = '';
      }
    };
    window.addEventListener('beforeunload', handler);
    return () => window.removeEventListener('beforeunload', handler);
  }, []);

  const recorded = Boolean(review?.inventory_recorded);
  const boundMismatch = Boolean(review?.session_id && review.session_id !== sessionId);
  const editLocked = busy || recorded || confirmationUncertain || !sessionWritable || boundMismatch;
  const selected = editor?.boxes.find((b) => b.box_id === selectedId);
  const boxPageSize = PAGE_SIZE;
  function changeEditor(update) {
    if (editLocked) return;
    unprotectedRef.current = true;
    setUnsynced(true);
    setNewBoxesAccepted(false);
    setDuplicateCheck(null); setBoxDecisions({});
    setNotice('Có thay đổi chưa lưu.');
    setEditor((current) => update(current));
  }

  function patchBox(id, patch) {
    changeEditor((current) => ({
      ...current,
      boxes: current.boxes.map((box) => box.box_id === id
        ? {
          ...box, note: cleanNote(box.note),
          ...patch, reviewed: false,
        } : box),
    }));
  }

  function assignMarker(marker, owner) {
    const oldOwner = editor.assignments[marker.detection_id];
    if (oldOwner === owner) return;
    changeEditor((current) => ({
      ...current,
      assignments: { ...current.assignments, [marker.detection_id]: owner },
      boxes: current.boxes.map((box) => {
        if (box.box_id !== oldOwner && box.box_id !== owner) return box;
        return {
          ...box, reviewed: false, note: cleanNote(box.note),
          marker_id: box.box_id === owner && box.marker_id === ''
            ? String(marker.marker_id) : box.marker_id,
        };
      }),
    }));
  }

  // Dành cho bản nháp cũ đã lưu trước khi có quy tắc tự chấp nhận.
  // Chỉ áp dụng cho vùng chưa sửa ID, tọa độ, ghi chú hoặc cách gán.
  function acceptClearRegions() {
    let accepted = 0;
    const boxes = editor.boxes.map((box) => {
      const original = review.analysis.boxes.find(
        (b) => b.box_id === box.box_id
      );
      if (box.reviewed || box.note || !original
          || !eligibleForAuto(review, original)) return box;
      if (String(original.suggested_marker_id) !== String(box.marker_id)) return box;
      if (!box.bounds.every((value, i) => value === original.bounds[i])) return box;

      const assignmentUnchanged = review.analysis.markers.every((marker) => {
        const before = marker.suggested_box_id === box.box_id;
        const after = editor.assignments[marker.detection_id] === box.box_id;
        return before === after;
      });
      if (!assignmentUnchanged) return box;

      accepted += 1;
      return { ...box, reviewed: true, note: AUTO_NOTE };
    });

    if (!accepted) {
      setNotice('Không có thêm vùng chưa sửa đủ điều kiện tự chấp nhận.');
      return;
    }
    changeEditor((current) => ({ ...current, boxes }));
    setSelectedId(boxes.find((b) => !b.reviewed)?.box_id || selectedId);
    setNotice(`Đã tự chấp nhận ${accepted} vùng rõ ràng. Cần lưu về backend.`);
  }

  function restoreSceneRegion(region) {
    if (!editor || editLocked || !imageReady || editor.boxes.length >= 500) return;
    const box = sceneReviewBox(region, review.width, review.height);
    if (!box || editor.boxes.some((item) => item.box_id === box.box_id)) return;
    changeEditor((current) => current.boxes.some((item) => item.box_id === box.box_id)
      ? current : { ...current, boxes: [...current.boxes, box], dismissed_scene_regions: (current.dismissed_scene_regions || []).filter(id => id !== region.region_id) });
    setSelectedId(box.box_id);
    setMode('select');
    setBoxQuery('');
    setBoxFilter('all');
    setBoxPage(Math.floor(editor.boxes.length / boxPageSize));
  }

  async function deleteBox() {
    if (!selected || !await ask('Xóa vùng đơn vị hàng đang chọn?')) return;
    const id = selected.box_id;
    changeEditor((current) => ({
      ...current,
      boxes: current.boxes.filter((b) => b.box_id !== id),
      assignments: Object.fromEntries(
        Object.entries(current.assignments).map(([marker, owner]) => [
          marker, owner === id ? '' : owner,
        ])
      ),
    }));
    setSelectedId('');
    setMode('select');
  }

  function point(event) {
    const svg = svgRef.current;
    const matrix = svg?.getScreenCTM();
    if (!matrix) return null;
    const p = svg.createSVGPoint();
    p.x = event.clientX;
    p.y = event.clientY;
    const result = p.matrixTransform(matrix.inverse());
    return [
      Math.max(0, Math.min(review.width, result.x)),
      Math.max(0, Math.min(review.height, result.y)),
    ];
  }

  function pointerDown(event) {
    if (editLocked || !imageReady || mode === 'select' || event.button !== 0) return;
    const p = point(event);
    if (!p) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    setDrag({ start: p, end: p });
  }

  function pointerUp(event) {
    if (!drag || editLocked) return;
    const end = point(event) || drag.end;
    const bounds = [
      Math.min(drag.start[0], end[0]), Math.min(drag.start[1], end[1]),
      Math.max(drag.start[0], end[0]), Math.max(drag.start[1], end[1]),
    ];
    setDrag(null);
    if (bounds[2] - bounds[0] < 10 || bounds[3] - bounds[1] < 10) {
      setError('Vùng quá nhỏ. Hãy kéo rộng hơn để bao đúng vùng cần chọn.');
      return;
    }
    if (mode === 'exclude') {
      if ((editor.excluded_regions || []).length >= 200) {
        setError('Tối đa 200 vùng che trong một ảnh.');
        return;
      }
      changeEditor((current) => ({
        ...current,
        excluded_regions: [...(current.excluded_regions || []), {
          region_id: `exclude-${crypto.randomUUID()}`, bounds,
        }],
      }));
      setShowMasks(true);
    } else if (mode === 'redraw' && selectedId) {
      patchBox(selectedId, { bounds });
    } else if (mode === 'add') {
      const id = `manual-${crypto.randomUUID()}`;
      changeEditor((current) => ({
        ...current,
        boxes: [...current.boxes, {
          box_id: id, bounds, marker_id: '', reviewed: false, note: '',
        }],
      }));
      setSelectedId(id);
    }
    setMode('select');
  }

  function boxIssue(box) {
    if (!validId(box.marker_id)) return 'ID phải là số nguyên từ 0 đến 249.';
    const assigned = review.analysis.markers.filter(
      (m) => editor.assignments[m.detection_id] === box.box_id
    );
    if (assigned.some((m) => m.marker_id !== Number(box.marker_id))) {
      return 'ID nhập khác marker đang gán. Kiểm tra hoặc bỏ gán marker sai.';
    }
    return '';
  }

  function markReviewed() {
    const issue = boxIssue(selected);
    if (issue) return setError(issue);
    changeEditor((current) => ({
      ...current,
      boxes: current.boxes.map((box) => box.box_id === selectedId
        ? { ...box, reviewed: true, note: cleanNote(box.note) } : box),
    }));
    setError('');
  }

  return {
    boxQuery, setBoxQuery, boxFilter, setBoxFilter, boxPage, setBoxPage, review, setReview,
    editor, setEditor, reviewId, setReviewId, selectedId, setSelectedId, mode, setMode, drag,
    setDrag, showMasks, setShowMasks, imageReady, setImageReady, imageVersion,
    setImageVersion, unsynced, setUnsynced, svgRef, unprotectedRef, recorded, boundMismatch,
    editLocked, selected, boxPageSize, changeEditor, patchBox, assignMarker,
    acceptClearRegions, restoreSceneRegion, deleteBox, point, pointerDown, pointerUp,
    boxIssue, markReviewed,
  };
}
