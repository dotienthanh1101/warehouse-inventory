import assert from 'node:assert/strict';
import {pickOverlapReference} from '../../frontend/src/features/review/reviewModel.js';
const weak={comparison_id:'wrong',reference_instance_id:'A',can_mark_duplicate:true,evaluation_status:'overlap_uncertain',inliers:0,appearance:{original:.95,masked:.92}};
const strong={...weak,comparison_id:'right',reference_instance_id:'B',inliers:20,inlier_ratio:.8,coverage_new:.2,coverage_recorded:.2,quality:{new:{quality_ok:true},recorded:{quality_ok:true}}};
assert.equal(pickOverlapReference([weak]),undefined);
assert.equal(pickOverlapReference([weak,strong]),strong);
assert.equal(pickOverlapReference([weak,strong],'wrong'),weak);
assert.equal(pickOverlapReference([strong,{...strong,reference_instance_id:'C'}]),undefined);
console.log('PASS: 4 occluded identity selection scenarios');
