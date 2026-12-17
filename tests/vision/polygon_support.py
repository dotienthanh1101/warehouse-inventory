"""Pixel support for a target and optional independent occluder masks."""
import cv2
from polygon_regions import raster,rect


def visible_region(target,others,shape):
    support = raster(target,shape)
    x,y,r,b = rect(target['bounds'],shape)
    for other in others:
        l,t,u,v = rect(other['bounds'],shape)
        if x>=u or y>=v or r<=l or b<=t:
            continue
        if not other.get('polygon'):
            support[t:v,l:u] = 0
            continue
        # Cover segmentation edge uncertainty without expanding the original bounds.
        margin = max(2,round(.015*min(u-l,v-t)))
        footprint = raster(other,shape)[t:v,l:u]
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(margin*2+1,)*2)
        covered = cv2.dilate(footprint,kernel)
        support[t:v,l:u][covered>0] = 0
    return support
