const AUTO_NOTE =
  '[AUTO] Tự động chấp nhận vùng AI không có cảnh báo; chưa kiểm tra thủ công.';

// A preview belongs to the detector's original bounds. Never move it with a correction.
export function previewPath(analysis, box) {
  const rings = analysis.review_polygons?.[box.box_id];
  if (!Array.isArray(rings) || !rings.length || rings.length > 24) return null;
  const source = analysis.boxes.find(item => item.box_id === box.box_id);
  if (!source || !source.bounds.every((n, i) => n === box.bounds[i])) return null;
  const [x, y, right, bottom] = box.bounds;
  let points = 0;
  for (const ring of rings) {
    if (!Array.isArray(ring) || ring.length < 3 || (points += ring.length) > 320) return null;
    if (!ring.every(p => Array.isArray(p) && p.length === 2 && p.every(Number.isFinite)
      && p[0] >= x && p[1] >= y && p[0] < right && p[1] < bottom)) return null;
  }
  return rings.map(ring => 'M' + ring.map(p => p.join(' ')).join('L') + 'Z').join(' ');
}


function validId(value) {
  return /^\d+$/.test(String(value))
    && Number(value) >= 0 && Number(value) <= 249;
}
function cleanNote(note = '') {
  return note === AUTO_NOTE ? '' : note;
}
function eligibleForAuto(review, original) {
  if (
    original.status !== 'proposed'
    || (original.warnings || []).length
    || !validId(original.suggested_marker_id)
  ) return false;

  const markers = review.analysis.markers.filter(
    (m) => m.suggested_box_id === original.box_id
  );

  return markers.length > 0 && markers.every(
    (m) => m.status === 'assigned'
      && !(m.warnings || []).length
      && m.marker_id === original.suggested_marker_id
  );
}
function editorFromReview(review) {
  if (review.human_review) {
    return {
      reviewId: review.review_id,
      dismissed_scene_regions: [...(review.human_review.dismissed_scene_regions || [])],
      boxes: review.human_review.boxes.map((box) => ({
        ...box,
        bounds: [...box.bounds],
        marker_id: box.marker_id == null ? '' : String(box.marker_id),
        note: box.note || '',
      })),
      excluded_regions: (review.human_review.excluded_regions || []).map((region) => ({
        ...region, bounds: [...region.bounds],
      })),
      assignments: { ...review.human_review.assignments },
    };
  }

  return {
    reviewId: review.review_id,
    excluded_regions: [],
    dismissed_scene_regions: [],
    boxes: review.analysis.boxes.map((box) => {
      const accepted = eligibleForAuto(review, box);
      return {
        box_id: box.box_id,
        bounds: [...box.bounds],
        marker_id: box.suggested_marker_id == null
          ? '' : String(box.suggested_marker_id),
        // Backend hiện dùng reviewed để chỉ vùng đủ điều kiện ghi.
        // Ghi chú phân biệt tự động với kiểm tra thủ công.
        reviewed: accepted,
        note: accepted ? AUTO_NOTE : '',
      };
    }),
    assignments: Object.fromEntries(
      review.analysis.markers.map((m) => [
        m.detection_id, m.suggested_box_id || '',
      ])
    ),
  };
}
function statusText(box) {
  if (!box.reviewed) return 'Cần kiểm tra';
  return box.note === AUTO_NOTE ? 'AI tự chấp nhận' : 'Đã kiểm tra thủ công';
}


const SCENE_REVIEW_REASONS = Object.freeze({
  weak_outer_boundary: 'Khung ngoài có đường biên yếu, cần kiểm tra riêng',
  near_full_frame: 'Gần phủ hết ảnh',
  covered_marker_frame: 'Khung rộng bao cùng marker với kiện',
  background_strips: 'Dải bám mép ảnh có thể là nền',
});

function sceneReviewReason(reason) {
  return Object.hasOwn(SCENE_REVIEW_REASONS, reason) ? SCENE_REVIEW_REASONS[reason] : '';
}

function sceneReviewBox(region, width, height) {
  const b = region?.bounds;
  if (!sceneReviewReason(region?.reason)
      || typeof region.region_id !== 'string' || !/^scene-review-[1-9]\d*$/.test(region.region_id)
      || !Array.isArray(b) || b.length !== 4 || !b.every(Number.isFinite)
      || b[0] < 0 || b[1] < 0 || b[0] >= b[2] || b[1] >= b[3]
      || b[2] > width || b[3] > height) return null;
  return { box_id: region.region_id, bounds: [...b], marker_id: '', reviewed: false,
    note: `${sceneReviewReason(region.reason)}. Được thêm lại để kiểm tra thủ công.` };
}

export {sceneReviewReason,sceneReviewBox,AUTO_NOTE,validId,cleanNote,eligibleForAuto,editorFromReview,statusText};

/** Do not preselect an identity from mixed/occluded pixels without support. */
export function pickOverlapReference(comparisons, selectedId) {
  const explicit = comparisons.find(c => c.comparison_id === selectedId);
  if (explicit) return explicit;
  const supported = comparisons.filter(c => c.reference_instance_id
    && c.evaluation_status === 'overlap_uncertain'
    && c.quality?.new?.quality_ok && c.quality?.recorded?.quality_ok
    && c.inliers >= 12 && c.coverage_new >= .08 && c.coverage_recorded >= .08
    && c.inlier_ratio >= .5);
  return new Set(supported.map(c => c.reference_instance_id)).size === 1 ? supported[0] : undefined;
}
