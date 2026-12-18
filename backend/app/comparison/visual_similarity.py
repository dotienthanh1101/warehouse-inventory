"""DINOv2 appearance + full-scene LoFTR, projected onto counted regions.

No inventory writes. Models return to CPU at the end of a comparison.
Region boundaries come from the saved human review.
They are rectangles, not the hand-labelled silhouettes in the research trials.
"""
import logging
import hashlib
from collections import OrderedDict
from backend.app.core.warehouse_scope import ScopedPath
import math
import os
import json
import threading
import sqlite3
from pathlib import Path
from contextlib import contextmanager

import cv2
import numpy as np
from PIL import Image, ImageOps
from backend.app.comparison.occlusion_evidence import prepare_evidence, apply_foreground

LOG = logging.getLogger(__name__)
ENGINE_VERSION = 'dinov2-loftr-visible-regions-v7'
LOW_SIM = 0.40
HIGH_SIM = 0.75
EDGE = 640
MODEL_ID = 'facebook/dinov2-small'
_LOCK = threading.Lock()
_DINO = _PROCESSOR = _LOFTR = None
# Bounded RAM caches, accessed only while the existing engine lock is held.
# Keys include warehouse, exact model inputs, model identity and device.
_FEATURE_CACHE = OrderedDict()
_MATCH_CACHE = OrderedDict()
_FEATURE_LIMIT = 512
_MATCH_LIMIT = 256
_MATCH_BYTES = 32 * 1024**2

def _input_key(*arrays):
    digest=hashlib.sha256()
    for value in arrays:
        a=np.ascontiguousarray(value)
        digest.update(str((a.shape,a.dtype.str)).encode('ascii'))
        digest.update(memoryview(a).cast('B'))
    return digest.hexdigest()

def _scene_key(branch):
    # Prepared arrays are immutable; use one fingerprint for repeated scenes.
    gray,valid=branch['gray'],branch['valid']
    if not gray.flags.writeable and not valid.flags.writeable:
        cached=branch.get('_fingerprint')
        if cached is None or cached[0] is not gray or cached[1] is not valid:
            cached=(gray,valid,_input_key(gray,valid))
            branch['_fingerprint']=cached
        return cached[2]
    return _input_key(gray,valid)


def _remember(cache,key,calculate,limit,max_bytes=None):
    if key in cache:
        cache.move_to_end(key)
        return cache[key]
    value=calculate()
    if max_bytes is not None:
        # Match values contain two NumPy coordinate arrays. Never retain an oversized value.
        size=lambda pair:sum(a.nbytes for a in pair)
        needed=size(value)
        if needed>max_bytes:return value
        used=sum(size(pair) for pair in cache.values())
        while cache and used+needed>max_bytes:
            _,old=cache.popitem(last=False)
            used-=size(old)
    cache[key]=value
    while len(cache)>limit:cache.popitem(last=False)
    return value



def choose_outcome(original_similarity, masked_similarity, geometry,
                   quality_ok=True, error=None, *, same_marker=False):
    """Matching product codes lower the review threshold, never prove identity."""
    if error or geometry is None:
        return 'not_evaluable', 'Chưa đủ dữ liệu đáng tin cậy; cần kiểm tra.'
    if not all(type(v) in (int, float) and math.isfinite(v)
               for v in (original_similarity, masked_similarity)):
        return 'not_evaluable', 'Thiếu đặc trưng ảnh hợp lệ.'
    if same_marker and masked_similarity >= LOW_SIM:
        return 'suspected_duplicate', 'Cùng mã hàng và ngoại quan sau khi che mã đạt ngưỡng cần xác nhận.'
    if not quality_ok:
        return 'not_evaluable', 'Không đủ bề mặt để đánh giá cặp này.'
    if masked_similarity < LOW_SIM:
        return 'new_candidate', 'Ngoại quan sau khi che mã dưới ngưỡng so sánh.'
    if geometry['outcome'] == 'suspected_duplicate' and min(original_similarity, masked_similarity) >= .60:
        return 'suspected_duplicate', 'Có đặc điểm tương ứng trên vật; kiểm tra hai ảnh.'
    if min(original_similarity, masked_similarity) >= HIGH_SIM:
        return 'suspected_duplicate', 'Ngoại quan giống nhau; chưa đủ hình học để khẳng định cùng kiện, cần xác nhận.'
    return 'not_evaluable', 'Không đủ bằng chứng nghi trùng ở cặp này.'


def bounds(value, width, height):
    if isinstance(value, dict):
        value = value.get('bounds')
    if (not isinstance(value, (list, tuple)) or len(value) != 4
            or not all(type(v) in (int, float) and math.isfinite(v) for v in value)):
        raise ValueError('Tọa độ vùng ảnh không hợp lệ.')
    x1, y1, x2, y2 = value
    if not (0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height):
        raise ValueError('Vùng ảnh nằm ngoài ảnh gốc.')
    return x1, y1, x2, y2


def osd_region():
    """Normalized optional camera timestamp rectangle; default preserves baseline."""
    raw=os.environ.get('WAREHOUSE_OSD_REGION')
    if raw is None:return (0,0,330/1920,70/1080)
    try:
        value=json.loads(raw)
        if value is None:return None
        if (not isinstance(value,list) or len(value)!=4 or
            not all(type(v) in (float,int) and math.isfinite(v) for v in value) or
            not (0<=value[0]<value[2]<=1 and 0<=value[1]<value[3]<=1)):
            raise ValueError()
        return tuple(value)
    except (ValueError,TypeError):
        raise ValueError('WAREHOUSE_OSD_REGION phải là null hoặc [x1,y1,x2,y2] chuẩn hóa 0–1.')

def prepare_scene(image, markers, exclusions):
    """Mask camera overlay in both branches, markers only in masked branch."""
    h, w = image.shape[:2]
    valid = np.full((h, w), 255, np.uint8)
    osd=osd_region()
    if os.environ.get('WAREHOUSE_OSD_REGION') is None:
        valid[:max(1, math.ceil(h * 70 / 1080)), :max(1, math.ceil(w * 330 / 1920))] = 0
    elif osd is not None:
        x1,y1,x2,y2=osd
        valid[math.floor(h*y1):math.ceil(h*y2), math.floor(w*x1):math.ceil(w*x2)]=0
    masked_valid = valid.copy()
    auto = manual = 0

    def erase(rect, pad):
        x1, y1, x2, y2 = bounds(rect, w, h)
        left, top = max(0, math.floor(x1-pad)), max(0, math.floor(y1-pad))
        right, bottom = min(w, math.ceil(x2+pad)), min(h, math.ceil(y2+pad))
        masked_valid[top:bottom, left:right] = 0

    for marker in markers:
        pts = np.asarray(marker.get('corners'), dtype=float)
        if pts.shape != (4, 2) or not np.isfinite(pts).all():
            raise ValueError('Tọa độ marker không hợp lệ.')
        xs, ys = pts[:, 0], pts[:, 1]
        erase([float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())],
              max(8, .15 * max(float(np.ptp(xs)), float(np.ptp(ys)))))
        auto += 1
    for exclusion in exclusions:
        erase(exclusion, 8)
        manual += 1

    scaled_w = EDGE
    scaled_h = max(8, int(h * EDGE / w) // 8 * 8)
    small = cv2.resize(image, (scaled_w, scaled_h), interpolation=cv2.INTER_AREA)
    scenes = {}
    for name, mask in [('original', valid), ('masked', masked_valid)]:
        small_mask = cv2.resize(mask, (scaled_w, scaled_h), interpolation=cv2.INTER_NEAREST)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        gray[small_mask == 0] = 127
        gray.setflags(write=False);small_mask.setflags(write=False)
        scenes[name] = {'gray': gray, 'valid': small_mask}
    return {'image': image, 'valid': valid, 'masked_valid': masked_valid,
            'scenes': scenes, 'scale': np.array([scaled_w/w, scaled_h/h], np.float32),
            'auto_mask_count': auto, 'manual_mask_count': manual}


def shared_regions(scene, box):
    """Yield occluded or ambiguous parts, never cut away the front item."""
    h,w=scene['image'].shape[:2]
    a=bounds(box,w,h)
    # Only prepared immutable scenes use a memo. Ad-hoc diagnostic scenes
    # may mutate comparison_boxes and must not reuse stale geometry.
    cache=scene.get('_shared_rectangles')
    if cache is not None and a in cache:
        yield from cache[a]
        return
    rectangles=scene.get('_comparison_rectangles')
    if rectangles is None:
        rectangles=[bounds(other,w,h) for other in scene.get('comparison_boxes',[])]
    skipped_self=False
    result=[]
    behind = scene.get('occlusion_profiles', {}).get(a, {}).get('behind', ())
    for b in rectangles:
        if a==b and not skipped_self:
            skipped_self=True
            continue
        overlap=(max(a[0],b[0]),max(a[1],b[1]),min(a[2],b[2]),min(a[3],b[3]))
        if (overlap == a and a != b) or b in behind:
            continue
        if overlap[2]>overlap[0] and overlap[3]>overlap[1]:
            result.append(overlap)
    if cache is not None:
        # Bound cached rectangles even for a densely overlapping scene.
        if len(cache)>=128:cache.pop(next(iter(cache)))
        cache[a]=tuple(result)
    yield from result


def exclude_shared(mask, scene, box, left=0, top=0):
    """Apply the same polygon (including holes) to crops and scene point masks."""
    h,w = scene['image'].shape[:2]
    key = bounds(box,w,h)
    cache = scene.get('_visible_rings')
    l,t,r,b = map(int, (math.floor(key[0]), math.floor(key[1]),
                        math.ceil(key[2]), math.ceil(key[3])))
    rings = cache.get(key) if cache is not None else None
    if rings is None:
        cuts = list(shared_regions(scene, box))
        if not cuts:
            return mask
        visible = np.full((b-t,r-l), 255, np.uint8)
        for x1,y1,x2,y2 in cuts:
            visible[math.floor(y1)-t:math.ceil(y2)-t,
                    math.floor(x1)-l:math.ceil(x2)-l] = 0
        rings, _ = cv2.findContours(visible, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        if cache is not None and len(cache) < 128:
            cache[key] = rings
    # Fill all contours together: even-odd filling keeps interior holes clear.
    polygon = np.zeros((b-t,r-l), np.uint8)
    if rings:
        cv2.fillPoly(polygon, rings, 255)
    mask[t-top:b-top,l-left:r-left] &= polygon
    return mask


def prepare_comparison_boxes(scene, boxes):
    scene['comparison_boxes'] = boxes
    h,w=scene['image'].shape[:2]
    scene['_comparison_rectangles'] = tuple(bounds(box,w,h) for box in boxes)
    scene['_shared_rectangles'] = {}
    scene['_visible_rings'] = {}
    scene['_region_masks'] = {}
    scene['occlusion_profiles'] = prepare_evidence(scene['image'], scene['masked_valid'], boxes)


def occlusion_profile(scene, box):
    h,w=scene['image'].shape[:2]
    return scene.get('occlusion_profiles', {}).get(tuple(bounds(box,w,h)), {})


def surface_metadata(scene, box):
    profile=occlusion_profile(scene,box)
    return {'relations':profile.get('relations', []),
            'foreground_filtered':profile.get('foreground') is not None,
            'excluded_bounds':[list(b) for b in list(shared_regions(scene,box))[:32]]}


def appearance_views(scene, box):
    image = scene['image']
    h, w = image.shape[:2]
    x1, y1, x2, y2 = bounds(box, w, h)
    left, top, right, bottom = math.floor(x1), math.floor(y1), math.ceil(x2), math.ceil(y2)
    too_small = min(right-left, bottom-top) < 20
    crop = image[top:bottom, left:right].copy()
    orig_mask = scene['valid'][top:bottom, left:right].copy()
    mask = scene['masked_valid'][top:bottom, left:right].copy()
    exclude_shared(orig_mask, scene, box, left, top)
    exclude_shared(mask, scene, box, left, top)
    profile=occlusion_profile(scene, box)
    apply_foreground(orig_mask,profile)
    apply_foreground(mask,profile)
    border = max(2, round(min(mask.shape) * .03))
    mask[:border, :] = mask[-border:, :] = 0
    mask[:, :border] = mask[:, -border:] = 0
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    visible = gray[mask > 0]
    fraction = float(np.count_nonzero(mask) / mask.size)
    # Conservative gates; not calibrated camera-quality probabilities.
    quality_ok = (not too_small and len(visible) >= 100 and fraction >= .20
                  and float(np.std(visible)) >= 8
                  and float(np.mean(visible < 8)) < .85
                  and float(np.mean(visible > 247)) < .85)
    scale = min(1.0, 320/max(gray.shape))
    qgray = cv2.resize(gray, (max(1,round(gray.shape[1]*scale)),max(1,round(gray.shape[0]*scale))), interpolation=cv2.INTER_AREA)
    qmask = cv2.resize(mask, (qgray.shape[1], qgray.shape[0]), interpolation=cv2.INTER_NEAREST)
    lap = cv2.Laplacian(qgray, cv2.CV_32F)
    if np.count_nonzero(qmask):
        quality_ok = quality_ok and float(np.var(lap[qmask > 0])) >= 20
    else:
        quality_ok = False
    fallback = not np.count_nonzero(mask)
    original = crop.copy()
    masked = crop.copy()
    # Never restore the occluder even if the residual surface is empty.
    original[orig_mask == 0] = 127
    masked[mask == 0] = 127
    # Zoom into the remaining visible region on low-coverage views, without
    # changing geometry masks or artificially declaring the crop high quality.
    if not fallback and fraction < .20:
        ys,xs=np.nonzero(mask)
        l,t,r,b=int(xs.min()),int(ys.min()),int(xs.max())+1,int(ys.max())+1
        original,masked=original[t:b,l:r],masked[t:b,l:r]
    views = {}
    for branch, bgr in [('original', original), ('masked', masked)]:
        rgb = Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
        views[branch] = ImageOps.pad(rgb, (224, 224), method=Image.Resampling.BICUBIC,
                                    color=(127, 127, 127))
    if too_small:
        reason = 'Vùng đơn vị hàng quá nhỏ để đối chiếu.'
    elif len(visible) < 100 or fraction < .20:
        reason = 'Sau khi che mã, còn quá ít diện tích bề mặt để đối chiếu.'
    elif float(np.std(visible)) < 8:
        reason = 'Sau khi che mã, bề mặt gần như trống hoặc không có đủ chi tiết.'
    elif float(np.mean(visible < 8)) >= .85 or float(np.mean(visible > 247)) >= .85:
        reason = 'Bề mặt quá tối hoặc quá sáng để đối chiếu.'
    elif not quality_ok:
        reason = 'Bề mặt thiếu chi tiết rõ nét để đối chiếu.'
    else:
        reason = ''
    return views, {'quality_ok': bool(quality_ok), 'visible_fraction': round(fraction, 3),
                   'reason': reason, 'weak_crop_fallback': bool(fallback)}


def _dependencies():
    try:
        import truststore
        truststore.inject_into_ssl()
        import torch
        return torch
    except ImportError as exc:
        raise ValueError('Thiếu thư viện so sánh. Chạy kiểm tra môi trường trong gói cập nhật.') from exc


def _model(kind):
    global _DINO, _PROCESSOR, _LOFTR
    if kind == 'dino':
        if _DINO is None:
            from transformers import AutoImageProcessor, AutoModel
            LOG.info('Loading DINOv2-Small for duplicate checks')
            processor = AutoImageProcessor.from_pretrained(MODEL_ID, use_fast=False)
            model = AutoModel.from_pretrained(MODEL_ID, use_safetensors=True).eval()
            _PROCESSOR, _DINO = processor, model
        return _DINO
    if _LOFTR is None:
        from kornia.feature import LoFTR
        LOG.info('Loading LoFTR indoor for duplicate checks')
        _LOFTR = LoFTR(pretrained='indoor').eval()
    return _LOFTR


def _feature_store():
    """Local disposable cache, never opened by unscoped evaluation tools."""
    from backend.app.core.warehouse_scope import current_warehouse_id, checked_file
    try:
        current_warehouse_id()
    except RuntimeError:
        return None
    path = Path(ScopedPath('data', 'appearance_cache.sqlite3'))
    connection = None
    try:
        checked_file(path.parent / 'warehouse.db')
        if os.path.lexists(path):
            checked_file(path)
        connection = sqlite3.connect(path, timeout=0.1)
        connection.execute('PRAGMA max_page_count=2048')
        connection.execute('CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, vector BLOB NOT NULL, digest BLOB NOT NULL)')
        return connection
    except (OSError, ValueError, sqlite3.Error):
        if connection is not None:
            connection.close()
        LOG.warning('Appearance cache unavailable. Computing features directly.')
        return None


def _cached_vector(store, key, dimension):
    if store is None or not key:
        return None
    try:
        row = store.execute('SELECT vector,digest FROM vectors WHERE key=?', (key,)).fetchone()
        if row is None:
            return None
        raw, digest = row
        if not isinstance(raw, bytes) or len(raw) != dimension * 4 or hashlib.sha256(key.encode() + raw).digest() != digest:
            return None
        vector = np.frombuffer(raw, dtype='<f4')
        if np.isfinite(vector).all() and abs(float(np.linalg.norm(vector)) - 1) < 1e-4:
            return vector
    except sqlite3.Error:
        LOG.warning('Cannot read appearance cache. Recomputing features.')
    return None


def _save_vectors(store, entries):
    if store is None or not entries:
        return
    try:
        with store:
            store.executemany('INSERT OR REPLACE INTO vectors VALUES (?,?,?)', entries)
            store.execute('DELETE FROM vectors WHERE rowid <= (SELECT rowid FROM vectors ORDER BY rowid DESC LIMIT 1 OFFSET 2048)')
    except sqlite3.Error:
        LOG.warning('Cannot persist appearance vectors. Using RAM cache.')


class SimilarityEngine:
    """Share GPU transfers only inside a serialized comparison."""
    def __init__(self, retain=False):
        self.torch = _dependencies()
        self.devices = set()
        self.resident = {}
        self.retain = retain
        self.store = None
        self.store_checked = False

    def release(self):
        if self.resident:
            for model in self.resident.values():
                model.to('cpu')
            self.resident.clear()
            self.torch.cuda.empty_cache()

    def _infer(self, kind, operation):
        """Move model only on a cache miss, preserve the original device policy."""
        torch = self.torch
        try:
            model = _model(kind)
            free = torch.cuda.mem_get_info()[0] if torch.cuda.is_available() else 0
            required = (1300 if kind == 'loftr' else 450)*1024**2
            if self.resident and kind not in self.resident and free < required:
                self.release()
                free = torch.cuda.mem_get_info()[0]
            device = 'cuda' if kind in self.resident or free >= required else 'cpu'
            moved = False
            def activate():
                nonlocal moved
                if not moved:
                    if kind in self.resident:
                        return
                    # Mark before moving: a partial CUDA allocation may still need cleanup.
                    moved = True
                    model.to(device)
                    if self.retain and device == 'cuda':
                        self.resident[kind] = model
            try:
                with torch.inference_mode():
                    result = operation(model, device, activate)
                self.devices.add(device)
                return result
            except torch.cuda.OutOfMemoryError:
                LOG.warning('GPU full during %s; retrying on CPU', kind)
                self.resident.pop(kind, None)
                model.to('cpu')
                torch.cuda.empty_cache()
                moved = False
                device = 'cpu'
                with torch.inference_mode():
                    result = operation(model, device, activate)
                self.devices.add(device)
                return result
            finally:
                if moved and kind not in self.resident:
                    model.to('cpu')
                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
        except Exception as exc:
            LOG.exception('Visual comparison model failed: %s', kind)
            raise ValueError(f'Không chạy được {kind}; chưa tự tính kiện mới. Xem cửa sổ backend.') from exc

    def embed(self, scene, boxes):
        prepared = {box['box_id']: appearance_views(scene, box) for box in boxes}
        torch = self.torch

        def run(model, device, activate):
            features = {}
            revision = getattr(model.config, '_commit_hash', None)
            if revision and not self.store_checked:
                self.store = _feature_store()
                self.store_checked = True
            pending = {}
            targets = {}
            for box_id, (views, quality) in prepared.items():
                features[box_id] = {'quality': quality}
                for branch, image in views.items():
                    key=(str(ScopedPath()),ENGINE_VERSION,MODEL_ID,id(model),device,_input_key(np.asarray(image)))
                    if key in _FEATURE_CACHE:
                        _FEATURE_CACHE.move_to_end(key)
                        features[box_id][branch] = _FEATURE_CACHE[key]
                        continue
                    disk_key = None
                    if self.store is not None:
                        disk_key = ':'.join((ENGINE_VERSION, MODEL_ID, revision, 'rgb224-v1', device, key[-1]))
                        cached = _cached_vector(self.store, disk_key, model.config.hidden_size)
                        if cached is not None:
                            features[box_id][branch] = _remember(_FEATURE_CACHE, key, lambda: cached, _FEATURE_LIMIT)
                            continue
                    pending[key] = (image, disk_key)
                    targets.setdefault(key, []).append((box_id, branch))
            keys = list(pending)
            for start in range(0, len(keys), 8):
                batch = keys[start:start+8]
                activate()
                inputs = _PROCESSOR(images=[pending[k][0] for k in batch], do_resize=False,
                                    do_center_crop=False, return_tensors='pt')
                result = model(**{k:v.to(device) for k,v in inputs.items()})
                vectors = result.last_hidden_state[:,0,:].float()
                norms = vectors.norm(dim=-1,keepdim=True)
                if not torch.isfinite(vectors).all().item() or (norms <= 1e-8).any().item():
                    raise ValueError('Đặc trưng DINOv2 không hợp lệ.')
                entries = []
                for key, vector in zip(batch, (vectors / norms).cpu().numpy(), strict=True):
                    arr = vector.copy()
                    arr.setflags(write=False)
                    _remember(_FEATURE_CACHE, key, lambda: arr, _FEATURE_LIMIT)
                    for box_id, branch in targets[key]:
                        features[box_id][branch] = arr
                    disk_key = pending[key][1]
                    if disk_key:
                        raw = arr.astype('<f4', copy=False).tobytes()
                        entries.append((disk_key, raw, hashlib.sha256(disk_key.encode() + raw).digest()))
                _save_vectors(self.store, entries)
            return features
        return self._infer('dino', run)

    def match_scenes(self, new, old):
        torch = self.torch

        def run(model, device, activate):
            matches = {}
            identical = same_scene_branches(new) and same_scene_branches(old)
            for branch in ('original', 'masked'):
                if branch == 'masked' and identical:
                    matches[branch] = matches['original']
                    continue
                a, b = new['scenes'][branch], old['scenes'][branch]
                key=(str(ScopedPath()),ENGINE_VERSION,id(model),device,_scene_key(a),_scene_key(b))
                def calculate():
                    activate()
                    tensors={f'image{i}':torch.from_numpy(d['gray'].astype(np.float32)/255)[None,None].to(device)
                             for i,d in enumerate((a,b))}
                    result=model(tensors)
                    p=result['keypoints0'].cpu().numpy().copy()
                    q=result['keypoints1'].cpu().numpy().copy()
                    confidence=result['confidence'].cpu().numpy()
                    good=(confidence>=.5)&inside(p,a['valid'])&inside(q,b['valid'])
                    pp,qq=p[good],q[good]
                    pp.setflags(write=False);qq.setflags(write=False)
                    return pp,qq
                matches[branch]=_remember(_MATCH_CACHE,key,calculate,_MATCH_LIMIT,_MATCH_BYTES)
            return matches
        return self._infer('loftr', run)


@contextmanager
def comparison_engine():
    with _LOCK:
        engine = SimilarityEngine(retain=True)
        try:
            yield engine
        finally:
            if engine.store is not None:
                engine.store.close()
            engine.release()


def same_scene_branches(scene):
    a,b=scene['scenes']['original'],scene['scenes']['masked']
    return np.array_equal(a['gray'],b['gray']) and np.array_equal(a['valid'],b['valid'])


def inside(points, mask):
    if not len(points):
        return np.zeros(0, bool)
    xy = np.rint(points).astype(int)
    valid = (xy[:, 0] >= 0) & (xy[:, 0] < mask.shape[1]) & (xy[:, 1] >= 0) & (xy[:, 1] < mask.shape[0])
    found = np.zeros(len(points), bool)
    found[valid] = mask[xy[valid, 1], xy[valid, 0]] > 0
    return found


def region_mask(scene, box, branch):
    h, w = scene['image'].shape[:2]
    x1, y1, x2, y2 = bounds(box, w, h)
    cache=scene.setdefault('_region_masks', {})
    key=(x1,y1,x2,y2,branch)
    if key in cache:
        return cache[key]
    mask = np.zeros((h, w), np.uint8)
    mask[math.ceil(y1):math.floor(y2), math.ceil(x1):math.floor(x2)] = 255
    mask &= scene['valid'] if branch == 'original' else scene['masked_valid']
    exclude_shared(mask, scene, box)
    profile=occlusion_profile(scene,box)
    if profile.get('foreground') is not None:
        l,t,r,b=math.floor(x1),math.floor(y1),math.ceil(x2),math.ceil(y2)
        apply_foreground(mask[t:b,l:r],profile)
    small = scene['scenes'][branch]['gray']
    mask = cv2.resize(mask, (small.shape[1], small.shape[0]), interpolation=cv2.INTER_NEAREST)
    result=cv2.erode(mask, np.ones((5, 5), np.uint8))
    # Bound memory even for sessions with many regions; eviction affects speed only.
    if len(cache)>=32:
        cache.pop(next(iter(cache)))
    cache[key]=result
    return result


def geometric_evidence(p, q, mask_a, mask_b):
    keep = inside(p, mask_a) & inside(q, mask_b)
    p, q = p[keep], q[keep]
    flags = np.zeros(len(p), bool)
    if len(p) >= 4:
        cv2.setRNGSeed(123)
        try:
            matrix, status = cv2.findHomography(p, q, cv2.RANSAC, 3.0)
            if matrix is not None and np.isfinite(matrix).all() and status is not None:
                flags = status.ravel().astype(bool)
        except cv2.error:
            pass
    count = int(flags.sum())
    ratio = count / max(1, len(p))
    coverage = []
    for pts, mask in ((p[flags], mask_a), (q[flags], mask_b)):
        area = np.zeros_like(mask)
        if len(pts) >= 3:
            cv2.fillConvexPoly(area, cv2.convexHull(pts.astype(np.float32)).astype(np.int32), 255)
        coverage.append(float(np.count_nonzero(area & mask) / max(1, np.count_nonzero(mask))))
    suspected = count >= 12 and ratio >= .5 and min(coverage) >= .08
    # Endpoints are returned in scene coordinates for inspection on the original image.
    return {'outcome': 'suspected_duplicate' if suspected else 'insufficient_evidence',
            'mutual_matches': len(p), 'inliers': count, 'inlier_ratio': round(ratio, 4),
            'coverage_new': round(coverage[0], 4), 'coverage_recorded': round(coverage[1], 4),
            'comparison_performed': True, 'method': 'LoFTR',
            'matched_points_new': p[flags][:60].tolist(),
            'matched_points_recorded': q[flags][:60].tolist()}


def compare_regions(new, old, box, reference, new_features, old_features, matches):
    if matches is None:
        raise ValueError('Thiếu kết quả ghép điểm; cần đối chiếu lại.')
    masks={branch:(region_mask(new,box,branch),region_mask(old,reference,branch))
           for branch in ('original','masked')}
    branches={'masked':geometric_evidence(*matches['masked'],*masks['masked'])}
    equivalent=(matches['original'] is matches['masked'] and
                all(np.array_equal(a,b) for a,b in zip(masks['original'],masks['masked'])))
    branches['original']=(branches['masked'] if equivalent else
                          geometric_evidence(*matches['original'],*masks['original']))
    original = float(np.clip(np.dot(new_features['original'], old_features['original']), -1, 1))
    masked = float(np.clip(np.dot(new_features['masked'], old_features['masked']), -1, 1))
    if not math.isfinite(original) or not math.isfinite(masked):
        raise ValueError('Điểm tương đồng không hợp lệ. Hãy đối chiếu lại.')
    quality_ok = new_features['quality']['quality_ok'] and old_features['quality']['quality_ok']
    same_marker = box.get('marker_id') is not None and box['marker_id'] == reference.get('marker_id')
    outcome, note = choose_outcome(original, masked, branches['masked'], quality_ok=quality_ok,
                                   same_marker=same_marker)
    if not quality_ok:
        failed = []
        for label, feature in [('Ảnh mới', new_features), ('Ảnh trước', old_features)]:
            if not feature['quality']['quality_ok']:
                failed.append(label + ': ' + feature['quality'].get('reason', 'Không đủ bề mặt để đối chiếu.'))
        note = ' '.join([*failed, note])
    # Keep original non-label geometry for audit only.
    if matches['original'] is matches['masked']:
        original_surface = branches['masked']
    elif all(np.array_equal(a,b) for a,b in zip(masks['original'],masks['masked'])):
        original_surface = branches['original']
    else:
        original_surface = geometric_evidence(*matches['original'],*masks['masked'])
    return {**branches['masked'], 'outcome': outcome, 'note': note,
            'branches': branches, 'original_nonlabel_geometry': original_surface,
            'evidence_strength': ('geometry' if branches['masked']['outcome']=='suspected_duplicate' else
                                  'appearance_only' if outcome=='suspected_duplicate' else 'uncertain'),
            'evaluation_status': 'usable' if quality_ok else 'insufficient_surface',
            'appearance': {'original': original, 'masked': masked},
            'quality': {'new': new_features['quality'], 'recorded': old_features['quality']},
            'occlusion': {'new':surface_metadata(new,box),'recorded':surface_metadata(old,reference)},
            'scene_matches': {key: len(value[0]) for key, value in (matches or {}).items()},
            'geometry_skipped': False,
            'matching_policy': 'full_scene_then_region_endpoint_filter',
            'mask_warning': None if new['auto_mask_count']+new['manual_mask_count'] and old['auto_mask_count']+old['manual_mask_count']
                            else 'Có ảnh chưa phát hiện marker; nhãn chưa đọc được cần che thủ công nếu có.',
            'point_coordinate_scale': {'new': new['scale'].tolist(), 'recorded': old['scale'].tolist()}}


def main():
    """Preload/check dependencies in an independent process, without a database."""
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--check-models', action='store_true', required=True)
    parser.parse_args()
    with comparison_engine() as engine:
        print(f'PyTorch: {engine.torch.__version__}', flush=True)
        for kind in ('dino', 'loftr'):
            print(f'Loading {kind} on CPU for readiness check...', flush=True)
            _model(kind)
            print(f'{kind}: ready', flush=True)
    print('Models ready. No inventory data read or written.', flush=True)


if __name__ == '__main__':
    main()
