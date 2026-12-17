// Exercise the installed editor without inserting any fallback labels.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { join } from 'node:path';

import * as editor from '../../../../frontend/src/features/review/reviewModel.js';
const rows = (await readFile(join(process.argv[2], 'rows.jsonl'), 'utf8')).trim().split(/\r?\n/).map(JSON.parse);
assert.equal(rows.length, 28);
let checked = 0;
for (const row of rows) {
  const seen = new Set();
  for (const region of row.trial.review) {
    assert(!seen.has(region.region_id));
    seen.add(region.region_id);
    const restored = editor.sceneReviewBox(region, 1280, 960);
    assert(restored);
    assert.deepEqual(restored.bounds, region.bounds);
    assert.equal(restored.reviewed, false);
    assert.equal(restored.marker_id, '');
    assert.equal(restored.box_id, region.region_id);
    checked++;
  }
}
assert(checked > 0);
const box = {box_id: 'box-1', bounds: [0,0,100,100]};
const analysis = {boxes: [box], review_polygons: {'box-1': [[[1,2],[40,35],[1,80]]]}};
assert.equal(editor.previewPath(analysis,box),'M1 2L40 35L1 80Z');
assert.equal(editor.previewPath(analysis,{...box,bounds:[1,1,90,90]}),null);
assert.equal(editor.previewPath({boxes:[box]},box),null);
analysis.review_polygons['box-1'][0][0] = [180,130];
assert.equal(editor.previewPath(analysis,box),null);
console.log({ checked, previewChecks: 4 });
