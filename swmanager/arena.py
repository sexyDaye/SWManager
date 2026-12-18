"""Account-local rival drain. Optional overlays never advance its route."""
import json
import logging
import re
import time
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
from .numeric import _read_text
from .dungeons import SUPPORTED_DUNGEONS

from .framecache import normalized as framecache_normalized, normalized_rgb
SIZE=(1000,562)
EXIT_TAPS=frozenset({'arena_back','arena_close_rivals','arena_return_home','return_home_map','tower_close_map'})
INPUT_SPACING_NEW_SCREEN=0.5   # 2026-12-10 design 41 (was 1.0, 2026-11-11): the screen already changed since the last tap
INPUT_SPACING_SAME_SCREEN=1.5  # the tapped screen may linger ~0.8 s; never re-tap it sooner
ARENA_PROGRESS_TAPS=frozenset({'arena_start','arena_reward','arena_result_close','arena_match_refresh','arena_refresh_streak_free',
                               'arena_rival_continue','arena_rival_stop','arena_rival_popup_challenge','arena_rival_confirm_yes'})
EXIT_TAP_REPEAT_SECONDS=1.2
RESULT_CLOSE_SETTLE_SECONDS=4.0
RIVAL_SETTLE_SECONDS=1.8  # a rival-list fling measured ~1.4 s to stop (2026-11-09)
RIVAL_SCAN_STEPS=2          # 2 x 3 rows reaches row 10 (Amir + nine crystal rivals)
RIVAL_STEP_ROWS=3
RIVAL_STEP_SWIPE_MS=900     # slow swipe: the list stops where the finger lifts
MATCH_MAX_DEFENDERS=3            # user rule 2026-11-10
MATCH_SCROLL_STEPS=3             # 10 users, 4 visible, 3 rows per slow step
# 2026-11-13 17:18 account2: the list was refreshed at :09, the next refresh was
# tried at :44 (cooldown dialog), then a blind 125 s wait -> refreshed 42 s late.
# The game's cooldown is 120 s from the real refresh: wait for it instead.
MATCH_REFRESH_COOLDOWN_SECONDS=121  # game cooldown + the user's one-second margin
# User rule 2026-11-11: near the weekly (Saturday) close, high-ranked users keep
# full defences. After this many consecutive REAL refreshes (a new list shown,
# not a cooldown dialog), each scrolled to the bottom without a defence of
# three or fewer, the remaining wings go to Amir in the 라이벌 tab.
MATCH_REFRESHES_BEFORE_AMIR=3
RIVALS_TAB_XY=[165,196]          # '라이벌' tab under '대전' (1920x1080: 318,376)
RIVAL_STABLE_LIMIT_SECONDS=6.0  # a flickering re-read must not hold the drain forever
SAME_TAP_REPEAT_SECONDS=3
# A second tap on these lands on the next screen's content (item/monster info).
SAME_TAP_GUARDED={'arena_match_view','claim_exploration','inspect_exploration_rewards','open_exploration_sale','tower_close_map',
                  # 2026-12-14 21:08 다에: '그만하기' went twice 0.55 s apart on the lingering frame; the second
                  # landed on a not-ready rival row ('대전 상대의 전투 준비가 아직 끝나지 않았습니다').
                  'arena_rival_stop','arena_rival_continue','arena_rival_not_ready_close',
                  'arena_rival_popup_close','arena_rival_popup_challenge','arena_rival_confirm_yes','arena_rival_confirm_no'}
ENERGY_HOLD_RESUME=50  # user 2026-11-11: below 50 wait, 50 or more run

def enemy_hp_bars(normalized):
    """Green HP fills of the enemy (back) row on a 1000x562 arena battle frame.

    2026-11-11: enemies stand at the top (bars y<175), ours in front (y>=190).
    Width is the remaining HP (a full bar is ~85 px).
    """
    a=np.asarray(normalized,dtype=np.int16)[55:175,150:900]
    r,g,b=a[...,0],a[...,1],a[...,2]
    mask=((g>140)&(r<130)&(b<110)&(g-r>50)).astype(np.uint8)
    _,_,stats,_=cv2.connectedComponentsWithStats(mask)
    return [{'x':150+int(x),'y':55+int(y),'w':int(w)} for x,y,w,h,area in stats[1:]
            if 3<=w<=95 and 6<=h<=10 and area>=w*h*.6]


class ArenaVision:
    def __init__(self,directory,bank):
        from .arena_notice import EquipmentNotice
        self.notice=EquipmentNotice();self.notice_enabled=False
        from .arena_match import MatchVision
        self.match=MatchVision(directory)
        self._wings_cache={}
        self._idle_facility_hint=None
        self.root=Path(directory)/'templates/arena'
        self.rules=json.loads((self.root/'rules.json').read_text()) if (self.root/'rules.json').exists() else {}
        self.templates={a['file']:np.asarray(Image.open(self.root/a['file']).convert('RGB'),dtype=np.float32)
                        for r in self.rules.values() for a in r['anchors']}
        for name in ('rival_ready_word','rival_wait_word','home_complete_scout_new','home_complete_scout_account1','exploration_notice'):
            path=self.root/(name+'.png')
            if path.exists():self.templates[name]=np.asarray(Image.open(path).convert('RGB'),dtype=np.float32)
        if (self.root/'resource_plus.png').exists():
            self.templates['resource_plus.png']=np.asarray(Image.open(self.root/'resource_plus.png').convert('RGB'),dtype=np.float32)
        if (self.root/'facility_marker.png').exists():
            self.templates['facility_marker.png']=np.asarray(Image.open(self.root/'facility_marker.png').convert('RGB'),dtype=np.float32)
        self.markers=[np.asarray(Image.open(p).convert('RGB'),dtype=np.float32) for p in sorted(self.root.glob('facility_marker*.png')) if 'priority' not in p.stem]
        self.complete_markers=[np.asarray(Image.open(p).convert('RGB'),dtype=np.float32) for p in sorted(self.root.glob('facility_marker*complete*.png'))]
        word=self.root/'facility_marker_complete_priority.png'
        self.complete_word=np.asarray(Image.open(word).convert('RGB'),dtype=np.float32) if word.exists() else None
        self.complete_words=[np.asarray(Image.open(p).convert('RGB'),dtype=np.float32)
                             for p in sorted(self.root.glob('facility_marker_complete_priority*.png')) if 'fallback' not in p.stem]
        self.complete_fallback_words=[np.asarray(Image.open(p).convert('RGB'),dtype=np.float32)
                             for p in sorted(self.root.glob('facility_marker_complete_priority_fallback*.png'))]
        self.complete_event={name:np.asarray(Image.open(self.root/(name+'.png')).convert('RGB'),dtype=np.float32)
                             for name in ('complete_event_badge','complete_event_facility') if (self.root/(name+'.png')).exists()}
        self.complete_facilities=[np.asarray(Image.open(p).convert('RGB'),dtype=np.float32)
                                  for p in self.root.glob('complete_event_facility*.png')]
        self.facility_bodies=[np.asarray(Image.open(p).convert('RGB'),dtype=np.float32)
                              for p in self.root.glob('repeat_facility_body*.png')]
        # 2026-11-21 12:36: the dungeon navigation's exact facility bodies (plain and
        # swirl portal). A full-image check costs ~0.04 s; the multi-scale idle/body
        # search below costs ~2 s and timed every tap out (windows_frame_expired).
        dungeon=self.root.parent/'dungeon'
        self.exact_bodies=[np.asarray(Image.open(p).convert('RGB'),dtype=np.float32)
                           for p in sorted(dungeon.glob('facility_body*.png'))]
        idle=self.root/'idle_facilities.json'
        self.idle_facilities=json.loads(idle.read_text(encoding='utf8')) if idle.exists() else []
        for pair in self.idle_facilities:
            for key in ('base','post'):
                pair[key]=np.asarray(Image.open(self.root/pair[key]).convert('RGB'),dtype=np.float32)
        self.event_badges=[np.asarray(Image.open(p).convert('RGB'),dtype=np.float32)
                           for p in self.root.glob('complete_event_badge*.png')]
        self.exploration_badges=[np.asarray(Image.open(p).convert('RGB'),dtype=np.float32)
                                 for p in [self.root/'complete_event_badge_evening.png',*self.root.glob('exploration_badge*.png')] if p.exists()]
        self.event_badges.extend(self.exploration_badges)
        self.complete_swords=[np.asarray(Image.open(p).convert('RGB'),dtype=np.float32)
                              for p in sorted((self.root.parent/'dungeon').glob('facility_progress_swords*.png'))
                              # 2026-11-12: the new-badge swords crop is looser and let an event
                              # COMPLETE pass without its facility base; the original templates
                              # already find the new COMPLETE badge (live account1 frame).
                              if not p.stem.endswith('_20261112')]
        self.clear_ground=np.asarray(Image.open(self.root/'home_clear_ground.png').convert('RGB'),dtype=np.float32) if (self.root/'home_clear_ground.png').exists() else None
        extra=json.loads((self.root/'wing_digits.json').read_text()) if (self.root/'wing_digits.json').exists() else {}
        self.bank={k:np.asarray(list(bank.get(k,[]))+extra.get(k,[]),dtype=bool) for k in bank.keys()|extra.keys()}

    def anchor_hit(self,normalized,a):
        x1,y1,x2,y2=a['roi'];m=a.get('margin',3)
        region=np.asarray(normalized.crop((x1-m,y1-m,x2+m,y2+m)),dtype=np.float32)
        needle=self.templates[a['file']];h,w=needle.shape[:2]
        if a.get('match') in {'gold_shape','gold_shape_antialias','light_shape'}:
            mask=lambda z:((z[...,0]>150)&(z[...,1]>110)&(z[...,0]>z[...,2]*1.25)&(z[...,1]>z[...,2]*1.15)).astype(np.float32)
            if a.get('match')=='light_shape':mask=lambda z:((z.min(2)>145)&(z.max(2)-z.min(2)<120)).astype(np.float32)
            region,needle=mask(region),mask(needle)
            if needle.sum()<40:return False
            _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(region,needle,cv2.TM_SQDIFF))
            actual=region[y:y+h,x:x+w]
            overlap=np.logical_and(actual,needle).sum()/max(1,np.logical_or(actual,needle).sum())
            # 2026-11-20 11:17 account3: the DRAW result's '아레나' subtitle sits
            # on bright battle effects (.81-.85 per frame); an anchor may set
            # its own overlap when its siblings carry the identity.
            if overlap>=a.get('overlap',.85):return True
            if a.get('match') in {'gold_shape_antialias','light_shape'} and overlap>=.60:
                kernel=np.ones((3,3),np.uint8)
                coverage=min(float((actual*cv2.dilate(needle,kernel)).sum()/max(1,actual.sum())),
                             float((needle*cv2.dilate(actual,kernel)).sum()/max(1,needle.sum())))
                return coverage>=.93
            return False
        _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(region,needle,cv2.TM_SQDIFF))
        actual=region[y:y+h,x:x+w]
        score=1-float(np.mean(np.abs(actual-needle)))/255
        if a['threshold']-.035<=score<a['threshold']:
            score=max(score,1-float(np.mean(np.abs(cv2.GaussianBlur(actual,(3,3),0)-cv2.GaussianBlur(needle,(3,3),0))))/255)
        return score>=a['threshold']

    def facts(self,image,normalized=None,navigation_only=False,*,entry_only=False):
        if not self.rules:return {}
        normalized=normalized if normalized is not None else framecache_normalized(image)
        def hit(a):return self.anchor_hit(normalized,a)
        for state,rule in self.rules.items():
            if navigation_only and not state.startswith('arena_home'):continue
            if state.startswith('arena_offer'):
                offers=[r for k,r in self.rules.items() if k.startswith('arena_offer')]
                matched=all(any(hit(r['anchors'][i]) for r in offers) for i in range(3))
            else:matched=all(hit(a) for a in rule['anchors'])
            if not matched:continue
            canonical='arena_battle_off' if state=='arena_battle_off_live' else state.removesuffix('_resume') if state in {'arena_battle_off_resume','dungeon_energy_notice_resume'} else state
            if state.startswith('arena_server_notice_'):canonical='arena_server_notice'
            if state=='arena_victory_scene':canonical='arena_victory'
            # 2026-11-11: a stalemate offers DRAW (top-left) -> 예 -> a DRAW result
            # whose reward panel is dismissed exactly like a victory.
            if state=='arena_draw_result':canonical='arena_victory'
            # DEFEATED + 보상 panel (2026-11-11 account3 stopped on it): dismissed
            # the same way, but remembered as a defeat for the avoid list.
            if state=='arena_defeat_result':canonical='arena_victory'
            if state=='arena_battle_on_verified':canonical='arena_battle'
            if state in {'arena_choice_live','arena_choice_v3','arena_choice_v3_maintenance'}:canonical='arena_choice'
            if state=='arena_rivals_live':canonical='arena_rivals'
            if state=='arena_lobby_v3':canonical='arena_lobby'  # 3-tab lobby (Dimension Arena update)
            if state=='dungeon_energy_notice_text':canonical='dungeon_energy_notice'
            f={'state':canonical,'arena_action':rule['action'],'arena_xy':rule['xy']}
            if state=='arena_defeat_result':f['arena_result']='defeat'
            if state=='arena_draw_result':f['arena_result']='draw'
            # Chooser layouts differ (2 cards vs Arena/World/Dimension cards).
            if rule.get('world_xy'):f['world_xy']=rule['world_xy']
            # 2026-12-14 game update: a rival battle ends on '라이벌' (next rival, same deck, auto kept) / '그만하기'.
            if rule.get('continue_xy'):f['continue_xy']=rule['continue_xy']
            if rule.get('yes_xy'):f['yes_xy']=rule['yes_xy']   # '이대로 전투를 시작하시겠습니까?' 예
            # 2026-11-27 17:11 account2: '점검 중' badge over the World Arena card (game maintenance).
            # Normal Arena stays available; the World Arena entry ends its request instead of tapping.
            if state=='arena_choice_v3_maintenance':f['world_maintenance']=True
            if state=='arena_server_notice_settlement':f['settlement_notice']=True
            if navigation_only:return f
            if canonical=='arena_preparation' and not entry_only:f['defenders']=self.match.defenders(normalized)
            # Both rival rules read every row; the old rule's fixed point was Amir's row.
            if state in {'arena_rivals','arena_rivals_live'} and not entry_only:f.update(self.rival_buttons(normalized))
            if rule.get('rows_shift') and not entry_only:f.update(self.rival_buttons(normalized,rule['rows_shift']))
            if state.startswith('arena_world'):
                back=rule['anchors'][-1]['roi']
                f['world_return_xy']=[(back[0]+back[2])/2,(back[1]+back[3])/2]
            box=rule.get('wings_roi')
            if not entry_only and box and state.startswith('arena_home'):
                plus=hit({'file':'resource_plus.png','roi':[962,84,986,107],'threshold':.97})
                box=[913,87,962,103] if plus else [933,88,983,103]
            from .framecache import POOL
            # 2026-11-11 speed: the wings read and the facility search are
            # independent of the completion markers; start them first.
            wings_pending=POOL.submit(self.read_wings,image,normalized,box) if box and not entry_only else None
            exact=(self.locate_exact_body(normalized)
                   if state=='arena_home_basic' and not entry_only else None)
            facility_pending=(POOL.submit(self.locate_facility,normalized)
                              if state=='arena_home_basic' and not entry_only and not exact else None)
            if state.startswith('arena_home'):
                f.update(self.home_completion(normalized, basic=state=='arena_home_basic'))
                if not entry_only and state=='arena_home_basic' and not f.get('facility_button'):
                    point=exact
                    if not point:
                        point=self.locate_idle_facility(normalized)
                        if point:f['idle_facility_verified']=True
                        else:point=facility_pending.result()
                    if point:f['facility_button']=point
            if wings_pending is not None:
                wings=wings_pending.result()
                if wings is not None:f['wings']=wings
            return f
        if not navigation_only and not entry_only:
            # '대전' list and its dialogs (user rule 2026-11-10). No rule above matched.
            f=self.match.state(normalized,image)
            if f:
                if f['state']=='arena_match':
                    f['match_rows']=[{'xy':r['xy']} for r in self.rival_rows(normalized) if r['ready']]
                    wings=self.read_wings(image,normalized,[49,532,120,550])
                    if wings is not None:f['wings']=wings
                return f
        return self.notice.facts(image) if self.notice_enabled and not navigation_only else {}

    def battle_auto_off(self,image):
        """2026-11-26 16:13 account1 (2 h stop): a match battle started with auto
        off, but its frame lacked the top-right orange gem that every
        'arena_battle_off' rule requires, so the screen stayed 'unknown' and the
        battle waited for manual input. The bottom-left gear and the auto-off
        play icon (arena_battle_off_live anchors 1-2) plus enemy HP bars identify
        it. Callers use this only inside an Arena battle phase."""
        try:
            rule=self.rules.get('arena_battle_off_live')
            if not rule:return None
            normalized=framecache_normalized(image)
            if not all(self.anchor_hit(normalized,a) for a in rule['anchors'][1:3]):return None
            if not enemy_hp_bars(normalized_rgb(image)):return None
            return list(rule['xy'])
        except Exception:
            logging.getLogger('swmanager').exception('arena auto-off fallback failed')
            return None

    def is_exploration_marker(self,im,point):
        x,y=point;a=np.asarray(im.crop((max(0,x-50),max(0,y-60),min(1000,x+50),min(562,y+8))),dtype=np.float32)
        for source,scale in ((source,scale) for source in self.exploration_badges for scale in np.arange(.65,1.41,.025)):
            t=cv2.resize(source,None,fx=float(scale),fy=float(scale));h,w=t.shape[:2]
            if a.shape[0]<h or a.shape[1]<w:continue
            mask=((t[:,:,0]>170)&(t[:,:,1]>90)&(t[:,:,2]<170)).astype(np.uint8)
            mask[round(h*.22):round(h*.80),round(w*.23):round(w*.78)]=0
            value,_,_,_=cv2.minMaxLoc(cv2.matchTemplate(a,t,cv2.TM_SQDIFF,mask=mask))
            if 1-float(np.sqrt(max(0,value)/max(1,np.sum(t[mask>0]**2))))>=.90:return True
        return False

    def rival_rows(self,im,shift=0):
        """All visible rival rows at any scroll offset: button point, ready/waiting, crystal reward.

        2026-11-09 list: Amir (honor only, always ready) then nine crystal rivals
        with cooldowns. Rows are found by their button words, not a fixed grid.
        2026-12-14: the '라이벌' popup after a rival battle has the same rows `shift` px to the left.
        """
        light=lambda z:((z.min(2)>145)&(z.max(2)-z.min(2)<120)).astype(np.float32)
        x1,y1,x2,y2=756+shift,104,858+shift,520
        region=light(np.asarray(im.crop((x1,y1,x2,y2)),dtype=np.float32))
        found=[]
        kernel=np.ones((3,3),np.uint8)
        for name,ready in (('rival_ready_word',True),('rival_wait_word',False)):
            needle=self.templates.get(name)
            if needle is None:continue
            needle=light(needle);h,w=needle.shape
            if needle.sum()<20:continue
            scores=cv2.matchTemplate(region,needle,cv2.TM_CCORR_NORMED)
            for y in range(scores.shape[0]):
                x=int(scores[y].argmax())
                if scores[y,x]<.80 or scores[max(0,y-6):y+7].max()>scores[y,x]:continue
                actual=region[y:y+h,x:x+w]
                overlap=np.logical_and(actual,needle).sum()/max(1,np.logical_or(actual,needle).sum())
                coverage=min(float((actual*cv2.dilate(needle,kernel)).sum()/max(1,actual.sum())),
                             float((needle*cv2.dilate(actual,kernel)).sum()/max(1,needle.sum())))
                # Live 3-tab rows score .82-.93 (overlap .70-.87); any other
                # column offset stays below .41, so these bounds keep a wide margin.
                if overlap<.62 or coverage<.88:continue
                cy=y1+y+h//2
                if any(abs(cy-r['xy'][1])<30 for r in found):continue
                found.append({'xy':[x1+x+w//2,cy],'ready':ready})
        found.extend(self.rival_gap_rows(region,found,x1,y1,light,kernel))
        rgb=np.asarray(im,dtype=np.int16)
        for row in found:
            cy=row['xy'][1]
            band=rgb[max(0,cy-34):cy+6,600+shift:740+shift]   # reward pills sit just above the button word
            r,g,b=band[...,0],band[...,1],band[...,2]
            pink=(r>190)&(b>110)&(g<110)&(r>g*1.7)
            row['crystal']=bool(pink.sum()>=25)
        return sorted(found,key=lambda r:r['xy'][1])

    def rival_gap_rows(self,region,found,x1,y1,light,kernel):
        """Re-read a row missing from the evenly spaced list with a looser match.

        2026-11-09 22:46 account1: every settled frame lacked one row (top: 그리디;
        after scrolling down: the ready +2 crystal 사이), so the drain decided
        'no crystal rival' and fought Amir five times. Rows sit 81 px apart
        (1000-wide); a ready word centre sits 10 px below a waiting one.
        """
        PITCH,READY_SHIFT=81,10
        if not found:return []
        bases=sorted(r['xy'][1]-(READY_SHIFT if r['ready'] else 0) for r in found)
        expected=[]
        for a,b in zip(bases,bases[1:]):
            n=round((b-a)/PITCH)
            if n>=2 and abs((b-a)-n*PITCH)<=12:
                expected+=[a+k*(b-a)/n for k in range(1,n)]
        if bases[0]-PITCH>=118:expected.append(bases[0]-PITCH)
        if bases[-1]+PITCH<=482:expected.append(bases[-1]+PITCH)
        extra=[]
        for base in expected:
            best=None
            for name,ready in (('rival_ready_word',True),('rival_wait_word',False)):
                needle=self.templates.get(name)
                if needle is None:continue
                needle=light(needle);h,w=needle.shape
                centre=base+(READY_SHIFT if ready else 0)
                lo=max(0,int(centre-12-y1-h//2));hi=min(region.shape[0]-h,int(centre+12-y1-h//2))
                for y in range(lo,hi+1):
                    scores=cv2.matchTemplate(region[y:y+h],needle,cv2.TM_CCORR_NORMED)[0]
                    x=int(scores.argmax());actual=region[y:y+h,x:x+w]
                    overlap=np.logical_and(actual,needle).sum()/max(1,np.logical_or(actual,needle).sum())
                    coverage=min(float((actual*cv2.dilate(needle,kernel)).sum()/max(1,actual.sum())),
                                 float((needle*cv2.dilate(actual,kernel)).sum()/max(1,needle.sum())))
                    if scores[x]<.65 or overlap<.45 or coverage<.80:continue
                    if best is None or overlap>best[0]:best=(overlap,{'xy':[x1+x+w//2,y1+y+h//2],'ready':ready,'inferred':True})
            if best and not any(abs(best[1]['xy'][1]-r['xy'][1])<30 for r in found+extra):
                extra.append(best[1])
        return extra

    def rival_buttons(self,im,shift=0):
        """Prefer a ready crystal rival; Amir (no crystal) only when none is ready."""
        rows=self.rival_rows(im,shift)
        if shift:   # the popup: no fixed-grid fallback (that grid is the old list's)
            crystal=[r for r in rows if r['ready'] and r['crystal']]
            plain=[r for r in rows if r['ready'] and not r['crystal']]
            return {'rival_rows':rows,'rival_crystal_ready':bool(crystal),'rival_plain_ready':bool(plain),
                    'crystal_xy':crystal[0]['xy'] if crystal else None,'plain_xy':plain[0]['xy'] if plain else None}
        if rows:
            crystal=[r for r in rows if r['ready'] and r['crystal']]
            plain=[r for r in rows if r['ready'] and not r['crystal']]
            choice=(crystal or plain or [None])[0]
            return {'rival_ready':True if choice else False if all(not r['ready'] for r in rows) and len(rows)>=5 else None,
                    'arena_action':'arena_challenge' if choice else None,'arena_xy':choice['xy'] if choice else None,
                    'rival_rows':rows,'rival_crystal_ready':bool(crystal),'rival_plain_ready':bool(plain)}
        return self.rival_buttons_grid(im)

    def rival_buttons_grid(self,im):
        """Read each rival's visible button; cooldown rows never authorize input."""
        light=lambda z:((z.min(2)>145)&(z.max(2)-z.min(2)<120)).astype(np.float32)
        ready=[];waiting=0
        def locate(name,row):
            needle=self.templates.get(name)
            if needle is None:return None
            needle=light(needle);h,w=needle.shape
            region=light(np.asarray(im.crop((756,116+82*row,858,182+82*row)),dtype=np.float32))
            _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(region,needle,cv2.TM_SQDIFF))
            actual=region[y:y+h,x:x+w];union=np.logical_or(actual,needle).sum()
            overlap=np.logical_and(actual,needle).sum()/max(1,union)
            kernel=np.ones((3,3),np.uint8)
            coverage=min(float((actual*cv2.dilate(needle,kernel)).sum()/max(1,actual.sum())),
                         float((needle*cv2.dilate(actual,kernel)).sum()/max(1,needle.sum())))
            return [756+x+w//2,116+82*row+y+h//2] if overlap>=.70 and coverage>=.93 else None
        for row in range(5):
            yes=locate('rival_ready_word',row);no=locate('rival_wait_word',row)
            if yes and not no:ready.append(yes)
            elif no and not yes:waiting+=1
        return {'rival_ready':True if ready else False if waiting==5 else None,
                'arena_action':'arena_challenge' if ready else None,'arena_xy':ready[0] if ready else None}

    def read_home_wings(self,image,normalized):
        # Called only after independent home-screen recognition. Selected
        # facilities may replace the bottom menu, but not the resource bar.
        values=[self.read_wings(image,normalized,box) for box in
                ([913,87,962,103],[933,88,983,103])]
        values=[v for v in values if v is not None]
        return values[0] if values and len(set(values))==1 else None

    def read_wings(self,image,normalized,box):
        native=[round(v*image.size[i%2]/SIZE[i%2]) for i,v in enumerate(box)]
        # Reuse a result only when every shifted OCR crop is identical on
        # the new frame. Each account owns its bounded cache.
        def pixels(source,roi):
            x1,y1,x2,y2=roi
            return source.crop((x1-1,y1-2,x2+1,y2)).tobytes()
        key=(image.size,tuple(box),pixels(image,native),pixels(normalized,box))
        if key in self._wings_cache:return self._wings_cache[key]
        value=self._read_wings(image,normalized,native,box)
        if len(self._wings_cache)>=8:self._wings_cache.pop(next(iter(self._wings_cache)))
        self._wings_cache[key]=value
        return value

    def _read_wings(self,image,normalized,native,box):
        readings=[]
        for source,roi in ((image,native),(normalized,box)):
            accepted=[]
            # Integer viewport fitting can move glyph edges by a pixel.
            # Reobserve the same complete ratio in neighboring ROIs;
            # disagreement in any readable candidate rejects the frame.
            for dx,dy in ((0,0),(-1,0),(1,0),(0,-1),(0,-2)):
                crop=source.crop([v+(dx if i%2==0 else dy) for i,v in enumerate(roi)])
                values=[_read_text(crop,self.bank,f) for f in (.5,.6,.7,.8,.9,.95)]
                valid=[v for v in values if v and re.fullmatch(r'\d{1,3}/10',v)]
                if len(set(valid))>1:accepted+=valid;break
                if len(valid)<2:
                    recovered=[_read_text(crop,self.bank,n/100,.72,.08) for n in range(80,94)]
                    recovered=[v for v in recovered if v and re.fullmatch(r'\d{1,3}/10',v)]
                    if len(recovered)<3:continue
                    valid+=recovered
                accepted+=valid
            if not accepted or len(set(accepted))!=1:break
            readings.append(int(accepted[0].split('/')[0]))
        return readings[0] if len(readings)==2 and readings[0]==readings[1] else None

    def scout_complete(self, normalized, near=None, full=False):
        templates=[self.templates[name] for name in ('home_complete_scout_new','home_complete_scout_account1')
                   if name in self.templates]
        if not templates:return None
        left,top,right,bottom=(100,60,900,480) if near is None else (
            max(0,near[0]-80),max(0,near[1]-65),min(1000,near[0]+80),min(562,near[1]+60))
        scene=np.asarray(normalized.crop((left,top,right,bottom)),dtype=np.float32)
        # 2026-12-09 speed (design 41): the masked search over 800x420 at 5 scales cost ~0.23 s per village
        # frame. Find each candidate on a half-size scene, then run the same masked search at full size
        # within 8 px of it. full=True keeps the old full-scene search (replay comparison).
        half=None if full else cv2.resize(scene,(scene.shape[1]//2,scene.shape[0]//2),interpolation=cv2.INTER_AREA)
        for template,scale in ((t,scale) for scale in (1,.9,1.1,.8,1.2) for t in templates):
            needle=template if scale==1 else cv2.resize(template,None,fx=scale,fy=scale)
            h,w=needle.shape[:2]
            if scene.shape[0]<h or scene.shape[1]<w:continue
            # Compare the badge and COMPLETE lettering separately. A timer
            # shares the badge but cannot supply matching completion text.
            mask=((needle[...,0]>155)&(needle[...,1]>95)&(needle[...,2]<145)).astype(np.uint8)
            if half is None:
                score,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(scene,needle,cv2.TM_SQDIFF,mask=mask))
            else:
                small=cv2.resize(needle,(w//2,h//2),interpolation=cv2.INTER_AREA)
                small_mask=((small[...,0]>155)&(small[...,1]>95)&(small[...,2]<145)).astype(np.uint8)
                if half.shape[0]<small.shape[0] or half.shape[1]<small.shape[1] or not small_mask.any():continue
                _,_,(hx,hy),_=cv2.minMaxLoc(cv2.matchTemplate(half,small,cv2.TM_SQDIFF,mask=small_mask))
                x0,y0=max(0,2*hx-8),max(0,2*hy-8)
                window=scene[y0:min(scene.shape[0],2*hy+h+8),x0:min(scene.shape[1],2*hx+w+8)]
                if window.shape[0]<h or window.shape[1]<w:continue
                score,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(window,needle,cv2.TM_SQDIFF,mask=mask))
                x,y=x0+x,y0+y
            actual=scene[y:y+h,x:x+w]
            if any(not sub.any() or 1-float(abs(a[sub]-t[sub]).mean())/255<.91
                   for a,t,sub in ((actual[:h//2],needle[:h//2],mask[:h//2]>0),
                                   (actual[h//2:],needle[h//2:],mask[h//2:]>0))):continue
            return [left+x+w//2,top+y+round(.83*h)]
        return None

    NOTICE_ROI=(0,60,110,450)
    NOTICE_THRESHOLD=.8

    def exploration_notice(self,normalized):
        """2026-11-11 account2: a finished exploration shows a glowing gate icon
        at the left edge of the village, arena and World Arena screens, while
        the battle building itself may show only the running repeat battle."""
        needle=self.templates.get('exploration_notice')
        if needle is None:return None
        left,top,right,bottom=self.NOTICE_ROI
        scene=np.asarray(normalized,dtype=np.float32)[top:bottom,left:right]
        h,w=needle.shape[:2]
        if scene.shape[0]<h or scene.shape[1]<w:return None
        _,score,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(scene,needle,cv2.TM_CCOEFF_NORMED))
        return [left+x+w//2,top+y+h//2] if score>=self.NOTICE_THRESHOLD else None

    def home_completion(self,normalized,basic):
        # 2026-11-11 speed: the three searches are pure; run them together and
        # use exactly the results the sequential version would have used.
        from .framecache import POOL
        pending=POOL.submit(self.completion_points,normalized,kind=None if basic else 'exploration',multiple=basic)
        notice_pending=POOL.submit(self.exploration_notice,normalized)
        scout=self.scout_complete(normalized)
        points={} if scout and not basic else pending.result()
        if scout:points['exploration']=scout
        facts={}
        if 'repeat' in points:
            facts.update(dungeon_complete=True,dungeon_complete_xy=points['repeat'])
        if 'exploration' in points:
            facts.update(exploration_complete=True,exploration_complete_xy=points['exploration'])
        if points:facts['facility_button']=points.get('repeat') or points['exploration']
        if 'exploration' not in points:
            notice=notice_pending.result()
            if notice:facts.update(exploration_complete=True,exploration_complete_xy=notice,exploration_notice=True)
        return facts

    def locate_complete(self,normalized,near=None,kind=None):
        if kind=='exploration' and near is not None:
            notice=self.exploration_notice(normalized)
            if notice and max(abs(a-b) for a,b in zip(notice,near))<=8:return notice
        if kind=='exploration':
            point=self.scout_complete(normalized,near)
            if point:return point
        points=self.completion_points(normalized,near,kind)
        return next(iter(points.values()),None)

    def completion_points(self,normalized,near=None,kind=None,multiple=False,full=False):
        if self.complete_word is None or not self.complete_swords:return {}
        left,top,right,bottom=100,60,900,480
        if near:
            left,top=max(100,near[0]-90),max(60,near[1]-85)
            right,bottom=min(900,near[0]+90),min(480,near[1]+115)
        scene=np.asarray(normalized,dtype=np.float32)[top:bottom,left:right]
        gold=lambda a:((a[:,:,0]>180)&(a[:,:,1]>140)&(a[:,:,2]<175)&(a[:,:,0]>a[:,:,1]*1.01)).astype(np.float32)
        foreground=gold(scene);candidates=[]
        kernel=np.ones((3,3),np.uint8)
        # 2026-12-09 speed (design 41): the whole-scene search (35 scales) cost ~0.24 s per village frame.
        # Without `near`, each scale's best positions are found on a half-size foreground (top 5), and the
        # same full-size SQDIFF decides the exact position within 6 px of each. full=True = old search.
        coarse=not full and near is None
        half=cv2.resize(foreground,(foreground.shape[1]//2,foreground.shape[0]//2),interpolation=cv2.INTER_AREA) if coarse else None
        sources=[(1,source) for source in self.complete_words]+[(0,source) for source in self.complete_fallback_words]
        for priority,source,scale in ((priority,source,scale) for priority,source in sources for scale in np.arange(.65,1.51,.025)):
            word=gold(cv2.resize(source,None,fx=float(scale),fy=float(scale)))
            h,w=word.shape
            if word.sum()<25 or h>scene.shape[0] or w>scene.shape[1]:continue
            if coarse:
                small=cv2.resize(word,(max(1,w//2),max(1,h//2)),interpolation=cv2.INTER_AREA)
                if small.shape[0]>half.shape[0] or small.shape[1]>half.shape[1]:continue
                coarse_scores=cv2.matchTemplate(half,small,cv2.TM_SQDIFF)
                scores=np.full((foreground.shape[0]-h+1,foreground.shape[1]-w+1),np.inf,dtype=np.float32)
                for _ in range(5):
                    _,_,(cx,cy),_=cv2.minMaxLoc(coarse_scores)
                    coarse_scores[max(0,cy-small.shape[0]):cy+small.shape[0]+1,max(0,cx-small.shape[1]):cx+small.shape[1]+1]=np.inf
                    x0,y0=max(0,2*cx-6),max(0,2*cy-6)
                    x1_,y1_=min(scores.shape[1],2*cx+7),min(scores.shape[0],2*cy+7)
                    if x0>=x1_ or y0>=y1_:continue
                    scores[y0:y1_,x0:x1_]=cv2.matchTemplate(foreground[y0:y1_+h-1,x0:x1_+w-1],word,cv2.TM_SQDIFF)
            else:
                scores=cv2.matchTemplate(foreground,word,cv2.TM_SQDIFF)
            if near is not None and kind is not None:
                # A fresh check proves this particular point, even if a more
                # prominent COMPLETE word is visible elsewhere.
                sx,sy=near[0]-left-w//2,near[1]-top-h//2
                x1,y1=max(0,sx-3),max(0,sy-3)
                x2,y2=min(scores.shape[1],sx+4),min(scores.shape[0],sy+4)
                if x1>=x2 or y1>=y2:continue
                scores=scores[y1:y2,x1:x2]
            else:x1=y1=0
            for _ in range(3 if multiple or (kind and near is None) else 1):
                _,_,(sx,sy),_=cv2.minMaxLoc(scores)
                x,y=x1+sx,y1+sy
                actual=foreground[y:y+h,x:x+w]
                score=np.logical_and(actual,word).sum()/max(1,np.logical_or(actual,word).sum())
                # Mutual stroke coverage tolerates resampling without
                # accepting dense gold decorations as COMPLETE.
                coverage=min(float((actual*cv2.dilate(word,kernel)).sum()/max(1,actual.sum())),
                             float((word*cv2.dilate(actual,kernel)).sum()/max(1,word.sum())))
                if score>=.53 or (score>=.42 and coverage>=.90):
                    candidates.append((priority,float(score),x,y,w,h))
                scores[max(0,sy-h):sy+h+1,max(0,sx-w):sx+w+1]=np.inf
        points={};validated=[];rejected=[]
        for _,_,x,y,w,h in sorted(candidates,reverse=True):
            point=[left+x+w//2,top+y+h//2]
            if any(max(abs(a-b) for a,b in zip(point,old))<=20 for old in validated):continue
            # 2026-12-17 09:08 다에: a COMPLETE word with neither swords nor an event medallion matched at 13 scales
            # on the same spot; each failed swords + medallion search cost ~200 ms, so the village recognition took
            # 3.5 s and every fresh-frame tap failed with windows_frame_expired (daily missions, morning routine).
            # Neither marker found above one scale of the word is found above the same word at another scale.
            if any(max(abs(a-b) for a,b in zip(point,old))<=8 for old in rejected):continue
            # COMPLETE letters and an independent crossed-swords marker must
            # agree spatially. Neither a bright building nor the word alone
            # can authorize opening a facility.
            # Event rims can overlap the first rows of COMPLETE. Retain the
            # complete rim while still requiring an independent base below.
            above=scene[max(0,y-60):y+h//2+3,max(0,x-12):min(800,x+w+12)]
            swords=False
            for source in self.complete_swords:
                for scale in np.arange(.65,1.46,.025):
                    needle=cv2.resize(source,None,fx=float(scale),fy=float(scale));nh,nw=needle.shape[:2]
                    if above.shape[0]<nh or above.shape[1]<nw:continue
                    low=needle.min(2);high=needle.max(2)
                    mask=(((low>155)&(high-low<95))|((needle[:,:,0]>180)&(needle[:,:,1]>125)
                        &(needle[:,:,2]<140)&(needle[:,:,0]>needle[:,:,1]*1.12))).astype(np.uint8)
                    if mask.sum()<40:continue
                    value,_,_,_=cv2.minMaxLoc(cv2.matchTemplate(above,needle,cv2.TM_SQDIFF,mask=mask))
                    confidence=1-float(np.sqrt(max(0,value)/max(1,np.sum(needle[mask>0]**2))))
                    if confidence>=.8:
                        swords=True
                        break
                if swords:break
            if not swords and not self.complete_event_context(
                    above,scene[y+h:min(420,y+h+100),max(0,x-35):min(800,x+w+35)]):
                rejected.append(point);continue
            validated.append(point)
            actual_kind='exploration' if self.is_exploration_marker(normalized,point) else 'repeat'
            if kind is None or kind==actual_kind:points.setdefault(actual_kind,point)
            if points and (not multiple or len(points)==2):break
        return points

    def complete_event_context(self,above,below=None):
        # Event medallions can cover the swords. Require the medallion rim
        # AND the repeat facility underneath COMPLETE. Ignore the multiplier
        # digits: their value is not relevant to completion or navigation.
        if len(self.complete_event)!=2:return False
        found=False
        for source,scale in ((source,scale) for source in self.event_badges for scale in np.arange(.65,1.41,.025)):
            t=cv2.resize(source,None,fx=float(scale),fy=float(scale))
            h,w=t.shape[:2]
            if above.shape[0]<h or above.shape[1]<w:continue
            mask=((t[:,:,0]>170)&(t[:,:,1]>90)&(t[:,:,2]<170)).astype(np.uint8)
            mask[round(h*.22):round(h*.80),round(w*.23):round(w*.78)]=0
            if mask.sum()<25:continue
            value,_,_,_=cv2.minMaxLoc(cv2.matchTemplate(above,t,cv2.TM_SQDIFF,mask=mask))
            score=1-float(np.sqrt(max(0,value)/max(1,np.sum(t[mask>0]**2))))
            if score>=.85:found=True;break
        if not found:return False
        if below is None:return True
        for source,scale in ((source,scale) for source in self.complete_facilities for scale in np.arange(.65,1.41,.025)):
            t=cv2.resize(source,None,fx=float(scale),fy=float(scale))
            h,w=t.shape[:2]
            if below.shape[0]<h or below.shape[1]<w:continue
            _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(below,t,cv2.TM_SQDIFF))
            if 1-float(np.mean(abs(below[y:y+h,x:x+w]-t)))/255>=.90:return True
        return False

    def locate_facility(self,normalized,complete_only=False,near=None):
        if complete_only:return self.locate_complete(normalized,near=near)
        left,top,right,bottom=100,60,900,480
        if near:
            left,top=max(left,near[0]-80),max(top,near[1]-80)
            right,bottom=min(right,near[0]+80),min(bottom,near[1]+80)
        scene=np.asarray(normalized,dtype=np.float32)[top:bottom,left:right]
        markers=self.complete_markers if complete_only else self.markers
        for needle in markers:
            h,w=needle.shape[:2]
            if scene.shape[0]<h or scene.shape[1]<w:continue
            _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(scene,needle,cv2.TM_SQDIFF))
            if 1-float(np.mean(np.abs(scene[y:y+h,x:x+w]-needle)))/255>=.94:
                return [left+x+w//2,top+y+h//2]
        # The marker is attached to a world-space building. Its size and glow
        # can change independently of the fixed-resolution home menu.
        mask=lambda a:((a[...,0]>180)&(a[...,1]>170)&(a[...,2]>100)).astype(np.float32)
        foreground=mask(scene)
        best=(0,None)
        for template in markers:
            for scale in (1,.85,1.15):
                target=mask(cv2.resize(template,None,fx=scale,fy=scale,interpolation=cv2.INTER_LINEAR))
                h,w=target.shape
                if target.sum()<20 or scene.shape[0]<h or scene.shape[1]<w:continue
                _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(foreground,target,cv2.TM_SQDIFF))
                actual=foreground[y:y+h,x:x+w]
                overlap=np.logical_and(actual,target).sum()/max(1,np.logical_or(actual,target).sum())
                if overlap>best[0]:best=(overlap,[left+x+w//2,top+y+h//2])
        return best[1] if best[0]>=.75 else self.locate_repeat_facility(normalized,near=near)

    def locate_exact_body(self,normalized):
        # 2026-12-09 speed (design 41): 11 bodies on the full frame cost ~0.22 s per village frame.
        # Find each candidate on a half-size frame, then score it at full size nearby (same .94 rule).
        a=np.asarray(normalized,dtype=np.float32)
        half=cv2.resize(a,(a.shape[1]//2,a.shape[0]//2),interpolation=cv2.INTER_AREA)
        cache=self.__dict__.setdefault('_half_bodies',{})
        for i,t in enumerate(self.exact_bodies):
            h,w=t.shape[:2]
            small=cache.get(i)
            if small is None:small=cache[i]=cv2.resize(t,(w//2,h//2),interpolation=cv2.INTER_AREA)
            _,_,(hx,hy),_=cv2.minMaxLoc(cv2.matchTemplate(half,small,cv2.TM_SQDIFF))
            x0,y0=max(0,2*hx-6),max(0,2*hy-6)
            scene=a[y0:min(a.shape[0],2*hy+h+6),x0:min(a.shape[1],2*hx+w+6)]
            if scene.shape[0]<h or scene.shape[1]<w:continue
            _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(scene,t,cv2.TM_SQDIFF))
            if 1-float(np.mean(np.abs(scene[y:y+h,x:x+w]-t)))/255>=.94:return [x0+x+w//2,y0+y+h//2]
        return None

    def locate_exact_body_full(self,normalized):
        """The pre-12-09 full-frame search (replay comparison only)."""
        a=np.asarray(normalized,dtype=np.float32)
        for t in self.exact_bodies:
            h,w=t.shape[:2]
            _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(a,t,cv2.TM_SQDIFF))
            if 1-float(np.mean(np.abs(a[y:y+h,x:x+w]-t)))/255>=.94:return [x+w//2,y+h//2]
        return None

    IDLE_SCAN_BUDGET=0.8

    def locate_idle_facility(self,normalized,near=None):
        """Two independent stone parts; an idle facility has no progress badge."""
        left,top,right,bottom=110,75,900,490
        if near:
            left,top=max(left,near[0]-110),max(top,near[1]-85)
            right,bottom=min(right,near[0]+110),min(bottom,near[1]+100)
        elif self._idle_facility_hint:
            point,samples=self._idle_facility_hint
            # Verify both stone parts on the current pixels before reusing
            # the location. Animation elsewhere does not require a rescan.
            for box,template in samples:
                actual=np.asarray(normalized.crop(box),dtype=np.float32)
                if 1-float(np.mean(abs(actual-template)))/255<.95:
                    self._idle_facility_hint=None
                    break
            else:
                return list(point)
        scene=np.asarray(normalized,dtype=np.float32)[top:bottom,left:right]
        # 2026-12-06 (다에 remote_command_timeout x2): the full scan took ~2.3 s when no idle facility is on
        # screen, so with 옥절's World Arena load a recognition passed the 3 s frame age, windows_frame_expired
        # read as user control and the remote ticket timed out. A full-village scan now stops after IDLE_SCAN_BUDGET
        # and resumes where it stopped on the next frame (same 0.8 s budget as locate_repeat_facility).
        combos=[(pair,scale) for pair in self.idle_facilities for scale in np.arange(.7,1.46,.025)]
        start=0 if near else getattr(self,'_idle_scan_pos',0)%max(1,len(combos))
        deadline=None if near else time.perf_counter()+self.IDLE_SCAN_BUDGET
        for index in range(start,len(combos)):
            pair,scale=combos[index]
            if deadline is not None and index>start and time.perf_counter()>deadline:
                self._idle_scan_pos=index
                return None
            if True:
                t=cv2.resize(pair['base'],None,fx=float(scale),fy=float(scale));h,w=t.shape[:2]
                if h>scene.shape[0] or w>scene.shape[1]:continue
                _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(scene,t,cv2.TM_SQDIFF))
                if 1-float(np.mean(abs(scene[y:y+h,x:x+w]-t)))/255<.95:continue
                post=cv2.resize(pair['post'],None,fx=float(scale),fy=float(scale));ph,pw=post.shape[:2]
                px,py=x+round(pair['offset'][0]*scale),y+round(pair['offset'][1]*scale)
                # 2026-11-09: a zoomed camera shifted the post 5 px from its
                # scaled offset (account1 idle village); both parts still >= .95.
                x1,y1=max(0,px-6),max(0,py-6)
                crop=scene[y1:min(scene.shape[0],py+ph+6),x1:min(scene.shape[1],px+pw+6)]
                if crop.shape[0]<ph or crop.shape[1]<pw:continue
                _,_,(xx,yy),_=cv2.minMaxLoc(cv2.matchTemplate(crop,post,cv2.TM_SQDIFF))
                if 1-float(np.mean(abs(crop[yy:yy+ph,xx:xx+pw]-post)))/255>=.95:
                    point=[left+x+round(pair['click_offset'][0]*scale),top+y+round(pair['click_offset'][1]*scale)]
                    if near is None:
                        base_x,base_y=left+x,top+y
                        post_x,post_y=left+x1+xx,top+y1+yy
                        self._idle_facility_hint=(tuple(point),(
                            ((base_x,base_y,base_x+w,base_y+h),t),
                            ((post_x,post_y,post_x+pw,post_y+ph),post)))
                        self._idle_scan_pos=0
                    return point
        if not near:self._idle_scan_pos=0
        return None

    def locate_repeat_facility(self,normalized,near=None):
        # Locate the stone/blue repeat facility and independently verify its
        # swords or event rim above. No count, countdown, or COMPLETE is needed.
        left,top,right,bottom=110,75,900,490
        if near:
            left,top=max(left,near[0]-120),max(top,near[1]-175)
            right,bottom=min(right,near[0]+120),min(bottom,near[1]+85)
        scene=np.asarray(normalized,dtype=np.float32)[top:bottom,left:right]
        # 2026-11-13 14:20 account2: a selected-building village took 5.5 s here
        # (13 body candidates x event-rim checks); every guarded tap then
        # failed 'windows_frame_expired' (2 s). Bounded: a later frame retries.
        deadline=time.perf_counter()+0.8
        for source in self.facility_bodies:
            for scale in np.arange(.7,1.46,.05):
                if time.perf_counter()>deadline:return None
                t=cv2.resize(source,None,fx=float(scale),fy=float(scale));h,w=t.shape[:2]
                if scene.shape[0]<h or scene.shape[1]<w:continue
                _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(scene,t,cv2.TM_SQDIFF))
                if 1-float(np.mean(abs(scene[y:y+h,x:x+w]-t)))/255<.90:continue
                above=scene[max(0,y-round(125*scale)):y+2,max(0,x-25):min(scene.shape[1],x+w+25)]
                below=scene[y:min(scene.shape[0],y+h+20),max(0,x-20):min(scene.shape[1],x+w+20)]
                if self.complete_event_context(above):return [left+x+w//2,top+y+h//2]
                for swords in self.complete_swords:
                    for z in np.arange(.7,1.46,.05):
                        needle=cv2.resize(swords,None,fx=float(z),fy=float(z));nh,nw=needle.shape[:2]
                        if nh>above.shape[0] or nw>above.shape[1]:continue
                        low=needle.min(2);high=needle.max(2)
                        mask=(((low>155)&(high-low<95))|((needle[:,:,0]>180)&(needle[:,:,1]>125)&(needle[:,:,2]<140)&(needle[:,:,0]>needle[:,:,1]*1.12))).astype(np.uint8)
                        if mask.sum()<40:continue
                        value,_,_,_=cv2.minMaxLoc(cv2.matchTemplate(above,needle,cv2.TM_SQDIFF,mask=mask))
                        if 1-float(np.sqrt(max(0,value)/max(1,np.sum(needle[mask>0]**2))))>=.83:
                            return [left+x+w//2,top+y+h//2]
        return None

    def locate_ground(self,normalized):
        if self.clear_ground is None:return None
        scene=np.asarray(normalized,dtype=np.float32)[350:550,130:500]
        needle=self.clear_ground;h,w=needle.shape[:2]
        _,_,(x,y),_=cv2.minMaxLoc(cv2.matchTemplate(scene,needle,cv2.TM_SQDIFF))
        if 1-float(np.mean(np.abs(scene[y:y+h,x:x+w]-needle)))/255>=.985:
            return [130+x+w//2,350+y+h//2]
        # A selected building can hide the world-map menu. Island lighting and
        # zoom change grass interpolation; locate an independently empty patch,
        # never a fixed village coordinate. Callers require a verified home UI.
        reference=np.median(needle,axis=(0,1));candidates=[]
        for yy in range(350,412,16):
            for xx in range(130,357,16):
                patch=np.asarray(normalized.crop((xx,yy,xx+64,yy+64)),dtype=float)
                median=np.median(patch,axis=(0,1))
                green=(patch[...,1]>patch[...,0]*1.1)&(patch[...,0]>patch[...,2]*1.5)
                if (green.mean()>=.995 and np.max(abs(median-reference))<=30
                        and patch.std(axis=(0,1)).max()<6):
                    candidates.append((float(patch.std()),[xx+32,yy+32]))
        return min(candidates,key=lambda item:item[0])[1] if candidates else None

class ArenaCycle:
    def __init__(self,worker):
        self.w=worker
        self.phase=worker.store.flag(worker.id,'arena_cycle') or ''
        self.last_input=-1e9
        due=worker.store.flag(worker.id,'arena_next_probe') or 0
        self.next_probe=time.monotonic()+max(0,due-time.time()) if due else 0
        retry=worker.store.flag(worker.id,'arena_rivals_retry_after') or 0
        self.rivals_retry_after=time.monotonic()+max(0,retry-time.time()) if retry else 0
        self.request=None
        self.deferred=None     # remote request waiting for a village/dungeon frame
        self.wings_snapshot=worker.store.flag(worker.id,'wings_snapshot') or {}
        self.started_at=0
        self.pending_start=False
        self.prebattle_wings=None
        self.auto_clicked=False
        self.reward_clicked=False
        self.auto_attempts=0
        self.reward_attempts=0
        self.deselect_attempts=0
        self.offers=[]
        self.server_notice_times=[]
        self.rival_controls_unread_since=None
        self.diagnostic_saved=False
        self.energy_return=bool(worker.store.flag(worker.id,'energy_notice_return'))
        self.other_energy_return=bool(worker.store.flag(worker.id,'other_energy_return'))
        self.energy_hold=worker.store.flag(worker.id,'energy_hold') or None
        context=worker.store.flag(worker.id,'arena_context') or {}
        if self.phase:
            for key in ('pending_start','prebattle_wings','auto_clicked','reward_clicked','auto_attempts','reward_attempts'):
                if key in context:setattr(self,key,context[key])

    def record_wings(self,facts):
        # Observation only: never resume, navigate, reset a probe deadline, or
        # estimate regeneration. Unreadable frames preserve the original time.
        wings=facts.get('wings')
        if type(wings) is int and 0<=wings<=999:
            self.wings_snapshot={'count':wings,'updated':time.time()}
            self.w.store.flag(self.w.id,'wings_snapshot',self.wings_snapshot)

    def enter_energy_hold(self,reason):
        """No recharge possible: wait for natural energy at home, keep draining Arena wings.

        User policy (2026-11-09): while the dungeon waits for energy, the 10-minute
        wing check continues and five or more wings are drained.
        """
        w=self.w
        if not w.crystal_blocked:w.block_crystal_recharge()
        self.energy_hold={'reason':reason,'since':time.time()}
        w.store.flag(w.id,'energy_hold',self.energy_hold)
        w.reason='energy_hold';w.history.append((time.time(),'energy_hold'))
        logging.getLogger('swmanager').info('%s energy hold (%s): arena drain continues, dungeon resumes at %s energy',
                                            w.id,reason,ENERGY_HOLD_RESUME)

    def mark_hold_settled(self):
        hold=getattr(self,'energy_hold',None)
        if hold:
            hold['settled']=time.time();hold.pop('settling',None)
            self.w.store.flag(self.w.id,'energy_hold',hold)
            logging.getLogger('swmanager').info('%s energy hold: completed dungeon settled; not restarting below %s energy',
                                                self.w.id,ENERGY_HOLD_RESUME)

    def leave_energy_hold(self,energy):
        self.energy_hold=None;self.w.store.flag(self.w.id,'energy_hold',False)
        if self.w.reason=='energy_hold':self.w.reason=''
        logging.getLogger('swmanager').info('%s energy hold released at %s energy; dungeon may restart',self.w.id,energy)

    def tick(self,o,now):
        hold=getattr(self,'energy_hold',None)
        w=self.w;energy=o.facts.get('energy')
        ticket=w.remote_ticket or {}
        from . import blessing_mode
        if (blessing_mode.entering(w) and not self.phase
                and o.state=='dungeon_home' and not w.operation and not w.store.unresolved(w.id)):
            # Reach the selected counter; old ordinary holds cannot cancel it.
            return False
        if ticket.get('initial') and o.state=='arena_choice':
            # An idle repeat-window probe can encounter an Arena selector
            # instead. It is not a dungeon screen: release only this automatic
            # navigation ticket so the verified Arena return route can own it.
            # Otherwise the dungeon planner raises "No recovery rule" here.
            if (w.operation or w.store.unresolved(w.id) or w.streak<2
                    or w.paused.is_set() or w.emergency.is_set() or w.stop.is_set()
                    or w.store.flag(w.id,'manual_pause')):return True
            fresh=w.rec.recognize(w.device.capture())
            if (fresh.state,fresh.facts)!=(o.state,o.facts):return True
            if (w.paused.is_set() or w.emergency.is_set() or w.stop.is_set()
                    or w.store.flag(w.id,'manual_pause') or w.operation or w.store.unresolved(w.id)):return True
            w.finish_remote('cancelled',w.name+': 아레나 선택 화면 확인 · 자동 던전 이동 종료')
            w.expected=None
            if not self.request:self.set_phase('return')
        # 2026-11-09: after a restart nothing re-entered the hold; the idle
        # dungeon re-entry then sat on a low-energy home until it timed out.
        if (not hold and w.crystal_blocked and not self.phase and o.state=='dungeon_home'
                and not w.ameria_authorized()
                and type(energy) is int and energy<ENERGY_HOLD_RESUME
                and not w.operation and not w.store.unresolved(w.id)
                and (not w.remote_ticket or w.remote_ticket.get('initial'))):
            if w.remote_ticket:self.cancel_held_dungeon_change()
            self.enter_energy_hold('low_energy_without_recharge')
            hold=self.energy_hold
        if hold:
            energy=o.facts.get('energy')
            energy=int(energy) if str(energy).isdecimal() else None
            if energy is not None and energy>=ENERGY_HOLD_RESUME and not self.phase:
                self.leave_energy_hold(energy)
        result=self._tick(o,now)
        hold=getattr(self,'energy_hold',None)
        # 2026-11-11 19:18 account1: the hold began right after a peek folded the
        # running repeat window, leaving the battle menu open. With that menu the
        # building's COMPLETE badge is not read, so the finished run sat unsold.
        # An open battle menu is opened to the repeat tab to check/settle it.
        complete=(o.facts.get('dungeon_complete') and o.facts.get('facility_button')) or o.facts.get('menu')=='repeat'
        if (hold and not result and not self.phase and o.state=='dungeon_home' and complete
                and not hold.get('settled') and not w.operation and not w.store.unresolved(w.id)):
            # User 2026-11-11: a COMPLETE repeat is always settled (runes sold)
            # while waiting for energy. Below the resume level it is not restarted.
            if not hold.get('settling'):
                hold['settling']=time.time();w.store.flag(w.id,'energy_hold',hold)
                logging.getLogger('swmanager').info('%s energy hold: opening the completed dungeon to sell runes',w.id)
            return False
        # While held, an idle home screen is owned here: no dungeon re-entry,
        # only the Arena probe/drain above (which keeps its 10-minute timer).
        if (getattr(self,'energy_hold',None) and not result and not self.phase
                and (o.state=='dungeon_home' or o.facts.get('arena_layout','').startswith('arena_home'))):
            ticket=w.remote_ticket or {}
            if ticket.get('energy_hold_return') and w.streak>=2:
                self.mark_hold_settled()
                w.finish_remote('cancelled',w.name+': 에너지 50 이상일 때 던전 자동 재개')
                w.expected=None
                return True
            # 2026-12-07 15:12 다에 (user "다에는 왜 멈췄니?"): the idle dungeon return was created on a
            # dungeon_return frame (magic shop) during the hold and the next frame was already home, so the
            # ticket never got energy_hold_return. This branch owns the held home and never ran it ->
            # remote_command_timeout 5 min later. The local idle ticket is not a user command: drop it
            # here (without marking the hold settled; a COMPLETE run is still sold above). All accounts.
            if (ticket.get('initial') and str(ticket.get('action','')).startswith('dungeon:') and w.streak>=2
                    and not w.operation and not w.store.unresolved(w.id)):
                logging.getLogger('swmanager').info('%s energy hold owns the home; idle dungeon return cancelled',w.id)
                w.finish_remote('cancelled',w.name+': 번개 50 미만 대기 · 던전 자동 복귀 취소')
                w.expected=None
                return True
            if (str(ticket.get('action','')).startswith('dungeon:') and not ticket.get('initial') and not ticket.get('channel_repeat')
                    and not w.operation and not w.store.unresolved(w.id) and w.streak>=2):
                # 2026-11-13 16:45 account1: a Dragon request during the hold was
                # never started (this branch owns the home) and paused on timeout.
                from .dungeons import label
                target=ticket['action'].split(':',1)[1]
                w.store.flag(w.id,'dungeon',target);w.store.flag(w.id,'dungeon_change_pending',False)
                w.finish_remote('cancelled',f"{w.name}: {label(target)} 요청 접수 · 크리스탈 충전 없이 대기(크리스탈 사용 안 함) · 에너지 50 모이면 던전 자동 재개")
                w.expected=None
            return True
        return result

    def _tick(self,o,now):
        from . import blessing_mode
        w=self.w;f=o.facts;s=f.get('arena_layout',o.state)
        self.record_wings(f)
        if s=='dungeon_rewards_pending':
            if w.operation or w.store.unresolved(w.id):return True
            if self.tap(o,'cancel_unsettled_rewards',f['arena_xy'],now):
                self.energy_return=False;w.store.flag(w.id,'energy_notice_return',False)
                if self.phase=='probe':
                    self.set_phase('');self.schedule_probe(now);w.expected=None
                else:
                    w.pause('Insufficient crystals' if w.crystal_blocked else 'unsettled_rewards_require_review')
            return True
        if s=='dungeon_energy_result':
            # Only the audited empty selection authorizes leaving these rewards.
            # A verified shortage plus a recharge block cannot start another run.
            if (w.expected=={'finished_no_sale'} and f.get('energy_shortage') in (True,'true','1')
                    and w.crystal_blocked and not w.remote_ticket
                    and not w.operation and not w.store.unresolved(w.id)):
                if self.tap(o,'close_energy_result',f['arena_xy'],now):
                    self.energy_return=True;w.store.flag(w.id,'energy_notice_return',True);w.expected=None
                    self.result_closed_at=time.monotonic()
                return True
            # 2026-11-09: the frame right after the close tap still shows the
            # result; letting the sale flow act on it tapped the home map.
            if self.energy_return and time.monotonic()-getattr(self,'result_closed_at',-1e9)<RESULT_CLOSE_SETTLE_SECONDS:
                return True
            if self.energy_return:
                self.energy_return=False;w.store.flag(w.id,'energy_notice_return',False)
            return False  # Preserve rewards; the audited sale/restart owns this result.
        if s=='dungeon_dimension_world' and (w.cfg.get('auto_initial_dragon') or (w.remote_ticket and w.remote_ticket['action'].startswith('dungeon:'))):
            if w.operation or w.store.unresolved(w.id):return True
            self.tap(o,'select_world_tab',f['arena_xy'],now)
            return True
        if s=='dungeon_other_energy_notice':
            if w.operation or w.store.unresolved(w.id):return True
            if self.tap(o,'close_other_energy_notice',f['arena_xy'],now):
                self.other_energy_return=True;w.store.flag(w.id,'other_energy_return',True);w.expected=None
            return True
        if self.other_energy_return and s in {'finished','sold'} and not w.remote_ticket:
            if w.operation or w.store.unresolved(w.id):return True
            if w.streak<2:return True
            w.rec.validate_live(w.account.get('sale_conditions_confirmed'),False)
            from .dungeons import home_dungeon
            target=home_dungeon(w)
            w.remote_ticket={'id':'other-energy-return-'+w.id,'action':'dungeon:'+target,
                             'callback':lambda *args:None,'phase':'requested','expires':now+300}
            w.store.flag(w.id,'dungeon_change_pending',target)
            self.other_energy_return=False;w.store.flag(w.id,'other_energy_return',False);w.expected=None
            return False
        if s=='dungeon_energy_result' and not w.crystal_blocked:
            return False  # Existing audited sale/recharge handles available funds.
        if self.request:
            # 2026-11-12 15:43 account1: the 20-min request limit ran out during a
            # won '대전' battle and paused on the VICTORY screen. Progress taps
            # extend it (see tap); a battle in progress is always finished.
            if now>self.request['expires'] and not (self.pending_start or s.startswith('arena_battle')
                                                    or s in {'arena_victory','arena_draw_offer','arena_draw_confirm'}):
                self.finish_request('failed','날개소모 또는 던전 복귀 확인 시간이 지났습니다')
                w.pause('arena_cycle_timeout');return True
            energy=str(f.get('energy',''))
            if (self.request.get('returning') and w.streak>=2 and not self.phase and o.state=='dungeon_home'
                    and getattr(self,'energy_hold',None) and not (energy.isdecimal() and int(energy)>=ENERGY_HOLD_RESUME)
                    and not w.operation and not w.store.unresolved(w.id)):
                # 2026-11-13 16:31 account2: wings spent, but the energy hold (no
                # crystals to recharge) never restarts the dungeon, so the request
                # waited for a resume that cannot come, timed out and paused.
                w.store.flag(w.id,'arena_return_dragon',False)
                if w.remote_ticket and str(w.remote_ticket.get('id','')).startswith(('arena-return-','other-energy-return-')):
                    self.cancel_held_dungeon_change()
                self.finish_request('succeeded','아레나 날개 소모 완료 · 크리스탈 충전 없이 대기(크리스탈 사용 안 함) · 에너지 50 모이면 던전 자동 재개')
                return True
            if self.request.get('returning') and w.streak>=2 and not self.phase and not w.remote_ticket and not w.store.flag(w.id,'arena_return_dragon'):
                from .dungeons import label
                resume=self.request.get('resume')
                if s in {'running','finished','sold'}:
                    name='인페라스' if resume=='dimension' else label(resume) if resume else None
                    self.finish_request('succeeded','아레나 날개 소모 완료 · '+(name+' 이어서 진행' if name else '던전 화면 복귀 확인'))
                elif o.state=='dungeon_home' and resume=='dimension':
                    # The Inferas cycle reopens its window once this request ends.
                    self.finish_request('succeeded','아레나 날개 소모 완료 · 인페라스 이어서 진행')
                elif o.state=='dungeon_home' and not resume and not f.get('battle_button'):
                    # (o.state: a village frame carries arena_layout, so s is 'arena_home_*')
                    self.finish_request('succeeded','아레나 날개 소모 완료 · 진행하던 던전이 없어 메인 화면 복귀 · 자동 관리 계속')
        ticket = w.remote_ticket or {}
        repeat_charge_dialog = (s == 'charge_method' and ticket.get('channel_repeat')
                                and ticket.get('phase') == 'started' and not w.ameria_authorized())
        if repeat_charge_dialog and w.channel_repeat_charge(o):
            w.channel_charge_route=True
            return False
        if repeat_charge_dialog:
            if w.operation or w.store.unresolved(w.id):
                return True
            if f.get('charge_close_xy') and self.tap(o, 'close_repeat_charge_dialog', f['charge_close_xy'], now):
                w.store.flag(w.id,'energy_notice_return',True);self.energy_return=True;w.expected=None
                ticket.update(phase='energy_wait', expires=now+3600)
            elif now >= ticket['expires']:
                w.pause('dungeon_repeat_energy_wait')
            return True
        if (self.energy_return and self.phase in {'probe','drain'} and o.state.startswith('arena_')
                and s not in {'dungeon_energy_notice','dungeon_energy_result'}):
            # 2026-11-13 12:34 account1: a completed repeat opened from the Arena
            # ended by energy shortage; closing it returned to the Arena lobby,
            # where this home-bound flag had no route and held the drain for good.
            # Keep draining; the village (energy hold) follows the drain's return.
            self.energy_return=False;w.store.flag(w.id,'energy_notice_return',False)
        if s in {'dungeon_energy_notice','dungeon_energy_result'} or self.energy_return:
            if w.operation or w.store.unresolved(w.id):return True
            if s=='shop':return False  # Shared audited balance check owns closing this screen.
            if s in {'dungeon_energy_notice','dungeon_energy_result'}:
                channel_charge=w.channel_repeat_charge(o)
                if (s == 'dungeon_energy_notice' and f.get('charge_shop_xy')
                        and (channel_charge or (w.ameria_authorized() and
                             (ticket.get('action') == 'dungeon:dragon' or blessing_mode.entering(w))))):
                    if self.tap(o,'charge_shop',f['charge_shop_xy'],now):
                        ticket['ameria_shortage_return'] = True
                        if channel_charge:w.channel_charge_route=True
                        w.last_action = 'charge_shop'
                        w.expected = {'shop'}
                        w.deadline = now + 20
                    return True
                action='close_energy_result' if s=='dungeon_energy_result' else 'close_energy_notice'
                if self.tap(o,action,f['arena_xy'],now):
                    w.store.flag(w.id,'energy_notice_return',True);self.energy_return=True;w.expected=None
                    if action=='close_energy_result':self.result_closed_at=time.monotonic()
                    if (ticket.get('channel_repeat') or ticket.get('initial')) and s == 'dungeon_energy_notice':
                        ticket.update(phase='energy_wait', expires=now+3600)
                    elif w.remote_ticket:
                        w.finish_remote('failed',w.name+': 게임에서 에너지 부족 안내 확인 · 구매 없이 복귀')
                return True
            if s=='dungeon_list':
                action='raid_close' if f.get('dungeon')=='raid' else 'close_map_list'
                xy=w.rec.profile['actions'][action];base=w.rec.profile['size']
                self.tap(o,action,[xy[i]*SIZE[i]/base[i] for i in range(2)],now)
                return True
            if s in {'restart','dungeon_restart','dungeon_map'}:
                action=('return_home_map' if s=='dungeon_map' else 'raid_cancel_preparation'
                        if f.get('raid_screen')=='preparation' and f.get('dungeon')=='raid' else 'cancel_preparation')
                xy=w.rec.profile['actions'][action];base=w.rec.profile['size']
                self.tap(o,action,[xy[i]*SIZE[i]/base[i] for i in range(2)],now)
                return True
            if s=='dungeon_world':
                self.tap(o,'close_repeat_world',[933,79],now)
                return True
            if s in {'running','finished','sold','dungeon_home'} or s.startswith('arena_home'):
                w.store.flag(w.id,'energy_notice_return',False);self.energy_return=False;w.expected=None
                if (w.remote_ticket or {}).get('phase') == 'energy_wait':
                    return True
                if w.crystal_blocked:
                    self.enter_energy_hold('insufficient_crystals');return True
                return False
            return True
        if ticket.get('phase') == 'energy_wait':
            if now >= ticket['expires']:
                w.pause('dungeon_repeat_energy_wait')
                return True
            energy = f.get('energy')
            minimum = 8 if ticket['action'] == 'dungeon:raid' else 9
            if (o.state == 'dungeon_home' and type(energy) is int and energy >= minimum
                    and w.streak >= w.cfg['stable_frames']):
                ticket.update(phase='requested', expires=now+300)
                return False
            return True
        if not w.cfg.get('arena_rivals_enabled',False) and not self.request:return False
        # 2026-11-13 12:29 account1: the icon opened an energy-shortage result
        # (layout 'dungeon_energy_result', state 'finished'); the Arena drain kept
        # owning it and the following charge dialog, so nothing moved. Judge by
        # the observed state; dungeon sale/charge screens are never the Arena's.
        if (self.phase in {'probe','drain'} and (s in {'running','finished','sold'} or o.state in {'running','finished','sold'})
                and now-getattr(self,'badge_tap_at',-1e9)<180):
            # 2026-11-13 user: our own tap on the completed-repeat icon opened
            # this window. Settle it (sale/restart below), then probe the Arena
            # again right away and keep any explicit request alive.
            w.store.event(w.id,{'kind':'arena_badge_dungeon_service','phase':self.phase})
            self.badge_tap_at=-1e9
            self.pending_start=self.auto_clicked=self.reward_clicked=False;self.prebattle_wings=None
            w.store.flag(w.id,'arena_probe_after_service',True)
            if self.request:self.request['expires']=now+1200;self.request.pop('returning',None)
            self.set_phase('');self.save_context();w.expected=None
            return False
        if self.phase in {'probe','drain'} and s in {'running','finished','sold'} and w.streak>=2 and now-self.last_input>=5 and not w.operation and not w.store.unresolved(w.id):
            # The player or another verified route reopened the dungeon display.
            # Preserve the interrupted intent as evidence, never resend a start.
            w.store.event(w.id,{'kind':'arena_interrupted_by_dungeon','phase':self.phase,
                               'pending_start':self.pending_start,'prebattle_wings':self.prebattle_wings})
            self.finish_request('failed','던전 화면 복귀로 날개소모 작업이 중단되었습니다')
            self.pending_start=self.auto_clicked=self.reward_clicked=False;self.prebattle_wings=None
            self.set_phase('');self.schedule_probe(now);w.expected=None
            return False
        if self.phase in {'probe','drain'} and o.state in {'charge_method','shop','purchase_confirm','purchase_done',
                                                           'sell_select','sell_confirm','sale_warning'}:
            return False   # the audited dungeon sale / balance check owns these screens
        self.read_arena_medals(o,now)
        if self.open_completed_badge(o,s,now):return True
        if self.phase and not self.started_at:self.started_at=now
        if self.started_at and self.phase and now-self.started_at>900:
            w.pause('arena_cycle_timeout');return True
        if w.remote_ticket or w.operation or w.store.unresolved(w.id) or w.store.flag(w.id,'dungeon_change_pending'):
            return bool(self.phase)
        if self.phase and s=='unknown':
            since=w.store.flag(w.id,'arena_unknown_since') or time.time()
            w.store.flag(w.id,'arena_unknown_since',since)
            if self.phase=='drain' and self.pending_start and not self.auto_clicked:
                point=self.unrecognized_auto_off(w)
                if point:
                    w.store.flag(w.id,'arena_unknown_since',False)
                    if self.auto_attempts>=3:w.pause('arena_auto_enable_failed');return True
                    if self.tap(o,'arena_auto',point,now):
                        self.auto_clicked=True;self.auto_attempts+=1;self.save_context()
                        logging.getLogger('swmanager').info('%s arena auto-off battle without the top-right marker: auto enabled',w.id)
                    return True
            # 2026-12-02 08:44 다에: a stalemate (both teams immune, full HP) stayed 'unknown' for 3 min and paused;
            # the game offers DRAW only later (seen ~6 min in), and arena_draw_offer is handled below. While our own
            # auto battle runs, wait up to 10 min (the whole cycle still stops at 15 min, arena_cycle_timeout).
            in_battle=self.phase=='drain' and self.auto_clicked and not self.reward_clicked
            if time.time()-since>=(600 if in_battle else 180):w.pause('arena_navigation_unverified')
            if self.phase=='drain' and self.auto_clicked and not self.reward_clicked:
                # 2026-11-19: skill effects keep a match battle 'unknown' for most
                # of its 1-2 minutes ('arena_battle' was seen for <1 s), so the
                # 2026-11-11 focus fire ran in only half of the 258 match fights.
                self.focus_enemy(o,now)
            return True
        if s!='unknown' and w.store.flag(w.id,'arena_unknown_since'):
            w.store.flag(w.id,'arena_unknown_since',False)
        if s in {'macro_test','crystal_shortage','battle_failed'}:return False
        if not self.phase and w.store.flag(w.id,'arena_return_dragon') and s in {'running','finished','sold'}:
            self.return_dragon(now)
            return False
        if s=='dungeon_promotion':return False
        if not self.phase and s.startswith('arena_world') and f.get('world_return_xy'):
            # Recover an interrupted map route even when no Arena phase was
            # saved. Resource evidence still decides whether to enter Arena.
            self.set_phase('probe');self.started_at=now
        if s.startswith('arena_offer'):
            self.offers=[v for v in self.offers if now-v<60]
            if len(self.offers)>=3:w.pause('promotion_close_failed');return True
            if self.tap(o,'close_promotion',f['arena_xy'],now):self.offers.append(now)
            return True
        # Startup can expose a real battle/result without saved Arena context.
        # Recover only the current battle; never resend a battle-start intent.
        if s in {'arena_battle','arena_battle_off','arena_victory'} and self.phase in {'','probe','return'}:
            self.pending_start=True;self.prebattle_wings=None
            self.auto_clicked=self.reward_clicked=False
            self.auto_attempts=self.reward_attempts=0
            self.set_phase('drain');self.started_at=now;self.save_context()
        if not self.phase and s in {'arena_rivals','arena_lobby','arena_choice','arena_preparation','arena_server_notice',
                                    'arena_match','arena_refresh_wait','arena_no_wings','arena_match_result','arena_refresh_streak',
                                    'arena_rival_result','arena_rival_not_ready','arena_rival_popup','arena_rival_confirm'}:
            wings=f.get('wings')
            self.set_phase('return' if s=='arena_preparation' or (type(wings) is int and not self.should_drain(wings)) else 'probe')
            self.started_at=now
        if self.phase=='probe' and s.startswith('arena_home') and f.get('dungeon_complete') and f.get('facility_button'):
            w.store.flag(w.id,'arena_probe_after_service',True)
            w.store.event(w.id,{'kind':'arena_probe_yield_to_completed_dungeon'})
            self.set_phase('');w.expected=None;self.schedule_probe(now)
            return False
        if not self.phase:
            if not self.request and now<self.rivals_retry_after:return False
            service_due=s=='running' and w.store.flag(w.id,'arena_probe_after_service')
            due=bool(self.request and not self.request.get('returning')) or now>=self.next_probe or service_due
            if s in {'finished','sold'} and w.expected!={'finished_no_sale'}:
                return False  # The sale/reward audit owns an unsettled result.
            if s in {'running','finished','sold'} and due and w.expected in (None,{'running'},{'finished_no_sale'}):
                # Minimize the display; the background battle keeps running.
                if w.streak<2 and not (self.request and str(self.request.get('id','')).startswith('morning-')
                                      and w.cfg.get('paired_frame_confirmation') and w.cfg.get('stable_frames')==2):return True
                if self.tap(o,'arena_peek',[934,81],now):
                    w.store.flag(w.id,'arena_probe_after_service',False)
                    self.set_phase('probe');self.schedule_probe(now);w.expected=None
                return True
            if not s.startswith('arena_home'):return s.startswith('arena_')
            if 'wings' not in f:
                if due:self.set_phase('probe');self.schedule_probe(now)
                else:return False
            # The timer limits background probes, not a fresh eligible balance
            # already verified on the home screen.
            if 'wings' in f:
                if not due and not self.should_drain(f['wings']):return False
                self.schedule_probe(now)
                self.set_phase('drain' if self.should_drain(f['wings']) else 'return');self.started_at=now
        if self.phase=='probe' and s.startswith('arena_home'):
            if 'wings' in f:
                self.set_phase('drain' if self.should_drain(f['wings']) else 'return');self.started_at=now
        if (self.phase=='return' and s.startswith('arena_home') and not self.request
                and hasattr(w,'dimension_cycle') and w.dimension_cycle.auto_ready(o)):
            # Priority 2026-11-09: Arena > dimension > ordinary dungeon. Nothing to
            # drain, so hand this verified home frame to the Inferas batch.
            self.set_phase('');return True
            # Village resource bars can be covered by monsters. Navigate only
            # through verified menus to the clear rival counter; no battle is
            # authorized until that counter has been read.
        if self.phase=='probe' and s in {'arena_rivals','arena_rival_result','arena_rival_popup'} and type(f.get('wings')) is int:
            self.set_phase('drain' if self.should_drain(f['wings']) else 'return')
        if self.phase=='probe' and s.startswith('arena_world') and type(f.get('wings')) is int:
            self.set_phase('drain' if self.should_drain(f['wings']) else 'return')
        if s=='arena_server_notice':
            self.server_notice_times=[stamp for stamp in self.server_notice_times if now-stamp<60]
            if len(self.server_notice_times)>=3:
                w.pause('arena_notice_close_unverified');return True
            if self.tap(o,f['arena_action'],f['arena_xy'],now):
                self.server_notice_times.append(now)
                if f.get('settlement_notice'):
                    previous=w.store.flag(w.id,'arena_settlement_notice') or {}
                    count=previous.get('count',0)+1 if time.time()-previous.get('closed_at',0)<120 else 1
                    w.store.flag(w.id,'arena_settlement_notice',{'count':count,'closed_at':time.time()})
                    if count>=2:
                        # A first informational notice may still allow rivals.
                        # Repeated settlement notices prove this route is
                        # blocked for now; return without hammering its entry.
                        self.rivals_retry_after=now+600
                        w.store.flag(w.id,'arena_rivals_retry_after',time.time()+600)
                        w.store.flag(w.id,'arena_return_dragon',True)
                        self.set_phase('return')
            return True
        # An interrupted Arena route can resume inside a dungeon menu.
        # Close only independently recognized navigation screens, never a battle
        # or an unresolved financial operation, before resuming the wing route.
        menu_routes={
            'dungeon_list':'raid_close' if f.get('dungeon')=='raid' else 'close_map_list',
            'dungeon_world':'close_repeat_world',
            'dungeon_map':'return_home_map',
            'restart':'raid_cancel_preparation' if f.get('raid_screen')=='preparation' else 'cancel_preparation',
            'dungeon_restart':'cancel_preparation'}
        if self.phase in {'probe','drain','return'} and s in menu_routes:
            if w.operation or w.store.unresolved(w.id):return True
            action=menu_routes[s];point=w.rec.profile['actions'].get(action)
            if not point:return True
            key=(s,action)
            previous=getattr(self,'menu_route_attempt',None)
            count=previous[1] if previous and previous[0]==key else 0
            if previous and previous[0]==key and now-previous[2]<2:return True
            if count>=3:w.pause('arena_navigation_unverified');return True
            base=w.rec.profile['size'];xy=[point[i]*SIZE[i]/base[i] for i in range(2)]
            if self.tap(o,action,xy,now):
                self.menu_route_attempt=(key,count+1,now);w.expected=None
            return True
        self.menu_route_attempt=None
        if self.phase=='return':
            # One tap per transition. The lobby can still be on screen ~0.8s
            # after 'back'; a second tap then lands on the village Shop button
            # at the same corner (2026-11-09).
            if now-self.last_input<1.5 and s in {'arena_lobby','arena_rivals','arena_choice',
                                                  'arena_preparation'} or (s.startswith('arena_world')
                                                  and now-self.last_input<1.5):
                return True
            if s.startswith('arena_world') and f.get('world_return_xy'):
                self.tap(o,'arena_return_home',f['world_return_xy'],now);return True
            if s=='arena_preparation':
                self.tap(o,'arena_cancel_preparation',[972,20],now);return True
            if s=='arena_choice':
                self.tap(o,'arena_choose',f.get('arena_xy') or [332,260],now);return True
            if self.request:
                w.store.flag(w.id,'arena_return_dragon',True)
                self.request['returning']=True
            if s in {'arena_refresh_wait','arena_no_wings'}:
                self.tap(o,'arena_dialog_close',f['close_xy'],now);return True
            if s=='arena_refresh_streak':
                self.tap(o,'arena_refresh_streak_free',f['arena_xy'],now);return True
            if s=='arena_match_result':
                self.tap(o,'arena_result_close',f['arena_xy'],now);return True
            if s in {'arena_rival_result','arena_rival_not_ready','arena_rival_popup','arena_rival_confirm'}:
                self.tap(o,f['arena_action'],f['arena_xy'],now);return True
            if s in {'arena_rivals','arena_match'}:
                self.tap(o,'arena_close_rivals',[880,86],now);return True
            if s=='arena_lobby':
                self.tap(o,'arena_back',[950,514],now);return True
            if s in {'running','finished','sold'}:
                self.set_phase('');w.expected=None;self.schedule_probe(now)
                self.return_dragon(now)
                return False
            if s.startswith('arena_home'):
                # Existing safe initial-entry navigation reopens the background
                # dungeon or selects Dragon Hard 30 when no battle exists.
                if self.request:self.request['returning']=True
                self.set_phase('');w.expected=None;self.schedule_probe(now)
                return False
            return True
        if not self.input_ready(o,now):return True
        checked_frame = None
        if self.phase=='probe' and s=='arena_match' and type(f.get('wings')) is int:
            # The list was already open (user or an earlier run): decide from its wing count.
            self.set_phase('drain' if self.should_drain(f['wings']) else 'return');return True
        if self.phase=='drain':
            scan=getattr(self,'match_scan',None) or {}
            if s=='arena_refresh_streak':
                if self.tap(o,'arena_refresh_streak_free',f['arena_xy'],now):
                    m=dict(getattr(self,'match_scan',None) or {})
                    m.update(refresh_pending=True,refresh_tap=now);self.match_scan=m
                    self.rival_scrolled_at=time.monotonic();self.last_match_rows=None
                return True
            if s in {'arena_match','arena_refresh_wait','arena_no_wings'}:return self.tick_match(o,now)
            if (s=='unknown' and (scan.get('refresh_pending') or self.w.last_action=='arena_match_refresh')
                    and now-self.last_input<8 and self.w.last_image is not None):
                # Win-streak buff: the game asks before refreshing. Confirm it.
                point=self.w.rec.arena.match.confirm_buttons(
                    normalized_rgb(self.w.last_image))
                if point:
                    self.w.streak=max(self.w.streak,2)
                    self.tap(o,'arena_refresh_confirm',point,now)
                return True
            if s=='arena_preparation' and not self.pending_start and scan.get('pending') is not None and not scan.get('amir'):
                return self.tick_match_preparation(o,now)
            if s=='arena_preparation' and not self.pending_start and scan.get('rivals_done') and not scan.get('amir'):
                # 2026-11-10 21:50: after 'skip' the preparation frame was still
                # visible and the generic rule tapped 'start', fighting a full
                # 4-monster defence. A skipped opponent is only ever cancelled.
                if now-self.last_input>=3:
                    self.tap(o,'arena_match_skip',self.w.rec.arena.match.spec['cancel_xy'],now)
                return True
            if s=='arena_lobby' and scan.get('rivals_done') and not scan.get('amir'):
                self.tap(o,'arena_match_open',self.w.rec.arena.match.spec['open_xy'],now);return True
        if s=='arena_rival_result':return self.rival_result(o,now)
        if s=='arena_rival_popup':return self.rival_popup(o,now)
        if s=='arena_rival_confirm':return self.rival_confirm(o,now)
        if s not in {'arena_rival_result','arena_rival_popup','arena_rival_not_ready','arena_rival_confirm'}:self.rival_screen_taps={}
        if (s=='arena_preparation' and self.pending_start and getattr(self,'rival_continue_at',None) is not None
                and not getattr(self,'rival_continue_started',False) and f.get('arena_action')=='arena_start'):
            # '라이벌' may open the next rival's preparation (deck kept) instead of the battle itself.
            if self.tap(o,'arena_start',f['arena_xy'],now):self.rival_continue_started=True
            return True
        if s=='arena_rivals':
            wings=f.get('wings')
            continued=getattr(self,'rival_continue_at',None)
            waiting=(wings is not None and self.pending_start and not self.reward_clicked
                     and self.prebattle_wings is not None and wings>=self.prebattle_wings and w.streak>=2)
            # v1.8.1: one list frame right after a restart (no input yet in this process) is not 'a minute
            # without a battle' — the list must also have been watched for 30 s (test_arena_wing_return).
            if not waiting:self.stale_list_since=None
            elif getattr(self,'stale_list_since',None) is None:self.stale_list_since=now
            if (waiting and (continued is not None and now-continued>=5
                             or now-self.last_input>=60 and now-self.stale_list_since>=30)):
                # The popup's rival went back to the list without a battle, or (2026-12-14 21:35 다에, after the user's
                # own popup battle and restarts) a saved start with the same wings waited on this list forever. A
                # settled rival list a minute after our last input shows no battle is running: nothing to reconcile.
                w.store.event(w.id,{'kind':'arena_rival_continue_no_battle','wings':wings})
                logging.getLogger('swmanager').info('%s arena: start without a battle cleared on the rival list (wings %s)',w.id,wings)
                self.pending_start=False;self.prebattle_wings=None;self.auto_clicked=False;self.auto_attempts=0
                self.rival_continue_at=None;self.save_context()
            if wings is None:
                if not self.diagnostic_saved and w.last_image is not None:
                    # 2026-12-04 12:20 옥절: storage maintenance had removed the empty run folder and this diagnostic
                    # save raised FileNotFoundError -> worker_error pause for 70 min. A diagnostic never stops play.
                    self.diagnostic_saved=True
                    w.save_diagnostic('arena-wings-unread.png')
                return True
            if self.pending_start:
                # Only a collected result and a fresh resource reading can
                # authorize another wing. No guessed decrements or double starts.
                if not self.reward_clicked and self.prebattle_wings is None:
                    # 2026-11-27 19:34-20:05 account1: a battle screen adopted without our own start (startup /
                    # the guild war the user played, line 'Startup can expose a real battle') left
                    # pending_start with no pre-battle wings. Nothing can ever reconcile it, so the rivals
                    # list waited 15 min -> arena_cycle_timeout, again after a restart (saved context).
                    # A settled rivals list shows no battle is running: close that adopted battle.
                    if w.streak<2:return True
                    w.store.event(w.id,{'kind':'arena_adopted_battle_closed_on_rivals','wings':wings})
                    logging.getLogger('swmanager').info('%s arena: adopted battle without our start closed on the rivals list (wings %s)',w.id,wings)
                elif not self.reward_clicked:
                    if wings>=self.prebattle_wings or w.streak<2:return True
                    w.store.event(w.id,{'kind':'arena_result_reconciled_from_rivals',
                                       'before':self.prebattle_wings,'after':wings})
                else:
                    # Regeneration or a server-side resource update can offset
                    # the spent wing. A collected victory followed by the same
                    # verified rivals screen proves the old battle ended; the
                    # resource delta alone must not stop or replay that battle.
                    if w.streak<2:return True
                    fresh_image = w.device.capture()
                    fresh = w.rec.recognize(fresh_image)
                    if (fresh.state,fresh.facts)!=(o.state,o.facts):return True
                    if (w.paused.is_set() or w.emergency.is_set() or w.stop.is_set()
                            or w.store.flag(w.id,'manual_pause')):return True
                    w.store.event(w.id,{'kind':'arena_collected_result_return_verified',
                                       'before':self.prebattle_wings,'after':wings})
                    # The same verified frame can also validate the next rival
                    # control. Device input still checks its age before tapping.
                    checked_frame = (fresh_image, fresh)
                self.pending_start=False;self.reward_clicked=False;self.auto_clicked=False
                self.auto_attempts=self.reward_attempts=0
                self.save_context()
            if wings==0:
                w.store.flag(w.id,'arena_return_dragon',True)
                self.set_phase('return');return True
            # Crystal rivals first (user policy 2026-11-09). Rivals 6-9 sit below
            # the fold: look there once, then come back up to Amir.
            if f.get('rival_rows') is not None:
                # 2026-11-09 18:51: the list was still settling after a scroll and
                # one frame missed a ready crystal rival (Morgana); the bot went
                # back up to Amir. Decide only on a settled, repeated reading.
                rows=[(r['xy'][1]//6,r['ready'],r['crystal']) for r in f['rival_rows']]
                stable=rows==getattr(self,'last_rival_rows',None)
                self.last_rival_rows=rows
                settled_for=time.monotonic()-getattr(self,'rival_scrolled_at',-1e9)-RIVAL_SETTLE_SECONDS
                if settled_for<0 or (not stable and settled_for<RIVAL_STABLE_LIMIT_SECONDS):
                    return True
            if f.get('rival_rows') is not None and not f.get('rival_crystal_ready'):
                scan=getattr(self,'rival_scan',None) or {}
                # 2026-11-10 account2: one fast fling overshot; Morgana (6th of 10)
                # passed through view and settled above the top edge every time.
                # Step down slowly, ~3 rows at a time, so every row is seen settled.
                steps=int(scan.get('down') or 0)
                search=self.rival_search()
                # 2026-12-18 옥절 10:57 (사용자 "라이벌이 계속 몇명씩 남아있고"): seven crystal rivals were ready in rows
                # 5-10, below the fold; the drain only read rows 1-4 and gave its wings to Amir. Look below only when no
                # crystal rival is visible, at most two slow steps, and not again this drain once nothing was there.
                if (search or not self.rivals_below_empty()) and steps<RIVAL_SCAN_STEPS:
                    if self.scroll_rivals(o,'down',now):self.rival_scan={**scan,'down':steps+1}
                    return True
                if not search and steps>=RIVAL_SCAN_STEPS:self.rival_below_empty_at=time.monotonic()
                if (search and self.phase=='drain' and not (getattr(self,'match_scan',None) or {}).get('amir')
                        and getattr(getattr(w.rec,'arena',None),'match',None) and w.rec.arena.match.spec):
                    # User rule 2026-11-10: rivals only for crystals. The remaining
                    # wings go to the '대전' list (defences of three or fewer).
                    if self.tap(o,'arena_match_tab',w.rec.arena.match.spec['tab_xy'],now):
                        self.match_scan={**(getattr(self,'match_scan',None) or {}),'rivals_done':True}
                        self.rival_scrolled_at=time.monotonic();self.last_match_rows=None
                    return True
                if not f.get('rival_plain_ready') and not scan.get('up'):
                    if self.scroll_rivals(o,'up',now):self.rival_scan={**scan,'up':True}
                    return True
            if 'rival_ready' in f and f['rival_ready'] is not True:
                if f['rival_ready'] is False:
                    w.store.event(w.id,{'kind':'arena_no_ready_rivals','wings':wings})
                    self.rivals_retry_after=now+600
                    w.store.flag(w.id,'arena_rivals_retry_after',time.time()+600)
                    w.store.flag(w.id,'arena_return_dragon',True)
                    self.set_phase('return');return True
                if self.rival_controls_unread_since is None:self.rival_controls_unread_since=now
                if now-self.rival_controls_unread_since>=180:w.pause('arena_navigation_unverified')
                return True
            self.rival_controls_unread_since=None
            if f.get('rival_ready') is True and self.rivals_retry_after:
                self.rivals_retry_after=0;w.store.flag(w.id,'arena_rivals_retry_after',0)
            self.prebattle_wings=wings
        if s=='arena_notice':
            # Notice registrations require separate body, dismiss control and
            # checkbox anchors. Missing/changed warnings authorize no input.
            action='arena_notice_close' if f.get('today_checked') else 'arena_notice_today'
            point=f.get('close_xy') if f.get('today_checked') else f.get('today_xy')
            if point:return self.tap(o,action,point,now)
            return True
        if s=='arena_preparation' and self.pending_start:return True
        if s=='arena_battle_off':
            if self.auto_clicked and (now-self.last_input<5 or w.streak<2):return True
            if self.auto_attempts>=3:w.pause('arena_auto_enable_failed');return True
            if self.tap(o,'arena_auto',f['arena_xy'],now):
                self.auto_clicked=True;self.auto_attempts+=1;self.save_context()
            return True
        if s=='arena_battle' and self.auto_clicked and self.phase=='drain':
            # 2026-11-27 18:58 account1: after the client update a match runs in rounds ('Round 2/3') and
            # auto turns off at each new round. A verified auto-on battle means the last tap worked, so
            # only consecutive failed taps count toward arena_auto_enable_failed.
            if self.auto_attempts:
                self.auto_attempts=0;self.save_context()
            self.focus_enemy(o,now)
            return True
        if s=='arena_victory':
            if self.reward_clicked and (now-self.last_input<5 or w.streak<2):return True
            if self.reward_attempts>=3:w.pause('arena_reward_unverified');return True
            if self.tap(o,'arena_reward',f['arena_xy'],now):
                self.reward_clicked=True;self.reward_attempts+=1;self.save_context()
                outcome=f.get('arena_result')
                if self.reward_attempts==1:
                    try:   # 2026-11-13 user: every Arena battle and its result is recorded
                        from .battle_log import shared
                        shared(w.cfg['data_dir']).battle(w.id,'arena',outcome or 'victory')
                    except Exception:logging.getLogger('swmanager').exception('battle log failed')
                fought=w.store.flag(w.id,'arena_match_fought')
                if outcome in ('defeat','draw') and fought:
                    fought[outcome]=True;w.store.flag(w.id,'arena_match_fought',fought)
            return True
        if s=='battle_continue_confirm' and f.get('confirmed') in (True,'true','1'):
            xy=w.rec.profile['actions']['confirm_start'];base=w.rec.profile['size']
            self.tap(o,'confirm_start',[xy[i]*SIZE[i]/base[i] for i in range(2)],now)
            return True
        if (s=='dungeon_home' and f.get('menu')!='basic') or f.get('arena_action')=='arena_deselect':
            point=f.get('deselect_xy')
            if not point:return True
            if self.deselect_attempts>=3:w.pause('home_menu_recovery_failed');return True
            if self.tap(o,'arena_deselect',point,now):self.deselect_attempts+=1
            return True
        if s in {'arena_draw_offer','arena_draw_confirm'}:
            # One tap per dialog step; the confirm dialog animates in.
            if now-self.last_input<2:return True
            if self.tap(o,f['arena_action'],f['arena_xy'],now):
                logging.getLogger('swmanager').info('%s arena stalemate %s',w.id,
                                                    'draw offered' if s=='arena_draw_offer' else 'draw confirmed')
                fought=w.store.flag(w.id,'arena_match_fought')
                if s=='arena_draw_confirm' and fought:
                    fought['draw']=True;w.store.flag(w.id,'arena_match_fought',fought)
            return True
        if s.startswith('arena_') and f.get('arena_action'):
            sent=self.tap(o,f['arena_action'],f['arena_xy'],now,checked_frame=checked_frame)
            if sent and s=='arena_preparation':
                self.pending_start=True
            if sent and f['arena_action']=='arena_challenge':
                kind='crystal' if f.get('rival_crystal_ready') else 'amir'
                logging.getLogger('swmanager').info('%s arena rival chosen=%s point=%s',w.id,kind,f['arena_xy'])
                self.rival_scan={}
            return True
        # Loading, animations and absent optional notices require observation,
        # never a blind close/back click. Persistent unknown screens stop safely.
        if self.started_at and now-self.started_at>900:w.pause('arena_cycle_timeout')
        return True

    RIVAL_RESULT_MAX_TAPS=3

    def rival_taps_exhausted(self,o):
        """Three taps on the same rival screen that never changed it: stop safely."""
        if (getattr(self,'rival_screen_taps',None) or {}).get(o.state,0)>=self.RIVAL_RESULT_MAX_TAPS:
            self.w.pause('arena_navigation_unverified');return True
        return False

    def count_rival_tap(self,o):
        taps=dict(getattr(self,'rival_screen_taps',None) or {});taps[o.state]=taps.get(o.state,0)+1
        self.rival_screen_taps=taps

    def rival_search(self):
        """User 2026-12-15 ("라이벌 그냥버튼누르면 다음라이벌자동매칭인데 왜커서내리면서 찾고있꼬"): no scrolling search of the
        rival list and no '대전' list any more. The first ready rival on screen (a visible crystal rival first), then
        '라이벌' for every next battle. The old search (11-09 crystal scroll, 11-10 '대전' list) only with
        manager-config "arena_rival_search": true."""
        return bool(self.w.cfg.get('arena_rival_search'))

    def rival_continue_ok(self,wings):
        """'라이벌' / the popup's rival choice: draining wings that all go to rivals now (the '대전' list was
        exhausted -> Amir mode), wings left, and nothing else (request return, activity switch, World Boss,
        user pause) needs the screen."""
        w=self.w;scan=getattr(self,'match_scan',None) or {}
        activity=getattr(w,'activity',None);world_boss=getattr(w,'world_boss',None)
        return (self.phase=='drain' and type(wings) is int and wings>=1 and (bool(scan.get('amir')) or not self.rival_search())
                and not (self.request and self.request.get('returning'))
                and not (activity is not None and getattr(activity,'active',False))
                and not (world_boss is not None and getattr(world_boss,'active',False))
                and not w.store.flag(w.id,'manual_pause'))

    def rival_result(self,o,now):
        """2026-12-14 game update (user: "아레나는 이제 라이벌 버튼을누르면 이어서 진행할수있어"): after a rival battle and
        its reward the result shows '라이벌' and '그만하기'. '라이벌' opens a rival popup over the stadium (21:2x 다에,
        same rows as the old list 64 px to the left); the chosen rival is fought with the same deck, auto kept.
        '라이벌' only when rival_continue_ok; otherwise '그만하기', back to the rival list where the usual
        crystal-first / '대전' order decides."""
        w=self.w;f=o.facts
        if not self.input_ready(o,now) or self.rival_taps_exhausted(o):return True
        wings=f.get('wings')
        # The popup was just closed without a choice: do not reopen it.
        reopen=now-getattr(self,'rival_popup_closed_at',-1e9)>=60
        if self.rival_continue_ok(wings) and f.get('continue_xy') and reopen:
            if self.tap(o,'arena_rival_continue',f['continue_xy'],now):
                self.count_rival_tap(o);self.popup_scan={};self.last_popup_rows=None
                logging.getLogger('swmanager').info('%s arena rival result: next rival popup (wings %s)',w.id,wings)
            return True
        if self.tap(o,'arena_rival_stop',f['arena_xy'],now):
            self.count_rival_tap(o);self.rival_continue_at=None
            logging.getLogger('swmanager').info('%s arena rival result: stop (phase %s, wings %s, amir %s)',w.id,self.phase,wings,
                                                bool((getattr(self,'match_scan',None) or {}).get('amir')))
        return True

    def rivals_below_empty(self):
        """Rows below the fold were looked at this drain and held no ready crystal rival (cooldowns are hours long)."""
        return time.monotonic()-getattr(self,'rival_below_empty_at',-1e9)<1800

    def rival_popup(self,o,now):
        """The '라이벌' popup: a ready crystal rival first, else Amir (only in Amir mode); otherwise close (X).

        2026-12-18 옥절 10:57: the popup opens at the top (Amir + rows 2-4); six ready crystal rivals sat in rows 5-10
        and the last wing went to Amir. When no crystal rival is visible, look below once per drain (two slow steps,
        the same swipe as the rival list), then come back up to Amir. A visible crystal rival never scrolls."""
        w=self.w;f=o.facts
        if not self.input_ready(o,now) or self.rival_taps_exhausted(o):return True
        if time.monotonic()-getattr(self,'rival_scrolled_at',-1e9)<RIVAL_SETTLE_SECONDS:return True  # list still moving
        wings=f.get('wings')
        choice=f.get('crystal_xy') or f.get('plain_xy')
        if self.rival_continue_ok(wings) and not f.get('crystal_xy'):
            scan=getattr(self,'popup_scan',None) or {}
            steps=int(scan.get('down') or 0)
            if not self.rivals_below_empty():
                # Decide on a settled, repeated reading (the popup slides in; partial frames read 1-3 rows).
                rows=[(r['xy'][1]//6,r['ready'],r['crystal']) for r in f.get('rival_rows') or []]
                stable=rows==getattr(self,'last_popup_rows',None);self.last_popup_rows=rows
                settled_for=time.monotonic()-getattr(self,'rival_scrolled_at',-1e9)-RIVAL_SETTLE_SECONDS
                if 'seen' not in scan:scan={**scan,'seen':now};self.popup_scan=scan
                if settled_for<0 or (not stable and now-scan['seen']<RIVAL_STABLE_LIMIT_SECONDS):return True
                if steps<RIVAL_SCAN_STEPS:
                    if self.scroll_rivals(o,'down',now):
                        self.popup_scan={k:v for k,v in scan.items() if k!='seen'}|{'down':steps+1}
                    return True
                self.rival_below_empty_at=time.monotonic()
                logging.getLogger('swmanager').info('%s arena rival popup: no ready crystal rival below; Amir this drain',w.id)
            if not f.get('plain_xy') and not scan.get('up'):
                if self.scroll_rivals(o,'up',now):self.popup_scan={k:v for k,v in scan.items() if k!='seen'}|{'up':True}
                return True
        if self.rival_continue_ok(wings) and choice:
            if not self.tap(o,'arena_rival_popup_challenge',choice,now):return True
            self.count_rival_tap(o)
            # The game starts the battle with the previous deck: account it like our own start.
            self.pending_start=True;self.prebattle_wings=wings
            self.reward_clicked=False;self.reward_attempts=0
            self.auto_clicked=True;self.auto_attempts=0   # auto is kept; an auto-off battle is re-enabled as usual
            self.popup_scan={};self.last_popup_rows=None
            self.rival_continue_at=now;self.rival_continue_started=False
            self.save_context()
            kind='crystal' if f.get('crystal_xy') else 'amir'
            w.store.event(w.id,{'kind':'arena_rival_continue','rival':kind,'wings':wings})
            logging.getLogger('swmanager').info('%s arena rival popup chosen=%s point=%s wings=%s',w.id,kind,choice,wings)
            return True
        if self.tap(o,'arena_rival_popup_close',f['arena_xy'],now):
            self.count_rival_tap(o);self.rival_popup_closed_at=now
            logging.getLogger('swmanager').info('%s arena rival popup: close (phase %s, wings %s)',w.id,self.phase,wings)
        return True

    def rival_confirm(self,o,now):
        """'다음 라이벌과의 전투에서도 이전 전투에서 사용한 덱이 그대로 유지됩니다. 이대로 전투를 시작하시겠습니까?'
        [예]/[아니오] after the popup's rival choice (2026-12-14 21:59 옥절: unknown, paused 22:09). '예' only right after
        our own choice in the popup while it is still wanted; otherwise '아니오' and no battle is expected."""
        w=self.w;f=o.facts
        if not self.input_ready(o,now) or self.rival_taps_exhausted(o):return True
        chosen=getattr(self,'rival_continue_at',None)
        if (self.pending_start and chosen is not None and now-chosen<60 and f.get('yes_xy')
                and self.rival_continue_ok(self.prebattle_wings)):
            if self.tap(o,'arena_rival_confirm_yes',f['yes_xy'],now):
                self.count_rival_tap(o)
                logging.getLogger('swmanager').info('%s arena rival confirm: yes (wings %s)',w.id,self.prebattle_wings)
            return True
        if self.tap(o,'arena_rival_confirm_no',f['arena_xy'],now):
            self.count_rival_tap(o)
            if self.pending_start and chosen is not None:
                self.pending_start=False;self.prebattle_wings=None;self.auto_clicked=False;self.auto_attempts=0
            self.rival_continue_at=None;self.rival_popup_closed_at=now;self.save_context()
            logging.getLogger('swmanager').info('%s arena rival confirm: no (phase %s)',w.id,self.phase)
        return True

    def tick_match(self,o,now):
        """'대전' list: view each user once, fight defences of <=3, refresh when the page is done."""
        from .arena_match import MatchVision,same_user,ROW_KEY_MAX_Y
        w=self.w;s,f=o.state,o.facts;m=dict(getattr(self,'match_scan',None) or {})
        if s=='arena_refresh_wait':
            # Only the X. '즉시 갱신' costs crystals and is never a control.
            seconds=f.get('refresh_wait_seconds');read_at=f.get('refresh_read_at')
            if type(seconds) is int and 0<=seconds<=120 and type(read_at) in (int,float):
                ready=read_at+seconds+1
                m.update(refresh_after=now+max(0,ready-time.time()),refresh_ready_wall=ready,
                         refresh_source='screen',refresh_read_at=read_at,refresh_wait_seconds=seconds)
                self.match_scan=m
            elif f.get('refresh_reading_pending'):
                since=m.setdefault('refresh_read_started',now);self.match_scan=m
                if now-since<8:return True
            if self.tap(o,'arena_refresh_close',f['close_xy'],now):
                if m.get('refresh_source')!='screen' or not (type(seconds) is int and type(read_at) in (int,float)):
                    base=m.get('refreshed_at')
                    after=base+MATCH_REFRESH_COOLDOWN_SECONDS if base and base+MATCH_REFRESH_COOLDOWN_SECONDS>now else now+10
                    m.update(refresh_after=after,refresh_ready_wall=time.time()+(after-now),
                             refresh_source='cooldown' if base else 'retry')
                m.pop('refresh_read_started',None);m['refresh_pending']=False;self.match_scan=m
                LOG=logging.getLogger('swmanager')
                LOG.info('%s arena refresh timer: read=%s seconds source=%s retry_in=%.1fs',
                         w.id,seconds,m.get('refresh_source'),max(0,m['refresh_after']-now))
            return True
        if s=='arena_no_wings':
            self.tap(o,'arena_nowings_close',f['close_xy'],now);return True
        wings=f.get('wings')
        if wings is None:return True
        if self.pending_start:
            # The list is back, so the battle (won or lost) is over.
            if w.streak<2:return True
            if not self.reward_clicked and self.prebattle_wings is not None and wings>=self.prebattle_wings:return True
            w.store.event(w.id,{'kind':'arena_match_result_return','before':self.prebattle_wings,'after':wings,
                               'reward':bool(self.reward_clicked)})
            self.settle_match_opponent()
            self.pending_start=False;self.reward_clicked=False;self.auto_clicked=False
            self.auto_attempts=self.reward_attempts=0;self.save_context()
        if wings==0:
            w.store.flag(w.id,'arena_return_dragon',True)
            self.set_phase('return');return True
        rows=f.get('match_rows') or []
        signature=[r['xy'][1]//6 for r in rows]
        stable=signature==getattr(self,'last_match_rows',None);self.last_match_rows=signature
        settled_for=time.monotonic()-getattr(self,'rival_scrolled_at',-1e9)-RIVAL_SETTLE_SECONDS
        if settled_for<0 or (not stable and settled_for<RIVAL_STABLE_LIMIT_SECONDS):return True
        if m.get('refresh_pending'):
            # A new list is on screen: this is one real refresh.
            tapped=m.get('refresh_tap',now)
            m.update(checked=[],idle_scrolls=0,refresh_pending=False,last_page=None,
                     refreshes=m.get('refreshes',0)+1,refreshed_at=tapped,
                     refresh_after=tapped+MATCH_REFRESH_COOLDOWN_SECONDS,
                     refresh_ready_wall=time.time()+(tapped+MATCH_REFRESH_COOLDOWN_SECONDS-now),refresh_source='cooldown')
            logging.getLogger('swmanager').info('%s arena match list refreshed (%d/%d without a target)',
                                                w.id,m['refreshes'],MATCH_REFRESHES_BEFORE_AMIR)
        checked=m.setdefault('checked',[])
        avoid=self.avoided_match_users()
        image=normalized_rgb(w.last_image)
        for row in rows:
            if row['xy'][1]>ROW_KEY_MAX_Y:continue
            key=MatchVision.row_key(image,row['xy'][1])
            if same_user(key,checked):continue
            if same_user(key,avoid):
                checked.append(key);continue   # lost/drew against this user: never again
            self.prebattle_wings=wings
            if self.tap(o,'arena_match_view',row['xy'],now):
                m.update(pending=key,idle_scrolls=0)
                self.match_list_frame=(w.last_image,row['xy'][1])   # evidence if the defence check catches a miss
            self.match_scan=m;return True
        page=[[round(v) for v in MatchVision.row_key(image,r['xy'][1]).nonzero()[1][:12]] for r in rows]
        bottom=m.get('idle_scrolls',0)>0 and page==m.get('last_page')
        m['last_page']=page
        if m.get('idle_scrolls',0)<MATCH_SCROLL_STEPS and not bottom:
            # 2026-11-10: three scrolls were spent even at the end of the list.
            # A scroll that shows exactly the same rows means the bottom.
            if self.scroll_rivals(o,'down',now):m['idle_scrolls']=m.get('idle_scrolls',0)+1
            self.match_scan=m;return True
        if m.get('refreshes',0)>=MATCH_REFRESHES_BEFORE_AMIR:
            # This list (the Nth refreshed one) was scrolled to the bottom and
            # held no defence of three or fewer: spend the rest on Amir.
            if self.tap(o,'arena_rivals_tab',RIVALS_TAB_XY,now):
                m['amir']=True;m.pop('pending',None);self.rival_scan={};self.last_rival_rows=None
                self.rival_scrolled_at=time.monotonic()
                w.store.event(w.id,{'kind':'arena_match_to_amir','refreshes':m['refreshes'],'wings':wings})
                logging.getLogger('swmanager').info('%s arena match: %d refreshes without a target; wings go to Amir',
                                                    w.id,m['refreshes'])
            self.match_scan=m;return True
        if now<m.get('refresh_after',0):
            self.match_scan=m;return True
        if self.tap(o,'arena_match_refresh',f['refresh_xy'],now):
            m['refresh_pending']=True;m['refresh_tap']=now;self.rival_scrolled_at=time.monotonic();self.last_match_rows=None
        self.match_scan=m;return True

    MATCH_AVOID_SECONDS=24*3600

    def avoided_match_users(self):
        """Row keys of '대전' users we lost or drew against (persisted, 24 h)."""
        from .arena_match import decode_key
        cutoff=time.time()-self.MATCH_AVOID_SECONDS
        keys=[]
        for item in self.w.store.flag(self.w.id,'arena_match_avoid') or []:
            if item.get('at',0)>=cutoff:
                try:keys.append(decode_key(item['key']))
                except Exception:continue
        return keys

    def avoided_match_defences(self):
        """Defence fingerprints of '대전' users we lost or drew against (24 h, 2026-11-30)."""
        from .arena_match import decode_defence
        cutoff=time.time()-self.MATCH_AVOID_SECONDS
        keys=[]
        for item in self.w.store.flag(self.w.id,'arena_match_avoid') or []:
            if item.get('at',0)>=cutoff and item.get('defence'):
                try:keys.append(decode_defence(item['defence']))
                except Exception:continue
        return keys

    def settle_match_opponent(self):
        """User rule 2026-11-11: a defeat or draw puts that user on the avoid list."""
        w=self.w;fought=w.store.flag(w.id,'arena_match_fought')
        if not fought:return
        w.store.flag(w.id,'arena_match_fought',{})
        result=('draw' if fought.get('draw') else 'defeat' if fought.get('defeat')
                else 'victory' if self.reward_clicked else 'defeat')
        if result=='victory':return
        cutoff=time.time()-self.MATCH_AVOID_SECONDS
        avoid=[i for i in (w.store.flag(w.id,'arena_match_avoid') or []) if i.get('at',0)>=cutoff]
        item={'key':fought['key'],'at':time.time(),'result':result}
        if fought.get('defence'):item['defence']=fought['defence']
        avoid.append(item)
        w.store.flag(w.id,'arena_match_avoid',avoid[-100:])
        logging.getLogger('swmanager').info('%s arena match %s; user will not be attacked again (avoid=%d)',
                                            w.id,result,len(avoid[-100:]))

    MATCH_AVOID_EVIDENCE_MAX=60

    def tick_match_preparation(self,o,now):
        """Opponent info: fight only a defence of three or fewer; a viewed user is never opened again.

        2026-11-30: the list row key missed the same user after a scroll and account1 drew
        twice and lost once against one defence. The defence portraits on this screen are
        the last check before a wing is spent: a defence we drew or lost to is cancelled.
        """
        from .arena_match import defence_key,same_defence,encode_defence,encode_key
        w=self.w;f=o.facts;m=dict(self.match_scan);count=f.get('defenders')
        if type(count) is not int:return True
        fight=1<=count<=MATCH_MAX_DEFENDERS
        defence=None;repeat=False
        if fight:
            try:
                defence=defence_key(normalized_rgb(w.last_image),w.rec.arena.match.spec['slots'])
            except Exception:
                logging.getLogger('swmanager').exception('%s arena defence key failed',w.id)
            if defence is not None:
                # Portraits slide in: decide only on two consecutive equal frames.
                previous=getattr(self,'prep_defence',None);self.prep_defence=defence
                if previous is None or not same_defence(defence,[previous],limit=6.0):return True
                repeat=same_defence(defence,self.avoided_match_defences())
                if repeat:fight=False
        point=f['arena_xy'] if fight else w.rec.arena.match.spec['cancel_xy']
        if self.tap(o,'arena_start' if fight else 'arena_match_skip',point,now):
            self.prep_defence=None
            key=m.pop('pending',None)
            if key is not None:m.setdefault('checked',[]).append(key)
            self.match_scan=m
            if repeat:self.remember_repeat_defence(key,defence,count)
            if fight:
                m['refreshes']=0   # 'consecutive' refreshes without a target
                self.match_scan=m
                self.pending_start=True;self.save_context()
                if key is not None:
                    fought={'key':encode_key(key),'at':time.time(),'draw':False}
                    if defence is not None:fought['defence']=encode_defence(defence)
                    w.store.flag(w.id,'arena_match_fought',fought)
            logging.getLogger('swmanager').info('%s arena match defenders=%s %s',w.id,count,
                                                'fight' if fight else 'skip (same defence as a draw/defeat)' if repeat else 'skip')
        return True

    def remember_repeat_defence(self,key,defence,count):
        """The list let a drawn/lost user through: add this row key too, keep evidence."""
        from .arena_match import encode_key,encode_defence,same_defence,decode_defence
        w=self.w;cutoff=time.time()-self.MATCH_AVOID_SECONDS
        avoid=[i for i in (w.store.flag(w.id,'arena_match_avoid') or []) if i.get('at',0)>=cutoff]
        origin=None
        for item in avoid:
            try:
                if item.get('defence') and same_defence(defence,[decode_defence(item['defence'])]):origin=item
            except Exception:continue
        if key is not None and origin is not None:
            # Same 24 h window as the original result; only the row key is new.
            avoid.append({'key':encode_key(key),'at':origin.get('at',time.time()),'result':origin.get('result'),
                          'defence':origin['defence'],'alias':True})
            w.store.flag(w.id,'arena_match_avoid',avoid[-100:])
        w.store.event(w.id,{'kind':'arena_match_repeat_defence_skipped','defenders':count,
                            'result':origin.get('result') if origin else None})
        logging.getLogger('swmanager').warning('%s arena match: list showed a user we %s against; '
                                               'defence matched on the preparation screen, cancelled (no wing)',
                                               w.id,origin.get('result') if origin else 'drew/lost')
        try:
            folder=Path(w.cfg['data_dir'])/'arena-match-avoid';folder.mkdir(parents=True,exist_ok=True)
            files=sorted(folder.glob('*.png'))
            for old in files[:max(0,len(files)-self.MATCH_AVOID_EVIDENCE_MAX+2)]:old.unlink(missing_ok=True)
            stamp=time.strftime('%m%d-%H%M%S')
            normalized_rgb(w.last_image).save(folder/f'{w.id}-{stamp}-prep.png')
            frame=getattr(self,'match_list_frame',None)
            if frame and frame[0] is not None:
                normalized_rgb(frame[0]).save(folder/f'{w.id}-{stamp}-list-y{frame[1]}.png')
        except Exception:
            logging.getLogger('swmanager').exception('%s arena repeat-defence evidence failed',w.id)

    def scroll_rivals(self,o,direction,now):
        """One verified touch fling inside the rival list ('down' reveals rivals 6-9)."""
        w=self.w
        if (w.cfg['mode']!='live' or w.streak<2 or not self.input_ready(o,now)
                or not callable(getattr(w.device,'drag',None))):return False
        recent=getattr(self,'recent_exit_taps',{})
        if time.monotonic()-recent.get('scroll_rivals_'+direction,-1e9)<EXIT_TAP_REPEAT_SECONDS:return False
        if w.operation or w.store.unresolved(w.id) or w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():return False
        image=w.device.capture();fresh=w.rec.recognize(image)
        if fresh.state!=o.state or fresh.facts.get('arena_layout',fresh.state) not in {'arena_rivals','arena_match','arena_rival_popup'}:return False
        if direction=='down':
            top,bottom=450,450-RIVAL_STEP_ROWS*81   # slow: moves exactly 3 rows, no fling
        else:
            top,bottom=180,450                       # fast fling back to Amir at the top
        start=(round(550*image.width/1000),round(top*image.height/562))
        end=(round(550*image.width/1000),round(bottom*image.height/562))
        if direction=='down':w.device.drag(start,end,duration_ms=RIVAL_STEP_SWIPE_MS)
        else:w.device.drag(start,end)
        self.rival_scrolled_at=time.monotonic();self.last_rival_rows=None;self.last_popup_rows=None
        self.last_input=now;w.streak=0;w.last_action='scroll_rivals_'+direction;self.last_input_screen=(o.state,o.facts.get('arena_layout'))
        self.recent_exit_taps={**recent,'scroll_rivals_'+direction:time.monotonic()}
        w.history.append((time.time(),'scroll_rivals_'+direction))
        logging.getLogger('swmanager').info('%s action=scroll_rivals_%s arena_phase=%s',w.id,direction,self.phase)
        if hasattr(w.device,'park_pointer'):w.device.park_pointer()
        return True

    # User 2026-11-13: the count of REAL match-list refreshes (3 -> Amir) is kept
    # until the Arena is left (drain finished -> 'return'), also across a
    # dungeon settlement in between and a manager restart. Persisted with its
    # time; a count unused for REFRESH_KEEP_SECONDS belongs to an old session.
    REFRESH_KEEP=('refreshes','amir','refresh_ready_wall','refresh_source','refresh_read_at','refresh_wait_seconds')
    REFRESH_KEEP_SECONDS=1800

    @property
    def match_scan(self):
        scan=self.__dict__.get('_match_scan')
        if scan is None:
            saved=self.w.store.flag(self.w.id,'arena_refresh_count') or {}
            scan={k:saved[k] for k in self.REFRESH_KEEP if k in saved} if time.time()-saved.get('at',0)<self.REFRESH_KEEP_SECONDS else {}
            if scan.get('refresh_ready_wall'):
                scan['refresh_after']=time.monotonic()+max(0,scan['refresh_ready_wall']-time.time())
            self.__dict__['_match_scan']=scan
        return scan

    @match_scan.setter
    def match_scan(self,value):
        value=dict(value or {})
        if value.get('refresh_ready_wall') and 'refresh_after' not in value:
            value['refresh_after']=time.monotonic()+max(0,value['refresh_ready_wall']-time.time())
        self.__dict__['_match_scan']=value
        kept={k:value[k] for k in self.REFRESH_KEEP if k in value}
        saved=self.w.store.flag(self.w.id,'arena_refresh_count') or {}
        if kept!={k:saved[k] for k in self.REFRESH_KEEP if k in saved} or (kept and time.time()-saved.get('at',0)>60):
            self.w.store.flag(self.w.id,'arena_refresh_count',{**kept,'at':time.time()} if kept else False)

    def set_phase(self,phase):
        if phase!=self.phase:
            self.rival_scan={};self.popup_scan={};self.rival_below_empty_at=-1e9
            ended=phase=='return' or (not phase and self.phase=='return')
            self.match_scan={} if ended else {k:v for k,v in self.match_scan.items() if k in self.REFRESH_KEEP}
        if not phase or not self.phase:self.started_at=0;self.deselect_attempts=0
        self.phase=phase;self.w.store.flag(self.w.id,'arena_cycle',phase)
        self.save_context()

    def should_drain(self,wings):
        # Automatically start at five or more; an explicit drain request may
        # start below five. An active drain continues separately down to zero.
        return type(wings) is int and wings>0 and (wings>=5 or self.request is not None)

    def schedule_probe(self,now):
        self.next_probe=now+600
        self.w.store.flag(self.w.id,'arena_next_probe',time.time()+600)

    START_STATES={'running','finished','sold','dungeon_home','dungeon_promotion','dimension_running'}
    DEFER_SECONDS=600

    def start_request(self,command_id,callback,observation=None,defer=False):
        w=self.w
        if self.request or self.phase:raise ValueError('이미 날개 확인·소모 작업을 진행 중입니다')
        if self.deferred and self.deferred['id']!=command_id:raise ValueError('이미 아레나 시작을 기다리는 요청이 있습니다')
        # 2026-11-21 21:39: screen-verification pauses (no transaction of ours) no longer
        # refuse an explicit request; it still starts only on a verified village/dungeon
        # frame (or waits). Sale/purchase pauses keep refusing.
        recoverable={'Insufficient crystals','unknown_screen_persisted','transition_timeout','loading_timeout',
                     'dungeon_selection_required','remote_command_timeout','exploration_screen_unverified',
                     'mailbox_unverified'}
        if w.store.flag(w.id,'manual_pause') or (w.paused.is_set() and w.reason not in recoverable):
            raise ValueError('계정이 일시정지 중입니다. 재개 후 날개소모를 요청해 주세요.')
        if w.store.unresolved(w.id) and hasattr(w,'retire_stale_sale_on_request'):w.retire_stale_sale_on_request()
        if defer and w.operation and not w.remote_ticket:
            # A sale being confirmed settles in seconds; the request waits for it.
            return self.defer(command_id,callback,'판매 확인 중')
        if w.operation or w.remote_ticket or w.store.unresolved(w.id) or w.store.flag(w.id,'dungeon_change_pending'):
            raise ValueError('현재 작업 결과 확인 후 날개소모를 요청해 주세요.')
        if observation is None:
            image=w.device.observe() if hasattr(w.device,'observe') else w.device.capture()
            o=w.rec.recognize(image)
        else:o=observation
        if o.state not in self.START_STATES:
            if defer:
                # 2026-11-19 21:50 account1: the all-accounts Arena request came
                # while a World Boss RESULT screen (unknown) had paused it; the
                # request failed at once and 42 s later the village was back.
                # Remote requests now wait for a village/dungeon frame instead.
                return self.defer(command_id,callback,o.state)
            raise ValueError('날개소모를 시작할 게임 화면 확인이 필요합니다')
        self.deferred=None
        if self.pending_start:
            self.pending_start=self.auto_clicked=self.reward_clicked=False
            self.prebattle_wings=None
            self.save_context()
        if w.paused.is_set():w.resume()
        # User 2026-11-12: the button leaves the running dungeon in the
        # background, spends the wings, then continues that same dungeon. With
        # no dungeon running it only does Arena and returns to the village.
        running=(o.state in {'running','finished','sold'}
                 or (o.state=='dungeon_home' and bool(o.facts.get('battle_button'))))
        resume=(o.facts.get('dungeon') or w.store.flag(w.id,'dungeon')) if running else None
        if o.state=='dimension_running' or (getattr(w,'dimension_cycle',None) and w.dimension_cycle.active):
            resume='dimension'    # 2026-11-13: Inferas keeps running; reopened afterwards
        self.request={'id':command_id,'callback':callback,'expires':time.monotonic()+1200,'resume':resume}
        w.expected=None

    def defer(self,command_id,callback,why):
        self.deferred={'id':command_id,'callback':callback,'until':time.monotonic()+self.DEFER_SECONDS}
        logging.getLogger('swmanager').info('%s arena request waits for a village/dungeon frame (%s)',self.w.id,why)

    def cancel_deferred(self,detail):
        ticket,self.deferred=self.deferred,None
        if ticket:ticket['callback'](ticket['id'],'failed',self.w.name+': '+detail)

    def poll_deferred(self,o=None):
        """Start a waiting remote request on a stable village/dungeon frame."""
        w=self.w;ticket=self.deferred
        if not ticket:return False
        if time.monotonic()>ticket['until']:
            self.cancel_deferred('10분 동안 아레나를 시작할 화면(마을·던전)이 확인되지 않아 요청을 종료했습니다')
            return False
        if (o is None or o.state not in self.START_STATES or w.streak<2 or w.paused.is_set()
                or self.request or self.phase or w.operation or w.store.unresolved(w.id)):
            return False
        try:self.start_request(ticket['id'],ticket['callback'],observation=o)
        except ValueError as exc:
            self.cancel_deferred(str(exc));return False
        logging.getLogger('swmanager').info('%s waiting arena request started on %s',w.id,o.state)
        return True

    def finish_request(self,status,detail):
        ticket,self.request=self.request,None
        if ticket:ticket['callback'](ticket['id'],status,self.w.name+': '+detail)

    def save_context(self):
        self.w.store.flag(self.w.id,'arena_context',
                          {key:getattr(self,key) for key in ('pending_start','prebattle_wings','auto_clicked','reward_clicked','auto_attempts','reward_attempts')})

    def on_resume(self):
        # An explicit resume starts a new observation budget, not a new battle.
        self.started_at=0
        self.auto_attempts=self.reward_attempts=0
        self.deselect_attempts=0
        self.save_context()

    def return_dragon(self,now):
        w=self.w
        if not w.store.flag(w.id,'arena_return_dragon'):return
        target=w.store.flag(w.id,'dungeon')
        if self.request:
            # User 2026-11-12: the explicit Arena button no longer switches to
            # Dragon. The dungeon left running in the background (or none)
            # simply continues; the normal dungeon handling reopens it.
            w.store.flag(w.id,'arena_return_dragon',False)
            return
        if target in SUPPORTED_DUNGEONS:
            # Automatic wing checks resume the selected background battle.
            # An explicit Arena command retains its advertised Dragon return.
            w.store.flag(w.id,'arena_return_dragon',False)
            return
        # Reuse the audited sale and verified Hard-30 navigation when the
        # background dungeon was another target (or its target is unknown).
        w.rec.validate_live(w.account.get('sale_conditions_confirmed'),False)
        from .dungeons import home_dungeon
        w.remote_ticket={'id':'arena-return-'+w.id,'action':'dungeon:'+home_dungeon(w),
                         'callback':lambda *args:None,'phase':'requested','expires':now+300}
        w.expected=None

    def cancel_held_dungeon_change(self):
        """Retire the idle navigation marker together with its held ticket."""
        w=self.w;ticket=w.remote_ticket or {};action=ticket.get('action','')
        if action.startswith('dungeon:') and w.store.flag(w.id,'dungeon_change_pending')==action.split(':',1)[1]:
            w.store.flag(w.id,'dungeon',action.split(':',1)[1])
            w.store.flag(w.id,'dungeon_change_pending',False)
        w.finish_remote('cancelled',w.name+': 번개 회복 대기 · 던전 이동 종료 · 아레나 관리 유지')
        w.expected=None

    def read_arena_medals(self,o,now):
        """User 2026-11-13: record Arena medals (lobby counter, bottom left) per
        account, read off the decision path at most once a minute."""
        w=self.w
        if w.last_image is None or getattr(self,'_arena_read_busy',False):return
        medal_due=o.state=='arena_lobby' and now-getattr(self,'medal_read_at',-1e9)>=60
        tier_due=o.state in {'arena_lobby','arena_rivals','arena_match'} and now-getattr(self,'tier_read_at',-1e9)>=60
        if not medal_due and not tier_due:return
        if medal_due:self.medal_read_at=now
        if tier_due:self.tier_read_at=now
        image=w.last_image.copy();observed_at=time.time();self._arena_read_busy=True
        def work():
            try:
                if tier_due:
                    from .arena_tier import read_lobby,record
                    points,rank=read_lobby(image)
                    if type(points) is int and type(rank) is int:
                        info=record(w.store,w.id,points,rank,observed_at=observed_at)
                        logging.getLogger('swmanager').info('%s arena tier %s %s (points %s, rank %s)',w.id,
                                                            info.get('tier'),info.get('stars'),points,rank)
                if medal_due:
                    from .honor import HonorLedger
                    from .battle_log import shared
                    value=HonorLedger.ocr([HonorLedger.crop_image(image)])[0]
                    if type(value) is int and 0<=value<=1_000_000:shared(w.cfg['data_dir']).arena_medal(w.id,value)
            except Exception:logging.getLogger('swmanager').exception('%s arena medal read failed',w.id)
            finally:self._arena_read_busy=False
        import threading
        threading.Thread(target=work,daemon=True,name='arena-medals').start()

    BADGE_SCREENS=frozenset({'arena_lobby','arena_rivals','arena_match'})

    def open_completed_badge(self,o,s,now):
        """User 2026-11-13: a finished repeat battle shows a glowing icon at the
        left edge of the Arena screens. Press it between battles, settle the
        dungeon, then continue the Arena (see the running/finished branch)."""
        w=self.w
        if self.phase not in {'probe','drain'} or s not in self.BADGE_SCREENS:return False
        if self.pending_start or w.operation or w.store.unresolved(w.id) or w.remote_ticket:return False
        # 2026-11-21 19:52 account3: with paired frame confirmation the lobby tap to the
        # rival list goes on the first frame, while this check waited for two -> the list
        # was closed for the icon and reopened over and over. Same gate as tap().
        paired=w.cfg.get('paired_frame_confirmation',False) and w.cfg.get('stable_frames')==2
        if w.last_image is None or now-getattr(self,'badge_tap_at',-1e9)<20 or (w.streak<2 and not paired):return False
        from .completion_badge import center
        point=center(normalized_rgb(w.last_image))
        if not point:return False
        if s in {'arena_rivals','arena_match'}:
            # 2026-11-13 12:27 account1: the icon was pressed under the open
            # rival/match list and the modal swallowed the tap. Close it first;
            # the icon is pressed on the bare Arena lobby.
            if now-getattr(self,'badge_close_at',-1e9)>=3 and self.tap(o,'arena_close_rivals',[880,86],now):
                self.badge_close_at=now
                logging.getLogger('swmanager').info('%s arena: closing the %s list to press the completed repeat icon',w.id,s)
            return True
        if self.tap(o,'arena_open_completed_dungeon',point,now):
            self.badge_tap_at=now
            logging.getLogger('swmanager').info('%s arena: completed repeat icon pressed (%s); settling it first',w.id,s)
        return True

    def unrecognized_auto_off(self,w):
        vision=getattr(w.rec,'arena',None)
        if vision is None or w.last_image is None or not hasattr(vision,'battle_auto_off'):return None
        return vision.battle_auto_off(w.last_image)

    def focus_enemy(self,o,now):
        """User 2026-11-11: in a '대전' fight (3 or fewer defenders) auto battle
        spreads attacks. Tap the weakest enemy once so everyone focuses it, and
        again on the next weakest after a kill (at most 4 taps per battle)."""
        w=self.w;fought=w.store.flag(w.id,'arena_match_fought') or {}
        if not fought.get('key') or w.last_image is None:return
        focus=getattr(self,'focus',None) or {}
        if focus.get('battle')!=fought.get('at'):focus={'battle':fought.get('at'),'count':None,'taps':0}
        self.focus=focus
        if focus['taps']>=4 or now-self.last_input<3:return
        bars=enemy_hp_bars(normalized_rgb(w.last_image))
        # The same enemy bar count on two consecutive frames (also on frames the
        # battle HUD was not recognized) before any tap.
        previous,focus['seen']=focus.get('seen'),len(bars)
        if not bars or previous!=len(bars):return
        if focus['count'] is not None and len(bars)>=focus['count']:return
        target=min(bars,key=lambda bar:bar['w'])
        if self.tap(o,'arena_focus_target',[target['x']+18,target['y']+65],now):
            focus.update(count=len(bars),taps=focus['taps']+1)
            try:   # evidence for checking 1/2/3-defender formations later
                folder=Path(w.cfg['data_dir'])/'arena-focus';folder.mkdir(exist_ok=True)
                w.last_image.save(folder/f"{w.id}-{time.strftime('%m%d-%H%M%S')}-{len(bars)}e-{target['x']}x{target['y']}.png")
            except Exception:
                pass
            logging.getLogger('swmanager').info('%s arena focus target: weakest of %d enemies (hp bar %d px)',
                                                w.id,len(bars),target['w'])

    def facility_fresh(self,o,image):
        """Targeted fresh proof for the village battle-facility tap, or None.

        2026-12-04 21:05 옥절: the exploration 10-minute check ('select_battle_facility') recognized the whole
        village frame (2.4~4 s) before tapping and the Windows input refused it every time
        ('windows_frame_expired', frame older than 3 s). Same proof as Worker.act's idle/repeat navigation:
        no promotion popup, the home basic menu, and the same facility marker within 3 (idle) / 8 px.
        Starts, purchases and sales keep full recognition."""
        w=self.w;f=o.facts;before=f.get('facility_button')
        if not before or w.rec.navigation.facts(image,promotion_only=True):return None
        route=w.rec.arena.facts(image,navigation_only=True)
        if route.get('state')!='arena_home_basic':return None
        normalized=framecache_normalized(image)
        idle=bool(f.get('idle_facility_verified'));kind=None
        if not idle:
            for k,flag in (('repeat','dungeon_complete'),('exploration','exploration_complete')):
                c=f.get(flag+'_xy')
                if (f.get(flag) is True and isinstance(c,(list,tuple)) and len(c)==2
                        and max(abs(a-b) for a,b in zip(c,before))<=3):
                    kind=k;break
        if idle:point=w.rec.arena.locate_idle_facility(normalized,near=before)
        elif kind:point=w.rec.arena.locate_complete(normalized,near=before,kind=kind)
        else:point=w.rec.arena.locate_facility(normalized,near=before)
        moved=max(abs(a-b) for a,b in zip(point,before)) if point else None
        if (moved is None or moved>(3 if idle else 8)) and not kind:
            # 2026-12-09 19:43 훈익: the portal came from the navigation body templates
            # (no arena marker there); prove it with the same templates.
            body=w.rec.navigation.locate_facility_body(normalized,before)
            if (isinstance(body,(list,tuple)) and len(body)==2
                    and max(abs(a-b) for a,b in zip(body,before))<=8):
                point,moved=body,max(abs(a-b) for a,b in zip(body,before))
                idle=False
        if moved is None or moved>(3 if idle else 8):
            logging.getLogger('swmanager').info('%s facility fresh rejected (tap) before=%s point=%s',w.id,before,point)
            return None
        from .vision import Observation
        return Observation(o.state,dict(f,facility_button=list(point)),{'facility_fresh':True})

    def input_ready(self,o,now):
        """0.5 s after a tap once the screen has changed (design 41 12-10), 1.5 s while it has not."""
        same=(o.state,o.facts.get('arena_layout'))==getattr(self,'last_input_screen',None)
        return now-self.last_input>=(INPUT_SPACING_SAME_SCREEN if same else INPUT_SPACING_NEW_SCREEN)

    def tap(self,o,name,xy,now,*,checked_frame=None):
        w=self.w
        paired=w.cfg.get('paired_frame_confirmation',False) and w.cfg['stable_frames']==2
        if w.cfg['mode']!='live' or not self.input_ready(o,now) or (w.streak<2 and not paired):return False
        # 2026-11-11 18:55: right after a restart, slow transitions showed the
        # old screen again and the same button was sent twice (account1 claim
        # opened a grindstone info; account3 match view opened a monster info).
        last=getattr(self,'last_tap',None)
        if (name in SAME_TAP_GUARDED and last and last[0]==name and list(last[1])==list(xy)
                and time.monotonic()-last[2]<SAME_TAP_REPEAT_SECONDS):
            return False
        # Back/close buttons share corners with village buttons (Shop, Edit).
        # A lingering transition frame must never re-send them, whatever clock
        # the caller's 'now' came from (2026-11-09: second Back opened Shop).
        recent=getattr(self,'recent_exit_taps',{})
        if name in EXIT_TAPS and time.monotonic()-recent.get(name,-1e9)<EXIT_TAP_REPEAT_SECONDS:return False
        fresh_image=w.device.capture() if checked_frame is None else checked_frame[0]
        quick=(name=='arena_world' and o.state=='dungeon_home' and o.facts.get('menu')=='basic'
               and o.facts.get('arena_action')=='arena_world' and hasattr(w.rec,'arena') and hasattr(w.rec,'navigation'))
        explore_quick=(name in {'select_exploration_facility','open_exploration'}
                       and o.state=='dungeon_home' and hasattr(w.rec,'arena') and hasattr(w.rec,'navigation'))
        facility_quick=(name=='select_battle_facility' and o.state=='dungeon_home' and o.facts.get('menu')=='basic'
                        and bool(o.facts.get('facility_button')) and list(xy)==list(o.facts['facility_button'])
                        and hasattr(w.rec,'arena') and hasattr(w.rec,'navigation'))
        if facility_quick:
            fresh=self.facility_fresh(o,fresh_image)
            if fresh is None:return False
        elif explore_quick:
            if w.rec.navigation.facts(fresh_image,promotion_only=True):return False
            route=w.rec.arena.facts(fresh_image,navigation_only=True)
            if name=='select_exploration_facility':
                prior=o.facts.get('exploration_complete_xy')
                if not prior and not o.facts.get('dungeon_complete'):prior=o.facts.get('facility_button')
                if (not o.facts.get('exploration_complete') or not prior or list(xy)!=prior
                        or route.get('state')!='arena_home_basic'):return False
                normalized=framecache_normalized(fresh_image)
                point=w.rec.arena.locate_complete(normalized,near=prior,kind='exploration')
                if not point:return False
            elif o.facts.get('menu')!='repeat' or list(xy)!=[562,514]:return False
            elif not route.get('state','').startswith('arena_home_repeat'):
                # 2026-12-06 11:38 희옥: the open repeat menu's Arena anchors (bottom icons) missed while the
                # '탐색전투' icon glowed COMPLETE; the full recognition still read menu=repeat through the
                # navigation rules, so 'open_exploration' was refused silently for minutes. Accept the
                # same navigation proof on the fresh frame (village + repeat menu, no promotion).
                nav=w.rec.navigation.facts(fresh_image)
                if nav.get('state')!='dungeon_home' or nav.get('menu')!='repeat':return False
            fresh=o
        elif quick:
            # This action only opens the world map. Recheck its home/menu
            # anchors, not world-space facilities, counters or asynchronous OCR.
            # Battle starts and all financial actions retain full recognition.
            if w.rec.navigation.facts(fresh_image,promotion_only=True):return False
            route=w.rec.arena.facts(fresh_image,navigation_only=True)
            if (route.get('state')!='arena_home_basic' or route.get('arena_action')!='arena_world'
                    or route.get('arena_xy')!=o.facts.get('arena_xy') or list(xy)!=route.get('arena_xy')):return False
            from .vision import Observation
            fresh=Observation('dungeon_home',{'menu':'basic','arena_action':'arena_world','arena_xy':route['arena_xy']},
                              {'home_route_verified':True})
        else:fresh=w.rec.recognize(fresh_image) if checked_frame is None else checked_frame[1]
        same=(fresh.state,fresh.facts)==(o.state,o.facts)
        if quick or explore_quick or facility_quick:same=True
        if name=='dimension_choose_region' and o.state==fresh.state=='dimension_regions':
            a=o.facts.get('regions',{});b=fresh.facts.get('regions',{})
            same=bool(a and a.keys()==b.keys() and all(max(abs(x-y) for x,y in zip(a[k],b[k]))<=6 for k in a))
        if name.startswith('tower_') and fresh.state==o.state:
            before=dict(o.facts);after=dict(fresh.facts)
            before.pop('repeat_complete_xy',None);after.pop('repeat_complete_xy',None)
            if name in {'tower_open_chest','tower_collect_result','tower_open_completed_dungeon'}:
                # The same reward can alternate between its common and
                # energy-shortage anchors. These annotations cannot change the
                # identity of the chest/title or authorize any purchase.
                for key in ('result_verified','energy_shortage'):
                    before.pop(key,None);after.pop(key,None)
            same=before==after
            if name=='tower_open_completed_dungeon':
                point=fresh.facts.get('repeat_complete_xy');prior=o.facts.get('repeat_complete_xy')
                same=same and bool(point and prior and max(abs(a-b) for a,b in zip(point,prior))<=2)
        if name=='arena_deselect' and fresh.state==o.state=='dungeon_home':
            same=bool(o.facts.get('deselect_xy') and fresh.facts.get('deselect_xy')==o.facts['deselect_xy'])
        if not same and name=='arena_peek' and fresh.state==o.state and o.state in {'running','finished','sold'} and list(xy)==[934,81]:
            # Folding only: refreshed resource/Amelia annotations cannot change
            # which independently recognized supported battle owns this X.
            target=o.facts.get('dungeon');difficulty=o.facts.get('difficulty')
            same=(target in SUPPORTED_DUNGEONS and difficulty==('5' if target=='raid' else 'hard')
                  and o.facts.get('battle_supported') is True and fresh.facts.get('battle_supported') is True
                  and (fresh.facts.get('dungeon'),fresh.facts.get('difficulty'))==(target,difficulty))
        if not same:return False
        if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():return False
        point=[round(v*fresh_image.size[i]/SIZE[i]) for i,v in enumerate(xy)]
        previous=(self.pending_start,self.auto_clicked,self.reward_clicked)
        if name=='arena_start':self.pending_start=True
        if name=='arena_auto':self.auto_clicked=True
        if name=='arena_reward':self.reward_clicked=True
        self.save_context()  # An interrupted battle start is never blindly resent.
        try:
            w.device.tap(point)
        except Exception as exc:
            from .engine import WindowsInputError
            if isinstance(exc,WindowsInputError) and str(exc) in {
                    'windows_user_active','windows_focus_changed','windows_geometry_changed',
                    'windows_window_obscured','windows_frame_expired','windows_fresh_capture_required',
                    'windows_emergency_stop'}:
                # These checks reject before mouse DOWN. Uncertain input keeps
                # its durable intent and cannot issue another battle start.
                self.pending_start,self.auto_clicked,self.reward_clicked=previous
                self.save_context()
            raise
        if name=='close_repeat_world':
            w.repeat_closed_at=time.monotonic()   # engine skips the fading result window
            if hasattr(w.device,'park_pointer'):w.device.park_pointer()
        w.last_image=fresh_image;w.last_action=name
        w.history.append((time.time(),name));w.streak=0;self.last_input=now
        self.last_input_screen=(o.state,o.facts.get('arena_layout'))
        self.last_tap=(name,list(xy),time.monotonic())
        if self.request and name in ARENA_PROGRESS_TAPS:
            self.request['expires']=max(self.request['expires'],time.monotonic()+1200)
        if self.started_at and name in ARENA_PROGRESS_TAPS:
            # 2026-11-11: the 900 s guard measured the whole '대전' drain (refresh
            # waits of 2 min, several battles) and paused account2 mid-battle.
            # It now means 15 min without a battle or list refresh.
            self.started_at=now
        if name in EXIT_TAPS:
            self.recent_exit_taps={**getattr(self,'recent_exit_taps',{}),name:time.monotonic()}
        import logging
        logging.getLogger('swmanager').info('%s action=%s arena_phase=%s',w.id,name,self.phase)
        return True
