"""Local RTA visual primitives. No network, mouse, OCR, or inferred cooldowns.

These primitives return evidence only. They do not certify/enable the live
adapter; every required screen phase still needs a replay contract.
"""
from collections import OrderedDict
from pathlib import Path
import cv2
import numpy as np
from PIL import Image

SIZE=(1000,562)
# Green fill in the calibrated 1000x562 pre-combat captures, excluding level disc.
HP_BAR_FULL_PIXELS=85
ALLY_ARROW_MIN_Y=165
SKILL_BOXES=((707,475,791,559),(806,475,890,559),(906,475,990,559))
# 2026-11-20 Ella (light Totemist): a 4th skill (Sun Tribe Totem) appears left of
# skill 1 when it becomes usable; skills 1-3 keep their boxes.
EXTRA_SKILL_BOXES=((600,475,684,559),)


_LAST_NORMALIZED=__import__('threading').local()


def normalized(image):
    if isinstance(image, np.ndarray):
        if image.shape != (SIZE[1], SIZE[0], 3) or image.dtype != np.uint8:
            raise ValueError('invalid_normalized_rta_frame')
        return image
    # 2026-11-20 speed: one turn frame was shrunk ~6 times (LANCZOS 1920x1080).
    # Reuse it for the same frame object, per thread (each account reads its own).
    cached=getattr(_LAST_NORMALIZED,'entry',None)
    if cached is not None and cached[0] is image:
        return cached[1]
    out=np.asarray(image.convert('RGB').resize(SIZE,Image.Resampling.LANCZOS))
    if out.flags.writeable:out.flags.writeable=False
    _LAST_NORMALIZED.entry=(image,out)
    return out


def combat_timer(image):
    """Read the live timer even when chat covers its upper border.

    The alternate route needs the bottom rail, right cap and a connected cyan
    fill in the original timer rectangle. It never infers a turn from chat or
    a skill icon alone; the adapter must still verify the current actor/panel.
    """
    im=normalized(image)
    timer=im[28:36,294:699]
    teal=(timer[...,1]>120)&(timer[...,2]>100)&(timer[...,0]<120)
    top=float(((im[20:28,300:690].max(2)<110).mean(1)).max())
    bottom_rows=(im[37:44,300:690].max(2)<110).mean(1)
    bottom=float(np.minimum(bottom_rows[:-1],bottom_rows[1:]).max())
    cap_columns=(im[23:40,699:712].max(2)<110).mean(0)
    cap=float(np.minimum(cap_columns[:-1],cap_columns[1:]).max())
    # Text can share the fill's color; require an actual filled bar component.
    connected=False
    if top<.9 and bottom>=.85 and cap>=.70:
        _,_,stats,_=cv2.connectedComponentsWithStats(teal.astype(np.uint8))
        connected=any(w>=4 and h>=3 and area>=16 for _,_,w,h,area in stats[1:])
    source='top_border' if top>=.9 else 'lower_frame' if connected else None
    fill=float(teal.mean()) if source else 0.0
    return {'present':bool(source and fill>.003),'frame_verified':bool(source),
            'fill':fill,'source':source,'top_coverage':top,
            'bottom_coverage':bottom,'right_cap_coverage':cap}


class SkillPanel:
    """Decode the actor from two agreeing known skill icons, then readiness.

    A matching dim icon identifies its picture but never authorizes a skill.
    Cooldown overlays are excluded from the brightness/readiness measurement.
    """
    def __init__(self,catalog,icon_directory,monster_ids):
        from .linked_skills import prepare_twin_angels
        catalog=prepare_twin_angels(catalog)
        self.catalog=catalog;self.monster_ids=list(map(str,monster_ids))
        # 2026-12-05 10:0x 옥절 (user: "뇌신 변신후 공격안해서 내가직접 조작함 … 변신캐릭 다이러겠네"): a monster
        # that transforms (catalog transforms_to, 63 pairs) is a different catalog entry with its own skills after
        # the transform (Parjanya 28311 -> 28411). Only the roster form's icons were known, so the transformed
        # panel read actor_icons_unverified and the turn idled. Every roster/fielded monster now brings its form.
        by_swarfarm={m.get('id'):str(k) for k,m in catalog['monsters'].items() if m.get('id') is not None}
        self.forms={str(k):by_swarfarm[m['transforms_to']] for k,m in catalog['monsters'].items()
                    if m.get('transforms_to') in by_swarfarm and by_swarfarm[m['transforms_to']]!=str(k)}
        self.references={}
        for identity in self.with_forms(self.monster_ids):
            for sid in catalog['monsters'][identity]['skill_ids']:
                if sid in self.references:continue
                skill=catalog['skills'][str(sid)]
                path=Path(icon_directory)/skill['icon_filename']
                if not path.exists():continue
                image=np.asarray(Image.open(path).convert('RGB').resize((100,100)),dtype=np.float32)
                self.references[sid]=cv2.GaussianBlur(image,(3,3),0)
        # 2026-11-10: Leo/Ragdoll (Dragon Knight) skill 2 sparkles when its HP
        # bonus applies; the plain icon then failed and only skill 1 was used.
        # Live glowing captures are extra references for the same skill id.
        self.variants=[]
        for path in sorted((Path(__file__).resolve().parents[1]/'profiles/templates/world_arena').glob('skill-glow-*.png')):
            sid=int(path.stem.split('-')[2])
            if sid in self.references:
                image=np.asarray(Image.open(path).convert('RGB').resize((100,100)),dtype=np.float32)
                self.variants.append((sid,cv2.GaussianBlur(image,(3,3),0)))
        # A large cooldown digit can hide both upper icons and consequently
        # prevent even a legal basic attack. These references identify artwork
        # only: matching one can never certify readiness, even when selected.
        self.locked_variants=[]
        for path in sorted((Path(__file__).resolve().parents[1]/'profiles/templates/world_arena').glob('skill-locked-*.png')):
            sid=int(path.stem.split('-')[2])
            if sid in self.references:
                image=np.asarray(Image.open(path).convert('RGB').resize((100,100)),dtype=np.float32)
                self.locked_variants.append((sid,cv2.GaussianBlur(image,(3,3),0)))
        # 2026-12-10 19:5x 훈익 (user: "불드나 공격을안함"): the game redrew Laika's skill 1 (2643 Dragon's Might, axe in
        # flames) and no catalog icon matches it (best .71), so her panel lost skill 1 and the turn stayed turn_pending until
        # the game timer acted. Live in-game captures 'skill-icon-<sid>-*.png' are extra plain references for that skill
        # (unlike skill-glow-* they do not enable the relaxed glow path).
        self.game_icons=[]
        for path in sorted((Path(__file__).resolve().parents[1]/'profiles/templates/world_arena').glob('skill-icon-*.png')):
            sid=int(path.stem.split('-')[2])
            if sid in self.references:
                image=np.asarray(Image.open(path).convert('RGB').resize((100,100)),dtype=np.float32)
                self.game_icons.append((sid,cv2.GaussianBlur(image,(3,3),0)))

    SCOPE_LIMIT=6   # fielded monsters (draft done): compare only their skills

    def with_forms(self,ids):
        """ids plus the transformed form of each (never a duplicate); order kept, forms after their base."""
        out=[]
        for i in map(str,ids):
            for j in (i,getattr(self,'forms',{}).get(i)):
                if j and j not in out and j in self.catalog['monsters']:out.append(j)
        return out

    def reference_scope(self):
        """2026-11-20 speed: SWC compared every turn icon with ~200 pool skills
        (225 ms). Only our fielded monsters (<=5 after the draft) can act, and
        actor resolution already ignores everyone else: same result, ~10x faster."""
        ids=tuple(self.monster_ids)
        if not ids or len(ids)>self.SCOPE_LIMIT:return None
        cached=getattr(self,'_scope_cache',None)
        if cached and cached[0]==ids:return cached[1]
        scope=frozenset(sid for i in self.with_forms(ids) for sid in self.catalog['monsters'].get(str(i),{}).get('skill_ids',()))
        self._scope_cache=(ids,scope);return scope

    def icon(self,image):
        # Cache only exact icon pixels. Current-frame selection, cooldown and
        # target evidence are still evaluated independently by the callers.
        cache=getattr(self,'_icon_cache',None)
        if cache is None:
            cache=self._icon_cache=OrderedDict()
        scope=self.reference_scope()
        key=(image.shape,image.dtype.str,image.tobytes(),scope)
        if key in cache:
            result=cache[key]
            cache.move_to_end(key)
        else:
            result=self._match_icon(image)
            cache[key]=result
            if len(cache)>24:
                cache.popitem(last=False)
        if result is None:return None
        # Cooldown evidence annotates the returned matches in describe().
        return {'matches':[dict(match) for match in result['matches']],
                'best_score':result['best_score']}

    def _match_icon(self,image):
        sample=cv2.resize(image,(100,100)).astype(np.float32)
        sample=cv2.GaussianBlur(sample,(3,3),0)
        winners=[]
        # Outside the center cooldown digit and the top-right hotkey number.
        boxes=((14,15,45,42),(15,60,48,85),(62,58,85,85))
        best_by_sid={}
        scope=self.reference_scope()
        references=[(sid,reference,False) for sid,reference in
                    list(self.references.items())+list(getattr(self,'variants',[]))+list(getattr(self,'game_icons',[]))
                    if scope is None or sid in scope]
        references.extend((sid,reference,True) for sid,reference in getattr(self,'locked_variants',[]) if scope is None or sid in scope)
        for sid,reference,locked in references:
            scores=[];gains=[]
            for x1,y1,x2,y2 in boxes:
                patch=reference[y1:y2,x1:x2]
                scene=sample[max(0,y1-6):min(100,y2+6),max(0,x1-6):min(100,x2+6)]
                _,score,_,xy=cv2.minMaxLoc(cv2.matchTemplate(scene,patch,cv2.TM_CCOEFF_NORMED))
                actual=scene[xy[1]:xy[1]+patch.shape[0],xy[0]:xy[0]+patch.shape[1]]
                gain=float((actual*patch).sum()/max(1,(patch*patch).sum()))
                scores.append(float(score));gains.append(gain)
            row={'skill_id':sid,'score':float(np.mean(scores)),
                 'minimum_score':min(scores),'gain':float(np.median(gains))}
            if locked:row['readiness_blocked']=True
            if sid not in best_by_sid or row['score']>best_by_sid[sid]['score']:best_by_sid[sid]=row
        winners=list(best_by_sid.values())
        winners.sort(key=lambda r:r['score'],reverse=True)
        if not winners:return None
        best=winners[0]
        if best['score']<.88 or best['minimum_score']<.7:return None
        # Shared artwork is retained as a group, not arbitrarily assigned to
        # one elemental family member. Actor intersection resolves the IDs.
        similar=[r for r in winners if r['score']>=best['score']-.025]
        return {'matches':similar,'best_score':best['score']}

    @staticmethod
    def gold_border(patch):
        border=np.zeros(patch.shape[:2],bool);border[:6,:]=True;border[-6:,:]=True;border[:,:6]=True;border[:,-6:]=True
        gold=(patch[...,0]>170)&(patch[...,1]>120)&(patch[...,2]<130)&(patch[...,0]>patch[...,2]*1.4)
        return float(gold[border].mean())

    def selected_shimmer_slots(self,im,identity,matched):
        """2026-11-21 Xing Zhe: the moving gold shimmer on the SELECTED icon
        dropped its match to .87 (< .88) on 41 of 171 turns; the basic attack
        then read as missing and the turn flickered to turn_pending for up to
        6 s. The actor is already proven by its other icons, so the one
        gold-bordered slot may be that actor's own skill at a relaxed score."""
        seen={self.catalog['skills'][str(m['skill_id'])]['slot'] for _,m in matched}
        golds=[self.gold_border(im[y1:y2,x1:x2]) for x1,y1,x2,y2 in SKILL_BOXES]
        order=sorted(range(len(golds)),key=lambda i:golds[i],reverse=True)
        top=order[0]
        if golds[top]<=.10 or golds[top]-golds[order[1]]<=.06 or top+1 in seen:return []
        x1,y1,x2,y2=SKILL_BOXES[top]
        sample=cv2.GaussianBlur(cv2.resize(im[y1:y2,x1:x2],(100,100)).astype(np.float32),(3,3),0)
        boxes=((14,15,45,42),(15,60,48,85),(62,58,85,85))
        best=None
        for sid in self.catalog['monsters'][identity]['skill_ids']:
            skill=self.catalog['skills'][str(sid)]
            if skill['passive'] or skill['slot']!=top+1:continue
            refs=[r for s,r in [(sid,self.references.get(sid))]+list(getattr(self,'variants',[]))+list(getattr(self,'game_icons',[]))
                  if s==sid and r is not None]
            for reference in refs:
                scores=[];gains=[]
                for bx1,by1,bx2,by2 in boxes:
                    patch=reference[by1:by2,bx1:bx2]
                    scene=sample[max(0,by1-6):min(100,by2+6),max(0,bx1-6):min(100,bx2+6)]
                    _,score,_,xy=cv2.minMaxLoc(cv2.matchTemplate(scene,patch,cv2.TM_CCOEFF_NORMED))
                    actual=scene[xy[1]:xy[1]+patch.shape[0],xy[0]:xy[0]+patch.shape[1]]
                    scores.append(float(score));gains.append(float((actual*patch).sum()/max(1,(patch*patch).sum())))
                row={'skill_id':sid,'score':float(np.mean(scores)),'minimum_score':min(scores),
                     'gain':float(np.median(gains)),'selected_shimmer':True}
                if row['score']>=.82 and row['minimum_score']>=.7 and (best is None or row['score']>best['score']):best=row
        if best is None:return []
        return [({'position':top,'box':SKILL_BOXES[top],'matches':[best],'best_score':best['score']},best)]

    def glow_missing_slots(self,im,identity,matched):
        """2026-12-07 11:0x 옥절 (user: "풍드나 2스 스킬쿨 돌았는데도 두번이나 안썼어요"): Leo's skill 2 glows when its
        low-HP bonus applies and the glow moves; on turns 22-23 of 25cab683 the glowing icon matched only .83/.85 (< .88),
        so slot 2 vanished from ready_skills and skill 1 was used twice. The actor is already proven by its other icons:
        an empty slot of the actor's own non-passive skill that has glow references may match at .80/.70 when it is bright
        (gain >= .9; cooldown icons are dim, gain .37). The cooldown digit check in describe() still applies."""
        seen={self.catalog['skills'][str(m['skill_id'])]['slot'] for _,m in matched}
        glow_ids={sid for sid,_ in getattr(self,'variants',[])}
        out=[]
        # 2026-12-10 19:5x 훈익 (user: "풍토템은 … 평타왼쪽 4번스킬 활성화되어도 인식을못하고 안씀"): a full totem (slot 4,
        # the box left of skill 1) glows and matched only .73 (< .88). Slot 4 is checked here too, in its own box.
        all_boxes=SKILL_BOXES+EXTRA_SKILL_BOXES
        boxes=((14,15,45,42),(15,60,48,85),(62,58,85,85))
        for sid in self.catalog['monsters'][identity]['skill_ids']:
            skill=self.catalog['skills'][str(sid)]
            if skill['passive'] or sid not in glow_ids or skill['slot'] in seen or not 1<=skill['slot']<=len(all_boxes):continue
            x1,y1,x2,y2=all_boxes[skill['slot']-1]
            sample=cv2.GaussianBlur(cv2.resize(im[y1:y2,x1:x2],(100,100)).astype(np.float32),(3,3),0)
            best=None
            for reference in [r for s,r in getattr(self,'variants',[]) if s==sid]:
                scores=[];gains=[]
                for bx1,by1,bx2,by2 in boxes:
                    patch=reference[by1:by2,bx1:bx2]
                    scene=sample[max(0,by1-6):min(100,by2+6),max(0,bx1-6):min(100,bx2+6)]
                    _,score,_,xy=cv2.minMaxLoc(cv2.matchTemplate(scene,patch,cv2.TM_CCOEFF_NORMED))
                    actual=scene[xy[1]:xy[1]+patch.shape[0],xy[0]:xy[0]+patch.shape[1]]
                    scores.append(float(score));gains.append(float((actual*patch).sum()/max(1,(patch*patch).sum())))
                row={'skill_id':sid,'score':float(np.mean(scores)),'minimum_score':min(scores),
                     'gain':float(np.median(gains)),'glow_missing':True}
                if (row['score']>=.80 and row['minimum_score']>=.70 and .9<=row['gain']<=1.4
                        and (best is None or row['score']>best['score'])):best=row
            if best:out.append(({'position':skill['slot']-1,'box':all_boxes[skill['slot']-1],'matches':[best],
                                 'best_score':best['score']},best))
        return out

    def describe(self,image):
        im=normalized(image);slots=[]
        if not hasattr(self,'cooldown_masks'):
            # Keep independent small/large glyph references. Bright artwork
            # can make a one-turn cooldown look ready by icon gain alone.
            # Each shape still requires the same strict .88 IoU below.
            self.cooldown_masks=[np.asarray(Image.open(p).convert('L'))>128 for p in
                sorted((Path(__file__).resolve().parents[1]/'profiles/templates/world_arena').glob('cooldown-one-*.png'))]
        for index,box in enumerate(SKILL_BOXES+EXTRA_SKILL_BOXES):
            x1,y1,x2,y2=box
            found=self.icon(im[y1:y2,x1:x2])
            if found:slots.append({'position':index,'box':box,**found})
        actors=[]
        candidates=self.with_forms(self.monster_ids)
        for identity in candidates:
            ids=set(self.catalog['monsters'][identity]['skill_ids']);matched=[]
            for slot in slots:
                options=[r for r in slot['matches'] if r['skill_id'] in ids]
                if options:matched.append((slot,max(options,key=lambda r:r['score'])))
            if len(matched)>=2 and len({m['skill_id'] for _,m in matched})>=2:
                actors.append((identity,matched,sum(m['score'] for _,m in matched)))
        actors.sort(key=lambda a:a[2],reverse=True)
        if not actors and 0<len(self.monster_ids)<=5:
            # 2026-11-20: with skills 2/3 on cooldown their big digits hide the
            # icons, only skill 1 matched and the actor stayed unverified, so the
            # turn idled until the game acted (Pudding Princess, Gandalf, Totemist).
            # After the draft only our <=5 fielded monsters can act: one strong,
            # unique match among them identifies the actor; unseen skills stay
            # not ready.
            singles=[]
            for identity in candidates:
                ids=set(self.catalog['monsters'][identity]['skill_ids'])
                for slot in slots:
                    options=[r for r in slot['matches'] if r['skill_id'] in ids]
                    if not options:continue
                    best=max(options,key=lambda r:r['score'])
                    if best['score']>=.92 and best['minimum_score']>=.8:singles.append((identity,slot,best))
            if len({s[0] for s in singles})==1:
                identity=singles[0][0]
                actors=[(identity,[(slot,best) for _,slot,best in singles],sum(b['score'] for _,_,b in singles))]
        if not actors:return {'verified':False,'reason':'actor_icons_unverified','icons':slots}
        if len(actors)>1 and actors[0][2]-actors[1][2]<.08:
            return {'verified':False,'reason':'actor_icons_ambiguous','icons':slots}
        identity,matched,_=actors[0];ready={};controls={};evidence={};selected=[]
        matched=list(matched)+self.selected_shimmer_slots(im,identity,matched)
        matched+=self.glow_missing_slots(im,identity,matched)
        for slot,match in matched:
            sid=match['skill_id'];skill=self.catalog['skills'][str(sid)]
            ready[sid]=(not skill['passive'] and .78<=match['gain']<=1.4
                        and match['score']>=.9 and match['minimum_score']>=.78)
            # 2026-12-05 11:4x skill audit (user: "모든몬스터들 … 제데로 스킬을 안쓰는거에대해 전수조사"): a glowing
            # (charged) icon of the verified actor's own skill scored .88-.89 (라미에라 S2, 3 glow captures were not
            # enough) and read 'cooldown'. Cooldown icons are dimmed (gain .35-.38 on 60 near matches); the only
            # bright near misses were half-swept cooldowns (gain .87, digit visible). Full brightness (gain >= .9),
            # score >= .86 and no digit (checked below) = ready. 5,000 random turn frames: 2 flips, both correct.
            if (not ready[sid] and not skill['passive'] and not match.get('readiness_blocked')
                    and .9<=match['gain']<=1.4 and match['score']>=.86 and match['minimum_score']>=.78):
                ready[sid]=True;match['glow_relaxed']=True
            if match.get('glow_missing') and not skill['passive'] and .9<=match['gain']<=1.4:
                ready[sid]=True
            x1,y1,x2,y2=slot['box'];controls[str(skill['slot'])]=[(x1+x2)//2,(y1+y2)//2]
            evidence[str(sid)]=match
            patch=im[y1:y2,x1:x2]
            border=np.zeros(patch.shape[:2],bool);border[:6,:]=True;border[-6:,:]=True;border[:,:6]=True;border[:,-6:]=True
            gold=(patch[...,0]>170)&(patch[...,1]>120)&(patch[...,2]<130)&(patch[...,0]>patch[...,2]*1.4)
            selected.append((float(gold[border].mean()),skill['slot']))
        selected.sort(reverse=True)
        selected_slot=(selected[0][1] if selected and selected[0][0]>.10
                       and (len(selected)==1 or selected[0][0]-selected[1][0]>.06) else None)
        for sid,match in ((sid,evidence[str(sid)]) for sid in ready):
            skill=self.catalog['skills'][str(sid)]
            if (skill['slot']==selected_slot and not skill['passive']
                    and .78<=match['gain']<=1.4
                    and (match.get('selected_shimmer') or match['score']>=.88 and match['minimum_score']>=.78)):
                # The selected icon has moving gold diagonal highlights. Its
                # independently verified gold border explains that small NCC
                # change; a dim cooldown/passive still cannot become ready.
                ready[sid]=True
        for slot,match in matched:
            x,y,xx,yy=slot['box'];sample=cv2.resize(im[y:yy,x:xx],(100,100))
            white=((sample.min(2)>165)&(sample.max(2)-sample.min(2)<70)).astype(np.float32)
            scene=white[25:78,27:77]
            for reference in self.cooldown_masks:
                t=reference.astype(np.float32);h,w=t.shape
                _,_,(cx,cy),_=cv2.minMaxLoc(cv2.matchTemplate(scene,t,cv2.TM_SQDIFF))
                actual=scene[cy:cy+h,cx:cx+w]
                inter=np.logical_and(actual,t).sum()
                iou=inter/max(1,np.logical_or(actual,t).sum())
                # 2026-11-21 Maris skill 3: white artwork touching the '1' made
                # IoU .83 while the digit itself was 98% present; 4.4 s lost per
                # turn re-tapping a cooled-down skill. Ready icons (2,494 checked
                # in challenge + world arena) stay <= .60 IoU / .84 coverage.
                if iou>.88 or (iou>=.75 and inter/max(1,t.sum())>=.95):
                    ready[match['skill_id']]=False
                    evidence[str(match['skill_id'])]['cooldown_visible']=True
                    break
            if match.get('readiness_blocked'):
                ready[match['skill_id']]=False
        return {'verified':True,'actor_com2us_id':identity,'ready_skills':ready,
                'controls':controls,'selected_skill':selected_slot,'evidence':evidence}


def ally_bar_hp(im,cx,top):
    """2026-12-11 12:50 희옥 05346ec2 T1 (user: "이타도리유지는 딸피인데 왜 빛아크가 힐을 불발한테줘?"): an ally arrow's HP was
    the spread of 'green' over five rows under the arrow, which took in the arrow's own tip and the cyan gauge's top edge
    (b 117-123 passed b<120): 이타도리 at ~2 % read 0.94 and 아르타미엘's heal went elsewhere. Only true green (blue under
    80 % of green) on one row counts; no fill over a cyan gauge = empty bar (0.0); None = no bar found here.
    On 2,430 ally arrows of 985 saved frames with a gauge-confirmed bar: errors >= 0.2 old 122, this 30."""
    reg=im[max(0,top):min(562,top+75),max(0,cx-75):min(1000,cx+75)].astype(np.int32)
    if reg.size==0:return None
    r,g,b=reg[...,0],reg[...,1],reg[...,2]
    fill=(g>95)&(g*10>r*13)&(b*10<g*8)
    rows=fill.sum(1)
    if rows.max(initial=0)>=2:
        xs=np.where(fill[int(rows.argmax())])[0]
        return min(1.0,float(xs.max()-xs.min()+1)/HP_BAR_FULL_PIXELS)
    cyan=(b>150)&(g>120)&(r<120)&(b*10>r*15)
    if (cyan.sum(1)>=8).any():return 0.0
    return None


class ArrowTargets:
    """Locate a positively matched colored arrow plus its health-bar context."""
    def __init__(self,reference_image,arrow_box):
        im=normalized(reference_image)
        boxes=[arrow_box] if isinstance(arrow_box[0],int) else arrow_box
        self.shapes=[]
        for x1,y1,x2,y2 in boxes:
            shape=self.colored(im[y1:y2,x1:x2]).astype(np.uint8)
            if shape.sum()<50:raise ValueError('arrow_reference_empty')
            self.shapes.append(shape)

    @staticmethod
    def colored(im):
        r,g,b=im[...,0].astype(float),im[...,1].astype(float),im[...,2].astype(float)
        return ((r>190)&(g>100)&(b<110))|((g>170)&(g>r*1.25)&(b<145))|((r>185)&(g<110)&(b<100))

    @staticmethod
    def enemy_health_bars(image,minimum_fill=1):
        """Fresh upper-side HP fills with independent level text and ATB."""
        # 2026-11-20 speed: computed ~3 times per turn frame; once per frame object.
        im=normalized(image)
        cached=getattr(ArrowTargets,'_bars_frame',None)
        if cached is not None and cached[0] is im and cached[1]==minimum_fill:return list(cached[2])
        bars=ArrowTargets._enemy_health_bars(im,minimum_fill)
        ArrowTargets._bars_frame=(im,minimum_fill,bars)
        return list(bars)

    @staticmethod
    def _enemy_health_bars(im,minimum_fill=1):
        g=((im[...,1]>95)&(im[...,1]>im[...,0].astype(float)*1.35)&(im[...,2]<120)).astype(np.uint8)
        g[:45]=0;g[215:]=0;g[:,:120]=0;g[:,900:]=0
        _,_,stats,_=cv2.connectedComponentsWithStats(g);bars=[]
        for x,y,w,h,area in stats[1:]:
            if not (minimum_fill<=w<=100 and 3<=h<=12 and area>=w*2):continue
            disc=im[max(0,y-12):y+20,max(0,x-38):max(0,x-5)]
            white=(disc.min(2)>170)&(disc.max(2)-disc.min(2)<80)
            below=im[y+h:min(562,y+h+10),x:min(1000,x+90)]
            cyan=(below[...,1]>90)&(below[...,2]>100)&(below[...,0]<100)
            top=im[max(0,y-7):y,x:min(1000,x+85)]
            track=im[y+h:min(562,y+22),x:min(1000,x+85)]
            if not top.size or not track.size or top.shape[1]!=85:continue
            # JPEG blends the top stroke with its adjacent silver outline.
            top_dark=(top.max(2)<120).sum(1)
            track_dark=(track.max(2)<110).sum(1)
            # An empty ATB gauge is legal too. Its framed, shaded track must
            # remain visible; a flat dark replacement or body shadow is not
            # an independently verified gauge.
            shaded=np.median(track.max(2),axis=1)
            atb=(cyan.sum()>=5 or ((track_dark>=75).sum()>=3 and np.ptp(shaded)>=20))
            if (white.sum()<50 or top_dark.max()<60 or (track_dark>=75).sum()<2
                    or not atb):continue
            bars.append((int(x),int(y),int(w),int(h)))
        return bars

    @staticmethod
    def visible_enemy_health(image):
        """Current enemy HP fills with an independent level-disc/ATB context."""
        units=[]
        for x,y,w,h in ArrowTargets.enemy_health_bars(image):
            point=[int(x+30),int(y+85)]
            if any(abs(point[0]-u['point'][0])<35 for u in units):continue
            units.append({'id':'enemy:hp:'+str(len(units)),'hp':min(1,float(w)/HP_BAR_FULL_PIXELS),
                          'affinity':'unknown','side':'enemy','point':point})
        return units

    def occluded_bar_arrows(self,im,points):
        """Arrows over enemy HP bars that the whole-shape match missed.

        2026-11-10 match 5d705298: four bars were read but only one arrow
        passed, so the 88% enemy was hit while the 43% one was not a candidate.
        Its arrow touched a red debuff icon (one blob); others touched the top
        gauge or were partly hidden. Per bar and per arrow colour, match only
        the visible part of the silhouette above that bar.
        """
        r,g,b=im[...,0].astype(float),im[...,1].astype(float),im[...,2].astype(float)
        classes=(('yellow',(r>190)&(g>140)&(b<110)),('green',(g>170)&(g>r*1.25)&(b<145)),
                 ('red',(r>185)&(g<110)&(b<100)))
        extra=[]
        for bx,by,bw,bh in self.enemy_health_bars(im,minimum_fill=1):
            if any(bx-10<=p[0]<=bx+90 and 8<=by-p[1]<=90 for p in points+extra):continue
            left=max(40,bx-10);right=min(900,bx+90);top=max(0,by-90);bottom=max(top+1,by-6)
            best=None
            for affinity,mask in classes:
                actual=mask[top:bottom,left:right].astype(np.float32)
                if actual.sum()<60:continue
                for source in self.shapes:
                    for scale in (.9,1,1.1):
                        n=cv2.resize(source,None,fx=scale,fy=scale,interpolation=cv2.INTER_NEAREST).astype(np.float32)
                        h,w=n.shape
                        if actual.shape[0]<h or actual.shape[1]<w or not n.sum():continue
                        overlap=cv2.matchTemplate(actual,n,cv2.TM_CCORR)
                        # Coverage of the arrow silhouette by this colour; pixels of
                        # the same colour outside it (hair, wings) are not penalised
                        # beyond the window's own silhouette-sized neighbourhood.
                        inside=cv2.matchTemplate(actual,np.ones_like(n),cv2.TM_CCORR)
                        cover=overlap/float(n.sum());purity=overlap/np.maximum(1,inside)
                        score=np.where((cover>=.72)&(purity>=.72),cover*purity,0)
                        _,value,_,(x,y)=cv2.minMaxLoc(score)
                        if value>0 and (best is None or value>best[0]):best=(value,left+x+w//2,top+y+h//2,affinity)
            if best:extra.append((best[1],best[2],min(1,float(bw)/HP_BAR_FULL_PIXELS),best[3]))
        return extra

    TIMER_BOX=(290,22,706,44)   # normalized timer rectangle drawn over tall enemies' arrows
    PROVOKE_LIMIT=.15           # mean abs difference of the provoke icon core (normalized frame)

    THREAT_LIMIT=.15

    @staticmethod
    def threat_icons(im):
        """Enemy Threat buffs (blue angry face): only that enemy may be attacked.

        2026-11-20 17:37 SWC account2: the middle enemy had Threat, the game drew
        one arrow over it, under the timer bar; the arrow reader fell back to
        'arrows hidden by the timer' and offered all three enemies, so the tap on
        another enemy did nothing and the turn waited for the user. Returns the
        normalized icon centres found on the enemy side."""
        cached=getattr(ArrowTargets,'_threat_frame',None)
        if cached is not None and cached[0] is im:return list(cached[1])
        found=ArrowTargets._threat_scan(im)
        ArrowTargets._threat_frame=(im,found)
        return list(found)

    @staticmethod
    def _threat_scan(im):
        core=getattr(ArrowTargets,'_threat_core',None)
        if core is None:
            path=Path(__file__).resolve().parents[1]/'profiles/templates/world_arena/status_threat.png'
            if not path.exists():return []
            t=Image.open(path).convert('RGB').resize((25,25),Image.Resampling.LANCZOS)
            core=ArrowTargets._threat_core=np.asarray(t,np.float32)[3:21,3:21]
        region=np.asarray(im,np.float32)[30:215,40:900]
        if region.shape[0]<core.shape[0]:return []
        r=cv2.matchTemplate(region,core,cv2.TM_SQDIFF)
        found=[]
        for _ in range(4):
            _,_,(x,y),_=cv2.minMaxLoc(r)
            if float(np.abs(region[y:y+18,x:x+18]-core).mean())/255>ArrowTargets.THREAT_LIMIT:break
            found.append((x+40+9,y+30+9))
            r[max(0,y-12):y+12,max(0,x-12):x+12]=np.inf
        return found

    @staticmethod
    def provoke_visible(im):
        """A Provoke icon (red angry face) on our side's status strips.

        2026-11-20: a single read arrow was taken as proof of a provoke. 903 such
        11-19/20 target frames carried the icon only 10 times; the rest were
        timer-covered arrows (the free low-HP enemy was never a candidate).
        Normalized live tiles: provoke 0.07-0.09, any other frame >= 0.237.
        """
        core=getattr(ArrowTargets,'_provoke_core',None)
        if core is None:
            path=Path(__file__).resolve().parents[1]/'profiles/templates/world_arena/status_provoke.png'
            if not path.exists():return True       # cannot rule a provoke out
            t=Image.open(path).convert('RGB').resize((25,25),Image.Resampling.LANCZOS)
            core=ArrowTargets._provoke_core=np.asarray(t,np.float32)[3:21,3:21]
        region=np.asarray(im,np.float32)[195:400]
        if region.shape[0]<core.shape[0]:return True
        r=cv2.matchTemplate(region,core,cv2.TM_SQDIFF)
        _,_,(x,y),_=cv2.minMaxLoc(r)
        return float(np.abs(region[y:y+18,x:x+18]-core).mean())/255<=ArrowTargets.PROVOKE_LIMIT


    def timer_hidden_arrows(self,im,mask,points,target_side,only_hidden=False):
        """Arrows partly covered by the combat timer, matched on their visible part.

        only_hidden (2026-11-20 match 68c4da61): one arrow was read, the other two
        sat behind the timer and were never tried, so the single (invincible)
        enemy looked like a provoke and the 25% enemy was not a candidate.
        Then only bars whose arrow area crosses the timer are examined.
        """
        # The timer is drawn over arrows on tall enemies. Require a fresh
        # horizontal HP bar and the visible remainder of the actual arrow;
        # ignore only the independently recognized timer's rectangle.
        timer_present=combat_timer(im)['frame_verified']
        if timer_present:
            green=((im[...,1]>95)&(im[...,1]>im[...,0].astype(float)*1.35)&(im[...,2]<120)).astype(np.uint8)
            green[:45]=0;green[215:]=0;green[:,:120]=0;green[:,900:]=0
            _,_,stats,_=cv2.connectedComponentsWithStats(green)
            bars=([(x,y,w,h,w*h) for x,y,w,h in self.enemy_health_bars(im,minimum_fill=1)]
                  if target_side=='enemy' else stats[1:])
            for bx,by,bw,bh,area in bars:
                if target_side!='enemy' and not (8<=bw<=100 and 3<=bh<=12 and bw>=bh*2.5 and area>=bw*2):continue
                if only_hidden and (any(bx-10<=p[0]<=bx+90 and 8<=by-p[1]<=90 for p in points)
                                    or by-90>self.TIMER_BOX[3] or bx+70<self.TIMER_BOX[0] or bx-5>self.TIMER_BOX[2]):continue
                left=max(40,bx-5);right=min(900,bx+70);top=max(0,by-90);bottom=max(top+1,by-8)
                actual=mask[top:bottom,left:right].astype(np.float32)
                visible=np.ones(actual.shape,np.float32)
                visible[max(0,22-top):max(0,min(bottom,44)-top),max(0,290-left):max(0,min(right,706)-left)]=0
                best=None
                for source in self.shapes:
                    for scale in (.9,1,1.1):
                        n=cv2.resize(source,None,fx=scale,fy=scale,interpolation=cv2.INTER_NEAREST).astype(np.float32)
                        h,w=n.shape
                        if actual.shape[0]<h or actual.shape[1]<w or not n.sum():continue
                        available=cv2.matchTemplate(visible,n,cv2.TM_CCORR)
                        overlap=cv2.matchTemplate(actual*visible,n,cv2.TM_CCORR)
                        extra=cv2.matchTemplate(actual*visible,np.ones_like(n),cv2.TM_CCORR)
                        score=overlap/np.maximum(1,extra+available-overlap)
                        score[(available<max(45,n.sum()*.35))|(overlap/np.maximum(1,available)<.85)]=0
                        _,value,_,(x,y)=cv2.minMaxLoc(score)
                        if value<.60 or (best and value<=best[0]):continue
                        best=(value,left+x+w//2,top+y+h//2,left+x,top+y,n)
                if best:
                    _,cx,cy,x,y,n=best;h,w=n.shape
                    pixels=im[y:y+h,x:x+w][(n>0)&(mask[y:y+h,x:x+w]>0)]
                    if not len(pixels):continue
                    color=np.median(pixels,axis=0)
                    affinity='green' if color[1]>color[0]*1.2 else 'red' if color[1]<110 else 'yellow'
                    if not any(abs(cx-p[0])+abs(cy-p[1])<18 for p in points):
                        points.append((cx,cy,min(1,bw/HP_BAR_FULL_PIXELS),affinity))
        return points

    def timer_top_arrows(self,im,mask):
        """Arrow shafts resting on the combat timer's top edge (2026-12-01).

        옥절 a1737301 09:47 / 희옥 959fd8d8 10:19: the last enemy was a tall winged
        monster in the top slot. Its HP bar and arrow head sit under the timer, only
        the arrow shaft (≈16 px wide, notched top) shows above it; zero enemies were
        read and the turn timed out. Used only when nothing else was found. The tap
        point (125 px below) lands on the monster body, as for every other arrow.
        """
        if not combat_timer(im)['frame_verified']:return []
        x0,y0,x1,_=self.TIMER_BOX
        left=x0-10;region=mask[0:y0+2,left:x1+10].astype(np.float32)
        found=[]
        for source in self.shapes:
            _,_,stats,_=cv2.connectedComponentsWithStats(source.astype(np.uint8))
            if len(stats)<2:continue
            x,y,w,h,_=max(stats[1:],key=lambda r:r[4])
            body=source[y:y+h,x:x+w].astype(np.float32)
            widths=(body>0).sum(1)
            if not len(widths) or widths.max()<20:continue          # a down arrow: shaft rows, then the wide head
            shaft_rows=int(np.argmax(widths>=widths.max()*.85))
            if shaft_rows<10:continue
            cols=np.where(body[:shaft_rows].sum(0)>0)[0]
            shaft=body[:shaft_rows,cols.min():cols.max()+1]
            sh,sw=shaft.shape
            if region.shape[0]<sh or region.shape[1]<sw:continue
            overlap=cv2.matchTemplate(region,shaft,cv2.TM_CCORR)
            extra=cv2.matchTemplate(region,np.ones_like(shaft),cv2.TM_CCORR)
            iou=overlap/np.maximum(1,extra+shaft.sum()-overlap)
            for _ in range(4):
                _,value,_,(mx,my)=cv2.minMaxLoc(iou)
                if value<.70:break
                iou[max(0,my-sh):my+sh,max(0,mx-sw):mx+sw]=0
                if my+sh<y0-6:continue                               # must rest on the timer
                cx=left+mx+sw//2;cy=my+sh//2
                if not x0<=cx<=x1 or any(abs(cx-p[0])<25 for p in found):continue
                # The enemy's own level disc pokes out just below the timer, left of the arrow
                # (dark ring >=217 px, white "40" >=38 px on the 13 live frames; sky blobs and
                # enemies whose bar is visible lower down: ring <=127).
                disc=im[43:60,max(0,cx-70):max(0,cx-15)].astype(int)
                if (int((disc.max(2)<90).sum())<180
                        or int(((disc.min(2)>200)&(disc.max(2)-disc.min(2)<40)).sum())<30):continue
                pixels=im[my:my+sh,left+mx:left+mx+sw][(shaft>0)&(mask[my:my+sh,left+mx:left+mx+sw]>0)]
                if not len(pixels):continue
                color=np.median(pixels,axis=0)
                affinity='green' if color[1]>color[0]*1.2 else 'red' if color[1]<110 else 'yellow'
                found.append((cx,cy,1.0,affinity))                    # HP hidden by the timer: unknown, read as full
        return found

    def describe(self,image,target_side=None):
        if target_side not in (None,'enemy','ally'):
            raise ValueError('invalid_target_side')
        if not getattr(self,'extra_shapes_loaded',False):
            for path in (Path(__file__).resolve().parents[1]/'profiles/templates/world_arena').glob('arrow-extra-*.png'):
                self.shapes.append(self.colored(np.asarray(Image.open(path).convert('RGB'))).astype(np.uint8))
            self.extra_shapes_loaded=True
        im=normalized(image);mask=self.colored(im).astype(np.uint8)
        scene=mask[0:430,40:900];points=[]
        # Crop padding and perspective vary. Compare each isolated filled
        # arrow silhouette in normalized coordinates, then require an HP bar.
        silhouettes=[]
        for shape in self.shapes:
            _,_,stats,_=cv2.connectedComponentsWithStats(shape)
            if len(stats)<2:continue
            x,y,w,h,area=max(stats[1:],key=lambda row:row[4])
            if h>=18 and w>=10:silhouettes.append(cv2.resize(shape[y:y+h,x:x+w],(24,32),interpolation=cv2.INTER_NEAREST))
        _,_,stats,_=cv2.connectedComponentsWithStats(scene)
        kernel=np.ones((3,3),np.uint8)
        for x,y,w,h,area in stats[1:]:
            if not (12<=w<=48 and 22<=h<=65 and .9<=h/w<=2.6 and 100<=area<=1600):continue
            glyph=cv2.resize(scene[y:y+h,x:x+w],(24,32),interpolation=cv2.INTER_NEAREST)
            matched=any(min(np.logical_and(glyph,cv2.dilate(s,kernel)).sum()/max(1,glyph.sum()),
                            np.logical_and(s,cv2.dilate(glyph,kernel)).sum()/max(1,s.sum()))>.91 for s in silhouettes)
            if not matched:continue
            cx,cy=x+40+w//2,y+h//2
            below=im[min(561,y+h):min(562,y+h+55),max(0,cx-70):min(1000,cx+70)]
            green=(below[...,1]>90)&(below[...,1]>below[...,0]*1.35)&(below[...,2]<120)
            rows=green.sum(1)
            if not len(rows) or rows.max()<1 or green.sum()<3:continue
            row=int(np.argmax(rows));ys,xs=np.where(green[max(0,row-2):row+3])
            if not len(xs):continue
            pixels=im[y:y+h,x+40:x+40+w][scene[y:y+h,x:x+w].astype(bool)].astype(float)
            color=np.median(pixels,axis=0)
            affinity='green' if color[1]>color[0]*1.2 else 'red' if color[1]<110 else 'yellow'
            points.append((cx,cy,min(1,float(xs.max()-xs.min()+1)/HP_BAR_FULL_PIXELS),affinity))
        for shape,scale in ((shape,scale) for shape in self.shapes for scale in (.9,1,1.1)):
            needle=cv2.resize(shape,None,fx=scale,fy=scale,interpolation=cv2.INTER_NEAREST)
            h,w=needle.shape
            if not needle.sum():continue
            score=cv2.matchTemplate(scene.astype(np.float32),needle.astype(np.float32),cv2.TM_CCORR_NORMED)
            for _ in range(12):
                _,value,_,(x,y)=cv2.minMaxLoc(score)
                if value<.90:break
                cx,cy=x+40+w//2,y+h//2
                score[max(0,y-h):y+h,max(0,x-w):x+w]=0
                if any(abs(cx-p[0])+abs(cy-p[1])<18 for p in points):continue
                # Filled glyph and surrounding negatives must agree. Bright
                # hair/flames cannot qualify merely by overlapping the glyph.
                actual=scene[y:y+h,x:x+w]
                union=np.logical_or(actual,needle).sum()
                if np.logical_and(actual,needle).sum()/max(1,union)<.82:continue
                below=im[min(561,cy+h//2):min(562,cy+h//2+55),max(0,cx-70):min(1000,cx+70)]
                green=(below[...,1]>90)&(below[...,1]>below[...,0]*1.35)&(below[...,2]<120)
                rows=green.sum(1)
                if not len(rows) or rows.max()<1 or green.sum()<3:continue
                row=int(np.argmax(rows));ys,xs=np.where(green[max(0,row-2):row+3])
                if not len(xs):continue
                color=im[cy,cx].astype(int)
                affinity='green' if color[1]>color[0]*1.2 else 'red' if color[1]<110 else 'yellow'
                hp=min(1,float(xs.max()-xs.min()+1)/HP_BAR_FULL_PIXELS)
                points.append((cx,cy,hp,affinity))
        units=[]
        if not points:
            self.timer_hidden_arrows(im,mask,points,target_side)
        if target_side=='enemy':
            points+=self.occluded_bar_arrows(im,points)
            if points:self.timer_hidden_arrows(im,mask,points,target_side,only_hidden=True)
        if target_side=='enemy':
            # Skill art and the active ally's floor ring can resemble arrows.
            # The selected skill names a side, not proof that every colored
            # shape belongs to it. Bind each arrow to a current enemy HP bar,
            # level text and ATB before exposing a legal target coordinate.
            # Small live fills remain usable when that arrow also agrees.
            bars=self.enemy_health_bars(im,minimum_fill=1)
            points=[p for p in points if any(x-10<=p[0]<=x+90 and 8<=y-p[1]<=90
                                             for x,y,w,h in bars)]
            # Threat on an enemy (icon just above/left of its HP bar) forces that
            # single target, whatever the arrows look like under the timer.
            owners=[(x,y,w,h) for x,y,w,h in bars for ix,iy in self.threat_icons(im)
                    if x-15<=ix<=x+95 and 0<=y-iy<=30]
            if len(owners)==1:
                x,y,w,h=owners[0]
                points=[p for p in points if x-10<=p[0]<=x+90 and 8<=y-p[1]<=90] or \
                       [(x+30,y-40,min(1,float(w)/HP_BAR_FULL_PIXELS),'yellow')]
            elif len(points)>=2 or (len(points)==1 and len(bars)>=2 and not self.provoke_visible(im)):
                # 2026-11-20: one arrow with other HP bars and no Provoke icon on
                # our side is not a provoke either (the others sat behind the timer).
                # Two verified arrows prove a free enemy choice (a provoke shows
                # exactly one). Every verified enemy HP bar is then a legal
                # target, even where its arrow is hidden by the top gauge or a
                # debuff icon (2026-11-10: the 43% enemy was not a candidate).
                for x,y,w,h in bars:
                    if any(x-10<=p[0]<=x+90 and 8<=y-p[1]<=90 for p in points):continue
                    points.append((x+30,y-40,min(1,float(w)/HP_BAR_FULL_PIXELS),'yellow'))
            if not points:points=self.timer_top_arrows(im,mask)   # 2026-12-01: top-slot enemy under the timer
        for side in ('enemy','ally'):
            # Selected skill arrows identify legal recipients. Their bounce
            # can cross the screen boundary used by the unknown-slot fallback.
            entries=sorted((p for p in points if (
                target_side==side if target_side is not None
                else (p[1]<180)==(side=='enemy'))),key=lambda p:p[0])
            if side=='ally' and target_side=='ally':
                # 2026-11-11 match b5530990: a yellow shape in the enemy row (arrow
                # height ~148) became 'ally:3' at 20% HP; Artamiel's heal kept
                # tapping that enemy until the timer ran out. Ally arrows sit at
                # 165+ (lowest real one 173); anything higher is the enemy row.
                entries=[e for e in entries if e[1]>=ALLY_ARROW_MIN_Y]
            for i,(x,y,hp,affinity) in enumerate(entries):
                units.append({'id':f'{side}:{i}','hp':hp,'affinity':affinity,'side':side,
                              'point':[int(x),min(540,int(y)+125)],'arrow':[int(x),int(y)]})
        return units
