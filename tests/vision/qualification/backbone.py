"""Evaluation-only, bounded reuse of independent LoFTR features within one gallery."""
from collections import OrderedDict
from copy import copy
from hashlib import sha256

import torch


class CachedFeatures(torch.nn.Module):
    def __init__(self,base,budget=512*1024**2):
        super().__init__()
        self.base = base
        self.budget = budget
        self.entries = OrderedDict()
        self.used = 0

    def clear(self):
        self.entries.clear()
        self.used = 0

    def forward(self,x):
        if self.base.training or torch.is_grad_enabled() or len(x)!=2 or x.dtype!=torch.float32:
            return self.base(x)
        # Kornia concatenates two equally sized scenes before the independent CNN.
        # Keep the original batch on every miss. Do not reuse pair-dependent attention.
        inputs = x.detach().contiguous().cpu().numpy()
        keys = [(x.device,tuple(x.shape),sha256(a).digest()) for a in inputs]
        if all(key in self.entries for key in keys):
            for key in keys:
                self.entries.move_to_end(key)
            return [torch.cat(blocks) for blocks in zip(*(self.entries[k][0] for k in keys))]
        result = self.base(x)
        for index,key in enumerate(keys):
            if key in self.entries:
                self.entries.move_to_end(key)
                continue
            cost = sum(t[0].numel()*t.element_size() for t in result)
            if cost>self.budget:
                continue
            while self.used+cost>self.budget:
                self.used -= self.entries.popitem(last=False)[1][1]
            if x.is_cuda and torch.cuda.mem_get_info(x.device)[0]<cost+768*1024**2:
                continue
            self.entries[key] = tuple(t[index:index+1].clone() for t in result),cost
            self.used += cost
        return result


class GalleryEngine:
    """Bind a private backbone to a shallow model copy. Keep shared modules untouched."""
    def __init__(self,engine):
        self.engine = engine
        self.torch = engine.torch
        self.embed = engine.embed
        self.local = None

    def match_scenes(self,a,b):
        return type(self.engine).match_scenes(self,a,b)

    def _infer(self,kind,operation):
        def run(model,device,activate):
            if device!='cuda' or kind!='loftr' or model.training:
                if self.local is not None:
                    self.local.backbone.clear()
                return operation(model,device,activate)
            if self.local is None or self.local.backbone.base is not model.backbone:
                self.local = copy(model)
                self.local._modules = model._modules.copy()
                self.local.backbone = CachedFeatures(model.backbone)
            try:
                return operation(self.local,device,activate)
            except torch.cuda.OutOfMemoryError:
                self.local.backbone.clear()
                raise
        return self.engine._infer(kind,run)
