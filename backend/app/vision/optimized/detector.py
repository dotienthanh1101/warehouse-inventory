import threading
from ..box_analysis import _contains, _touches
from contextvars import ContextVar
from functools import wraps
from time import perf_counter
from collections import Counter
import cv2
import numpy as np
import torch
from PIL import Image
from torchvision.ops import nms
from backend.app.vision.package_surface import refine_proposals, filter_prompt_proposals, surface_evidence
from backend.app.vision.proposal_review_candidate import PROMPTS, refine_for_review
from backend.app.vision.proposal_review_policy import area, intersection, iou
from transformers import AutoConfig, AutoModelForZeroShotObjectDetection, AutoProcessor

MODEL_ID = 'IDEA-Research/grounding-dino-tiny'
# Shape-neutral proposals. No requirement that an item be a cardboard carton.
PROMPT = 'a package. a bag. a pouch. a box. a bottle. a container.'
_model = None
_processor = None
_inference_lock = threading.Lock()
_split_processor_verified = None
_review_processor_verified = {}
_frame_features = ContextVar('grounding_frame_features', default=None)


def _sample_pyramid(value, sizes, locations, weights):
    """Write each pyramid level straight into the common reduction buffer."""
    _, queries, heads, levels, points, _ = locations.shape
    channels = value.shape[-1]
    grids = locations.mul(2).sub_(1).permute(3, 2, 1, 4, 0, 5).contiguous()
    grids = grids.view(levels, heads, queries, points, 2)
    samples = value.new_empty((heads, channels, queries, levels, points))
    pieces = value.split([height * width for height, width in sizes], dim=1)
    for level, (piece, (height, width)) in enumerate(zip(pieces, sizes)):
        plane = piece.reshape(height, width, heads, channels).permute(2, 3, 0, 1).contiguous()
        # Bilinear interpolation, zero padding, align_corners=False.
        torch.ops.aten.grid_sampler_2d.out(plane, grids[level], 0, 0, False,
                                          out=samples[:, :, :, level])
    samples.mul_(weights[0].transpose(0, 1).unsqueeze(1))
    reduced = samples.flatten(-2).sum(-1)
    return reduced.reshape(1, heads * channels, queries).transpose(1, 2).contiguous()


def _verified_sampling(forward, state):
    """Check exact parity once per detector, retaining the library fallback."""
    @wraps(forward)
    def run(*args, **kwargs):
        if (state['enabled'] is False or len(args) != 7 or kwargs
                or not torch.is_inference_mode_enabled()):
            return forward(*args, **kwargs)
        value, _, sizes, _, locations, weights, _ = args
        if (value.ndim != 4 or value.shape[0] != 1 or locations.ndim != 6
                or locations.shape[0] != 1 or locations.shape[-1] != 2
                or locations.shape[2] != value.shape[2] or len(sizes) != locations.shape[3]
                or weights.shape != locations.shape[:-1]
                or any(x.dtype != torch.float32 or not x.is_cuda for x in (value, locations, weights))):
            return forward(*args, **kwargs)
        try:
            result = _sample_pyramid(value, sizes, locations, weights)
        except (AttributeError, RuntimeError, TypeError, ValueError):
            state['enabled'] = False
        else:
            if state['enabled'] is None:
                original = forward(*args, **kwargs)
                state['enabled'] = torch.equal(original, result)
                return original
            return result
        return forward(*args, **kwargs)
    return run


def _reuse_backbone(forward):
    """Keep one exact visual input per analysis. Text still runs for every prompt."""
    @wraps(forward)
    def run(*args, **kwargs):
        cache = _frame_features.get()
        if (cache is None or len(args) != 2 or kwargs or not torch.is_inference_mode_enabled()
                or not all(isinstance(arg, torch.Tensor) for arg in args)):
            return forward(*args, **kwargs)
        pixels, mask = args
        if cache:
            old_pixels, old_mask, features, positions = cache
            if (pixels.device == old_pixels.device and mask.device == old_mask.device
                    and pixels.dtype == old_pixels.dtype and mask.dtype == old_mask.dtype
                    and torch.equal(pixels, old_pixels) and torch.equal(mask, old_mask)):
                # Grounding DINO appends an extra pyramid level to the position list.
                return list(features), list(positions)
            cache.clear()
        result = forward(pixels, mask)
        if (isinstance(result, tuple) and len(result) == 2
                and all(isinstance(part, list) for part in result)):
            cache.extend((pixels, mask, tuple(result[0]), tuple(result[1])))
        return result
    return run


def _same_processor_inputs(a,b):
    return set(a)==set(b) and all(
        isinstance(a[k],torch.Tensor) and isinstance(b[k],torch.Tensor)
        and a[k].dtype==b[k].dtype and a[k].shape==b[k].shape
        and torch.equal(a[k],b[k]) for k in a)


def _prompt_inputs(image, attempts):
    """Reuse image preprocessing only after exact CPU tensor parity has passed.

    Model forwards remain separate: no increased batch size or VRAM demand.
    The first frame verifies all prompt branches against the legacy processor.
    Unknown processor versions automatically keep the original path.
    """
    global _split_processor_verified
    options={'size':{'shortest_edge':640,'longest_edge':960},'return_tensors':'pt'}
    def combined(prompt):
        return _processor(images=image,text=prompt,**options)
    if _split_processor_verified is False:
        for prompt,_ in attempts:yield combined(prompt)
        return
    try:
        visual=dict(_processor.image_processor(images=image,**options))
        if not visual or not set(visual).issubset({'pixel_values','pixel_mask'}) or 'pixel_values' not in visual:
            raise ValueError('Unexpected image processor keys')
        text=[dict(_processor(text=prompt,return_tensors='pt')) for prompt,_ in attempts]
        if any(not t or set(t)&set(visual) or 'input_ids' not in t for t in text):
            raise ValueError('Unexpected text processor keys')
        merged=[{**visual,**t} for t in text]
        if _split_processor_verified is None:
            reference=[combined(prompt) for prompt,_ in attempts]
            _split_processor_verified=all(_same_processor_inputs(a,b) for a,b in zip(reference,merged))
            if not _split_processor_verified:
                yield from reference
                return
        yield from merged
    except (AttributeError,TypeError,ValueError,RuntimeError,KeyError):
        _split_processor_verified=False
        for prompt,_ in attempts:yield combined(prompt)


def _load_model(*, local_only=False):
    """Called under _inference_lock by both preload and the first real request."""
    global _model, _processor
    if _model is None:
        config = AutoConfig.from_pretrained(MODEL_ID, local_files_only=local_only)
        config.disable_custom_kernels = True
        device = 'cuda' if torch.cuda.is_available() else 'cpu'
        _processor = AutoProcessor.from_pretrained(MODEL_ID, local_files_only=local_only)
        _model = AutoModelForZeroShotObjectDetection.from_pretrained(
            MODEL_ID, config=config, use_safetensors=True, local_files_only=local_only).to(device).eval()
        backbone = getattr(getattr(_model, 'model', None), 'backbone', None)
        if device == 'cuda' and backbone is not None and hasattr(backbone, 'position_embedding'):
            backbone.forward = _reuse_backbone(backbone.forward)
            sampling_state = {'enabled': None}
            encoder = getattr(_model.model, 'encoder', None)
            for layer in encoder.modules() if encoder is not None else ():
                if type(layer).__name__ == 'MultiScaleDeformableAttention':
                    layer.forward = _verified_sampling(layer.forward, sampling_state)


def _propose(frame, diagnostics=None, markers=()):
    diagnostics = diagnostics if diagnostics is not None else []
    _load_model()
    image = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
    attempts = [
        (PROMPT, .35),
        ('a cardboard box. a paper box.', .25),
        ('a plastic bag. a paper bag. a pouch. a parcel.', .25),
        ('a bottle. a container.', .25),
    ]
    rows = []
    device=next(_model.parameters()).device
    visual_on_device={}
    for number, ((prompt,threshold),prepared) in enumerate(zip(attempts,_prompt_inputs(image,attempts))):
        inputs={}
        for k,v in prepared.items():
            previous=visual_on_device.get(k)
            if k in ('pixel_values','pixel_mask') and previous is not None and previous[0] is v:
                inputs[k]=previous[1]
            else:
                inputs[k]=v.to(device)
                if _split_processor_verified is True and k in ('pixel_values','pixel_mask'):visual_on_device[k]=(v,inputs[k])
        with torch.inference_mode():
            out = _model(**inputs)
        result = _processor.post_process_grounded_object_detection(
            out, inputs['input_ids'], threshold=threshold, text_threshold=.20,
            target_sizes=[(image.height, image.width)])[0]
        boxes = result['boxes'].detach().float().cpu()
        scores = result['scores'].detach().float().cpu()
        boxes[:, 0::2] = boxes[:, 0::2].clamp(0, image.width)
        boxes[:, 1::2] = boxes[:, 1::2].clamp(0, image.height)
        valid = (boxes[:, 2] > boxes[:, 0]) & (boxes[:, 3] > boxes[:, 1])
        boxes, scores = boxes[valid], scores[valid]
        diagnostics.append({'prompt': prompt, 'threshold': threshold,
                            'candidate_count': len(boxes),
                            'highest_model_score': round(float(out.logits.sigmoid().max().item()), 4)})
        family = ('primary', 'box', 'bag', 'container')[number]
        rows.extend({'bounds': b, 'score': float(s), 'family': family}
                    for b, s in zip(boxes.tolist(), scores.tolist()))
        # Do not keep previous forward activations alive during the next forward.
        del out,result,inputs,boxes,scores,valid
    # A first detection does not prove that all units in the frame were found.
    # Expanded-prompt candidates need independent prompt-family support unless
    # a real detected marker protects the region. No ground truth is consulted.
    rows = filter_prompt_proposals(rows, markers, diagnostics)
    if not rows:
        return []
    boxes = torch.tensor([row['bounds'] for row in rows], dtype=torch.float32)
    scores = torch.tensor([row['score'] for row in rows], dtype=torch.float32)
    keep = nms(boxes, scores, .50)
    return [(boxes[i].tolist(), float(scores[i])) for i in keep]


def _review_inputs(image, view, variant, cache):
    """Reuse CPU image tensors on the same crop, after prompt-specific parity."""
    options={'size':{'shortest_edge':640,'longest_edge':960},'return_tensors':'pt'}
    prompt=(PROMPTS+GENERAL_PROMPTS)[variant]
    def combined():
        return dict(_processor(images=image,text=prompt,**options))
    visual=cache.get(tuple(view))
    key=(id(_processor),variant)
    if visual and _review_processor_verified.get(key) is not False:
        try:
            text=dict(_processor(text=prompt,return_tensors='pt'))
            if not text or set(text)&set(visual) or 'input_ids' not in text:
                raise ValueError('Unexpected split processor keys')
            merged={**visual,**text}
            if _review_processor_verified.get(key) is True:
                return merged
            reference=combined()
            _review_processor_verified[key]=_same_processor_inputs(reference,merged)
            return merged if _review_processor_verified[key] else reference
        except (AttributeError,TypeError,ValueError,RuntimeError,KeyError):
            _review_processor_verified[key]=False
    reference=combined()
    visual={k:v for k,v in reference.items() if k in ('pixel_values','pixel_mask')}
    if ('pixel_values' in visual and set(reference).issubset({'pixel_values','pixel_mask','input_ids','attention_mask','token_type_ids'}) and len(cache)<4):
        cache[tuple(view)]=visual
    return reference


def _predict_review_region(frame, view, variant, cache=None):
    l,t,r,b=view
    image=Image.fromarray(cv2.cvtColor(frame[t:b,l:r],cv2.COLOR_BGR2RGB))
    inputs=_review_inputs(image,view,variant,cache if cache is not None else {})
    inputs={k:v.to(next(_model.parameters()).device) for k,v in inputs.items()}
    with torch.inference_mode():
        prediction=_model(**inputs)
    result=_processor.post_process_grounded_object_detection(
        prediction,inputs['input_ids'],threshold=.30,text_threshold=.20,
        target_sizes=[(b-t,r-l)])[0]
    return list(zip(result['boxes'].detach().float().cpu().tolist(),
                    result['scores'].detach().float().cpu().tolist()))


# Additional general-object search does not alter the four established package prompts.
GENERAL_PROMPTS = (
    'a hand tool. pliers. scissors. a screwdriver. a device. a loose product.',
    'a separate physical item. a tool. an object. a product.',
)

def _defer_scene_envelope(anchors, markers, width, height, observations, diagnostics, review):
    """A broad secondary box enclosing smaller goods may be the scene itself."""
    if markers or len(anchors) < 2:
        return anchors
    outer, _ = max(anchors, key=lambda row: area(row[0]))
    left, top, right, bottom = outer
    edges = sum((left <= .03*width, top <= .03*height,
                 right >= .97*width, bottom >= .97*height))
    if edges < 2 or area(outer) < .60*width*height:
        return anchors
    others = [(box, score) for box, score in anchors if box != outer]
    if not others or any(area(box) > .45*area(outer) or
                         intersection(outer, box) < .9*area(box) for box, _ in others):
        return anchors
    if any(iou(outer, box) >= .5 for box, _ in observations):
        return anchors
    votes = {row['family'] for row in diagnostics if row.get('prompt_consensus') == 'kept'
             and iou(outer, row['bounds']) >= .5}
    if not votes or 'primary' in votes:
        return anchors
    # A single secondary proposal can be part of a larger item. Keep both
    # unless the primary prompt independently identifies the inner package.
    if len(others) == 1 and not any(
            row.get('prompt_consensus') == 'kept' and row['family'] == 'primary'
            and iou(others[0][0], row['bounds']) >= .65 for row in diagnostics):
        return anchors
    review.append({'region_id': f'scene-review-{len(review)+1}', 'bounds': list(outer),
                   'reason': 'near_full_frame'})
    diagnostics.append({'proposal_review': 'deferred_envelope', 'bounds': list(outer)})
    return others


def _corroborated_regions(anchors, markers, width, height, observations, diagnostics):
    """Recover disjoint packages supported by both package and general prompts."""
    if markers or len(anchors) < 2:
        return []
    candidates = [row for row in diagnostics if row.get('prompt_consensus') == 'rejected'
                  and row['score'] >= .35]
    added = []
    for row in sorted(candidates, key=lambda item: -item['score']):
        box = list(map(round, row['bounds']))
        x, y, r, b = box
        # Match supplemental_regions: a clipped fragment is not a new package.
        margin = max(2, round(.01 * min(width, height)))
        if not (margin <= x < r <= width-margin and margin <= y < b <= height-margin):
            continue
        if not .01*width*height <= area(box) <= .5*width*height:
            continue
        if any(intersection(box, a) >= .2*min(area(box), area(a)) for a, _ in anchors + added):
            continue
        if not any(score >= .30 and iou(box, other) >= .8 for other, score in observations):
            continue
        added.append((box, row['score']))
        if len(added) == 4:
            break
    return added


def supplemental_regions(frame, anchors, markers, predict, evidence_fn, diagnostics, observations=None):
    """Conservative disjoint candidates, always require human review."""
    h,w=frame.shape[:2]
    view=(0,0,w,h)
    def candidates(rows):
        result=[]
        for b,score in rows:
            if len(b)!=4 or not np.isfinite([*b,score]).all() or not .32<=score<=1:
                continue
            b=tuple(map(round,b))
            x,y,r,t=b
            # Exclude clipped scene edges, specks and background-sized regions.
            margin=max(2,round(.01*min(w,h)))
            if not (margin<=x<r<=w-margin and margin<=y<t<=h-margin):
                continue
            if not .002*w*h<=area(b)<=.55*w*h:continue
            if any(intersection(b,a)>=.20*min(area(b),area(a)) for a,_ in anchors):continue
            result.append((b,float(score)))
        return sorted(result,key=lambda row:-row[1])[:12]
    first=candidates(predict(view,2) if observations is None else observations)
    if not first:return []
    second=candidates(predict(view,3))
    added=[]
    for b,score in first:
        matches=[q for q in second if iou(b,q[0])>=.65]
        if not matches or any(intersection(b,a)>=.35*min(area(b),area(a)) for a,_ in added):continue
        evidence=evidence_fn(frame,list(b),markers)
        if not evidence.get('reliable') or evidence.get('empty') or evidence.get('marker_only'):continue
        added.append((list(b),score))
        diagnostics.append({'general_object':'manual_review','bounds':list(b),'score':score})
        if len(added)>=4:break
    return added


def clutter_regions(frame, anchors, markers, predict, evidence_fn, diagnostics):
    """Search overlapping local views only in textured scenes, with two prompt votes."""
    h,w=frame.shape[:2]
    # Bounded low-resolution texture estimate, independent of the model.
    sample=frame[np.linspace(0,h-1,144).astype(int)[:,None],
                 np.linspace(0,w-1,192).astype(int)].astype(np.float32)
    delta=np.linalg.norm(np.diff(sample,axis=1),axis=2)
    if min(h,w)<480 or np.mean(delta>=28)<.12:
        return []
    # Overlap the two views so goods near their seam are not clipped.
    views=([(0,0,round(.68*w),h),(round(.32*w),0,w,h)] if w>=h
           else [(0,0,w,round(.68*h)),(0,round(.32*h),w,h)])
    added=[]
    def proposals(view, rows):
        l,t,r,b=view
        margin=max(3,round(.015*min(r-l,b-t)))
        result=[]
        for raw,score in rows:
            if len(raw)!=4 or not np.isfinite([*raw,score]).all() or not .36<=score<=1:continue
            x,y,z,q=map(round,raw)
            if not (margin<=x<z<=r-l-margin and margin<=y<q<=b-t-margin):continue
            c=(x+l,y+t,z+l,q+t)
            if min(z-x,q-y)<24 or not .001*w*h<=area(c)<=.22*w*h:continue
            if any(iou(c,a)>=.45 or intersection(c,a)>=.72*min(area(c),area(a))
                   for a,_ in [*anchors,*added]):continue
            result.append((c,float(score)))
        return sorted(result,key=lambda x:-x[1])[:16]
    for view in views:
        first=proposals(view,predict(view,2))
        if not first:continue
        second=proposals(view,predict(view,3))
        for c,score in first:
            if not any(iou(c,q)>=.65 for q,_ in second):continue
            if any(iou(c,a)>=.45 or intersection(c,a)>=.72*min(area(c),area(a)) for a,_ in added):continue
            ev=evidence_fn(frame,list(c),markers)
            if not ev.get('reliable') or ev.get('empty') or ev.get('marker_only'):continue
            added.append((list(c),score))
            diagnostics.append({'general_object':'clutter_manual_review','bounds':list(c),'score':score})
            if len(added)>=8:return added
    return added


def warm_capture():
    """Initialize the cached model and kernels without reading a camera or creating a draft."""
    with _inference_lock:
        if _model is not None:
            return
        _load_model(local_only=True)
        if not torch.cuda.is_available():
            return
        token = _frame_features.set([])
        try:
            _propose(np.zeros((540,960,3), dtype=np.uint8))
        finally:
            _frame_features.reset(token)


def analyze_frame(frame, *, refine_review=True):
    token = _frame_features.set([])
    try:
        return _analyze_frame(frame, refine_review=refine_review)
    finally:
        _frame_features.reset(token)


def _analyze_frame(frame, *, refine_review=True):
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or frame.dtype != np.uint8:
        raise ValueError('Cần ảnh BGR uint8 ba kênh.')
    stage_start=perf_counter()
    height, width = frame.shape[:2]
    params = cv2.aruco.DetectorParameters()
    params.maxErroneousBitsInBorderRate = 0.0
    detector = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_250), params)
    corners, ids, _ = detector.detectMarkers(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
    markers = [{'detection_id': f'marker-{i+1}', 'marker_id': int(mid),
                'corners': corner.reshape(4, 2).tolist(), 'suggested_box_id': None,
                'status': 'unassigned', 'warnings': []}
               for i, (mid, corner) in enumerate(zip(ids.flatten(), corners))] if ids is not None else []
    warnings = []
    diagnostics = []
    detection_error = None
    marker_ms=1000*(perf_counter()-stage_start)
    stage_start=perf_counter()
    with _inference_lock:
        try:
            proposals = _propose(frame, diagnostics, markers)
        except (RuntimeError, OSError, ValueError) as error:
            proposals = []
            detection_error = f'{type(error).__name__}: {error}'
            print('[package-detection]', detection_error, flush=True)
            warnings.append('Chưa đề xuất được vùng vật thể; hãy khoanh đơn vị hàng trên ảnh.')
    propose_ms=1000*(perf_counter()-stage_start)
    stage_start=perf_counter()
    proposals = refine_proposals(frame, proposals, markers, diagnostics)
    surface_ms=1000*(perf_counter()-stage_start)
    stage_start=perf_counter()
    scene_review = []
    recovered = set()
    if refine_review and not detection_error:
        def surface(bounds):
            evidence=surface_evidence(frame,list(bounds),markers)
            return evidence['reliable'] and not (evidence['empty'] or evidence['marker_only'])

        review_inputs_cache = {}
        def predict(view,variant):
            with _inference_lock:
                return _predict_review_region(frame,view,variant,review_inputs_cache)

        proposals, scene_review, recovered = refine_for_review(
            frame,proposals,markers,diagnostics,predict,surface)

    general = set()
    if refine_review and not detection_error:
        try:
            observations = predict((0, 0, width, height), 2)
            proposals = _defer_scene_envelope(proposals, markers, width, height, observations,
                                               diagnostics, scene_review)
            extra=supplemental_regions(frame,proposals,markers,predict,surface_evidence,diagnostics,
                                       observations)
            general={tuple(b) for b,_ in extra}
            proposals.extend(extra)
            local=clutter_regions(frame,proposals,markers,predict,surface_evidence,diagnostics)
            general.update(tuple(b) for b,_ in local)
            proposals.extend(local)
            for box, score in _corroborated_regions(proposals, markers, width, height,
                                                    observations, diagnostics):
                if surface(box):
                    general.add(tuple(box))
                    proposals.append((box, score))
                    diagnostics.append({'general_object':'cross_prompt_review',
                                        'bounds':box, 'score':score})
        except (RuntimeError, OSError, ValueError, cv2.error) as error:
            diagnostics.append({'general_object':'unavailable','error_type':type(error).__name__})
            warnings.append('Không hoàn tất lượt tìm vật thể bổ sung; kiểm tra ảnh trước khi ghi.')
    diagnostics.append({'stage_timing_ms':{'marker':round(marker_ms,2),'proposals':round(propose_ms,2),
                        'surface':round(surface_ms,2),'review':round(1000*(perf_counter()-stage_start),2)},
                        'split_processor_verified':_split_processor_verified})
    boxes = [{'box_id': f'box-{i+1}', 'bounds': bounds, 'score': score,
              'marker_ids': [], 'suggested_marker_id': None,
              'status': 'unresolved', 'warnings': []}
             for i, (bounds, score) in enumerate(sorted(proposals, key=lambda p:p[0][0]))]
    for box in boxes:
        if tuple(box['bounds']) in general:
            box['warnings'].append('Vật thể bổ sung: xác nhận loại hàng và ranh giới trước khi ghi.')
        if tuple(box['bounds']) in recovered:
            box['warnings'].append('Có thể là kiện bị che. Kiểm tra ranh giới và loại hàng trước khi ghi.')
    if refine_review:
        for i, box in enumerate(boxes):
            x1,y1,x2,y2 = box['bounds']
            if any(min(x2,b['bounds'][2]) > max(x1,b['bounds'][0])
                   and min(y2,b['bounds'][3]) > max(y1,b['bounds'][1])
                   for j,b in enumerate(boxes) if j != i):
                box['warnings'].append('Các vùng chồng lấn; cần kiểm tra ranh giới và danh tính từng kiện.')
    blocked = set()
    for marker in markers:
        points = np.float32(marker['corners'])
        containing = [i for i,b in enumerate(boxes) if _contains(b['bounds'], points)]
        touching = [i for i,b in enumerate(boxes) if _touches(b['bounds'], points)]
        if len(containing) == 1:
            owner = containing[0]
            boxes[owner]['marker_ids'].append(marker['marker_id'])
            marker['suggested_box_id'] = boxes[owner]['box_id']
            marker['status'] = 'assigned'
            if len(touching) > 1:
                message = 'Marker giao với vùng vật thể khác; kiểm tra đơn vị hàng sở hữu marker.'
                boxes[owner]['warnings'].append(message)
                marker['warnings'].append(message)
                marker['status'] = 'assigned_with_warning'
            if any(r['reason']=='covered_marker_frame' and _contains(r['bounds'],points)
                   for r in scene_review):
                message = 'Hai khung bao cùng marker. Kiểm tra khung kiện trước khi ghi.'
                boxes[owner]['warnings'].append(message)
                marker['warnings'].append(message)
                marker['status'] = 'assigned_with_warning'
        else:
            blocked.update(touching)
            marker['warnings'].append('Chưa xác định ranh giới đơn vị hàng mang marker; hãy khoanh/gán thủ công.')
    for i, box in enumerate(boxes):
        if box['score'] < .35:
            box['warnings'].append('Vùng được tìm ở ngưỡng mở rộng; kiểm tra khung đề xuất.')
        mids = set(box['marker_ids'])
        if len(mids) == 1 and i not in blocked and tuple(box['bounds']) not in general:
            box['suggested_marker_id'] = next(iter(mids))
            box['status'] = 'proposed_with_warning' if box['warnings'] else 'proposed'
        else:
            box['warnings'].append('Cần xác định mã và ranh giới của đơn vị hàng.')
    pending = sum(b['status'] != 'proposed' for b in boxes)
    empty_background = not boxes and any(
        d.get('proposal_review')=='discarded_empty_full_frame' for d in diagnostics)
    if not boxes:
        if empty_background:
            warnings.append('Không phát hiện kiện trong ảnh.')
        else:
            warnings.append('Chưa có vùng đơn vị hàng. Khoanh toàn bộ từng vật, không chỉ riêng marker.')
    if pending:
        warnings.append(f'Có {pending} vùng đơn vị hàng cần kiểm tra.')
    if empty_background:
        warnings.append('Nếu kiện hàng phủ kín ảnh, hãy chụp lại rộng hơn hoặc thêm vùng thủ công.')
    if any(m['suggested_box_id'] is None for m in markers):
        warnings.append('Có marker chưa được gán vào đơn vị hàng.')
    if scene_review:
        warnings.append('Có đề xuất tách riêng. Kiểm tra ở mục Khung nghi vấn.')
    counts = Counter(b['suggested_marker_id'] for b in boxes if b['suggested_marker_id'] is not None)
    return {'analysis_version': ('marker-package-prompt-consensus-v7'
                                 if refine_review else 'marker-package-prompt-consensus-v5'),
            **({'scene_review': scene_review} if scene_review else {}),
            **({'empty_background_detected': True} if empty_background else {}),
            'detection_diagnostics': diagnostics, 'detection_error': detection_error, 'width': width, 'height': height,
            'review_status': 'draft', 'requires_attention': bool(warnings),
            'boxes': boxes, 'markers': markers, 'warnings': warnings,
            'summary': {'detected_boxes': len(boxes), 'detected_markers': len(markers),
                        'clear_proposals': sum(b['status']=='proposed' for b in boxes),
                        'warning_proposals': sum(b['status']=='proposed_with_warning' for b in boxes),
                        'unresolved_boxes': sum(b['status']=='unresolved' for b in boxes),
                        'proposed_counts_by_marker_id': dict(sorted(counts.items()))},
            'inventory_recorded': False}
