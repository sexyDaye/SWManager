"""Read the player's displayed World Arena result reward from saved evidence."""
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image,ImageOps

LABEL=(199,400,300,430)
AMOUNT=(368,396,418,431)  # own 명예훈장, below victory points; never opponent score
_TEMPLATE=None
_ZERO=None


def white(a):
    return ((a.min(2)>170)&(a.max(2)-a.min(2)<70)).astype(np.float32)


def reward_crops(path):
    global _TEMPLATE
    if _TEMPLATE is None:
        template=Path(__file__).resolve().parents[1]/'profiles/templates/world_arena/honor_reward_label.png'
        with Image.open(template) as im:_TEMPLATE=white(np.asarray(im.convert('RGB'),np.float32))
    if isinstance(path,Image.Image):im=path.convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
    else:
        with Image.open(path) as image:
            im=image.convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
    x,y,x2,y2=LABEL
    area=white(np.asarray(im.crop((x-2,y-2,x2+2,y2+2)),np.float32))
    _,_,(px,py),_=cv2.minMaxLoc(cv2.matchTemplate(area,_TEMPLATE,cv2.TM_SQDIFF))
    actual=area[py:py+_TEMPLATE.shape[0],px:px+_TEMPLATE.shape[1]]
    iou=np.logical_and(actual,_TEMPLATE).sum()/max(1,int(np.logical_or(actual,_TEMPLATE).sum()))
    if _TEMPLATE.sum()<150 or iou<.80:return None
    crop=ImageOps.grayscale(im.crop(AMOUNT))
    size=(round(crop.width*198/crop.height),198)
    return [crop.resize(size,Image.Resampling.LANCZOS),
            crop.point(lambda v:255 if v>170 else 0).resize(size,Image.Resampling.LANCZOS)]


def verified_zero(crop):
    """A lone round zero is often ignored by OCR; require its known glyph too."""
    global _ZERO
    if _ZERO is None:
        path=Path(__file__).resolve().parents[1]/'profiles/templates/world_arena/honor_reward_zero.png'
        with Image.open(path) as im:_ZERO=(np.asarray(im.convert('L'))>170).astype(np.float32)
    actual=(np.asarray(crop.convert('L').resize((_ZERO.shape[1],_ZERO.shape[0])))>170).astype(np.float32)
    return np.logical_and(actual,_ZERO).sum()/max(1,int(np.logical_or(actual,_ZERO).sum()))>=.94


def result_evidence(folder,account,result,known_fingerprint=None):
    """Latest readable own reward, with a fingerprint so late frames can retry."""
    latest=None
    # Result stages always keep numbered files, including after the rolling tail.
    for meta in sorted(Path(folder).glob('[0-9]*.json'),reverse=True):
        try:
            data=json.loads(meta.read_text(encoding='utf-8'))
            frame=data.get('frame') or {}
            if data.get('stage')!='result' or data.get('account')!=account:continue
            if frame.get('match_id') not in (None,Path(folder).name):continue
            if frame.get('result') not in (None,result):continue
            image=meta.with_suffix('.jpg')
            if not image.exists():continue
            fingerprint=f'{meta.name}:{meta.stat().st_mtime_ns}:{image.stat().st_mtime_ns}'
            if fingerprint==known_fingerprint:return meta.name,fingerprint,None
            if latest is None:latest=(meta.name,fingerprint,None)
            crops=reward_crops(image)
            if crops:return meta.name,fingerprint,crops
        except (OSError,ValueError,KeyError):continue
    return latest or (None,'no-result-frame',None)
