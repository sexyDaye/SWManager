"""Account-local dungeon changes; only verified Abyss Hard, 30 runs."""
import json
import time
from pathlib import Path
import numpy as np
from PIL import Image

NAMES = {'giant': '거인의 던전', 'dragon': '용의 던전', 'death': '죽음의 던전',
         'steel':'강철의 던전','punisher':'심판의 던전','raid':'이계 레이드'}
ABYSS_DUNGEONS=frozenset(NAMES)-{'raid'}
SUPPORTED_DUNGEONS=frozenset(NAMES)

def home_dungeon(w):
    """The account's own dungeon for automatic returns (Trial end, Arena/energy return, background).

    2026-12-09 21:47 훈익: the Trial's return after Normal 100 asked for a fixed 'dungeon:dragon'
    and paused on the locked Dragon Hard. Defaults (user 12-09): 훈익 Giant, others Death; the
    saved account/identity choice ('dungeon') wins."""
    saved=w.store.flag(w.id,'dungeon')
    if saved in SUPPORTED_DUNGEONS:return saved
    fallback=(getattr(w,'account',None) or {}).get('morning_routine_dungeon') or 'death'
    return fallback if fallback in SUPPORTED_DUNGEONS else 'death'
ALIASES = {'거던': 'giant', '거인': 'giant', '거인의던전': 'giant',
           '용던': 'dragon', '용': 'dragon', '용의던전': 'dragon',
           '죽던': 'death', '죽음': 'death', '죽음의던전': 'death', '레이드':'raid','이계레이드':'raid',
           '강철':'steel','강던':'steel','강철의던전':'steel','심판':'punisher','심던':'punisher','심판의던전':'punisher'}

def label(target):
    return ('레이드 5단계 30회' if target=='raid' else
            NAMES[target]+' 12층(심연 Hard) 30회' if target in {'steel','punisher'} else NAMES.get(target,'던전')+' 심연 Hard 30회')

def preparation_verified(facts):
    if facts.get('dungeon')=='raid':
        from .raid import preparation_verified as raid_verified
        return raid_verified(facts)
    return facts.get('difficulty')=='hard' and (facts.get('dungeon') not in {'steel','punisher'} or facts.get('floor')==12)

def normalize(value):
    value = str(value).replace(' ', '')
    value = ALIASES.get(value, value)
    if value not in NAMES:
        raise ValueError('거던 / 용던 / 죽던 / 강철 / 심판 / 레이드 중 선택해 주세요.')
    return value

def menu(number):
    from .channel_menu import branch
    return branch(f'{number}번 · 일반 던전',
        '강철·심판은 12층(심연 Hard), 일반 던전은 심연 하드, 레이드는 5단계로 30회 진행합니다. 기존 편성을 사용해요.',
        [(name+' · 30회',f'{number}번 {name} 변경') for name in ('거던','용던','죽던')]+[
        ('강철 12층 · 30회',f'{number}번 강철 12층 30회 시작'),('심판 12층 · 30회',f'{number}번 심판 12층 30회 시작'),('레이드 5단계 · 30회',f'{number}번 레이드 5단계 시작')]+
        [('뒤로',f'{number}번 전투 메뉴')])


def charge_method_close(image, profile_dir):
    path = Path(profile_dir) / 'templates/dungeon/charge_method_close.png'
    if not path.is_file():
        return None
    with Image.open(path) as template:
        expected = np.asarray(template.convert('RGB'), dtype=np.int16)
    actual = np.asarray(image.crop((729,143,758,173)).convert('RGB'), dtype=np.int16)
    return [743,157] if np.abs(actual-expected).mean() <= 12 else None


class Navigation:
    def __init__(self, directory):
        path = Path(directory) / 'templates' / 'dungeon' / 'navigation.json'
        self.specs = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        self.templates = {k: np.asarray(Image.open(path.parent / (k+'.png')).convert('RGB'), dtype=np.float32)
                          for k in self.specs}
        titles=path.parent/'battle_titles.json'
        self.battle_titles=json.loads(titles.read_text(encoding='utf8')) if titles.exists() else []
        self._half_templates={}
        from .kairos_extra import KairosList
        self.kairos=KairosList(directory)
        for title in self.battle_titles:
            for anchor in title['anchors']:
                anchor['pixels']=np.asarray(Image.open(path.parent/anchor['file']).convert('RGB'),dtype=np.float32)

    def battle_context(self,image):
        """Actual repeat title, independent of the user's saved dungeon target."""
        import cv2
        im=np.asarray(image.convert('RGB').resize((1000,562),Image.Resampling.LANCZOS),dtype=np.float32)
        def hit(anchor,strict_name=False):
            x1,y1,x2,y2=anchor['roi'];region=im[y1-3:y2+3,x1-3:x2+3]
            needle=anchor['pixels'];h,w=needle.shape[:2]
            _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(region,needle,cv2.TM_SQDIFF))
            actual=region[y:y+h,x:x+w]
            score=max(1-float(abs(actual-needle).mean())/255,
                1-float(abs(cv2.GaussianBlur(actual,(3,3),0)-cv2.GaussianBlur(needle,(3,3),0)).mean())/255)
            if score<.97:return False
            if strict_name:
                # Beige title backgrounds dominate RGB averages; require the
                # actual dark name glyphs too (Steel and Punisher share suffixes).
                a,t=actual.max(2)<135,needle.max(2)<135
                return np.logical_and(a,t).sum()/max(1,np.logical_or(a,t).sum())>=.85
            return True
        matches=[title for title in self.battle_titles if all(hit(a,i==0) for i,a in enumerate(title['anchors']))]
        if len(matches)!=1:return {}
        title=matches[0]
        return {k:v for k,v in {'battle_name':title['name'],'battle_supported':title['supported'],
                               'dungeon':title.get('dungeon'),'difficulty':title.get('difficulty'),
                               'floor':title.get('floor')}.items() if v is not None}

    def building_progress_roi(self,image):
        boxes=self.building_progress_rois(image)
        return boxes[0] if boxes else None

    def building_progress_rois(self,image):
        """Locate the repeat-battle swords, never a number at a fixed village spot."""
        if 'facility_progress_swords' not in self.templates:return []
        import cv2
        im=image.resize((1000,562),Image.Resampling.LANCZOS)
        scene=np.asarray(im,dtype=np.float32)[100:480,100:900]
        best=(0,None)
        for source in (v for k,v in self.templates.items() if k.startswith('facility_progress_swords')):
          for scale in (.85,1,1.15):
            needle=cv2.resize(source,None,fx=scale,fy=scale,interpolation=cv2.INTER_LINEAR)
            h,w=needle.shape[:2]
            _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(scene,needle,cv2.TM_SQDIFF))
            score=1-float(np.mean(np.abs(scene[y:y+h,x:x+w]-needle)))/255
            if score>best[0]:best=(score,(100+x+w/2,100+y+h/2,scale))
        if best[0]<self.specs['facility_progress_swords']['threshold']:
            # Grass, buildings and the icon's glow vary independently. Compare
            # the blades and gold handles only, across continuous icon scales.
            candidates=[]
            for source in (v for k,v in self.templates.items() if k.startswith('facility_progress_swords')):
                for scale in np.arange(.7,1.36,.05):
                    needle=cv2.resize(source,None,fx=float(scale),fy=float(scale),interpolation=cv2.INTER_LINEAR)
                    h,w=needle.shape[:2];low=needle.min(2);high=needle.max(2)
                    mask=(((low>155)&(high-low<95))|((needle[:,:,0]>180)&(needle[:,:,1]>125)
                        &(needle[:,:,2]<140)&(needle[:,:,0]>needle[:,:,1]*1.12))).astype(np.uint8)
                    if mask.sum()<40:continue
                    result=cv2.matchTemplate(scene,needle,cv2.TM_SQDIFF,mask=mask)
                    value,_,(x,y),_=cv2.minMaxLoc(result)
                    score=1-float(np.sqrt(max(0,value)/max(1,np.sum(needle[mask>0]**2))))
                    if score>=.8:candidates.append((score,(100+x+w/2,100+y+h/2,float(scale))))
            points=[]
            for score,point in sorted(candidates,reverse=True):
                if all(abs(point[0]-p[0])+abs(point[1]-p[1])>10 for p in points):points.append(point)
                if len(points)>=10:break
        else:points=[best[1]]
        return [[round(x-22*scale),round(y+16*scale),round(x+22*scale),round(y+32*scale)] for x,y,scale in points]

    def dim_repeat_menu(self,im):
        """2026-11-12 account3: the village repeat menu is sometimes drawn dimmed
        (labels ~150 instead of ~210, explore glow behind its label). Plain
        colour scores fell to .89-.91 and the plain village went 'unknown' until
        the screen-hold pause. Compare the label shapes brightness-independently
        and reject popups (parchment panel) and full-screen dim overlays."""
        import cv2
        def ncc(name):
            best=-1.
            for key in [k for k in self.specs if k==name or k.startswith(name+'_')]:
                x1,y1,x2,y2=self.specs[key]['roi'];m=6
                a=cv2.cvtColor(np.asarray(im.crop([x1-m,y1-m,x2+m,y2+m]).convert('RGB'),dtype=np.float32),cv2.COLOR_RGB2GRAY)
                t=cv2.cvtColor(self.templates[key],cv2.COLOR_RGB2GRAY)
                best=max(best,float(cv2.matchTemplate(a,t,cv2.TM_CCOEFF_NORMED).max()))
            return best
        if not all(n in self.specs for n in ('village_repeat','village_info','village_edit')):return False
        if ncc('village_info')<.98 or ncc('village_edit')<.98:return False
        repeat=ncc('village_repeat');explore=ncc('village_explore') if 'village_explore' in self.specs else 1.
        # 2026-11-13 09:21 account2: '연속전투/탐색전투' drawn half-transparent
        # (.81/.89) while '차원이동' (repeat menu only; '몬스터' in the basic
        # menu) stays opaque. A covered/blacked slot still fails (< .70).
        opaque_dimension=('village_dimension_move' in self.specs and ncc('village_dimension_move')>=.97
                          and repeat>=.70 and explore>=.70)
        if not opaque_dimension:
            if repeat<.94:return False
            if explore<.85:return False   # dimmed live .89-.92
        z=np.asarray(im.crop((250,60,750,470)).convert('RGB'),dtype=np.int16)
        r,g,b=z[...,0],z[...,1],z[...,2]
        parchment=float(((r>180)&(g>150)&(b>100)&(b<200)&(r>b+40)&(r>=g)).mean())
        return parchment<.15 and float(z.mean())>100

    def locate_facility_body(self, normalized, near, radius=40, threshold=.94):
        """Portal-body templates around ``near`` on a 1000x562 frame, or None.

        2026-12-09 19:43 훈익: the village portal was read from these templates, but the fresh tap proof
        (arena markers) found no marker near it and refused every tap. Same templates, small window."""
        import cv2
        a=np.asarray(normalized.convert('RGB'),dtype=np.float32)
        for key in ['facility_body']+sorted(k for k in self.templates if k.startswith('facility_body_')):
            t=self.templates[key];h,w=t.shape[:2]
            x0,y0=max(0,near[0]-w//2-radius),max(0,near[1]-h//2-radius)
            scene=a[y0:min(a.shape[0],near[1]+h//2+radius+1),x0:min(a.shape[1],near[0]+w//2+radius+1)]
            if scene.shape[0]<h or scene.shape[1]<w:continue
            _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(scene,t,cv2.TM_SQDIFF))
            if 1-float(np.mean(np.abs(scene[y:y+h,x:x+w]-t)))/255>=threshold:
                return [x0+x+w//2,y0+y+h//2]
        return None

    def _x_glyph(self, im, threshold):
        """Centre of the gold close X in the top-right promotion slot when its silhouette IoU reaches threshold."""
        name='promotion_close_generic'
        if name not in self.templates:return None
        import cv2
        x1,y1,x2,y2=self.specs[name]['roi'];margin=6
        mask=lambda a:((a[...,0]>180)&(a[...,1]>160)&(a[...,0]>a[...,2]*1.15)&(a[...,1]>a[...,2]*1.05)).astype(np.float32)
        needle=mask(self.templates[name]);h,w=needle.shape
        region=mask(np.asarray(im.crop((x1-margin,y1-margin,x2+margin,y2+margin)),dtype=np.float32))
        if needle.sum()<40:return None
        _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(region,needle,cv2.TM_SQDIFF))
        actual=region[y:y+h,x:x+w]
        overlap=np.logical_and(actual,needle).sum()/max(1,np.logical_or(actual,needle).sum())
        return [x1-margin+x+w//2,y1-margin+y+h//2] if overlap>=threshold else None

    def facts(self, image, promotion_only=False, normalized=None):
        if not self.specs:
            return {}
        im = normalized if normalized is not None else image.resize((1000,562), Image.Resampling.LANCZOS)
        def match(name):
            if name not in self.specs:return False
            spec = self.specs[name]
            import cv2
            x1,y1,x2,y2=spec['roi']; margin=6
            a = np.asarray(im.crop([x1-margin,y1-margin,x2+margin,y2+margin]).convert('RGB'), dtype=np.float32)
            t = self.templates[name]
            if name in {'siege_attack_victory_banner','siege_attack_victory_text'}:
                # The victory overlay can cover a dungeon pass advertisement.
                # Match its yellow/white lettering without the translucent background.
                mask=(lambda z:(z[...,0]>190)&(z[...,1]>140)&(z[...,2]<130)) if name.endswith('banner') else (lambda z:(z.min(2)>150)&(z.max(2)>205))
                a,t=mask(a).astype('float32'),mask(t).astype('float32');h,w=t.shape
                if t.sum()<50:return False
                _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(a,t,cv2.TM_SQDIFF));actual=a[y:y+h,x:x+w]
                return np.logical_and(actual,t).sum()/max(1,np.logical_or(actual,t).sum())>=.9
            if name.startswith('title_hard_'):
                # Gold background similarity hid the different dungeon names.
                # Compare the actual dark title glyphs, not the shared panel.
                mask=lambda z:(z.max(2)<130).astype(np.float32)
                a,t=mask(a),mask(t);h,w=t.shape
                if t.sum()<40:return False
                _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(a,t,cv2.TM_SQDIFF))
                actual=a[y:y+h,x:x+w]
                return np.logical_and(actual,t).sum()/max(1,np.logical_or(actual,t).sum())>=.84
            if name=='village_resource':
                # The red-energy icon sits on a translucent bar; the village
                # behind it (grass/rock) moved the plain score to .917 on
                # 2026-11-09 (account1 stuck on a selected building). Compare
                # the icon's own orange/red pixels. Villages .78-.90, others <.38.
                warm=lambda z:(z[...,0]>150)&(z[...,0]>z[...,2]+60)&(z[...,1]<z[...,0]-30)
                aw,tw=warm(a),warm(t);h,w=tw.shape
                if any(np.count_nonzero(aw[y:y+h,x:x+w]&tw)/max(1,np.count_nonzero(aw[y:y+h,x:x+w]|tw))>=.7
                       for y in range(2*margin+1) for x in range(2*margin+1)):
                    return True
            if name.startswith('boss_75'):
                mask=lambda x:(x[...,0]>180)&(x[...,1]>170)&(x[...,2]>100)
                a,t=mask(a),mask(t)
                h,w=t.shape
                return any(np.count_nonzero(a[y:y+h,x:x+w]&t)/max(1,np.count_nonzero(a[y:y+h,x:x+w]|t))>=.85
                           for y in range(2*margin+1) for x in range(2*margin+1))
            _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(a,t,cv2.TM_SQDIFF))
            h,w=t.shape[:2]
            actual=a[y:y+h,x:x+w]
            score=1-float(np.mean(np.abs(actual-t)))/255
            threshold=spec.get('threshold',.975)
            if image.size!=(1000,562) and threshold-.035<=score<threshold:
                score=max(score,1-float(np.mean(np.abs(cv2.GaussianBlur(actual,(3,3),0)-cv2.GaussianBlur(t,(3,3),0))))/255)
            return score>=threshold
        def hit(name):
            return match(name) or any(match(key) for key in self.specs if key.startswith(name+'_'))
        def locate(name,threshold=.97):
            if name not in self.templates:return None
            import cv2
            a=np.asarray(im.convert('RGB'),dtype=np.float32)
            t=self.templates[name];h,w=t.shape[:2]
            _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(a,t,cv2.TM_SQDIFF))
            if 1-float(np.mean(np.abs(a[y:y+h,x:x+w]-t)))/255 < threshold:return None
            return [x+w//2,y+h//2]
        def facility():
            # 2026-11-21 11:09 account1: the idle portal showed a swirl and floating
            # rune stones (.896-.912 vs the plain body); each variant is a full body.
            # 2026-12-09: nine variants cost ~33 ms each on the full frame (input window 1.2 s).
            # Find each candidate on a half-size frame, then score it at full size nearby
            # with the same .94 rule.
            import cv2
            full=np.asarray(im.convert('RGB'),dtype=np.float32)
            half=cv2.resize(full,(full.shape[1]//2,full.shape[0]//2),interpolation=cv2.INTER_AREA)
            for key in ['facility_body']+sorted(k for k in self.templates if k.startswith('facility_body_')):
                t=self.templates[key];h,w=t.shape[:2]
                cache=self.__dict__.setdefault('_half_templates',{});small=cache.get(key)
                if small is None:
                    small=cache[key]=cv2.resize(t,(w//2,h//2),interpolation=cv2.INTER_AREA)
                _,_,(hx,hy),_=cv2.minMaxLoc(cv2.matchTemplate(half,small,cv2.TM_SQDIFF))
                x0,y0=max(0,2*hx-6),max(0,2*hy-6)
                scene=full[y0:min(full.shape[0],2*hy+h+6),x0:min(full.shape[1],2*hx+w+6)]
                if scene.shape[0]<h or scene.shape[1]<w:continue
                _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(scene,t,cv2.TM_SQDIFF))
                if 1-float(np.mean(np.abs(scene[y:y+h,x:x+w]-t)))/255>=.94:
                    return [x0+x+w//2,y0+y+h//2]
            return None
        def active_battle():
            point=locate('active_repeat_icon')
            return {'battle_button':point} if point else {}
        # Package artwork changes independently of its fixed gold close glyph.
        # Siege standings (1st/2nd/3rd), outcome banners and reward amounts
        # vary. Require both fixed result phrases and both reward labels;
        # touching the overlay dismisses it without a confirmation button.
        if all(hit(name) for name in ('siege_result_prefix','siege_result_suffix',
                                     'siege_result_guild_label','siege_result_crystal_label')):
            return {'state':'dungeon_promotion','close_verified':True,'close_xy':[500,245],
                    'overlay':'siege_result','overlay_page':'siege_end_rewards'}
        if all(hit(name) for name in ('siege_attack_defeat_banner','siege_attack_defeat_text','siege_attack_score_icon')):
            return {'state':'dungeon_promotion','close_verified':True,'close_xy':[500,245],
                    'overlay':'siege_attack_result','overlay_page':'siege_end_defeat'}
        # 2026-12-11 14:51 다에 (user: "점령전 저렇게 패배나 승리가 뜨면 눌러서 닫도록"): 'DEFEATED / 점령전에서 2위를
        # 하였습니다' stayed 10 min (unknown_screen_persisted, then a game restart). The defeat text template was made on
        # another rank ('N위' differs: .718) and the village shows through the translucent box (plain text scores
        # .94-.96 < .97). Banner + score icon as before, and the fixed white letters of '점령전에서' / '를 하였습니다' /
        # '크리스탈' (the rank digit is outside them): this page .92/.94/.91, other screens <= .14.
        def white_iou(name):
            if name not in self.specs or name not in self.templates:return 0.0
            import cv2
            x1,y1,x2,y2=self.specs[name]['roi'];m=6
            white=lambda z:(z.min(2)>150)&(z.max(2)>205)
            a=white(np.asarray(im.crop([x1-m,y1-m,x2+m,y2+m]).convert('RGB'),dtype=np.float32)).astype(np.float32)
            t=white(self.templates[name]).astype(np.float32);h,w=t.shape
            if t.sum()<50:return 0.0
            _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(a,t,cv2.TM_SQDIFF));actual=a[y:y+h,x:x+w]
            return float(np.logical_and(actual,t).sum()/max(1,np.logical_or(actual,t).sum()))
        if (hit('siege_attack_defeat_banner') and hit('siege_attack_score_icon')
                and all(white_iou(n)>=.85 for n in ('siege_result_prefix','siege_result_suffix','siege_result_crystal_label'))):
            return {'state':'dungeon_promotion','close_verified':True,'close_xy':[500,245],
                    'overlay':'siege_attack_result','overlay_page':'siege_end_defeat'}
        if all(hit(name) for name in ('siege_attack_victory_banner','siege_attack_victory_text','siege_attack_victory_score')):
            return {'state':'dungeon_promotion','close_verified':True,'close_xy':[500,245],
                    'overlay':'siege_attack_result','overlay_page':'siege_end_victory'}
        if hit('rune_inspect_title') and hit('rune_inspect_close') and hit('rune_inspect_done'):
            return {'state':'dungeon_promotion','close_verified':True,'close_xy':[500,520],
                    'overlay':'rune_inspection'}
        # 2026-12-01: the event title changes every month (11월 '출석 이벤트' ->
        # 12월 '행복한 12월! 연말 특별 출석 이벤트'), so the fixed '매일매일 출석
        # 보상이 2배!' line under the 출석 패스 banner is an alternative anchor.
        if ((hit('attendance_title') or hit('attendance_double'))
                and hit('attendance_pass') and hit('attendance_close')):
            x1,y1,x2,y2=self.specs['attendance_close']['roi']
            return {'state':'dungeon_promotion','close_verified':True,
                    'close_xy':[(x1+x2)//2,(y1+y2)//2],'overlay':'daily_attendance'}
        if all(hit(name) for name in ('skill_event_title','skill_event_prompt','skill_event_close')):
            return {'state':'dungeon_promotion','close_verified':True,'close_xy':[962,58],
                    'overlay':'skill_event'}
        # 2026-12-07 10:24 (Monday) 다에·희옥: the weekly '아레나 보상' popup ('Arena Reward', crystals already
        # '획득!!!') held both accounts after login as an unknown screen. Fixed title/label/button only (the tier
        # badge and amount change weekly); '확인' only acknowledges a reward that was already granted.
        if all(name in self.specs and hit(name) for name in ('arena_weekly_title','arena_weekly_label','arena_weekly_ok')):
            return {'state':'dungeon_promotion','close_verified':True,'close_xy':[500,428],
                    'overlay':'arena_weekly_reward'}
        # 2026-12-13 15:49 칸다소바 (user "칸다소바는 왜 또 멈췄니"): opening the Cairos list showed a one-time notice
        # '새로운 도전을 할 수 있는 심판의 던전 [심연의 층] 난이도가 열렸습니다.' over the list -> unknown 15 s -> paused
        # unknown_screen_persisted. Fixed first line, '확인' and the '심연의 층 ?' caption (the dungeon name in the
        # second line varies); '확인' only acknowledges the notice. All accounts.
        if all(name in self.specs and hit(name) for name in ('abyss_unlock_text','abyss_unlock_ok','abyss_unlock_caption')):
            return {'state':'dungeon_promotion','close_verified':True,'close_xy':[500,420],
                    'overlay':'abyss_unlock_notice'}
        # 2026-12-17 08:33 다에·옥절·희옥 (user "예외처리잘해요"): after the attendance popup the login showed the
        # '12월의 따스한 한정 패키지' package shop (prices in won, or crystals on 옥절) and all three accounts paused
        # unknown_screen_persisted. Its X sits on the character's crystal staff, so the generic X silhouette scores .818
        # (< .85). The shop label at the bottom left and the refund footer are fixed (1.000 / .996 on all three); with
        # both verified the same X silhouette at .75 is enough. Only the located X is tapped, never a price button.
        if 'package_shop_label' in self.specs and hit('package_shop_label') and hit('package_shop_footer'):
            point=self._x_glyph(im,.75)
            if point:
                return {'state':'dungeon_promotion','close_verified':True,'close_xy':point,'overlay':'package_shop'}
        # Search only its observed top-right slot, requiring the complete X
        # silhouette; an empty slot or a close control elsewhere is not an ad.
        name='promotion_close_generic'
        if name in self.templates:
            import cv2
            x1,y1,x2,y2=self.specs[name]['roi'];margin=6
            mask=lambda a:((a[...,0]>180)&(a[...,1]>160)&(a[...,0]>a[...,2]*1.15)&(a[...,1]>a[...,2]*1.05)).astype(np.float32)
            needle=mask(self.templates[name]);h,w=needle.shape
            region=mask(np.asarray(im.crop((x1-margin,y1-margin,x2+margin,y2+margin)),dtype=np.float32))
            if needle.sum()>=40:
                _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(region,needle,cv2.TM_SQDIFF))
                actual=region[y:y+h,x:x+w]
                overlap=np.logical_and(actual,needle).sum()/max(1,np.logical_or(actual,needle).sum())
                if overlap>=self.specs[name]['threshold']:
                    return {'state':'dungeon_promotion','close_verified':True,
                            'close_xy':[x1-margin+x+w//2,y1-margin+y+h//2]}
        if hit('pass_body') and hit('pass_premium') and hit('pass_close'):
            return {'state':'dungeon_promotion','close_verified':True}
        if hit('event_close') and hit('event_back') and hit('event_label'):
            return {'state':'dungeon_promotion','close_verified':True}
        if promotion_only:return {}
        # 2026-12-18 08:48 옥절: a 30-run repeat battle was already running, the village portal was not found, and
        # the world-map route tapped Cairos -> '연속전투 진행 중에는 해당 전투를 진행할 수 없습니다.' [확인] -> unknown,
        # paused 15 s later. Read the notice (sentence + its 확인) so the dungeon route can close it. All accounts.
        if hit('repeat_busy_text') and hit('repeat_busy_ok'):
            return {'state':'dungeon_repeat_busy','ok_xy':[500,338]}
        kairos=self.kairos.facts(im)
        if kairos.get('dungeon') in {'steel','punisher'}:return kairos
        if all(hit(name) for name in ('complete30_title','complete30_message','complete30_again')):
            return {'state':'finished','result_verified':True,**self.battle_context(image)}
        if hit('scenario_title') and hit('restart_vs') and hit('restart_cancel'):
            return {'state':'dungeon_return','action':'cancel_preparation'}
        if hit('single_start') and hit('restart_vs') and hit('restart_cancel'):
            return {'state':'dungeon_return','action':'cancel_preparation'}
        if hit('magic_title') and hit('magic_refresh') and hit('magic_close'):
            return {'state':'dungeon_return','action':'close_magic_shop'}
        if hit('map_back') and locate('map_mountain',.96) and locate('map_forest',.96):
            return {'state':'dungeon_map'}
        if hit('map_back'):
            # 2026-12-06 19:56 account1: the world map was panned 314 px left; both labels were found at exactly
            # their usual spacing but scored .944/.953 (< .96, other map art behind the label) -> unknown_screen
            # paused. Accept a panned map when both labels sit at their usual relative offset; the Cairos tap moves
            # by the same shift, and a Cairos point off screen sends the route home instead (all accounts).
            mountain,forest=locate('map_mountain',.93),locate('map_forest',.93)
            if mountain and forest:
                rel=[forest[0]-mountain[0],forest[1]-mountain[1]]
                if abs(rel[0]-MAP_LABEL_OFFSET[0])<=4 and abs(rel[1]-MAP_LABEL_OFFSET[1])<=4:
                    shift=[mountain[0]-MAP_MOUNTAIN_CENTER[0],mountain[1]-MAP_MOUNTAIN_CENTER[1]]
                    cairos=[MAP_CAIROS[0]+shift[0],MAP_CAIROS[1]+shift[1]]
                    f={'state':'dungeon_map','map_shift':shift}
                    if 40<=cairos[0]<=900 and 60<=cairos[1]<=530:f['cairos_xy']=cairos
                    return f
        if hit('village_repeat') and hit('village_explore') and hit('village_info'):
            return {'state':'dungeon_home','menu':'repeat',**active_battle()}
        if self.dim_repeat_menu(im):
            return {'state':'dungeon_home','menu':'repeat',**active_battle()}
        if hit('village_battle') and hit('village_monster') and hit('village_community'):
            return {'state':'dungeon_home','menu':'basic','facility_button':facility(),**active_battle()}
        # Selecting another village building replaces the bottom menu. Return
        # to the battle facility without relying on that building's position.
        def resembles(name):
            # Plain best score of a slot and its variants (repeat menus .91-.95,
            # selected-building menus .76-.79 on 2026-11-09 screens).
            import cv2
            best=0.
            for key in [k for k in self.specs if k==name or k.startswith(name+'_')]:
                x1,y1,x2,y2=self.specs[key]['roi'];m=6;t=self.templates[key];h,w=t.shape[:2]
                a=np.asarray(im.crop([x1-m,y1-m,x2+m,y2+m]).convert('RGB'),dtype=np.float32)
                _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(a,t,cv2.TM_SQDIFF))
                best=max(best,1-float(np.mean(np.abs(a[y:y+h,x:x+w]-t)))/255)
            return best>=.88
        if (hit('village_info') and hit('village_edit') and hit('village_resource')
                and not resembles('village_repeat') and not resembles('village_explore')):
            return {'state':'dungeon_home','menu':'facility','facility_button':facility(),**active_battle()}
        if hit('world_text') and hit('world_cairos'):
            return {'state':'dungeon_world'}
        if hit('list_title') and hit('list_names'):
            selected = [key for key in NAMES if hit('selected_'+key)]
            if len(selected)!=1:return kairos or {}
            hard = hit('hard_text') or hit('hard_text_locked')
            return {**{k:v for k,v in kairos.items() if k in {'dungeon_choices','hard_xy','kairos_scrolling'}},
                    'state':'dungeon_list','dungeon':selected[0], 'hard_visible':hard,
                    'hard_unlocked':hard and hit('hard_button'),
                    'hard_locked':hard and hit('hard_locked')}
        if hit('stop_text') and hit('stop_after') and hit('stop_yes') and hit('stop_no'):
            return {'state':'dungeon_stop_confirm','after_battle':True}
        if hit('restart_vs') and hit('restart_cancel'):
            bosses=[key for key in NAMES if hit('boss_'+key)]
            titles=[key for key in NAMES if hit('title_hard_'+key)]
            # Stable Hard title is independent of the boss's animated portrait
            # and level glyph. Conflicting dungeon signals never authorize input.
            # Public chat banners can obscure the left dungeon title. Verify
            # the separate right Hard word plus the unambiguous boss instead.
            target=bosses[0] if len(bosses)==1 else titles[0] if len(titles)==1 else None
            hard_header=any(hit('hard_header_'+key) for key in NAMES)
            if (target and hard_header and len(bosses)<=1 and len(titles)<=1
                    and (not titles or not bosses or titles==bosses)
                    and (len(bosses)==1 or hit('boss_75_'+target))):
                return {'state':'dungeon_restart','dungeon':target, 'difficulty':'hard',
                        **({'floor':12} if target in {'steel','punisher'} else {}),
                        'repeat':'30' if hit('repeat_30') else '10' if hit('repeat_10') else None}
        if (hit('restart_vs') and match('prep_single_start_20261130') and match('prep_single_cancel_20261130')
                and not hit('restart_cancel') and not hit('repeat_30') and not hit('repeat_10')):
            # 2026-11-30 23:22 account3 (also 11-26 21:07 account2): the world-map route
            # opens a SINGLE-battle preparation (start/cancel only, no '연속 전투' box).
            # It can never start a repeat; recognised only so it is cancelled.
            bosses=[key for key in NAMES if hit('boss_'+key)]
            if len(bosses)==1 and any(hit('hard_header_'+key) for key in NAMES):
                return {'state':'dungeon_restart','dungeon':bosses[0],'difficulty':'hard','repeat':None,
                        'single_battle':True}
        return kairos or {}

# Unpanned world map (1000x562): map_mountain/map_forest template centres and the Cairos tap (profiles, calibrate_dungeons).
MAP_MOUNTAIN_CENTER=(627,94)
MAP_LABEL_OFFSET=(193,89)
MAP_CAIROS=(550,483)

def transition(worker, observation, *, repeat_progress=None):
    """Override navigation only for an explicit active change request."""
    ticket=worker.remote_ticket
    if not ticket or not ticket['action'].startswith('dungeon:'):return None
    target=ticket['action'].split(':',1)[1]
    state,f=observation.state,observation.facts
    if (ticket.get('initial') and state in {'dungeon_world','dungeon_list','dungeon_map','dungeon_return','restart','dungeon_restart'}
            and getattr(worker,'hold_blocks_restart',lambda o:False)(observation)):
        # An empty repeat menu leads to the world/list rather than a result.
        # Energy-hold settlement may inspect it, but must not select another
        # dungeon below 50. Already-open preparation follows the same exit.
        ticket.update(home_only=True,energy_hold_return=True)
    if state=='dungeon_repeat_busy':
        # The game itself says a repeat battle is running: close the notice, go home, start nothing (all accounts).
        ticket.update(home_only=True,repeat_busy=True)
        worker.repeat_running_at=time.monotonic()
        return 'close_repeat_busy', {'dungeon_list','dungeon_map','dungeon_home','dungeon_world'}
    if not ticket.get('home_only'):
        from .raid import transition as raid_transition
        raid_action=raid_transition(worker,observation,target)
        if raid_action:return raid_action
    if ticket.get('home_only'):
        if f.get('raid_screen')=='preparation':
            return 'raid_cancel_preparation',{'dungeon_world','dungeon_list'}
        if f.get('raid_screen') in {'difficulty','options'}:
            return 'raid_close',{'dungeon_world'}
        if state in {'finished','sold'} and worker.expected=={'finished_no_sale'}:
            return 'close_repeat_world', {'dungeon_home','tower_battle','tower_result','tower_summary','dungeon_map'}
        if state in {'restart','dungeon_restart'}:return 'cancel_preparation', {'dungeon_home','dungeon_world','dungeon_map','dungeon_list'}
        if state=='dungeon_world':return 'close_repeat_world', {'dungeon_home','dungeon_map'}
        if state=='dungeon_list':return 'close_map_list', {'dungeon_map','dungeon_home','dungeon_world'}
        if state=='dungeon_home':
            if ticket.get('repeat_busy'):
                worker.finish_remote('cancelled',worker.name+': 연속전투 진행 중 확인 · 던전 새로 시작 안 함')
                return None
            if ticket.get('energy_hold_return'):
                worker.arena_cycle.mark_hold_settled()
                worker.finish_remote('cancelled',worker.name+': 에너지 50 이상일 때 던전 자동 재개')
            return ('wait',None)
    if state=='dimension_running':
        # A running Inferas batch is a battle in the same repeat window.
        state='running';f={**f,'dungeon':'dimension'}
    if state=='running':
        switching = target != 'raid' and ticket['phase'] == 'requested' and not ticket.get('home_only')
        same_battle = (f.get('dungeon') == target and preparation_verified(f)
                       and f.get('battle_supported') is not False)
        progress = repeat_progress or {}
        count, total = progress.get('count'), progress.get('total')
        if (progress.get('source') == 'building' or type(count) is not int
                or type(total) is not int or total not in {10, 30} or not 0 <= count <= total):
            total = None
        if switching and same_battle and total == 30:
            worker.store.flag(worker.id,'dungeon',target)
            worker.finish_remote('succeeded',worker.name+': 진행 중인 '+label(target)+' 유지 · 자동 관리 적용')
            return None
        if (target=='raid' and ticket['phase']=='requested' and f.get('dungeon')=='raid'
                and f.get('difficulty')=='5' and worker.progress.get('total')==30):
            worker.store.flag(worker.id,'dungeon',target)
            worker.finish_remote('succeeded',worker.name+': 진행 중인 레이드 5단계 30회 유지 · 자동 관리 적용')
            return None
        if ticket.get('initial') and ticket['phase']=='requested':
            # Opening a home menu may reveal an already active background battle.
            worker.store.flag(worker.id,'dungeon_change_pending',False)
            worker.finish_remote('succeeded',worker.name+': 진행 중인 전투 유지')
            return None
        if switching and (
                (same_battle and total is None)
                or (not f.get('dungeon') and worker.store.flag(worker.id, 'dungeon') == target)
                or (f.get('dungeon') == target and not f.get('difficulty'))):
            # A report may retain an older count. Wait for the active batch's
            # own title and repeat counter before adopting or stopping it.
            return 'wait', None
        if ticket['phase']=='started':
            if target in {'steel','punisher'} and (f.get('dungeon')!=target or not preparation_verified(f)):
                return 'wait',None
            if ((target=='raid' or ticket.get('channel_repeat'))
                    and (f.get('dungeon')!=target or f.get('difficulty')!=('5' if target=='raid' else 'hard'))):
                return 'wait',None
            worker.store.flag(worker.id,'dungeon',target)
            worker.finish_remote('succeeded',worker.name+': '+label(target)+' 전투 시작 확인')
            return None
        if ticket['phase']=='stopping':return ('wait',None)
        if ticket['phase']!='requested':raise ValueError('던전 전환 중 예상하지 않은 전투 화면입니다')
        return 'stop_battle', {'dungeon_stop_confirm'}
    if state=='dungeon_stop_confirm':
        if ticket['phase']!='requested' or not f.get('after_battle'):
            raise ValueError('전투 완료 후 종료 확인이 필요합니다')
        return 'confirm_stop_battle', {'running','finished','sold','dimension_finished'}
    if state=='dungeon_world':
        ticket.pop('single_prep',None)   # the repeat window's own world: the right route
        return 'open_cairos', {'dungeon_list'}
    if state=='dungeon_return':
        return f['action'], {'dungeon_home','running','dungeon_world','dungeon_map'}
    if state=='dungeon_home':
        if f.get('battle_button') or f.get('menu')=='repeat' or f.get('facility_button'):
            ticket.pop('single_prep',None)
        if f.get('battle_button'):return 'open_active_battle', {'running','finished','sold'}
        if f.get('menu')=='repeat':return 'open_repeat', {'dungeon_world','running','finished','sold'}
        if f.get('facility_button'):return 'select_battle_facility', {'dungeon_home'}
        # 2026-11-21 19:04 account3: the village camera had moved and the battle
        # facility was off screen -> 5 min 'wait' -> remote_command_timeout.
        # The bottom 'Battle' button reaches the same Cairos list via the world map.
        if f.get('menu')=='basic' and target in ABYSS_DUNGEONS:
            # 2026-11-30: the map route only reaches a single-battle preparation. After
            # that was seen, stop with a clear reason instead of looping map->prep.
            # 2026-12-13 15:56 칸다소바 (also 12-09 20:00 다에, then fixed by hand): the village camera had moved and
            # the portal sat under the bottom menu. Before stopping, drag the village up from verified empty
            # ground (no tap on a building), at most twice per request, and look for the portal again. All accounts.
            if ticket.get('single_prep'):
                if f.get('deselect_xy') and ticket.get('village_drags',0)<2:
                    ticket['village_drags']=ticket.get('village_drags',0)+1
                    return 'village_drag_up', {'dungeon_home'}
                raise ValueError('repeat_facility_not_found')
            return 'open_battle_map', {'dungeon_map'}
        # 2026-11-27 18:11 account3 (also 16:38): the bottom bar showed only 형상변환/정보/편집 ('facility'
        # menu) with the battle facility off screen -> 'wait' 5 min -> remote_command_timeout. A tap on
        # verified empty ground restores the basic menu; the basic route above then takes over.
        if f.get('menu')=='facility' and f.get('deselect_xy'):
            return 'deselect_village', {'dungeon_home'}
        return ('wait',None)
    if state=='dungeon_map':
        # Energy hold (home_only) returns home; 19:50 account3 at 42 energy looped
        # map -> Cairos -> close list -> map before this check.
        if (ticket['phase']=='requested' and target in ABYSS_DUNGEONS and not ticket.get('home_only')
                and not ticket.get('single_prep') and not (f.get('map_shift') and not f.get('cairos_xy'))):
            return 'open_map_cairos', {'dungeon_list'}
        return 'return_home_map', {'dungeon_home'}
    if state=='dungeon_list':
        if ticket['phase']=='returning':return 'close_map_list', {'dungeon_map','dungeon_home','dungeon_world'}
        if ticket.get('single_prep'):
            return 'close_map_list', {'dungeon_map','dungeon_home','dungeon_world'}
        if f.get('dungeon')!=target:
            from .kairos_extra import scroll_route
            if target!='raid' and (target in {'steel','punisher'} or f.get('kairos_scrolling')):
                scroll=scroll_route(target,f)
                if scroll:return scroll,{'dungeon_list'}
            return 'choose_'+target, {'dungeon_list'}
        if f.get('hard_locked'):raise ValueError('dungeon_hard_locked')
        if not f.get('hard_visible') and f.get('kairos_scrolling'):
            return 'dungeon_scroll_stage_down',{'dungeon_list'}
        if not f.get('hard_visible') or not f.get('hard_unlocked'):
            return ('wait',None)  # Let the game's automatic list scroll settle.
        return 'choose_hard', {'dungeon_restart','restart'}
    if state in {'dungeon_restart','restart'}:
        if f.get('single_battle'):
            # World-map entry gave a single battle; go back and use the repeat facility.
            ticket['single_prep']=True
            return 'cancel_preparation', {'dungeon_list','dungeon_map','dungeon_world','dungeon_home'}
        if ticket.get('initial') and f.get('dungeon') in NAMES and f.get('dungeon')!=target:
            return 'cancel_preparation', {'dungeon_world','dungeon_map','dungeon_home'}
        if f.get('dungeon')!=target or not preparation_verified(f):
            raise ValueError('dungeon_target_unverified')
        if str(f.get('repeat'))=='10':
            ready=getattr(worker,'repeat_box_ready',lambda:True)()
            return ('set_repeat_30', {'dungeon_restart','restart'}) if ready else ('wait',None)
        if str(f.get('repeat'))!='30':raise ValueError('Repeat count is not 30')
        from . import blessing_mode
        if (blessing_mode.entering(worker) and not worker.ameria_authorized()
                and ticket.get('phase')=='started'):
            # Preparation shows only the blessing badge, not its numeric count.
            # One verified start exposes the counter/shortage; never replay it
            # or authorize any purchase before observing the positive number.
            return 'wait',None
        return 'start', {'running','battle_continue_confirm','energy_required','charge_method'}
    if state in {'finished','sold'} and worker.expected=={'finished_no_sale'}:
        if ticket.get('initial') and getattr(worker,'hold_blocks_restart',lambda o:False)(observation):
            # User 2026-11-11: below 50 energy the runes are sold and the
            # repeat window is closed; the run is not restarted.
            worker.arena_cycle.mark_hold_settled()
            worker.finish_remote('cancelled','energy hold: completed dungeon settled')
            return 'close_repeat_world', None
        if ticket.get('channel_repeat') and not ticket.get('scout_home_checked'):
            return 'close_repeat_world', {'dungeon_home','dungeon_world'}
        return 'select_dungeon', {'dungeon_world'}
    return None
