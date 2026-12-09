"""Verify draft/pool portrait identity despite dimming and different tile margins."""
from collections import OrderedDict
from dataclasses import dataclass, field
from functools import lru_cache
import hashlib,threading,time,zipfile,cv2,numpy as np
from PIL import Image
from swmanager.world_arena_assets import PortraitIndex
from swmanager.world_arena_adapter import WorldScreenAdapter


class _SharedCatalogIndex:
    """2026-11-11 memory: the SIFT catalog index (bank + FLANN trees, ~400 MB)
    is a last-resort opponent hint. Load it in the background when first asked
    for, share it between accounts, and drop it after 20 idle minutes."""
    IDLE_SECONDS=1200

    def __init__(self,directory):
        self.directory=directory;self.lock=threading.Lock();self.index=None
        self.loading=False;self.failed=False;self.used=0.0;self.reaper=None
        self.match_lock=threading.Lock()   # SIFT/FLANN matching is shared by all accounts

    def get(self):
        """The index, or None while it loads (never blocks a live turn)."""
        with self.lock:
            self.used=time.monotonic()
            if self.index is not None or self.failed:return self.index
            if not self.loading:
                self.loading=True
                threading.Thread(target=self._load,name='catalog-portrait-index',daemon=True).start()
            return None

    def _load(self):
        try:index=PortraitIndex(self.directory,allow_build=False);failed=False
        except (OSError,ValueError,KeyError,zipfile.BadZipFile,cv2.error):index=None;failed=True
        with self.lock:
            self.index,self.failed,self.loading=index,failed,False
            if index is not None and self.reaper is None:
                self.reaper=threading.Thread(target=self._reap,name='catalog-portrait-reaper',daemon=True)
                self.reaper.start()

    def _reap(self):
        while True:
            time.sleep(60)
            with self.lock:
                if self.index is not None and time.monotonic()-self.used>=self.IDLE_SECONDS:
                    self.index=None;self.reaper=None
                    return


_SHARED_INDEXES={}
_SHARED_LOCK=threading.Lock()


def _catalog_index(directory):
    with _SHARED_LOCK:
        holder=_SHARED_INDEXES.get(directory)
        if holder is None:holder=_SHARED_INDEXES[directory]=_SharedCatalogIndex(directory)
    return holder,holder.match_lock


@dataclass
class _CatalogProbe:
    next_inset: int = 0
    identities: set = field(default_factory=set)
    supporting_matches: int = 0
    strong_match: bool = False
    complete: bool = False
    identity: str | None = None


class CatalogOpponentPortraits:
    """Bounded full-catalog hints for opponent slots with no account reference."""
    INSETS = (0,4,8)

    def __init__(self,directory):
        self.holder,self.index_lock=_catalog_index(directory.resolve())
        self.results=OrderedDict()

    @property
    def index(self):
        return self.holder.get()

    def identify(self,portrait,deadline=None):
        if self.index is None:return None
        key=(portrait.shape,portrait.tobytes())
        if key not in self.results:
            if deadline is not None and time.perf_counter()>=deadline:return None
            self.results[key]=_CatalogProbe()
            if len(self.results)>64:self.results.popitem(last=False)
        else:self.results.move_to_end(key)
        probe=self.results[key]
        if not probe.complete:self._continue(Image.fromarray(portrait),probe,deadline)
        return probe.identity

    def _continue(self,image,probe,deadline):
        while probe.next_inset<len(self.INSETS):
            if deadline is not None and time.perf_counter()>=deadline:return
            if not self.index_lock.acquire(blocking=deadline is None):return
            try:
                inset=self.INSETS[probe.next_inset]
                crop=image.crop((inset,inset,image.width-inset,image.height-inset))
                index=self.index
                if index is None:return   # released or still loading: no hint this frame
                result=index.match(crop)
            finally:self.index_lock.release()
            probe.next_inset+=1
            if result.get('verified') is not True:continue
            ids=result.get('identities',[])
            probe.identities.update(ids)
            if len(probe.identities)>1:
                probe.complete=True
                return
            if len(ids)==1 and result.get('error',99)<32:
                probe.supporting_matches+=1
                probe.strong_match|=result['inliers']>=8 and result['error']<27
        probe.complete=True
        if len(probe.identities)==1 and (probe.supporting_matches>=2 or probe.strong_match):
            probe.identity=next(iter(probe.identities))

@lru_cache(maxsize=2)
def _dense_refs(directory):
    """Shared, read-only face patches for DenseCatalogPortraits (~0.8 s to build)."""
    import json
    catalog=json.loads((directory/'catalog.json').read_text(encoding='utf-8'))['monsters']
    by_image={}
    for monster in catalog.values():
        if monster.get('awaken_level') not in (1,2):continue
        by_image.setdefault(monster['image_filename'],[]).append(monster)
    ids=[];full=[];small=[]
    for name,monsters in sorted(by_image.items()):
        path=directory/'icons/monsters'/name
        if not path.is_file():continue
        raw=cv2.imdecode(np.frombuffer(path.read_bytes(),np.uint8),cv2.IMREAD_COLOR)
        if raw is None:continue
        sample=cv2.GaussianBlur(cv2.resize(raw[...,::-1],(100,100)).astype(np.float32),(3,3),0)
        patch=np.ascontiguousarray(sample[35:73,40:88])
        # Identical art (e.g. 1st/2nd awakening): the first awakening is the common pick.
        monsters.sort(key=lambda m:(m.get('awaken_level'),m['com2us_id']))
        ids.append(str(monsters[0]['com2us_id']));full.append(patch)
        small.append(cv2.resize(patch,(16,13),interpolation=cv2.INTER_AREA))
    return tuple(ids),tuple(full),tuple(small)


class DenseCatalogPortraits:
    """Opponent draft portraits vs every awakened catalog icon (face template + colour).

    2026-11-09: the SIFT catalog index identified almost no opponent (0 of 5 at
    the ban in 61% of 312 matches). The same face-template rule used for our own
    roster found 148/150 own draft portraits at ~40 ms each. Elemental variants
    share the face, so near-ties are decided by mean chromaticity.
    """
    SCORE=.84          # true draft portraits .87-.97; wrong-layout crops <.76
    CHROMA=.13         # catalog icons vs tinted draft tiles; variants are split by the closest colour
    VARIANT_BAND=.03   # candidates this close in shape are treated as variants
    COARSE_TOP=40
    RECHECK=.80        # a cached slot identity must still match this well
    # 2026-12-04 design 34 D1 fix 9: bright light-element / white portraits (light unicorn 21514, 19614) score
    # .80-.84 in shape on the washed ban screen while the next different monster is far below (.57-.68). Accept
    # them only when the top is alone in the variant band and leads every other family by LOW_MARGIN
    # (11-27~12-04 ban/pick frames: 168 new names, 0 wrong, 0 element variant; qa-native/recog-d1-20261203 ev6b).
    LOW_SCORE=.80
    LOW_MARGIN=.10

    def __init__(self,directory):
        from pathlib import Path
        self.ids,self.full,self.small=_dense_refs(Path(directory).resolve())
        self.slots={}

    @staticmethod
    def scene(portrait):
        sample=cv2.GaussianBlur(cv2.resize(portrait,(100,100)).astype(np.float32),(3,3),0)
        return np.ascontiguousarray(sample[25:96,29:99])

    # 2026-12-03 design 34 D1: ban-screen opponent tiles are drawn washed (selectable): actual ~= a*icon + b on all
    # three channels with a ~0.6, b ~90 (pick tiles: a ~0.46, b ~3). The mean chromaticity of a washed tile moves
    # toward grey, so the right monster failed CHROMA (.13-.34) and an element variant could win (34715 over 34712).
    WASH_A=(0.35,0.9)
    WASH_B=(40.0,140.0)

    @classmethod
    def washed_chroma(cls,actual,patch):
        """Chroma of (actual - b) / a for a shared (a, b) fitted to this icon patch, or None outside the wash regime."""
        x=patch.astype(np.float64).ravel();y=actual.astype(np.float64).ravel()
        if x.size!=y.size or x.size==0:return None
        vx=float(x.var())
        if vx<1.0:return None
        a=float(((x-x.mean())*(y-y.mean())).mean())/vx;b=float(y.mean())-a*float(x.mean())
        if not (cls.WASH_A[0]<=a<=cls.WASH_A[1] and cls.WASH_B[0]<=b<=cls.WASH_B[1]):return None
        return WorldScreenAdapter.chroma_distance(np.clip((actual-b)/a,0,255).astype(np.float32),patch)

    def score(self,scene,index):
        patch=self.full[index]
        _,value,_,xy=cv2.minMaxLoc(cv2.matchTemplate(scene,patch,cv2.TM_CCOEFF_NORMED))
        actual=scene[xy[1]:xy[1]+patch.shape[0],xy[0]:xy[0]+patch.shape[1]]
        chroma=WorldScreenAdapter.chroma_distance(actual,patch)
        try:
            washed=self.washed_chroma(actual,patch)
        except Exception:
            washed=None   # a refinement never stops the reader (11-26 rule): raw chroma as before
        return value,(washed if washed is not None else chroma)

    def low_score_ok(self,ranked):
        """Below SCORE: the top is alone in the variant band and leads every other monster family by LOW_MARGIN."""
        best=ranked[0]
        if best[0]<self.LOW_SCORE:return False
        if any(r[0]>=best[0]-self.VARIANT_BAND for r in ranked[1:]):return False
        family=self.ids[best[2]][:-1]
        other=next((r[0] for r in ranked[1:] if self.ids[r[2]][:-1]!=family),0.0)
        return best[0]-other>=self.LOW_MARGIN

    def identify(self,portrait,slot=None):
        """Return a com2us id or None. `slot` caches a verified answer per UI slot."""
        if not self.ids:return None
        scene=self.scene(portrait)
        cached=self.slots.get(slot) if slot is not None else None
        if cached is not None:
            value,chroma=self.score(scene,cached)
            if value>=self.RECHECK and chroma<=self.CHROMA:return self.ids[cached]
            self.slots.pop(slot,None)
        small=cv2.resize(scene,(scene.shape[1]//3,scene.shape[0]//3),interpolation=cv2.INTER_AREA)
        coarse=np.fromiter((cv2.minMaxLoc(cv2.matchTemplate(small,t,cv2.TM_CCOEFF_NORMED))[1] for t in self.small),
                           dtype=np.float32,count=len(self.small))
        ranked=[]
        for index in np.argsort(-coarse)[:self.COARSE_TOP]:
            value,chroma=self.score(scene,int(index))
            ranked.append((value,chroma,int(index)))
        ranked.sort(reverse=True)
        best=ranked[0]
        if best[0]<self.SCORE:
            try:
                if not self.low_score_ok(ranked):return None
            except Exception:
                return None   # a refinement never stops the reader (11-26 rule): unknown as before
        variants=[r for r in ranked if r[0]>=best[0]-self.VARIANT_BAND]
        choice=min(variants,key=lambda r:r[1])
        if choice[1]>self.CHROMA:return None
        # Two different colour-compatible faces this close stay unknown.
        rivals=[r for r in variants if r is not choice and r[1]<=self.CHROMA and abs(r[1]-choice[1])<.004
                and abs(r[0]-choice[0])<.01]
        if rivals:return None
        if slot is not None:self.slots[slot]=choice[2]
        return self.ids[choice[2]]


class PortraitVerifier:
    def __init__(self,adapter):
        self.cache={};self.sift=cv2.SIFT_create(nfeatures=90,contrastThreshold=.015)
        self.mask=np.zeros((96,96),np.uint8);self.mask[24:81,12:94]=255;self.mask[62:,:32]=0
        self.refs={}
        for identity,path in adapter.profile['portraits'].items():
            raw=np.asarray(Image.open(adapter.root/path).convert('RGB').resize((96,96)))
            kp,des=self.sift.detectAndCompute(cv2.cvtColor(raw,cv2.COLOR_RGB2GRAY),self.mask)
            self.refs[identity]=(kp,des,adapter.portraits[identity])
        self.matcher=cv2.BFMatcher()

    def identify(self,portrait,candidates=None,tall=False):
        raw=cv2.resize(portrait,(96,96));key=(hashlib.sha1(raw[24:80,32:90].tobytes()).digest(),tuple(sorted(candidates or [])),tall)
        if key in self.cache:return self.cache[key]
        kp,des=self.sift.detectAndCompute(cv2.cvtColor(raw,cv2.COLOR_RGB2GRAY),self.mask)
        matches=[]
        if des is not None:
            sample=cv2.GaussianBlur(cv2.resize(portrait,(100,100)).astype(np.float32),(3,3),0)
            for identity,(rk,rd,ref) in self.refs.items():
                if (candidates is not None and identity not in candidates) or rd is None or len(rd)<2:continue
                good=[m for m,n in self.matcher.knnMatch(des,rd,k=2) if m.distance<.7*n.distance]
                if len(good)<5:continue
                transform,inliers=cv2.estimateAffinePartial2D(np.float32([rk[m.trainIdx].pt for m in good]),
                    np.float32([kp[m.queryIdx].pt for m in good]),method=cv2.RANSAC,ransacReprojThreshold=2)
                if transform is None or inliers.sum()<5:continue
                scale=float(np.hypot(transform[0,0],transform[0,1]))
                if not .65<scale<1.45 or abs(transform[0,1])>.25:continue
                best=None
                for factor in [.85,.9,1,1.1,1.15]:
                    patch=cv2.resize(ref[35:73,40:88],None,fx=factor,fy=factor)
                    scene=sample[12:94,8:100]
                    _,score,_,xy=cv2.minMaxLoc(cv2.matchTemplate(scene,patch,cv2.TM_CCOEFF_NORMED))
                    actual=scene[xy[1]:xy[1]+patch.shape[0],xy[0]:xy[0]+patch.shape[1]]
                    # Grayscale SIFT cannot separate elemental variants.
                    if WorldScreenAdapter.chroma_distance(actual,patch)>WorldScreenAdapter.CHROMA_LIMIT:continue
                    gain=float((actual*patch).sum()/max(1,(patch*patch).sum()))
                    if (not tall and gain>=.70 and WorldScreenAdapter.pixel_color_distance(actual,patch)
                            >WorldScreenAdapter.PIXEL_COLOR_LIMIT):continue
                    error=float(abs(actual-patch*gain).mean())/255/max(.35,gain)
                    admitted=(score>=.80 and error<.12) or (inliers.sum()>=10 and score>=.74 and error<.11)
                    if admitted and (best is None or score>best[0]):best=(score,error,gain)
                if best:matches.append((best[0],-best[1],identity,best[2],int(inliers.sum())))
        matches.sort(reverse=True)
        valid=bool(matches and (len(matches)==1 or matches[0][0]-matches[1][0]>.025
                               or matches[0][1]-matches[1][1]>.035))
        result=(matches[0][2],matches[0][3]) if valid else (None,None)
        if len(self.cache)>2048:self.cache.clear()
        self.cache[key]=result
        return result
