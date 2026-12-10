"""Read visible red-bordered debuff tiles, associated with observed HP bars.

This reports counts, never invented effect names. A colored arrow, buff, model
texture or missing icon does not establish a particular debuff or immunity.
"""
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
from swmanager.world_arena_screen import normalized,HP_BAR_FULL_PIXELS

TEMPLATES=Path(__file__).resolve().parents[1]/'profiles/templates/world_arena'
# Icon cores (48px tile, border and stack digit excluded), matched with a small
# shift search. 2026-11-09 live tiles: defense break <=.088 vs others >=.199;
# invincible <=.099 vs others >=.141.
NAMED_ICONS={'defense_break':('status_defense_break.png',.15,'debuffs'),
             'invincible':('status_invincible.png',.12,'buffs'),
             'defend':('status_defend.png',.12,'buffs'),
             # 2026-11-25 design 25 §14: compared with the official icons (swarfarm, downloaded with
             # the user's OK) the old 'soul protection' wings tile (옥절 63b9e777) is IMMUNITY; real soul
             # protection is wings + cross. The blue cross tile is RECOVERY (continuous heal).
             'immunity':('status_immunity.png',.10,'buffs'),
             'soul_protection':('status_soul_protection.png',.15,'buffs'),
             'shield':('status_shield.png',.12,'buffs'),
             'recovery':('status_recovery.png',.06,'buffs'),
             'provoke':('status_provoke.png',.14,'debuffs'),
             'threat':('status_threat.png',.13,'buffs'),
             # 2026-11-25 §14: cut from real ally strips (qa-native/world-arena-20261031 match5-turn,
             # match18-current, ally-care) where the official icon alone missed or confused them
             # (brand vs attack break, silence, stun, glancing).
             'glancing':('status_glancing.png',.12,'debuffs'),'speed_up':('status_speed_up.png',.12,'buffs'),
             'slow':('status_slow.png',.12,'debuffs'),'attack_break':('status_attack_break.png',.12,'debuffs'),
             'brand':('status_brand.png',.12,'debuffs'),'silence':('status_silence.png',.12,'debuffs'),
             'stun':('status_stun.png',.12,'debuffs'),'cleanse_block':('status_cleanse_block.png',.12,'debuffs'),
             'unrecoverable':('status_unrecoverable.png',.12,'debuffs'),'attack_up':('status_attack_up.png',.12,'buffs')}
# Every other buff/debuff of rta_local/status_catalog.py from its official icon: game tiles match
# their own icon at .065-.13 with >= .077 to the next icon (262 evidence tiles), so .15 + margin .04.
SWARFARM=Path(__file__).resolve().parents[1]/'data-reference/status-icons-swarfarm'
SWARFARM_LIMIT=.15
MARGIN=.04


STRIP_SPAN=130   # normalized px from an HP bar start that its status strip may use
# 2026-12-05 09:4x 옥절 f7519274 (user: "무적인데 왜때리는거야 ?"): the top turn gauge (normalized x ~292-708,
# y 23-41) covers the upper third of the status icons of the two back-centre enemies. Their invincible tiles
# scored .157/.167 (limit .12) and were missed while all 4 enemies were invincible. Such cells are compared on
# the visible rows below the gauge only: right icon .058-.084, next icon >= .18 on the evidence frames.
GAUGE=(290,710,42)   # x0, x1, first row below the gauge (normalized 1000x562)
PARTIAL_LIMIT=.12


class StatusIcons:
    """Named enemy status icons on the status strip above a verified HP bar."""
    def __init__(self):
        self.cores={}
        for name,(file,limit,kind) in NAMED_ICONS.items():
            path=TEMPLATES/file
            if path.exists():
                t=np.asarray(Image.open(path).convert('RGB'),np.float32)
                self.cores[name]=(t[6:40,6:40],limit,kind)
        from rta_local.status_catalog import STATUS
        for name,info in STATUS.items():
            path=SWARFARM/(info['icon']+'.png')
            if name in self.cores or not path.exists():continue
            im=Image.open(path).convert('RGBA');bg=Image.new('RGBA',im.size,(20,20,20,255));bg.alpha_composite(im)
            t=np.asarray(bg.convert('RGB').resize((48,48),Image.LANCZOS),np.float32)
            self.cores[name]=(t[6:40,6:40],SWARFARM_LIMIT,info['kind']+'s')
        self.small={n:cv2.resize(c,(17,17),interpolation=cv2.INTER_AREA) for n,(c,_,_) in self.cores.items()}
        # 2026-12-10 design 41: the coarse pre-selection ran one matchTemplate per icon per cell (~1,600 calls a frame,
        # 0.28-0.53 s at a turn start with three accounts). Same squared differences as one matrix product.
        self._names=list(self.small)
        self._stack=np.stack([self.small[n].reshape(-1) for n in self._names]).astype(np.float32) if self._names else None
        self._stack_sq=(self._stack**2).sum(1) if self._names else None

    def coarse(self,small,count=6):
        """The `count` icons whose 17x17 small template has the lowest TM_SQDIFF minimum on the 32x32 cell."""
        if self.__dict__.get('loop_coarse') or self._stack is None:
            return sorted(self.cores,key=lambda n:float(cv2.minMaxLoc(cv2.matchTemplate(small,self.small[n],cv2.TM_SQDIFF))[0]))[:count]
        win=np.lib.stride_tricks.sliding_window_view(small,(17,17,3)).reshape(-1,17*17*3)
        best=((win**2).sum(1)[:,None]+self._stack_sq[None,:]-2.0*(win@self._stack.T)).min(0)
        return [self._names[i] for i in np.argsort(best,kind='stable')[:count]]

    def cells(self,image,bar):
        """Named icons in the status strip above one bar: [(name, kind, x, y)] at 1000x562."""
        hits=[]
        if not self.cores:return hits
        sx,sy=image.size[0]/1000,image.size[1]/562
        bx,by=bar[0],bar[1]
        for row in range(2):
            for column in range(8):
                x=bx-4+column*25;y=by-28-row*25
                if x<0 or y<0 or x+24>1000:continue
                box=(round((x-4)*sx),round((y-4)*sy),round((x+28)*sx),round((y+28)*sy))
                cell=np.asarray(image.crop(box).resize((64,64))).astype(np.float32)
                # Speed (44 icons x 16 cells x 4 enemies per frame): an icon tile is saturated or
                # bright; plain background is skipped, then only the 6 coarse-nearest icons are matched.
                mid=cell[12:52,12:52]
                if mid.std()<28 and (mid.max(2)-mid.min(2)).mean()<40:continue
                cut=max(0,GAUGE[2]-y) if x+24>GAUGE[0] and x<GAUGE[1] else 0
                # 1-10 hidden rows: visible rows only. More hidden rows leave too little icon for that (cut 13 read a
                # false stealth), so those cells keep the previous full comparison (a real immunity tile there is
                # still read: tests/test_kill_order_dealer_20261125 SoulProtection).
                if 0<cut<=10:
                    hit=self._partial(cell,cut)
                    if hit:hits.append((hit[0],hit[1],x,y))
                    continue
                small=cv2.resize(cell,(32,32),interpolation=cv2.INTER_AREA)
                near=self.coarse(small)
                scores=[]
                for name in near:
                    core,limit,kind=self.cores[name]
                    _,_,(px,py),_=cv2.minMaxLoc(cv2.matchTemplate(cell,core,cv2.TM_SQDIFF))
                    scores.append((float(np.abs(cell[py:py+34,px:px+34]-core).mean())/255,name,limit,kind))
                scores.sort()
                best=scores[0]
                second=next((d for d,n,_,_ in scores[1:] if n!=best[1]),1.0)
                # One icon per cell: the nearest template, only when clearly nearer than any other.
                if best[0]<=best[2] and second-best[0]>=MARGIN:
                    hits.append((best[1],best[3],x,y))
        return hits

    def _partial(self,cell,cut):
        """A cell whose top `cut` normalized rows are under the turn gauge: every icon core is compared on the
        rows below it only (icon top = cell row 8, core row j = cell row 14+j, 2 cell px per normalized px)."""
        k=max(0,2*cut-4);region=cell[8+2*cut:]
        if region.std()<28 and (region.max(2)-region.min(2)).mean()<40:return None   # plain background
        # Coarse pre-selection at half size (same as full cells): the 6 nearest icons are compared exactly.
        memo=self.__dict__.setdefault('_small_part',{})
        if k not in memo:
            memo[k]={n:cv2.resize(c[k:],(17,max(1,(34-k)//2)),interpolation=cv2.INTER_AREA) for n,(c,_,_) in self.cores.items()}
        small=cv2.resize(region,(32,region.shape[0]//2),interpolation=cv2.INTER_AREA)
        near=sorted(self.cores,key=lambda n:float(cv2.minMaxLoc(cv2.matchTemplate(small,memo[k][n],cv2.TM_SQDIFF))[0]))[:6]
        scores=[]
        for name in near:
            core,limit,kind=self.cores[name]
            part=core[k:]
            if region.shape[0]<part.shape[0]:return None
            _,_,(px,py),_=cv2.minMaxLoc(cv2.matchTemplate(region,part,cv2.TM_SQDIFF))
            scores.append((float(np.abs(region[py:py+part.shape[0],px:px+34]-part).mean())/255,name,min(limit,PARTIAL_LIMIT),kind))
        if not scores:return None
        scores.sort()
        best=scores[0]
        second=next((d for d,n,_,_ in scores[1:] if n!=best[1]),1.0)
        return (best[1],best[3]) if best[0]<=best[2] and second-best[0]>=MARGIN else None

    def scan(self,image,bar):
        """bar is (x,y,w,h) at 1000x562; returns {'debuffs':set(),'buffs':set()}."""
        found={'debuffs':set(),'buffs':set()}
        for name,kind,_,_ in self.cells(image,bar):found[kind].add(name)
        return found

    def turns(self,image,x,y):
        """Remaining turns: the yellow digit at the tile's lower right (design 25 §15 P1).
        Templates 1/2/3 cut from game tiles (status_digits.npz; normalised bounding box of the
        yellow stroke): right .08-.16 vs wrong >= .29. Anything else / unreadable -> 1."""
        if not hasattr(self,'digits'):
            path=TEMPLATES/'status_digits.npz'
            self.digits=dict(np.load(path)) if path.exists() else {}
        if not self.digits:return 1
        sx=image.size[0]/1000
        box=(round((x+13)*sx),round((y+11)*sx),round((x+25)*sx),round((y+25)*sx))
        c=np.asarray(image.crop(box).resize((48,56))).astype(float)
        m=((c[...,0]>170)&(c[...,1]>140)&(c[...,2]<130)).astype(np.uint8)
        # Low-resolution frames break a '2' into pieces: close small gaps first.
        m=cv2.morphologyEx(m,cv2.MORPH_CLOSE,np.ones((5,5),np.uint8))
        n,lab,st,_=cv2.connectedComponentsWithStats(m)
        if n<=1:return 1
        k=1+int(np.argmax(st[1:,4]));bx,by,bw,bh,_=st[k]
        if bh<6:return 1
        g=cv2.resize((lab[by:by+bh,bx:bx+bw]==k).astype(np.float32),(10,14),interpolation=cv2.INTER_AREA)
        d={int(name):float(np.abs(g-t).mean()) for name,t in self.digits.items()}
        best=min(d,key=d.get)
        return best if d[best]<=.22 else 1

    def scan_units(self,image,bars):
        """Statuses of several units at once (design 25 §14, allies): every icon goes to the bar
        that owns it (owner_distance), so a neighbour's strip never leaks in. bars: [(x,y)] at
        1000x562. Returns [{'buffs':set(),'debuffs':set()}] in the same order."""
        out=[{'buffs':set(),'debuffs':set(),'turns':{}} for _ in bars]
        seen=set()
        for bar in bars:
            for name,kind,x,y in self.cells(image,bar):
                if (x,y,name) in seen:continue
                seen.add((x,y,name))
                owner=min(range(len(bars)),key=lambda i:self.owner_distance(bars[i],x,y))
                out[owner][kind].add(name)
                out[owner]['turns'][name]=max(out[owner]['turns'].get(name,0),self.turns(image,x,y))
        return out

    @staticmethod
    def owner_distance(bar,x,y):
        """Same ownership metric as debuff tiles: strip just above, left-aligned to the bar.

        2026-11-20: only icons LEFT of a bar were penalised, so the invincible
        icon over the rightmost enemy (x = its bar - 4) belonged to the enemy to
        its left (no penalty, smaller height gap). That enemy was marked
        invincible and the really invincible one was attacked. A strip spans
        the bar start to ~5 icons (125 px) right of it; outside costs as much.
        """
        return abs((bar[1]-5)-(y+24))+max(0,bar[0]-6-x)*2+max(0,x-bar[0]-STRIP_SPAN)*2


class DebuffReader:
    # 2026-11-26 stale_frame (design 03 step 3): naming the icons of every enemy strip took ~210 ms on
    # every frame of our turn. Enemy statuses do not change while we choose, so within one own turn
    # (cache_key) the named icons are reused per HP bar position for CELL_TTL seconds; HP bars, red
    # debuff tiles and target matching still run on every frame.
    CELL_TTL=2.5           # 14:40: 1.0 s expired mid-turn on slow frames (live p50 jumped to 200-330 ms)

    def _cells(self,source,box,cache_key):
        import time
        now=time.monotonic()
        memo=getattr(self,'_cell_memo',None)
        if cache_key is None or not memo or memo[0]!=cache_key:
            memo=self._cell_memo=(cache_key,[])
        if cache_key is not None:
            for bx,by,at,cells in memo[1]:
                # bars bob vertically up to ~30 px with the monster animation; the left edge stays
                if abs(bx-box[0])<=10 and abs(by-box[1])<=40 and now-at<=self.CELL_TTL:
                    return cells
        cells=[(name,kind,x,y,self.icons.turns(source,x,y)) for name,kind,x,y in self.icons.cells(source,box)]
        if cache_key is not None:
            memo[1][:]=[m for m in memo[1] if not (abs(m[0]-box[0])<=10 and abs(m[1]-box[1])<=40)][-12:]
            memo[1].append((box[0],box[1],now,cells))
        return cells

    ENEMY_SLOTS=4          # World Arena / SWC: 5 picks - 1 ban = 4 enemies on the field
    DROP_CONFIRM=.30       # a fall of more than 30 %p of a bar needs a second frame

    def _stable_bars(self,bars,cache_key):
        """Enemy HP bars made stable within one match (design 25 §10, 2026-11-26, v3 14:30).

        Evidence: green combat text crossing a bar left pieces (9th match 6a254dc2: 14-22 %, uid 1->5->9);
        a speck near the 4th enemy read 7 % on the first turn (b466cd1f); a fixed narrow green pattern
        passed '3 frames' and became a ghost enemy at 6 % (dab1b57d); a bar whose right part was covered
        read .96 -> .06 -> .85 (다에 d1ee5c6f) and was attacked first.
        Rules:
          slot      one enemy bar = one LEFT EDGE (it bobs vertically up to ~30 px, shrinks from the right).
                    A slot is confirmed after 3 frames of a wide (>= half bar) reading; at most 4 confirmed.
          4 known   no new slots; anything not starting at a confirmed edge is dropped (pieces, icons, UI).
          < 4 known (match start, right after a restart) a narrow blob at no slot counts after 3 frames at
                    the same place; a wide one starts a pending slot.
          fragment  a component starting inside a known bar on its row -> dropped; if the bar had only
                    pieces this frame its last clean reading stands in.
          sudden    a reading more than 30 %p below the slot's accepted value needs a second consecutive
                    frame; until then the accepted value stands in (turn_min_hp only sees confirmed values).
        """
        match=cache_key[0] if isinstance(cache_key,tuple) and cache_key else None
        if match is None:return bars
        memo=getattr(self,'_bar_memo',None)
        if not memo or memo[0]!=match:
            memo=self._bar_memo=(match,[])
            self._narrow_seen={}
        known=memo[1];full=HP_BAR_FULL_PIXELS
        self._bar_tick=getattr(self,'_bar_tick',0)+1;tick=self._bar_tick
        ZONE=200               # enemy bars live in the top band (42-150 seen); the top ally bar sits at ~245
        wide=lambda b:b[2]>=full*.5 and b[3]>=6 and b[1]<ZONE
        confirmed=lambda:[k for k in known if k.get('hits',0)>=3]
        def at_edge(x,y,h,pool):
            return next((k for k in pool if abs(x-k['x'])<=5 and abs(y-k['y'])<=35 and h>=6),None)
        def inside(x,y,pool):
            return next((k for k in pool if abs(y-k['y'])<=12 and k['x']+5<x<=k['x']+full),None)
        full_set=len(confirmed())>=self.ENEMY_SLOTS
        # 1. learn / correct slot edges from wide readings (only while the 4 enemies are not all known)
        if not full_set:
            for bar in sorted((b for b in bars if wide(b)),key=lambda b:b[0]):
                x,y,w,h=bar
                slot=next((k for k in known if abs(y-k['y'])<=12 and x<=k['x']+5 and x+w>=k['x']-5),None)
                if slot is None:slot=at_edge(x,y,h,known)
                if slot is None and inside(x,y,known) is None:
                    known.append({'x':x,'y':y,'last':None,'hits':0,'tick':tick})
                elif slot is not None and x<slot['x'] and slot.get('hits',0)<3:slot['x']=x
            known[:]=[k for k in known if not any(o is not k and abs(k['y']-o['y'])<=12 and o['x']+5<k['x']<=o['x']+full
                                                  for o in known)]
        pool=confirmed() if full_set else known
        clean,fragmented,used=[],set(),set()
        for bar in bars:
            x,y,w,h=bar
            slot=at_edge(x,y,h,pool)
            if slot is not None:
                if id(slot) in used:continue                 # one reading per slot and frame
                used.add(id(slot))
                last=slot.get('last')
                if last and slot.get('hits',0)>=3 and (last[2]-w)/full>self.DROP_CONFIRM:
                    low=slot.get('low')
                    if not (low and abs(low[2]-w)<=full*.10 and slot.get('low_tick')==tick-1):
                        slot['low'],slot['low_tick']=bar,tick
                        clean.append(last);continue          # unconfirmed sudden drop: accepted value stands
                slot.pop('low',None)
                slot['y']=y;slot['last']=bar;slot['hits']=slot.get('hits',0)+1;slot['tick']=tick
                # an unconfirmed slot (first frames of a match) speaks only for a near-full bar: every enemy
                # starts full, and a first-frame piece read 54 % (dab1b57d) or 7 % (b466cd1f)
                if slot['hits']>=3 or w>=full*.85:clean.append(bar)
                continue
            piece=inside(x,y,pool)
            if piece is not None:
                fragmented.add(id(piece));continue           # a piece of a known bar (text / effect over it)
            if full_set:continue                             # all 4 enemies known: nothing else is an enemy bar
            if y>=ZONE:
                clean.append(bar);continue                   # outside the enemy band: unchanged, never a slot
            if w<full*.5:
                seen=self.__dict__.setdefault('_narrow_seen',{})
                if len(seen)>200:seen.clear()                # clear first, then count (14:00 KeyError)
                key=(round(x/6),round(y/12))
                seen[key]=seen.get(key,0)+1
                if seen[key]<3:continue
                known.append({'x':x,'y':y,'last':bar,'hits':1,'tick':tick})
                continue                                     # speaks once the slot is confirmed (3 hits)
            clean.append(bar)
        for k in pool:
            if id(k) in fragmented and id(k) not in used and k.get('last') and k.get('hits',0)>=3:
                clean.append(k['last'])                      # only pieces this frame: last clean reading
        if len(known)>24:                                    # keep the most recently seen slots
            known.sort(key=lambda k:-k.get('tick',0));del known[24:]
        return clean

    def _off_slot(self,unit,cache_key):
        """True for an enemy target with no HP bar that stands at none of the 4 confirmed enemy slots.

        2026-11-26 19:37 옥절 446d2a61: an extra 'enemy:0' (arrow ~(150,123), target (288,477) px) appeared on
        28 own-turn frames next to the 4 real enemies; with no bar its arrow-strip HP (3 px = 4 %) stood and it
        was picked as the finishing target 6 times. With all 4 enemies' bars known, a fifth target away from
        every slot is not an enemy on the field. Any doubt (slots unknown, error) keeps the target."""
        try:
            match=cache_key[0] if isinstance(cache_key,tuple) and cache_key else None
            memo=getattr(self,'_bar_memo',None)
            if match is None or not memo or memo[0]!=match:return False
            slots=[k for k in memo[1] if k.get('hits',0)>=3]
            if len(slots)<self.ENEMY_SLOTS:return False
            arrow=unit.get('arrow');point=unit.get('point')
            # Horizontal position only: a hit / knock-back animation moves a real enemy (bar and arrow
            # together) 60-85 px down from its slot (replay 3dacba2a, bee0d11e); its column stays.
            if arrow:
                near=any(abs(k['x']+42-arrow[0])<60 for k in slots)
            elif point:
                near=any(abs(k['x']+30-point[0])<60 for k in slots)
            else:return False
            if not near:
                seen=self.__dict__.setdefault('_off_slot_logged',set())
                key=(match,tuple(arrow or point))
                if key not in seen and len(seen)<64:
                    seen.add(key)
                    import logging
                    logging.getLogger('swmanager').info('enemy target %s at %s dropped: no HP bar and none of the 4 enemy slots',
                                                        unit.get('id'),arrow or point)
            return not near
        except Exception:
            import logging
            logging.getLogger('swmanager').exception('off-slot target check failed; target kept')
            return False

    def _slot_at(self,arrow,cache_key):
        """The confirmed enemy bar slot under a target arrow whose HP bar was not read this frame.

        2026-12-05 옥절 f7519274: 세아라 at 2 % HP had too little green to count as a bar, so her status strip
        (invincible 2 turns) was never read and she was attacked 4 turns in a row. Her slot (left edge known
        from earlier full readings) still locates the strip. Same arrow-to-bar relation as the bar match."""
        try:
            match=cache_key[0] if isinstance(cache_key,tuple) and cache_key else None
            memo=getattr(self,'_bar_memo',None)
            if match is None or not memo or memo[0]!=match:return None
            near=[k for k in memo[1] if k.get('hits',0)>=3 and abs(k['x']+42-arrow[0])<70 and 0<=k['y']-arrow[1]<=110]
            return min(near,key=lambda k:abs(k['x']+42-arrow[0]),default=None)
        except Exception:
            import logging
            logging.getLogger('swmanager').exception('enemy slot lookup failed; status strip skipped')
            return None

    def read(self,image,targets,raw=None,cache_key=None):
        im=normalized(image);r,g,b=[im[...,i].astype(float) for i in range(3)]
        red=((r>135)&(r>g*1.65)&(r>b*1.35)&(g<125)).astype(np.uint8)
        red[245:]=0
        # Bridge one-pixel gaps in compressed borders; do not join adjacent tiles.
        contours,_=cv2.findContours(red,cv2.RETR_EXTERNAL,cv2.CHAIN_APPROX_SIMPLE)
        tiles=[]
        for contour in contours:
            x,y,w,h=cv2.boundingRect(contour)
            if not (18<=w<=29 and 18<=h<=29 and .75<=w/h<=1.3):continue
            patch=red[y:y+h,x:x+w]
            edge=np.concatenate((patch[:2].ravel(),patch[-2:].ravel(),patch[:, :2].ravel(),patch[:, -2:].ravel()))
            # A red outline must surround a non-uniform icon interior.
            white=(im[y:y+h,x:x+w].min(2)>170)&(im[y:y+h,x:x+w].max(2)-im[y:y+h,x:x+w].min(2)<85)
            if edge.mean()<.30 or patch.mean()>.83 or white.sum()<8:continue
            if any(abs(x-a)+abs(y-z)<6 for a,z,_,_ in tiles):continue
            tiles.append((x,y,w,h))
        green=((g>95)&(g>r*1.35)&(b<120)).astype(np.uint8)
        green[:35]=0;green[250:]=0
        _,_,stats,_=cv2.connectedComponentsWithStats(green)
        bars=[(int(x),int(y),int(w),int(h)) for x,y,w,h,area in stats[1:]
              if 3<=w<=105 and 3<=h<=12 and w>=h*1.5 and area>=w*1.5]
        try:
            bars=self._stable_bars(bars,cache_key)
        except Exception:
            # A refinement of the raw bars must never stop the worker (2026-11-26 KeyError, two accounts).
            import logging
            logging.getLogger('swmanager').exception('stable bar filter failed; raw bars used')
        # Red arrows can join neighboring icon backgrounds into one contour.
        # Recover each tile at the status-strip grid, anchored to a real HP bar.
        for bx,by,_,_ in bars:
            for row in range(2):
                for column in range(8):
                    x=bx-4+column*25;y=by-28-row*25;w=h=24
                    if x<0 or y<0 or x+w>1000:continue
                    patch=red[y:y+h,x:x+w];rgb=im[y:y+h,x:x+w]
                    white=(rgb.min(2)>170)&(rgb.max(2)-rgb.min(2)<85)
                    edges=np.concatenate((patch[:3].ravel(),patch[-3:].ravel(),patch[:,:3].ravel(),patch[:,-3:].ravel()))
                    sides=[patch[:3].mean(),patch[-3:].mean(),patch[:,:3].mean(),patch[:,-3:].mean()]
                    if not (.30<=patch.mean()<=.83 and edges.mean()>.25 and sorted(sides)[1]>.20 and white.sum()>=8):continue
                    if any(min(x+w,a+aw)>max(x,a) and min(y+h,z+ah)>max(y,z)
                           and (min(x+w,a+aw)-max(x,a))*(min(y+h,z+ah)-max(y,z))>min(w*h,aw*ah)*.45 for a,z,aw,ah in tiles):continue
                    tiles.append((x,y,w,h))
        matched=[]
        for unit in targets:
            item=dict(unit)
            if unit.get('side')!='enemy':matched.append(item);continue
            anchor=unit.get('arrow')
            if anchor:
                near=[bar for bar in bars if 7<=bar[1]-anchor[1]<=95 and abs(bar[0]+42-anchor[0])<70]
                best=min(near,key=lambda q:abs(q[0]+42-anchor[0])+abs(q[1]-anchor[1]-36),default=None)
            else:
                x,y=unit['point'];best=min((bar for bar in bars if abs(bar[1]+85-y)<18 and abs(bar[0]+30-x)<30),
                                         key=lambda q:abs(q[0]+30-x),default=None)
            item['debuffs']=[];item['debuff_evidence']=[]
            if best:
                x,y,w,h=best
                item['hp']=min(1,w/HP_BAR_FULL_PIXELS)
                item['hp_box']=[x,y,w,h]
                item['_tiles']=[tile for tile in tiles if -1<=y-(tile[1]+tile[3])<=48
                                and x-10<=tile[0]<=x+180
                                and not any(StatusIcons.owner_distance(other,tile[0],tile[1]+tile[3]-24)
                                            <StatusIcons.owner_distance(best,tile[0],tile[1]+tile[3]-24)
                                            for other in bars if other is not best)]
            if not best and self._off_slot(unit,cache_key):continue
            if not best and anchor:
                slot=self._slot_at(anchor,cache_key)
                if slot is not None:item['_status_box']=[slot['x'],slot['y'],0,8]
            matched.append(item)
        # Each tile belongs to one bar, even where enemy status strips overlap.
        for tile in tiles:
            owners=[u for u in matched if tile in u.get('_tiles',[])]
            if owners:
                owner=min(owners,key=lambda u:StatusIcons.owner_distance(u['hp_box'],tile[0],tile[1]+tile[3]-24))
                owner['debuff_evidence'].append(list(tile))
        if not hasattr(self,'icons'):self.icons=StatusIcons()
        source=raw if isinstance(raw,Image.Image) else Image.fromarray(im)
        owned=[u for u in matched if u.get('side')=='enemy' and (u.get('hp_box') or u.get('_status_box'))]
        box_of=lambda u:u.get('hp_box') or u['_status_box']
        named_by={id(u):{'debuffs':set(),'buffs':set(),'turns':{}} for u in owned}
        for unit in owned:
            for name,kind,x,y,left in self._cells(source,box_of(unit),cache_key):
                # Each icon belongs to the nearest bar; strips of adjacent enemies overlap.
                owner=min(owned,key=lambda u:StatusIcons.owner_distance(box_of(u),x,y))
                named_by[id(owner)][kind].add(name)
                named_by[id(owner)]['turns'][name]=left
        for unit in matched:
            unit.pop('_tiles',None);unit.pop('_status_box',None)
            if 'debuff_evidence' in unit:
                unit['debuffs']=['visible_debuff:'+str(i) for i in range(len(unit['debuff_evidence']))]
            if id(unit) in named_by:
                named=named_by[id(unit)]
                # A named debuff replaces one anonymous slot; the count stays honest.
                for name in sorted(named['debuffs']):
                    if name in unit['debuffs']:continue
                    anonymous=[d for d in unit['debuffs'] if d.startswith('visible_debuff:')]
                    if anonymous:unit['debuffs'].remove(anonymous[-1])
                    unit['debuffs'].append(name)
                unit['buffs']=sorted(named['buffs'])
                unit['status_turns']=dict(named['turns'])   # design 25 §15: remaining turns per status
        return matched
