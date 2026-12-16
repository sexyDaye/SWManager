"""Account-bound screen adapter for the common local RTA controller.

No mouse input or network is performed here. Draft captions use the existing
asynchronous local OCR cache; the combat path uses only preloaded local pixels.
Unrecognized images return verified=False and never invent a click target.
"""
import hashlib
import json
import logging
import math
import time
import uuid
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
from .world_arena_screen import SkillPanel,ArrowTargets,normalized,HP_BAR_FULL_PIXELS,combat_timer


OWN=((110,152,195,238),(211,105,296,190),(313,105,398,190),
     (211,202,296,287),(313,202,398,287))
OPP=((805,152,890,238),(604,105,689,190),(705,105,790,190),
     (604,202,689,287),(705,202,790,287))
OWN_ALTERNATE=((124,105,209,190),(226,105,311,190),(328,152,413,238),
               (124,202,209,287),(226,202,311,287))
OPP_ALTERNATE=((591,152,676,238),(694,105,779,190),(796,105,881,190),
               (694,202,779,287),(796,202,881,287))


class WorldScreenAdapter:
    capabilities=frozenset({'stage_ids','roster_ids','actor_ids','skill_readiness',
        'target_masks','controls','selection_ack','action_ack','latest_frame'})

    def target_status(self,image,targets):
        return targets

    TURN_HP_RADIUS=60   # px (full frame); enemies stand far further apart

    def turn_min_hp(self,targets,key):
        """2026-11-20 user report (both '딸피 안 죽이고 다른 거 침'): one frame read a 6%
        enemy as 34% and the kill order picked a 26% enemy. Nothing heals an enemy
        between frames of our own turn, so each enemy (matched by its target point)
        keeps the lowest HP read during this turn. Same rule for every mode."""
        memo=getattr(self,'_turn_hp',None)
        if not memo or memo[0]!=key:memo=self._turn_hp=(key,[])
        seen=memo[1]
        for unit in targets:
            hp=unit.get('hp');pt=unit.get('point')
            if (unit.get('side')!='enemy' or not isinstance(hp,(int,float)) or not math.isfinite(hp)
                    or not isinstance(pt,(list,tuple)) or len(pt)!=2):continue
            near=[r for r in seen if abs(r[0]-pt[0])<=self.TURN_HP_RADIUS and abs(r[1]-pt[1])<=self.TURN_HP_RADIUS]
            if len(near)==1:
                record=near[0]
                if hp<record[2]:record[2]=hp
                elif hp>record[2]:unit['hp']=record[2]
            elif not near:seen.append([pt[0],pt[1],hp])
        return targets

    def track_enemy_targets(self,targets,match):
        """Attach anonymous identities without reusing any input coordinates."""
        scope=(self.account,match)
        if scope!=getattr(self,'enemy_tracking_scope',None):
            self.enemy_tracking_scope=scope
            self.enemy_tracks=[]
            self.enemy_track_sequence=0
        result=[dict(unit) for unit in targets]
        observations=[]
        for index,unit in enumerate(result):
            if unit.get('side')!='enemy':
                continue
            unit['uid']=None
            anchors={}
            hp_box=unit.get('hp_box')
            if isinstance(hp_box,(list,tuple)) and len(hp_box)==4:
                anchors['hp']=hp_box[:2]
            if not unit.get('_cached_arrow'):
                arrow=unit.get('arrow')
                if isinstance(arrow,(list,tuple)) and len(arrow)==2:
                    anchors['arrow']=arrow
            anchors={kind:tuple(point) for kind,point in anchors.items()
                     if all(isinstance(value,(int,float)) and not isinstance(value,bool)
                            and math.isfinite(value) for value in point)}
            if anchors:
                observations.append((index,anchors))

        def nearby(first,second,require_all):
            shared=first.keys() & second.keys()
            checks=[abs(first[kind][0]-second[kind][0])<=32
                    and abs(first[kind][1]-second[kind][1])<=24 for kind in shared]
            return bool(checks) and (all(checks) if require_all else any(checks))

        candidates={}
        ambiguous=set()
        for index,anchors in observations:
            candidates[index]=[track for track in self.enemy_tracks
                               if nearby(anchors,track['anchors'],True)]
            # Duplicate arrows or HP assignments cannot establish identity.
            if any(other!=index and nearby(anchors,other_anchors,False)
                   for other,other_anchors in observations):
                ambiguous.add(index)
        for index,anchors in observations:
            matches=candidates[index]
            if index in ambiguous or len(matches)>1:
                continue
            if matches:
                track=matches[0]
                if sum(track is candidate for values in candidates.values() for candidate in values)!=1:
                    continue
                track['anchors'].update(anchors)
            else:
                self.enemy_track_sequence+=1
                track={'uid':f'{self.account}:{match}:enemy:{self.enemy_track_sequence}',
                       'anchors':dict(anchors)}
                self.enemy_tracks.append(track)
            result[index]['uid']=track['uid']
        self.enemy_tracks=self.enemy_tracks[-32:]
        return result

    def selected_target_side(self,panel):
        if panel.get('verified') is not True:
            return None
        catalog=self.controller.planner.catalog
        actor=catalog['monsters'].get(str(panel.get('actor_com2us_id')))
        selected=panel.get('selected_skill')
        if actor is None or selected is None:
            return None
        targets={catalog['skills'][str(sid)]['target'] for sid in actor['skill_ids']
                 if catalog['skills'][str(sid)]['slot']==selected
                 and (not catalog['skills'][str(sid)].get('linked_form') or
                      str(sid) in {str(k) for k in panel.get('ready_skills',{})})
                 and not catalog['skills'][str(sid)]['passive']}
        if len(targets)!=1:
            return None
        return {'enemy':'enemy','ally':'ally','allies':'ally','self':'ally'}.get(targets.pop())

    def opponent_identities(self, image, entries, boxes, stage='pick'):
        ids={entry['id']:entry['monster_id'] for entry in entries if entry.get('monster_id')}
        # 2026-11-25: remember the drafted opponents for battle identification (element affinity).
        store=self.__dict__.setdefault('match_opponents',{})
        key=getattr(self,'roster_match',None)
        if key is not None and not ids and entries:
            # 2026-11-30 18:25 (희옥 6 of 8 matches 'enemy positions: layout None (known matches [])'): opponents
            # outside our roster are named by the catalog-portrait path (rta_local.runner), which never reached the
            # block below, so the draft layout and the banned slot were never stored and battle positions stayed off
            # (희옥 28% / 다에 10% unnamed enemy rows). Layout and banned slots need no roster match: record them here.
            layouts=self.__dict__.setdefault('match_layout',{})
            layouts[key]='alternate' if boxes is OPP_ALTERNATE else 'primary' if boxes is OPP else layouts.get(key)
            banned_slots=self.__dict__.setdefault('match_banned_slots',{})
            for entry in entries:
                if entry.get('banned'):
                    banned_slots.setdefault(key,set()).add(entry['id'])
            if len(layouts)>8:layouts.pop(next(iter(layouts)))
            if len(banned_slots)>8:banned_slots.pop(next(iter(banned_slots)))
        if key is not None and ids:
            # 2026-11-30 (user: 다른 속성으로 표시하는 것 잘 잡도록): 옥절 9b930e68 opponent:4 was read 프라하 (15711) at
            # the pick stage, then 기아나 (15715, same monster, other element) at the ban stage, and the store kept the
            # LAST read. Every read is now a vote per slot; the slot keeps the most frequent id (tie: the first read).
            votes=self.__dict__.setdefault('match_opponent_votes',{}).setdefault(key,{})
            slots=store.setdefault(key,{})
            # 2026-11-30 17:55 (user: 리그나·테츠야 엉뚱한 이름; 밴픽에서 다 아는데 왜): 다에 d2803d78 slot 3 read 테츠야 on
            # every pick-stage frame and 레골라스 at the ban stage; the pick majority won and 테츠야 (not even drafted)
            # fought under the wrong name. Audit 11-29~30 (in-battle skill banners): 18 of 111 matches had a casting
            # enemy missing from our names, and in 17 the ban-stage read was right (large still portraits). The
            # ban-stage reading of a slot now decides it when it is a DIFFERENT monster; element variants of the same
            # monster keep the first read (the 11-30 01:40 프라하/기아나 rule, where the ban read was the wrong one).
            ban_votes=self.__dict__.setdefault('match_opponent_ban_votes',{}).setdefault(key,{})
            for k,v in ids.items():
                tally=votes.setdefault(k,{})
                if not tally and slots.get(k):
                    # 2026-12-03 design 34 D1: the dense/catalog path (rta_local.runner) stores a slot without a vote, so
                    # ONE roster read replaced it — 66 times 11-29~12-03, 56 element variants, and the battle affinity reads
                    # sided with the earlier dense read 35 : 10 (희옥 b35ec96d: 25215 -> 25211, our ban, named in battle).
                    # The stored read is the slot's first vote: variants keep it, another monster needs a majority.
                    tally[str(slots[k])]=1
                tally[str(v)]=tally.get(str(v),0)+1
                if stage=='ban':
                    bt=ban_votes.setdefault(k,{});bt[str(v)]=bt.get(str(v),0)+1
                best=max(tally.items(),key=lambda kv:(kv[1],-list(tally).index(kv[0])))[0]
                first=next(iter(tally))
                bt=ban_votes.get(k)
                if bt:
                    ban_best=max(bt.items(),key=lambda kv:(kv[1],-list(bt).index(kv[0])))[0]
                    if ban_best[:-1]!=best[:-1]:
                        if slots.get(k)!=ban_best:
                            logging.getLogger('swmanager').info('%s opponent slot %s ban-stage read %s over pick majority %s %s',
                                                                getattr(self,'account','?'),k,ban_best,best,dict(tally))
                        best=first=ban_best
                if best!=first and best[:-1]==first[:-1]:
                    # Same monster, other element: shape scores do not separate element variants (0.945 / 0.914);
                    # the first read of the slot stays, the disagreement is logged (and flagged by check_enemy_ids).
                    if tally[best]==2 or tally[best]%10==0:
                        logging.getLogger('swmanager').info('%s opponent slot %s element variant kept %s over %s %s',
                                                            getattr(self,'account','?'),k,first,best,dict(tally))
                    best=first
                # 2026-12-03 design 34 D1 fix 8: the element variant settled on every reader's reads of the slot
                # (rta_local.runner settle_element_variants: ban-stage majority, else all-frame majority) wins here,
                # so this roster vote does not put the first read back on the next frame.
                choice=((self.__dict__.get('match_variant_choice') or {}).get(key) or {}).get(k)
                if choice and str(choice)!=best and str(choice)[:-1]==best[:-1]:best=str(choice)
                if slots.get(k)!=best and best in {str(x) for kk,x in slots.items() if kk!=k}:
                    # 2026-12-03 (희옥 b35ec96d: one frame read 25211 in slots 3 and 4): an RTA team never repeats a
                    # monster; the slot that already has it keeps it, this slot keeps its own read.
                    dup_seen=self.__dict__.setdefault('opponent_dup_logged',set())
                    if (key,k,best) not in dup_seen:
                        if len(dup_seen)>64:dup_seen.clear()
                        dup_seen.add((key,k,best))
                        logging.getLogger('swmanager').info('%s opponent slot %s read %s already on another slot, kept %s',
                                                            getattr(self,'account','?'),k,best,slots.get(k))
                    continue
                if slots.get(k)!=best:
                    if k in slots:
                        logging.getLogger('swmanager').info('%s opponent slot %s vote %s -> %s %s',getattr(self,'account','?'),
                                                            k,slots[k],best,dict(tally))
                    slots[k]=best
            if len(self.match_opponent_votes)>8:self.match_opponent_votes.pop(next(iter(self.match_opponent_votes)))
            if len(self.match_opponent_ban_votes)>8:self.match_opponent_ban_votes.pop(next(iter(self.match_opponent_ban_votes)))
            if len(store)>8:store.pop(next(iter(store)))
            # 2026-11-26: the banned pick never fights; unidentified enemies are one of the other four.
            banned=self.__dict__.setdefault('match_banned',{})
            banned_slots=self.__dict__.setdefault('match_banned_slots',{})
            for entry in entries:
                if entry.get('banned') and entry.get('monster_id'):
                    banned.setdefault(key,set()).add(str(entry['monster_id']))
                if entry.get('banned'):
                    banned_slots.setdefault(key,set()).add(entry['id'])
            if len(banned)>8:banned.pop(next(iter(banned)))
            if len(banned_slots)>8:banned_slots.pop(next(iter(banned_slots)))
            # 2026-11-26 design 29: the draft layout decides where each opponent stands in battle.
            layouts=self.__dict__.setdefault('match_layout',{})
            layouts[key]='alternate' if boxes is OPP_ALTERNATE else 'primary' if boxes is OPP else None
            # 2026-11-27 18:08 (옥절 9·10·12판째 위치 식별 2자리만): slot ids at ban differed from the picks.
            # Log each change of (layout, slot ids, banned slots) once to see whether the layouts mix slot numbers.
            sig=(layouts[key],tuple(sorted(ids.items())),tuple(sorted(banned_slots.get(key,()))))
            seen=self.__dict__.setdefault('opponent_ids_logged',{})
            if seen.get(key)!=sig:
                seen[key]=sig
                if len(seen)>8:seen.pop(next(iter(seen)))
                logging.getLogger('swmanager').info('%s draft opponent ids: layout %s ids %s banned %s store %s',getattr(self,'account','?'),
                    sig[0],dict(sig[1]),list(sig[2]),dict(store.get(key) or {}))
            if len(layouts)>8:layouts.pop(next(iter(layouts)))
        return ids

    # 2026-11-26 design 29 (user: "밴픽끝나고 시작하면 적 몬스터 위치가 어디인지는 미리 계산 가능하지 않아요?").
    # Verified on 3 matches / 12 enemies: in the 'alternate' draft layout (single slot next to VS) the
    # opponents stand in the back row from RIGHT to LEFT in draft order single, column-2 top, column-2 bottom,
    # column-3 top, column-3 bottom, with the banned pick left out. Back-row HP-bar centres at 1000 px width.
    # 'primary' (single slot at the far edge, OPP): 옥절 6cc1f64e 15:01 — column next to VS top, bottom, the next
    # column top, bottom, then the single (5th pick) — the same rule: pick order stands right -> left.
    DRAFT_ORDER={'alternate':('opponent:0','opponent:1','opponent:3','opponent:2','opponent:4'),
                 'primary':('opponent:1','opponent:3','opponent:2','opponent:4','opponent:0')}
    ENEMY_ROW_X=(784,628,471,300)          # right -> left
    ENEMY_ROW_TOLERANCE=75

    def drop_extra_enemies(self,targets,match):
        """2026-11-27 09:03 (옥절 01e5ea98): phantom 5th/6th enemy targets ('육이미후 6%', '라미에라 7%') stood next to
        real ones before the bar slots were confirmed; position identity named them like their neighbours (duplicate
        names) and the bot attacked the phantom as a finishing target. A World Arena battle has at most 4 enemies
        (5 picks - 1 ban): with more than 4, only the target closest to each of the 4 back-row positions stays."""
        enemies=[u for u in targets if u.get('side')=='enemy']
        if len(enemies)<=len(self.ENEMY_ROW_X):return targets
        best={}
        for u in enemies:
            point=u.get('point')
            if not point:continue
            rank=min(range(len(self.ENEMY_ROW_X)),key=lambda i:abs(self.ENEMY_ROW_X[i]-float(point[0])))
            d=abs(self.ENEMY_ROW_X[rank]-float(point[0]))
            if rank not in best or d<best[rank][0]:best[rank]=(d,u)
        keep={id(v[1]) for v in best.values()}
        dropped=[u for u in enemies if id(u) not in keep]
        if dropped and not self.__dict__.setdefault('extra_enemy_logged',{}).get(match):
            self.extra_enemy_logged[match]=True
            logging.getLogger('swmanager').info('%s extra enemy targets dropped (%d > 4): %s',getattr(self,'account','?'),len(enemies),
                [(u.get('id'),u.get('point'),round(u.get('hp',0),2)) for u in dropped])
        return [u for u in targets if u.get('side')!='enemy' or id(u) in keep]

    def publish_draft_preview(self,match):
        """2026-11-29 (user: 밴픽에서 어디에 배치되는지 아는데 파워밸런스가 늦게 뜸): before our first describe of the
        battle, publish the threat overlay from the draft: the standing opponents at their fixed back-row positions
        (design 29 order), full HP, same uids the tracker gives (rightmost = enemy:4). Every 2 s until a real turn."""
        last=self.__dict__.setdefault('draft_preview_at',{})
        if time.monotonic()-last.get(match,-9)<2.0:return False
        if (self.__dict__.get('match_first_turn') or {}).get(match) is not None:return False
        layout=(self.__dict__.get('match_layout') or {}).get(match)
        order=self.DRAFT_ORDER.get(layout)
        slots=(self.__dict__.get('match_opponents') or {}).get(match) or {}
        banned=(self.__dict__.get('match_banned_slots') or {}).get(match) or set()
        if not banned:
            choice=(self.__dict__.get('match_ban_choice') or {}).get(match)
            banned={choice} if choice else set()
        if not order or len(banned)!=1 or not slots:return False
        standing=[slot for slot in order if slot not in banned]
        targets=[];enemies=[]
        for rank,slot in enumerate(standing[:len(self.ENEMY_ROW_X)]):
            cid=slots.get(slot)
            uid='%s:%s:enemy:%d'%(self.account,match,len(self.ENEMY_ROW_X)-rank)
            targets.append({'side':'enemy','uid':uid,'id':'enemy:%d'%(len(self.ENEMY_ROW_X)-rank-1),
                            'point':[self.ENEMY_ROW_X[rank],175],'hp':1.0})
            enemies.append({'uid':uid,'hp':1.0,'com2us_id':str(cid) if cid else None})
        publisher=self.__dict__.get('threat_publisher')
        if publisher is None:
            from .wa_threat_live import ThreatPublisher
            publisher=self.threat_publisher=ThreatPublisher(self.account,self.root)
        draft=[str(c) for k,c in slots.items() if k not in banned]
        publisher.submit('update',match,0,None,targets,enemies,[],draft_cids=draft)
        last[match]=time.monotonic()
        if len(last)>8:last.pop(next(iter(last)))
        return True

    def position_identities(self,match,enemies):
        """uid -> com2us id from the draft order and the enemy's fixed battle position (None if unknown)."""
        layout=(self.__dict__.get('match_layout') or {}).get(match)
        order=self.DRAFT_ORDER.get(layout)
        if not order:
            if not self.__dict__.get('position_layout_logged',{}).get(match):
                self.__dict__.setdefault('position_layout_logged',{})[match]=True
                # 2026-11-26 19:34 (옥절 43260a4e): positions stayed off with no log at all -> say why, once per match
                logging.getLogger('swmanager').info('%s enemy positions: layout %s (known matches %s), not used',
                    getattr(self,'account','?'),layout,list((self.__dict__.get('match_layout') or {}).keys())[-3:])
            return {}
        slots=(self.__dict__.get('match_opponents') or {}).get(match) or {}
        banned=(self.__dict__.get('match_banned_slots') or {}).get(match) or set()
        if not banned:
            choice=(self.__dict__.get('match_ban_choice') or {}).get(match)
            banned={choice} if choice else set()
        if len(banned)!=1:
            if not self.__dict__.get('position_ban_logged',{}).get(match):
                self.__dict__.setdefault('position_ban_logged',{})[match]=True
                logging.getLogger('swmanager').info('%s enemy positions: banned slot unknown (%s), not used',getattr(self,'account','?'),sorted(banned))
            return {}                         # the order needs the one banned slot
        standing=[slot for slot in order if slot not in banned]
        out={}
        for e in enemies:
            point=e.get('point')
            if not point or not e.get('uid'):continue
            x=float(point[0])
            rank=min(range(len(self.ENEMY_ROW_X)),key=lambda i:abs(self.ENEMY_ROW_X[i]-x))
            if abs(self.ENEMY_ROW_X[rank]-x)>self.ENEMY_ROW_TOLERANCE or rank>=len(standing):continue
            cid=slots.get(standing[rank])
            if cid:out[e['uid']]=str(cid)
        if out and not self.__dict__.get('position_used_logged',{}).get(match):
            self.__dict__.setdefault('position_used_logged',{})[match]=True
            logging.getLogger('swmanager').info('%s enemy positions: layout %s banned %s -> %s',getattr(self,'account','?'),layout,sorted(banned),out)
        return out

    def name_uidless_by_position(self,match,enemies,slot_cids,banned_ids=()):
        """2026-12-03 design 34 D1 (R2 적 식별 89~94%): 1,241 of 1,651 unnamed enemy rows (11-29~12-02, three accounts)
        had no tracker uid on that frame (anchors ambiguous), and position_identities names only enemies with a uid.
        The fixed back-row position from the draft order does not need a uid: an enemy with no monster id yet takes the
        monster of its position (same order, same tolerance), never one another enemy of this frame already has."""
        if not any(c is None for c in slot_cids):return
        layout=(self.__dict__.get('match_layout') or {}).get(match)
        order=self.DRAFT_ORDER.get(layout)
        slots=(self.__dict__.get('match_opponents') or {}).get(match) or {}
        banned=(self.__dict__.get('match_banned_slots') or {}).get(match) or set()
        if not banned:
            choice=(self.__dict__.get('match_ban_choice') or {}).get(match)
            banned={choice} if choice else set()
        if not order or len(banned)!=1 or not slots:return
        standing=[slot for slot in order if slot not in banned]
        held={str(c) for c in slot_cids if c}
        named=0
        for k,e in enumerate(enemies):
            if slot_cids[k] or e.get('uid'):continue
            point=e.get('point')
            if not point:continue
            x=float(point[0])
            rank=min(range(len(self.ENEMY_ROW_X)),key=lambda i:abs(self.ENEMY_ROW_X[i]-x))
            if abs(self.ENEMY_ROW_X[rank]-x)>self.ENEMY_ROW_TOLERANCE or rank>=len(standing):continue
            cid=slots.get(standing[rank])
            if not cid or str(cid) in held or str(cid) in banned_ids:continue
            slot_cids[k]=str(cid);held.add(str(cid));named+=1
        if named:
            self.uidless_position_named=getattr(self,'uidless_position_named',0)+named

    def scan_ally_status(self,image,bars):
        """Ally buffs/debuffs for the given HP bars (design 25 §14); never raises."""
        try:
            from rta_local.status_effects import StatusIcons
            icons=self.__dict__.get('status_icons') or StatusIcons()
            self.status_icons=icons
            return icons.scan_units(image,bars)
        except Exception:
            logging.getLogger('swmanager').exception('%s ally status read failed',self.account)
            return [{'buffs':set(),'debuffs':set()} for _ in bars]

    def identify_enemies(self,match,actor,enemies):
        """Attach com2us_id to battle enemies whose element is unique among the drafted opponents."""
        from rta_local.enemy_identity import EnemyIdentities
        opponents=list((getattr(self,'match_opponents',{}) or {}).get(match,{}).values())
        # 2026-11-26 14:15 옥절 (dab1b57d): '아라곤' was named in battle although we had banned it. The banned
        # pick never fights (the threat publisher already drops it, line ~1166); never name a unit with it.
        banned=set((self.__dict__.get('match_banned') or {}).get(match,set()))
        choice=(self.__dict__.get('match_ban_choice') or {}).get(match)
        if choice and ((getattr(self,'match_opponents',{}) or {}).get(match) or {}).get(choice):
            banned.add(str(self.match_opponents[match][choice]))   # our own ban when the red mark was not read
        opponents=[o for o in dict.fromkeys(str(o) for o in opponents) if o not in banned]
        if not opponents:return enemies
        tracker=getattr(self,'enemy_identity',None)
        if tracker is None or tracker.match!=match:
            monsters=self.controller.planner.monsters if self.controller.planner else {}
            tracker=self.enemy_identity=EnemyIdentities(lambda i:(monsters.get(str(i)) or {}).get('element'))
            tracker.reset(match,opponents)
        tracker.opponents=[str(o) for o in opponents]
        tracker.observe(actor,enemies)
        named=dict(tracker.assign())
        # Design 29: the fixed battle position from the draft order wins over element elimination.
        placed=self.position_identities(match,enemies)
        # 2026-12-03: the position comes from the store slot; a monster we banned never fights (희옥 b35ec96d).
        placed={u:c for u,c in placed.items() if str(c) not in banned}
        if placed:
            taken=set(placed.values())
            named={u:c for u,c in named.items() if u not in placed and c not in taken}
            named.update(placed)
        # 2026-11-26 (peer report: two enemies both named 손행자): one monster is one enemy per match.
        # Element elimination wins; a banner identity only fills an enemy whose monster is not
        # already taken (and is dropped when the element rule later names that monster elsewhere).
        banner=(self.__dict__.get('banner_identities') or {})
        taken=set(named.values())
        for e in enemies:
            uid=e.get('uid')
            if uid in named:continue
            cid=banner.get((match,uid))
            if cid and str(cid) in banned:
                banner.pop((match,uid),None);continue   # a banned pick never fights
            if cid and cid not in taken:
                named[uid]=cid;taken.add(cid)
            elif cid:
                banner.pop((match,uid),None)
        # 2026-11-25 design 24: an enemy whose HP jumps from <=12% to >=60% entered a second phase
        # (Beast Rider family dismounts on lethal damage; also a revive) — marked for the kill order.
        hist=self.__dict__.setdefault('enemy_low_hp',{})
        phase=self.__dict__.setdefault('enemy_second_phase',set())
        # 2026-11-30 17:50 (user: 물발키리 숨 쉬는 동안 점수가 70 80 32로 왔다갔다 — 스킬 쓸 때만 바뀌어야): on some frames
        # the strict tracker gives an enemy no uid (anchors not read) and its monster id, hence its threat, falls to the
        # neutral ~30. Enemy positions are fixed in a battle: with the same enemy count as the previous frame, a slot
        # without a monster id keeps that slot's previous one (never one another enemy already has). Only the monster
        # id is carried, not the uid, so targeting / focus keep their independent anchors (tests/test_enemy_tracking).
        slot_cids=[named.get(e.get('uid')) for e in enemies]
        prev=self.__dict__.get('enemy_prev_cids')
        if prev and prev[0]==match and len(prev[1])==len(enemies):
            held={c for c in slot_cids if c}
            for k,c in enumerate(slot_cids):
                old=prev[1][k]
                if not c and old and old not in held:
                    slot_cids[k]=old;held.add(old)
                    self.enemy_cid_carried=getattr(self,'enemy_cid_carried',0)+1
        try:
            self.name_uidless_by_position(match,enemies,slot_cids,banned)
        except Exception:
            logging.getLogger('swmanager').exception('%s uid-less position identity failed',self.account)
        self.enemy_prev_cids=(match,list(slot_cids))
        for k,e in enumerate(enemies):
            cid=named.get(e.get('uid')) or slot_cids[k]
            if cid:e['com2us_id']=cid
            uid,hp=e.get('uid'),e.get('hp')
            if cid and uid:
                # Design 24 stage 5: cooldown state per identified enemy; 'loaded' once observed.
                from rta_local.enemy_skills import EnemySkills
                skills=self.__dict__.setdefault('enemy_skills',EnemySkills())
                skills.reset(match);skills.bind(uid,cid)
                if skills.loaded(uid):e['buffs']=list(e.get('buffs') or [])+['loaded']
            if uid and isinstance(hp,(int,float)):
                if hp<=.12:hist[(match,uid)]=True
                elif hp>=.6 and hist.pop((match,uid),False):phase.add((match,uid))
                if (match,uid) in phase:e['buffs']=list(e.get('buffs') or [])+['second_phase']
        return enemies

    def __init__(self,account,controller,vision,profile,root):
        self.account=account;self.controller=controller;self.vision=vision
        self.profile=profile;self.root=Path(root)
        self.warm_portraits()   # design 25 §16: portrait DB loads off the frame path
        self.offline_verified=profile.get('offline_verified') is True
        self.favorites=list(profile['favorites'])
        if self.favorites!=controller.favorites:raise ValueError('world_arena_roster_mismatch')
        self.portraits={identity:cv2.GaussianBlur(np.asarray(Image.open(self.root/path).convert('RGB').resize((100,100)),np.float32),(3,3),0)
                        for identity,path in profile['portraits'].items()}
        self.panel=SkillPanel(controller.planner.catalog,self.root/profile['skill_icons'],self.favorites)
        arrow=Image.open(self.root/profile['arrow_reference']).convert('RGB')
        self.targets=ArrowTargets(arrow,profile['arrow_boxes'])
        draft=normalized(Image.open(self.root/profile['draft_reference']))
        x1,y1,x2,y2=OWN[0];self.ban_mark=self.red_region(draft[y1:y2,x1:x2])
        x1,y1,x2,y2=OWN[2];self.leader_mark=self.red_region(draft[y1:y2,x1:x2],True)
        self.queue_id=uuid.uuid4().hex;self.last_stage='';self.committed=[];self.last_opponent=()
        self.combat=False;self.turn_number=0;self.turn_actor=None;self.own_turn=False
        self.roster_cache={};self.last_caption='';self.last_frames=[]
        self.metrics={'descriptions':0,'maximum_ms':0,'unknown_turns':0}

    @staticmethod
    def chroma_distance(actual,patch):
        """Brightness-independent color difference (sum of chromaticity deltas)."""
        a=np.asarray(cv2.mean(actual)[:3]);p=np.asarray(cv2.mean(patch)[:3])
        return float(np.abs(a/max(1.0,a.sum())-p/max(1.0,p.sum())).sum())

    # Elemental variants share face geometry (e.g. white vs fire Dragon
    # Knight scored .889 NCC with .095 RGB error). True matches, including
    # dim locked and ban-ringed tiles, measured <=.042; variants >=.075.
    CHROMA_LIMIT=.06

    @staticmethod
    def pixel_color_distance(actual,patch):
        """Mean per-pixel chromaticity delta over colorful pixels (helmet emblems, trims)."""
        ca=actual/np.maximum(1,actual.sum(2,keepdims=True));cp=patch/np.maximum(1,patch.sum(2,keepdims=True))
        sat=lambda z:(z.max(2)-z.min(2))/np.maximum(1,z.max(2))
        colorful=np.maximum(sat(actual),sat(patch))>.25
        if not colorful.any():return 0.0
        return float(np.abs(ca-cp).sum(2)[colorful].mean())

    # Bright pickable pool tiles: true matches (also checked ones) measured
    # <=.066; white Dragon Knight vs water/fire references .18/.139.
    PIXEL_COLOR_LIMIT=.10

    def identity(self,portrait,candidates=None,tall=False):
        sample=cv2.GaussianBlur(cv2.resize(portrait,(100,100)).astype(np.float32),(3,3),0)
        own_row=bool(tall and getattr(self,'_own_row',False))
        key='v9:'+('t' if tall else '')+('o' if own_row else '')+str(sorted(candidates) if candidates else '')+hashlib.sha1(cv2.resize(sample,(20,20)).astype(np.uint8).tobytes()).hexdigest()
        if key in self.roster_cache:
            self.color_rejected=self.roster_cache.get('rej:'+key,False)
            return self.roster_cache[key]
        best=[];rejected=0.0
        for identity,reference in self.portraits.items():
            if candidates is not None and identity not in candidates:continue
            patch=reference[35:73,40:88]
            # Large team-panel portraits draw the face lower than pool tiles;
            # the pool window clipped it (true locked picks scored ~.49).
            scene=sample[25:96 if tall else 84,29:99]
            _,score,_,xy=cv2.minMaxLoc(cv2.matchTemplate(scene,patch,cv2.TM_CCOEFF_NORMED))
            actual=scene[xy[1]:xy[1]+patch.shape[0],xy[0]:xy[0]+patch.shape[1]]
            gain=float((actual*patch).sum()/max(1,(patch*patch).sum()))
            # Colour check only where a row could win (every rule needs >.72).
            # Low rows stay as runner-ups, which only makes margins stricter.
            # The per-pixel check needs exact alignment; it runs in the
            # shift/scale-tolerant PortraitVerifier instead.
            chroma=1.0
            if score>=.6:
                chroma=self.chroma_distance(actual,patch)
                if chroma>self.CHROMA_LIMIT:
                    rejected=max(rejected,score);continue
            error=float(np.abs(actual-patch*gain).mean())/255
            best.append((score,identity,gain,error,chroma))
        best.sort(reverse=True)
        # A strong face match rejected only by colour is a known elemental
        # variant; callers may skip slower geometric fallbacks for it.
        self.color_rejected=bool(rejected>=.80 and (not best or best[0][0]<.6))
        if not best:
            self.roster_cache['rej:'+key]=self.color_rejected
            self.roster_cache[key]=(None,None)
            return None,None
        margin=best[0][0]-best[1][0] if len(best)>1 else 1
        color_error=best[0][3]/max(.35,best[0][2])
        color_margin=min((row[3]/max(.35,row[2]) for row in best[1:]
                          if row[0]>=best[0][0]-.06),default=1)-color_error
        matched=bool(best and ((best[0][0]>.88 and best[0][3]<.10 and margin>.035)
                             or (best[0][0]>.84 and best[0][3]<.08 and margin>.12)
                             or (best[0][0]>.72 and best[0][3]<.055 and margin>.25)
                             # Elemental Dragon Knights share face geometry.
                             # Require the independently measured RGB error to
                             # separate their colors when NCC alone is close.
                             or (best[0][0]>.84 and color_error<.08
                                 and margin>.015 and color_margin>.04)
                             # Stark variants share almost all facial geometry.
                             # Near-exact RGB agreement plus an independent
                             # residual gap is stronger than geometry alone.
                             or (best[0][0]>.985 and color_error<.015
                                 and margin>.012 and color_margin>.02)
                             # Locked team-panel picks are drawn at ~50%
                             # brightness, which inflates absolute RGB error.
                             # Require strict colour agreement instead
                             # (true .005-.020; white vs water knight .027).
                             or (tall and best[0][0]>.70 and margin>.15
                                 and color_error<.13 and best[0][4]<.022)
                             # 2026-12-04 23:0x own team rows (only our picked favorites can be there): runner-ups
                             # whose colour is clearly off (chroma > winner + .012, or under the .6 score where
                             # chroma is not measured) do not narrow the margin. 카자마 진 33112 (chroma .023-.027
                             # vs 테츠야 31112's .004-.007) and 벨라쥬엘 17012 (.564) made 테츠야/벨제뷔트 own rows
                             # unknown (qa-native/pick-plan-20261204/fav_regress.json).
                             or (own_row and best[0][0]>.70 and color_error<.13 and best[0][4]<.022
                                 and best[0][0]-max((row[0] for row in best[1:] if row[4]<=best[0][4]+.012),default=0)>.15)))
        result=(best[0][1],best[0][2]) if matched else (None,None)
        if len(self.roster_cache)>4096:self.roster_cache.clear()
        self.roster_cache[key]=result;self.roster_cache['rej:'+key]=self.color_rejected and result[0] is None
        return result

    @staticmethod
    def red_region(portrait,left=False):
        h,w=portrait.shape[:2]
        p=portrait[int(h*.62):int(h*.97),int(w*.01):int(w*.36)] if left else portrait[int(h*.62):int(h*.97),int(w*.65):int(w*.99)]
        red=(p[...,0]>150)&(p[...,1]<110)&(p[...,2]<110)
        return cv2.resize(red.astype(np.uint8),(30,30),interpolation=cv2.INTER_NEAREST)

    def unawakened_star(self,portrait):
        # One dim gold star occupies too little of the top band for the
        # awakened-row heuristic. Match its recorded five-point shape instead;
        # this proves an occupied slot, never a monster identity.
        if not hasattr(self,'unawakened_star_mask'):
            path=self.vision.root/'marker-unawakened-star.png'
            self.unawakened_star_mask=((np.asarray(Image.open(path).convert('L'))>127).astype(np.uint8)
                                       if path.exists() else None)
        reference=self.unawakened_star_mask
        if reference is None:return False
        s=portrait[:29,:29].astype(float)
        actual=((s[...,0]>65)&(s[...,1]>45)&(s[...,0]>s[...,1]*1.12)&(s[...,1]>s[...,2]*1.5)).astype(np.uint8)
        if actual.shape!=reference.shape or reference.sum()<100 or not .8<=actual.sum()/reference.sum()<=1.25:return False
        kernel=np.ones((3,3),np.uint8)
        a=np.logical_and(actual,cv2.dilate(reference,kernel)).sum()/max(1,actual.sum())
        b=np.logical_and(reference,cv2.dilate(actual,kernel)).sum()/reference.sum()
        return bool(min(a,b)>.92)

    def caption_phase(self,im):
        def white(p):
            return ((p.min(2)>160)&(p.max(2)-p.min(2)<90)).astype(np.uint8)
        if not hasattr(self,'phase_masks'):
            self.phase_masks={p.stem.removeprefix('phase-'):white(np.asarray(Image.open(p).convert('RGB')))
                              for p in self.vision.root.glob('phase-*.png')}
        actual=white(im[15:40,300:580]);kernel=np.ones((3,3),np.uint8);scores=[]
        for name,reference in self.phase_masks.items():
            if not reference.sum() or not .7<actual.sum()/reference.sum()<1.4:continue
            score=min(np.logical_and(actual,cv2.dilate(reference,kernel)).sum()/max(1,actual.sum()),
                      np.logical_and(reference,cv2.dilate(actual,kernel)).sum()/reference.sum())
            scores.append((score,name))
        scores.sort(reverse=True)
        return scores[0][1] if scores and scores[0][0]>.92 and (len(scores)==1 or scores[0][0]-scores[1][0]>.04) else None

    def practice_result_word(self,im):
        """2026-12-04 일반전 result: the ranked gold DEFEATED/VICTORY/DRAW word, centred at y 255-308 (1000x562)
        with no result panel. Same gold mask and size/overlap checks as the ranked word; one word must win."""
        words=getattr(self,'_practice_words',None)
        if words is None:
            words={}
            for result,name in (('defeat','defeat_word.png'),('victory','victory-word.png'),('draw','draw-word.png')):
                path=self.vision.root/name
                if path.exists():
                    t=np.asarray(Image.open(path).convert('RGB'),np.float32)
                    words[result]=(t[...,0]>170)&(t[...,1]>120)&(t[...,2]<t[...,0]*.8)
            self._practice_words=words
        text=im[255:308,321:674].astype(np.float32)
        am=(text[...,0]>170)&(text[...,1]>120)&(text[...,2]<text[...,0]*.8)
        kernel=np.ones((3,3),np.uint8);hits=[]
        for result,rm in words.items():
            if rm.shape!=am.shape or rm.sum()<=100 or not .8<am.sum()/rm.sum()<1.25:continue
            cover=np.logical_and(cv2.dilate(am.astype(np.uint8),kernel),rm).sum()/rm.sum()
            precise=np.logical_and(cv2.dilate(rm.astype(np.uint8),kernel),am).sum()/max(1,am.sum())
            if cover>.9 and precise>.9:hits.append(result)
        return hits[0] if len(hits)==1 else None

    def red_mark(self,portrait,left=False):
        actual=self.red_region(portrait,left)
        if left:
            # The local leader badge is a filled red shield with a white L.
            # Its border differs from the older draft reference. Require the
            # recorded shield's area AND both spatial overlaps; a red portrait
            # or the hollow ban ring alone must not acknowledge a leader.
            if not hasattr(self,'local_leader_masks'):
                self.local_leader_masks=[(np.asarray(Image.open(p).convert('L'))>127).astype(np.uint8)
                                         for p in self.vision.root.glob('marker-leader-local-*.png')]
            kernel=np.ones((3,3),np.uint8)
            for reference in self.local_leader_masks:
                if reference.sum()<=30 or not .7<=actual.sum()/reference.sum()<=1.45:continue
                a=np.logical_and(actual,cv2.dilate(reference,kernel)).sum()/max(1,actual.sum())
                b=np.logical_and(reference,cv2.dilate(actual,kernel)).sum()/reference.sum()
                if min(a,b)>.88:return True
        if not left:
            path=self.vision.root/'marker-ban.png'
            if path.exists():
                if not hasattr(self,'ban_variant'):self.ban_variant=(np.asarray(Image.open(path).convert('L'))>127).astype(np.uint8)
                ref=self.ban_variant
                # Portrait art can add red pixels behind the ring. Verify the
                # ring's spatial shape without rejecting that extra red area.
                if 60<=actual.sum()<=260:
                    _,score,_,_=cv2.minMaxLoc(cv2.matchTemplate(np.pad(actual,6).astype(np.float32),ref.astype(np.float32),cv2.TM_CCORR_NORMED))
                    if score>.75:return True
        reference=self.leader_mark if left else self.ban_mark
        if reference.sum()<=30 or not .7<=actual.sum()/reference.sum()<=1.45:return False
        kernel=np.ones((3,3),np.uint8)
        a=np.logical_and(actual,cv2.dilate(reference,kernel)).sum()/max(1,actual.sum())
        b=np.logical_and(reference,cv2.dilate(actual,kernel)).sum()/reference.sum()
        return bool(min(a,b)>.88)

    def disabled_confirm(self,im,point):
        if not point:return False
        x,y=map(int,point);patch=im[max(0,y-18):y+18,max(0,x-35):x+35]
        edge=cv2.Canny(patch,60,150);needle=self.vision.confirm_template
        if edge.shape[0]<needle.shape[0] or edge.shape[1]<needle.shape[1]:return False
        _,score,_,_=cv2.minMaxLoc(cv2.matchTemplate(edge,needle,cv2.TM_CCOEFF_NORMED))
        gold=(patch[...,0]>145)&(patch[...,1]>100)&(patch[...,0]>patch[...,2]*1.3)
        return bool(score>.63 and gold.mean()<.15)

    def opponent_portrait(self,p,index):
        """Design 25 §16 (2026-11-25 user: 형상변환 고려): an opponent pick not in our own pool is matched
        against every monster (official icons + collected skins + confirmed draft portraits,
        data-reference/portrait-db.json). Never blocks a frame: the first sight of a portrait queues
        the match on one background worker and returns None (unknown); a later frame of the same
        portrait gets the cached answer. An unknown one is saved once per match to
        data-runtime/unknown-portraits/ to become a learned template later."""
        from rta_local.weights import w
        if not w('portrait.enabled',False):return None
        key=hashlib.sha1(cv2.resize(p,(16,16)).astype(np.uint8).tobytes()).hexdigest()
        cache=self.__dict__.setdefault('opponent_portrait_cache',{})
        if key in cache:
            job=cache[key]
            if not getattr(job,'done',lambda:True)():return None
            return job.result() if hasattr(job,'result') else job
        pool=self.__dict__.get('portrait_pool')
        if pool is None:
            from concurrent.futures import ThreadPoolExecutor
            pool=self.portrait_pool=ThreadPoolExecutor(1,thread_name_prefix='portrait')
        match=getattr(self,'roster_match',None) or 'm'
        crop=np.asarray(p).astype(np.uint8).copy()
        def work():
            try:
                from rta_local.portraits import identify
                cid=identify(crop)
            except Exception:
                logging.getLogger('swmanager').exception('%s opponent portrait failed',self.account)
                cid=None
            if cid is None:
                folder=self.root/'data-runtime'/'unknown-portraits'
                name='%s-%s-%d.png'%(time.strftime('%Y%m%d'),match,index)
                try:
                    folder.mkdir(parents=True,exist_ok=True)
                    if not (folder/name).exists():Image.fromarray(crop).save(folder/name)
                except OSError:pass
            return cid
        if len(cache)>512:cache.clear()
        cache[key]=pool.submit(work)
        return None

    def watch_skill_banner(self,image):
        """Design 25 R1/R3 (2026-11-25): skill-name banners ('토끼의 민첩함') are read off the frame
        path. Every 0.25 s, if the banner worker is idle, a copy of the frame goes to it: pixel test,
        OCR, dictionary match against the drafted monsters. An opponent's skill starts that enemy's
        cooldown tracking; the banner position names an enemy the element rule could not identify.
        Our own skills are ignored. 2026-11-26: the pixel test moved off the frame path too, and the
        first reads of every match are logged + saved (data-runtime/banner-debug/) to verify live."""
        now=time.monotonic()
        watcher=self.__dict__.get('banner_watcher')
        if watcher is not None and watcher.thread.is_alive():return   # design 29 B: the fast watcher owns banners
        if now-self.__dict__.get('banner_checked',0)<.25:return
        if self.banner_ocr_busy():return
        self.banner_checked=now
        self.submit_banner_ocr(image.copy(),None,source='describe')

    def banner_ocr_busy(self):
        job=self.__dict__.get('banner_job')
        return job is not None and not job.done()

    def start_banner_watch(self,device):
        """Design 29 B: one fast banner thread per account (rta_local.banner_watch)."""
        try:
            from rta_local.weights import w
            if not w('banner.watch',True) or getattr(device,'renderer',None) is None:return   # renderer only
            current=self.__dict__.get('banner_watcher')
            if current is not None and current.thread.is_alive():return
            from rta_local.banner_watch import BannerWatcher
            # 2026-11-27 14:30 (user: "월드아레나 수정 후 자꾸 멈추는게 많네"): 20 fps watchers + OCR on three accounts in
            # one process doubled describe p90 (GIL). 10 fps still sees every banner (they stay ~1 s).
            fps=w('banner.fps',10.0)
            self.banner_watcher=BannerWatcher(self,device,fps=fps).start()
            logging.getLogger('swmanager').info('%s banner watch started (%.0f fps)',self.account,fps)
        except Exception:
            logging.getLogger('swmanager').exception('%s banner watch start failed',self.account)

    def submit_banner_ocr(self,frame_copy,box,source='describe'):
        publisher=self.__dict__.get('threat_publisher')
        match=getattr(self,'roster_match',None)
        opponents=[str(c) for c in ((getattr(self,'match_opponents',{}) or {}).get(match,{}) or {}).values()]
        if publisher is None:return
        ours=set(str(c) for c in (publisher.our_team or ()))|set(str(c) for c in (getattr(self.panel,'monster_ids',None) or ()))
        pool=self.__dict__.get('banner_pool')
        if pool is None:
            from concurrent.futures import ThreadPoolExecutor
            pool=self.banner_pool=ThreadPoolExecutor(1,thread_name_prefix='banner')
        log=logging.getLogger('swmanager')
        given=box
        def work():
            try:
                from rta_local.skill_banner import find,read,best_match
                box=given
                if box is None:
                    boxes=find(frame_copy)
                    if not boxes:return
                    box=boxes[0]
                last=self.__dict__.get('banner_last')
                if last and time.monotonic()-last[0]<1.2 and abs(last[1][0]-box[0])+abs(last[1][1]-box[1])<40:return
                self.banner_last=(time.monotonic(),box)
                from rta_local.threat import knowledge
                kb,_,_=knowledge()
                names={}
                for cid in set(opponents)|ours:
                    for s in (kb.get(cid) or {}).get('skills',[]):
                        if s.get('name_ko') and not s.get('passive'):names['%s:%s'%(cid,s['slot'])]=s['name_ko']
                # Design 29 B (15:05): the skill icon left of the name is matched first (0.78 vs 0.36 on a live
                # banner); OCR of the stylised font is only the fallback.
                from rta_local.skill_banner import icon_match
                from rta_local.weights import w as _w
                w_ocr_off=lambda:not _w('banner.watch_ocr',False)
                hit=icon_match(frame_copy,box,sorted(set(opponents)|ours))
                if not hit and source=='watch' and w_ocr_off():
                    # 2026-11-27: OCR of the stylised font matched ~0 of thousands of watcher banners and cost the
                    # most CPU; watcher banners are named by the skill icon only (describe-path banners keep OCR).
                    return
                if hit:
                    # the icon rule's own test (>= 0.60 and 0.15 above every other skill) is the confidence check;
                    # the publisher's 0.75 bar is on the OCR similarity scale, so an icon hit counts as a clear read
                    reads=['icon:%s:%.2f'%hit];hit=(hit[0],max(hit[1],.9))
                else:
                    reads=read(frame_copy,box)
                    hit=best_match(reads,names) if names else None
                seen=self.__dict__.setdefault('banner_debug',{})
                n=seen.get(match,0);seen[match]=n+1
                if n<30:
                    log.info('%s skill banner box=%s reads=%s match=%s opponents=%d ours=%d src=%s',
                             self.account,box,reads,hit,len(opponents),len(ours),source)
                    if n<12:
                        folder=self.root/'data-runtime'/'banner-debug';folder.mkdir(parents=True,exist_ok=True)
                        frame_copy.convert('RGB').resize((1000,562)).save(folder/('%s-%02d.jpg'%(match,n)),quality=80)
                if not hit:return
                key,score=hit;cid,slot=key.split(':');slot=int(slot)
                if cid in ours and cid not in opponents:return
                uid=publisher.note_enemy_skill(match,cid,slot,(box[0]+box[2]/2,box[1]+box[3]/2),reads[0] if reads else '',score)
                if uid:   # publisher already required a clear read or two agreeing reads to name it
                    self.__dict__.setdefault('banner_identities',{})[(match,uid)]=cid
                    log.info('%s enemy skill seen %s slot %s (%s, %.2f) caster %s',
                             self.account,cid,slot,reads[0] if reads else '',score,uid)
            except Exception:
                log.exception('%s skill banner read failed',self.account)
        self.banner_job=pool.submit(work)

    def warm_portraits(self):
        """Load the portrait DB in the background at start so the first draft frame stays fast."""
        from rta_local.weights import w
        if not w('portrait.enabled',False) or self.__dict__.get('portrait_warm'):return
        self.portrait_warm=True
        import threading
        def load():
            try:
                from rta_local.portraits import database
                database()
            except Exception:
                logging.getLogger('swmanager').exception('%s portrait DB load failed',self.account)
        threading.Thread(target=load,name='portrait-warm',daemon=True).start()

    def pick_hold_ids(self):
        """Favorites on the account's `pick_hold` (rta_local.policy.LocalController.pick_hold; empty for every other
        controller). 2026-12-04 docs/okjeol/pick-plan-20261204.md 즐겨찾기 교체."""
        hold=getattr(self.controller,'pick_hold',None)
        if not callable(hold):return frozenset()
        try:
            value=hold()
            if not isinstance(value,(set,frozenset,list,tuple)):return frozenset()   # mocks / other controllers
            return frozenset(map(str,value))&frozenset(self.portraits)
        except Exception:
            logging.getLogger('swmanager').exception('%s pick_hold read failed (roster uses every portrait)',self.account)
            return frozenset()

    def roster_portraits(self):
        """Held favorites are never picked, so they are not in our team; their portraits only name pool tiles. Team
        and opponent rows are read without them, as before they were added (opponents' copies go to the catalog path
        as before). Replay of 1,400 saved 옥절 draft frames (qa-native/pick-plan-20261204/fav_regress.py): 카자마 진
        33112 cut 테츠야 31112's team-panel margin .24 -> .14 and 벨라쥬엘 17012 cut 벨제뷔트 23115's .21 -> .15, under
        the tall rule's .15, so those rows read unknown. None = every portrait (no hold: reads unchanged)."""
        hold=self.pick_hold_ids()
        return frozenset(self.portraits)-hold if hold else None

    def roster(self,im,boxes,opponent=False):
        entries=[]
        candidates=self.roster_portraits()
        for index,box in enumerate(boxes):
            x1,y1,x2,y2=box;p=im[y1:y2,x1:x2]
            self._own_row=not opponent
            try:identity,gain=self.identity(p,candidates,tall=True)
            finally:self._own_row=False
            if identity is None and not opponent and getattr(self,'checked_favorites',None):
                identity,gain=self.identity(p,self.checked_favorites,tall=True)
            if identity is None and opponent:
                identity=self.opponent_portrait(p,index)
            if identity is None:
                # Opponent portraits need stable UI slot IDs even when their
                # bestiary identity is unknown. Never assign a guessed ID.
                stars=p[:max(1,int(p.shape[0]*.24))]
                vivid=((stars.max(2)-stars.min(2))>70)&(stars.max(2)>140)
                s=stars.astype(float)
                awakened=(s[...,0]>s[...,1]*1.2)&(s[...,2]>s[...,1]*1.15)&(s[...,0]>65)
                orange = ((s[...,0] > 95) & (s[...,0] > 1.35*s[...,1])
                          & (s[...,1] > 1.2*s[...,2]))
                if not opponent or (vivid.mean()<.13 and awakened.mean()<.06
                                    and orange.mean()<.065 and not self.red_mark(p) and not self.unawakened_star(p)):continue
                identity='opponent:'+str(index)
            entries.append({'id':'opponent:'+str(index) if opponent else identity,
                            'monster_id':identity if not identity.startswith('opponent:') else None,
                            'index':index,'point':[(x1+x2)//2,(y1+y2)//2],
                            'banned':self.red_mark(p),'leader':self.red_mark(p,True),'gain':gain})
        return entries

    def pool(self,im,tentative,opponent):
        available=[];controls={};page_ids=[];alignment=[]
        for x,y in self.pool_grid(im):
            identity,gain=self.identity(im[y:y+73,x:x+73])
            if identity is not None and gain is not None and gain>=.70:
                identity=self.pool_variant(im[y:y+73,x:x+73],identity)
            # Page evidence includes locked/occupied portraits too. Never
            # identify a page by available candidates alone: a selection or
            # opponent lock would then look like a successful swipe.
            page_ids.append(identity if gain is not None and gain>=.70 else None)
            if self.account=='account2' and identity is not None and gain is not None and gain>=.70:
                alignment.append({'identity':identity,'x':x,'y':y,
                                  'patch':im[y+18:y+58,x+18:x+62].copy()})
            if identity is None or identity in self.committed or identity in opponent:continue
            if gain is None or (gain<.70 and identity not in tentative):continue
            if identity not in available:
                available.append(identity);controls[identity]=[x+36,y+36]
        if self.profile.get('local_draft_protocol') and len(page_ids)<22:
            columns=len(page_ids)//2
            page_ids=page_ids[:columns]+[None]*(11-columns)+page_ids[columns:]+[None]*(11-columns)
        self.pool_page_ids=page_ids
        if self.account=='account2':
            self.pool_alignment_tiles={'match_id':getattr(self,'roster_match',None),
                'stage_id':f'pick:{len(self.committed)}:{len(self.last_opponent)}','tiles':alignment}
        return available,controls

    # 2026-12-04 01:1x (user: "몬스터 우측 스크롤하며 인식률 잘 나오는지도 체크해 … 그것도 수정하고"): on 옥절's right
    # pool page 물시즈카 25011 read as 풍기오우 25013 (same face, other eye colour: NCC .894 vs .788, chroma .036 under the
    # .06 limit), so the page held 25013 twice and a pick could tap the wrong element. Owned element variants of the
    # read monster are re-decided by the tile's colour layout (rta_local.portraits.tile_distance, as for replay popups);
    # the switch needs VARIANT_TILE_MARGIN, measured on saved pool pages of all three accounts.
    VARIANT_TILE_MARGIN=.8

    def pool_variant(self,tile,identity):
        try:
            family=self.__dict__.setdefault('variant_families',{})
            if identity not in family:
                family[identity]=[k for k in self.portraits if k!=identity and k[:-1]==identity[:-1]]
            if not family[identity]:return identity
            from rta_local.portraits import tile_distance
            own=tile_distance(tile,identity)
            if own is None:return identity
            other=[(d,k) for k in family[identity] for d in (tile_distance(tile,k),) if d is not None]
            if not other:return identity
            best,key=min(other)
            if own-best<self.VARIANT_TILE_MARGIN:return identity
            note=(getattr(self,'roster_match',None),identity,key)
            if self.__dict__.get('variant_note')!=note:
                self.variant_note=note
                logging.getLogger('swmanager').info('%s pool variant: %s read as %s by tile colours (%.2f vs %.2f)',
                                                    self.account,identity,key,own,best)
            return key
        except Exception:
            logging.getLogger('swmanager').exception('%s pool variant check failed',self.account)
            return identity

    @staticmethod
    def reconcile_checked(checked,own_ids):
        """A checked pool id missing from our large portraits, whose owned same-family variant is there, is that variant."""
        return [next((j for j in own_ids if j!=i and j[:-1]==i[:-1] and j not in checked),i) if i not in own_ids else i
                for i in checked]

    def arm_pool_alignment(self,direction,proof,sent_at):
        """Temporary visual references only; never a saved input coordinate."""
        tiles=getattr(self,'pool_alignment_tiles',{})
        if (self.account!='account2' or proof.get('account')!=self.account
                or proof.get('stage')!='pick' or proof.get('verified') is not True
                or proof.get('match_id')!=tiles.get('match_id')
                or proof.get('stage_id')!=tiles.get('stage_id')):return
        chosen=[]
        for tile in sorted(tiles.get('tiles',()),key=lambda tile:tile['x'],reverse=direction=='right'):
            if any(old['identity']==tile['identity'] for old in chosen):continue
            chosen.append(tile)
            if len(chosen)==2:break
        if len(chosen)!=2:return
        self.pool_alignment_pending={'account':self.account,'match_id':proof['match_id'],
            'stage_id':proof['stage_id'],'sent_at':sent_at,'attempts':0,'last_stamp':None,'anchors':chosen}
        self.pool_alignment_tiles={}

    def recover_pool_alignment(self,im,cells):
        pending=getattr(self,'pool_alignment_pending',None)
        if not pending:return None
        stamp=getattr(self,'pool_frame_stamp',None)
        scope=(self.account,getattr(self,'roster_match',None),
               f'pick:{len(self.committed)}:{len(self.last_opponent)}')
        if (scope!=(pending['account'],pending['match_id'],pending['stage_id'])
                or getattr(self,'pool_caption_phase',None)!='pick'
                or not isinstance(stamp,(int,float)) or stamp-pending['sent_at']>2):
            self.pool_alignment_pending=None;return None
        # Neither a prefetched pre-swipe frame nor the initial carousel motion
        # consumes either of the two bounded alignment attempts.
        if stamp-pending['sent_at']<.4 or pending['last_stamp']==stamp:return None
        pending['last_stamp']=stamp;pending['attempts']+=1
        origins=[];evidence=[]
        for anchor in pending['anchors']:
            patch=anchor['patch'].astype(np.float32);y=anchor['y']
            scene=im[y+18:y+58].astype(np.float32)
            if patch.shape!=(40,44,3) or float(patch.std())<10:break
            scores=cv2.matchTemplate(scene,patch,cv2.TM_CCOEFF_NORMED)[0]
            x=int(scores.argmax());score=float(scores[x]);other=scores.copy()
            other[max(0,x-12):x+13]=-1
            actual=scene[:,x:x+44]
            gain=float((actual*patch).sum()/max(1,(patch*patch).sum()))
            error=float(np.abs(actual-patch*gain).mean())/255/max(.35,gain)
            if score<.94 or score-float(other.max())<.06 or not .70<=gain<=1.35 or error>.065:break
            origins.append((x-18)%84)
            evidence.append({'identity':anchor['identity'],'row':y,'peak':x,'score':round(score,4)})
        candidate=None
        if len(origins)==2:
            delta=(origins[1]-origins[0]+42)%84-42
            if abs(delta)<=2:
                origin=round(origins[0]+delta/2)%84;known=set()
                # One nominated alignment, at most 22 current identities.
                # Never run the full recognizer for all 84 possible offsets.
                for x,y in cells(origin):
                    identity,gain=self.identity(im[y:y+73,x:x+73])
                    if identity is not None and gain is not None and gain>=.70:known.add(identity)
                    if len(known)>=6:candidate=origin;break
        self.pool_alignment_evidence={'stage_id':pending['stage_id'],'attempt':pending['attempts'],
            'origin':candidate,'anchors':evidence,'verified':candidate is not None}
        if candidate is not None or pending['attempts']>=2:self.pool_alignment_pending=None
        return candidate

    def pool_grid(self,im):
        if not self.profile.get('local_draft_protocol'):
            return [(154+84*c,387+82*r) for r in range(2) for c in range(10)]
        origin=getattr(self,'pool_origin',70)
        def cells(start):
            # The leftmost partly clipped portrait is not a full pick tile.
            first=start if start>=70 else start+84
            return [(first+84*c,387+82*r) for r in range(2) for c in range(11) if first+84*c+73<=1000]
        recovered=self.recover_pool_alignment(im,cells) if self.account=='account2' else None
        if recovered is not None:origin=recovered
        def count(start):return sum(self.identity(im[y:y+73,x:x+73])[0] is not None for x,y in cells(start))
        known=count(origin)
        if known<10:
            # A swipe-recovered origin (e.g. 19) must not outlive its page:
            # it carried into later matches and blanked every pool tile.
            for other in (70,82):
                if other==origin:continue
                found=count(other)
                if found>known:origin,known=other,found
        if known<6:
            # 2026-11-27 20:34 account2 (29th match): after a right swipe the last pool page stopped at origin 39
            # (a half-cut first column), the two-anchor alignment failed and 70/82 read 0 of 22 tiles -> the frame
            # stayed unverified and the game auto-picked picks 4-5. Measure the origin from the tile borders.
            try:
                edge=self.edge_pool_origin(im)
                if edge is not None and edge not in (origin,70,82):
                    found=count(edge)
                    if found>known:origin,known=edge,found
            except Exception:
                logging.getLogger('swmanager').exception('%s pool edge origin failed',self.account)
        self.pool_origin=origin
        return cells(origin)

    @staticmethod
    def edge_pool_origin(im):
        """Pool tile origin (0..83) from the periodic vertical tile borders (84 px pitch, 73 px tiles)."""
        band=np.asarray(im[390:455],dtype=np.float32)
        if band.ndim!=3 or band.shape[1]<200:return None
        g=np.abs(np.diff(band.mean(2),axis=1)).sum(0)
        best,score=None,-1.0
        for o in range(84):
            xs=range(o-84,g.shape[0],84)
            v=float(sum(g[x] for x in xs if 0<=x<g.shape[0])+sum(g[x+72] for x in xs if 0<=x+72<g.shape[0]))
            if v>score:best,score=o,v
        return best

    @staticmethod
    def health(image,memo=None):
        """Read only ally bars with independent green HP / cyan ATB evidence (+ remembered bar edges)."""
        im=normalized(image);r,g,b=im[...,0].astype(float),im[...,1].astype(float),im[...,2].astype(float)
        blue=((b>100)&(g>95)&(r<100)&(b>r*1.5)).astype(np.uint8)
        blue[:180]=0;blue[420:]=0
        _,_,stats,_=cv2.connectedComponentsWithStats(blue)
        units=[]
        for x,y,w,h,area in stats[1:]:
            if not (45<=w<=120 and 2<=h<=9 and area>w):continue
            y0=max(180,y-15);above=im[y0:y,max(0,x-3):min(1000,x+115)]
            green=(above[...,1]>95)&(above[...,1]>above[...,0]*1.3)&(above[...,2]<120)
            rows=green.sum(1)
            if not len(rows) or rows.max()<4:continue
            row=int(rows.argmax());xs=np.where(green[row])[0]
            if not len(xs) or xs.min()>12:continue
            hp=min(1,(xs.max()-xs.min()+1)/HP_BAR_FULL_PIXELS)
            point=[int(x+50),int(y+35)]
            if any(abs(point[0]-u['point'][0])+abs(point[1]-u['point'][1])<30 for u in units):continue
            units.append({'id':'ally:'+str(len(units)),'hp':hp,'point':point,
                          'bar':[int(max(0,x-3)+xs.min()),int(y0+row)],   # design 25: ally status strip anchor
                          'alive':True,'selectable':True,'affinity':'unknown'})
        # 2026-11-26 (peer: only 2-3 of 4 allies per frame; 옥절 9th match 1-2 of 4 on 39 of 57 turn
        # frames): the cyan ATB had to be >= 45 px, so an ally with a low attack gauge (it just acted)
        # was missing. An ally bar's LEFT EDGE stays put in a match (it bobs vertically): once a bar was
        # confirmed by its gauge it is remembered (memo, per match), and a green bar starting at that
        # edge counts as that ally whatever its gauge shows.
        if memo is not None:
            # a refinement must never stop the worker (2026-11-26 14:00 KeyError lesson): on any error
            # the gauge-confirmed units stand as before
            base=list(units)
            try:
                tick=(max((k[2] for k in memo if len(k)>2),default=0))+1
                kept=[]
                for u in sorted(units,key=lambda u:u['bar'][0]):
                    bx,by=u['bar']
                    # a bar starting inside a known ally bar on its row is a piece (effect / text over it)
                    if any(abs(k[1]-by)<=12 and k[0]+5<bx<=k[0]+HP_BAR_FULL_PIXELS for k in memo):continue
                    slot=next((k for k in memo if abs(k[0]-bx)<=5 and abs(k[1]-by)<=35),None)
                    if slot is None:
                        over=next((k for k in memo if abs(k[1]-by)<=12 and bx<k[0]<=bx+HP_BAR_FULL_PIXELS),None)
                        if over is not None:over[:]=[bx,by,tick]   # the true left edge is the leftmost
                        else:memo.append([bx,by,tick])
                    else:slot[1]=by;slot[2:]=[tick]
                    kept.append(u)
                units[:]=kept
                green=((g>95)&(g>r*1.35)&(b<120)).astype(np.uint8)
                green[:180]=0;green[460:]=0
                _,_,gstats,_=cv2.connectedComponentsWithStats(green)
                for x,y,w,h,area in gstats[1:]:
                    if not (3<=w<=105 and 5<=h<=12 and w>=h*1.5 and area>=w*1.5):continue
                    slot=next((k for k in memo if abs(k[0]-x)<=5 and abs(k[1]-(y+h//2))<=35),None)
                    if slot is None:continue
                    slot[2:]=[tick]
                    point=[int(x+50),int(y+h+1+35)]
                    if any(abs(u['bar'][0]-x)<=5 and abs(u['bar'][1]-(y+h//2))<=35 for u in units):continue
                    units.append({'id':'ally:'+str(len(units)),'hp':min(1,w/HP_BAR_FULL_PIXELS),'point':point,
                                  'bar':[int(x),int(y+h//2)],'alive':True,'selectable':True,'affinity':'unknown'})
                # keep the 8 most recently seen ally bar edges (newest were dropped before, 2026-11-26 14:20)
                if len(memo)>8:
                    memo.sort(key=lambda k:-(k[2] if len(k)>2 else 0));del memo[8:]
            except Exception:
                logging.getLogger('swmanager').exception('ally bar memory failed; gauge-confirmed allies used')
                units[:]=base
            before=list(units)
            try:
                units[:]=WorldScreenAdapter.fill_ally_columns(im,units,memo)
            except Exception:
                logging.getLogger('swmanager').exception('ally column fill failed; bars read above used')
                units[:]=before
        return units

    # 2026-12-03 design 34 D1 (R3 첫 턴 아군 4마리 72~80%): ally HP bars start in 4 fixed screen columns (bar left edge at
    # 1000 px, measured on 2,022 own-turn frames of 11-29~12-02, three accounts; the 8 px spread is the monster size).
    # On the first own turn the cyan gauges are short or empty and floating '면역 / 공격 게이지 증가' text splits them,
    # so the gauge-confirmed reader saw 4 of 4 allies on ~51% of first-turn frames (memo still empty).
    ALLY_COLUMNS=((86,106),(262,283),(483,504),(723,742))
    ALLY_COLUMN_Y=(200,390)

    @staticmethod
    def fill_ally_columns(im,units,memo=None):
        """An empty ally column takes a green HP fill that starts in it and has the bar's structure: the level badge's
        white digits right left of it and a gauge track (cyan or dark) right under it. Never more than 4 allies."""
        cols=WorldScreenAdapter.ALLY_COLUMNS
        if len(units)>=len(cols):return units
        have={i for u in units for i,(a,b) in enumerate(cols) if a-20<=u['bar'][0]<=b+20}
        if len(have)==len(cols):return units
        # 2026-12-03 11:47: the colour mask covers the ally band only (+4~6 ms per describe on every frame with < 4
        # allies when it covered the whole frame); components are the same — rows outside the band were zeroed before.
        y0,y1=WorldScreenAdapter.ALLY_COLUMN_Y
        band=im[y0:y1]
        r,g,b=band[...,0].astype(float),band[...,1].astype(float),band[...,2].astype(float)
        green=((g>95)&(g>r*1.35)&(b<120)).astype(np.uint8)
        _,_,gstats,_=cv2.connectedComponentsWithStats(green)
        added=[]
        for i,(a,bb) in enumerate(cols):
            if i in have or len(units)+len(added)>=len(cols):continue
            best=None
            for x,y,w,h,area in gstats[1:]:
                x,y,w,h,area=int(x),int(y)+y0,int(w),int(h),int(area)
                if not (a-2<=x<=bb+2 and 10<=w<=95 and 5<=h<=12 and w>=h*1.5 and area>=w*1.5):continue
                badge=im[max(0,y-6):y+h+8,max(0,x-27):max(0,x-3)]
                if badge.size==0 or int((badge.min(2)>205).sum())<10:continue
                band=im[y+h:y+h+4,x+2:x+42].astype(float)
                if band.size==0:continue
                br,bg,bb_=band[...,0],band[...,1],band[...,2]
                if not (((bb_>100)&(bg>95)&(br<100)&(bb_>br*1.5)).sum()>=3 or band.mean()<135):continue
                if best is None or w>best[2]:best=(x,y,w,h)
            if best is None:continue
            x,y,w,h=best
            added.append({'id':'ally:'+str(len(units)+len(added)),'hp':min(1,w/HP_BAR_FULL_PIXELS),'point':[x+50,y+h+1+35],
                          'bar':[x,y+h//2],'alive':True,'selectable':True,'affinity':'unknown'})
        if len(units)+len(added)<len(cols):
            try:
                added+=WorldScreenAdapter.ally_rows_fallback(im,units+added,memo)
            except Exception:
                logging.getLogger('swmanager').exception('ally row fallback failed; column fill used')
        return units+added if added else units

    ALLY_ROW_MIN_COVER=.40

    @staticmethod
    def ally_rows_fallback(im,units,memo=None):
        """2026-12-03 10:5x design 34 D1 (R3, new matches 22/25): green status text over a bar ('면역', '저항', '공격 게이지
        증가') merges with the fill into one tall blob, so the shape test above fails. Per row instead: >= 3 consecutive rows
        whose green covers >= 40% of the column's bar span, the level badge's white digits left of it and the cyan gauge
        within 6 rows under it. HP from the BRIGHT fill only (the text is a darker olive green and runs past it). Only for a
        column with no gauge-confirmed bar in this match yet (memo) — first sightings, where allies are nearly always full:
        on 697 bars both readers saw, hp error p50 0.012 / p90 0.024, but 3.6% read >= 0.2 high."""
        cols=WorldScreenAdapter.ALLY_COLUMNS
        have={i for u in units for i,(a,b) in enumerate(cols) if a-20<=u['bar'][0]<=b+20}
        seen={i for k in (memo or ()) for i,(a,b) in enumerate(cols) if a-20<=k[0]<=b+20}
        y0,y1=WorldScreenAdapter.ALLY_COLUMN_Y
        sub=im[y0:y1].astype(np.int16)
        green=(sub[...,1]>95)&(sub[...,1]*100>sub[...,0]*135)&(sub[...,2]<120)
        added=[]
        for i,(a,bb) in enumerate(cols):
            if i in have or i in seen or len(units)+len(added)>=len(cols):continue
            rows=np.nonzero(green[:,a+4:a+80].mean(1)>=WorldScreenAdapter.ALLY_ROW_MIN_COVER)[0]
            runs=[]
            for y in rows.tolist():
                if runs and y==runs[-1][1]+1:runs[-1][1]=y
                else:runs.append([y,y])
            best=None
            for s,e in runs:
                n=e-s+1
                if n<3 or n>14:continue
                ys,ye=s+y0,e+y0
                lo=max(0,a-6)
                seg=im[ys:ye+1,lo:a+125].astype(np.int16)
                bright=((seg[...,1]>165)&(seg[...,1]*100>seg[...,0]*160)&(seg[...,2]<130)).sum(0)>=2
                if not bright.any():continue
                left=lo+int(np.argmax(bright))                # the bright fill starts at the bar's true left edge
                if not (a-2<=left<=bb+2):continue
                badge=im[max(0,ys-6):ye+8,max(0,left-27):max(0,left-3)]
                if badge.size==0 or int((badge.min(2)>205).sum())<10:continue
                track=False
                for dy in range(1,7):
                    band=im[ye+dy:ye+dy+3,left+2:left+42].astype(np.int16)
                    if band.size==0:break
                    if int(((band[...,2]>100)&(band[...,1]>95)&(band[...,0]<100)&(band[...,2]*10>band[...,0]*15)).sum())>=6:
                        track=True;break
                if not track:continue
                filled=np.nonzero(bright[left-lo:left-lo+95])[0]
                width=int(filled.max())+1 if filled.size else 0
                if width<4:continue
                if best is None or n>best[0]:best=(n,left,ys,ye,width)
            if best is None:continue
            n,left,ys,ye,width=best
            added.append({'id':'ally:'+str(len(units)+len(added)),'hp':min(1,width/HP_BAR_FULL_PIXELS),
                          'point':[left+50,ye+1+35],'bar':[left,ys+n//2],'alive':True,'selectable':True,
                          'affinity':'unknown'})
        return added

    def note_turn_pending(self,pil,match,panel):
        """2026-11-28 (user: "실레나 오늘자로그 검수해서 개선"): 271 target taps of 11-28 were rejected as
        fresh_unverified stage=turn_pending, 9 in 10 right after a skill-2 tap (many monsters), 3-14 s lost per turn.
        No frame of that state existed (evidence was saved only for a verified panel). Read-only evidence: one frame
        per turn that stays turn_pending >= 0.8 s after a skill was chosen, at most 30 per account per day."""
        try:
            sel=self.controller.data.get('selection') or {}
            if not self.own_turn or sel.get('token')!=str(match)+':turn:'+str(self.turn_number):
                self.turn_pending_since=None
                return
            key=(str(match),self.turn_number)
            since=self.__dict__.get('turn_pending_since')
            if not since or since[0]!=key:
                self.turn_pending_since=(key,time.monotonic())
                return
            if time.monotonic()-since[1]<.8:return
            done=self.__dict__.setdefault('turn_pending_saved',[])
            day=time.strftime('%Y%m%d');count=self.__dict__.setdefault('turn_pending_count',{})
            if key in done or count.get(day,0)>=30:return
            done.append(key);del done[:-50];count.clear() if day not in count else None
            count[day]=count.get(day,0)+1
            meta=json.loads(json.dumps({'kind':'turn_pending_after_skill','account':self.account,'turn':self.turn_number,
                                        'selection':dict(sel),'panel':panel},default=str))
            from .world_arena_live import FRAME_POOL,save_evidence
            FRAME_POOL.submit(save_evidence,self.root/'qa-native/world-arena-runtime'/str(match)/('turn-pending-'+str(self.turn_number)),
                              pil.copy(),meta)
        except Exception:
            if not self.__dict__.get('turn_pending_error'):
                self.turn_pending_error=True
                logging.getLogger('swmanager').exception('%s turn_pending evidence failed',self.account)

    def describe(self,image,captured_at):
        started=time.perf_counter()
        frame=self._describe(image,captured_at)
        self.last_stage_seen=frame.get('stage')   # design 29 B: the banner watcher runs off our input turn
        if getattr(self,'combat',False) and frame.get('stage') in ('animation','turn_pending','turn'):
            self.watch_skill_banner(image)
        if frame.get('stage')=='result' and frame.get('result') in ('victory','defeat'):
            # Design 25 §15.2: the match log gets its win/loss label for weight learning.
            publisher=self.__dict__.get('threat_publisher')
            if publisher is not None:publisher.submit('finish',frame['result'])
        elapsed=(time.perf_counter()-started)*1000
        self.metrics['descriptions']+=1;self.metrics['maximum_ms']=max(self.metrics['maximum_ms'],elapsed)
        # 2026-11-26: latency evidence for stale_frame (MAX_FRAME_AGE 0.25 s): describe time and the frame's
        # age when describe started, logged as p50/p90/max every 150 frames.
        timing=self.__dict__.setdefault('timing',{'total':[],'age':[]})
        timing['total'].append(elapsed)
        try:timing['age'].append(max(0.0,(time.monotonic()-float(captured_at))*1000-elapsed))
        except (TypeError,ValueError):pass
        if len(timing['total'])>=150:
            def q(v,p):
                v=sorted(v);return round(v[min(len(v)-1,int(p*len(v)))]) if v else None
            stages=' '.join('%s=%s/%s'%(k,q(v,.5),q(v,.9)) for k,v in sorted(timing.items()) if k not in ('total','age') and v)
            logging.getLogger('swmanager').info('%s describe timing ms p50/p90/max total=%s/%s/%s age_at_start=%s/%s %s',
                self.account,q(timing['total'],.5),q(timing['total'],.9),round(max(timing['total'])),
                q(timing['age'],.5),q(timing['age'],.9),stages)
            self.timing={'total':[],'age':[]}
        self.last_frames.append({k:frame.get(k) for k in ('stage','stage_id','verified','actor_com2us_id','selected_skill','confirm_enabled')})
        self.last_frames=self.last_frames[-30:]
        return frame

    @staticmethod
    def prefer_alternate(primary,alternate,primary_opp,alternate_opp):
        """Draft layout: the boxes that see more occupied slots; on a tie, the ones that NAME more slots.
        2026-12-04 (옥절 487efdad 08:54, 7a5a76ef 09:18): second picker's first turn — one opponent portrait read as
        'opponent:3' (unnamed) in the primary boxes and as 'opponent:0' (named 15713 / 13812) in the alternate boxes.
        The 1:1 tie kept primary, the name never came, and after the 3 s name wait our first pick was decided as if
        no opponent had picked (draft policy opponents=[])."""
        a,p=len(alternate)+len(alternate_opp),len(primary)+len(primary_opp)
        if a!=p:return a>p
        named=lambda rows:sum(1 for r in rows if r.get('monster_id'))
        return named(alternate)+named(alternate_opp)>named(primary)+named(primary_opp)

    def _stage(self,name,t0):
        timing=self.__dict__.setdefault('timing',{'total':[],'age':[]})
        timing.setdefault(name,[]).append((time.perf_counter()-t0)*1000)

    def _describe(self,image,captured_at):
        im=normalized(image);pil=Image.fromarray(im)
        # Full-resolution frame for small status icons (buff/debuff names).
        self.raw_frame=image if isinstance(image,Image.Image) else pil
        self.pool_frame_stamp=captured_at
        self.pool_alignment_tiles={}
        pending_alignment=getattr(self,'pool_alignment_pending',None)
        if pending_alignment and (pending_alignment['account']!=self.account
                                  or captured_at-pending_alignment['sent_at']>2):
            self.pool_alignment_pending=None
        pending=self.controller.budget.data.get('pending')
        if not pending and self.queue_id in self.controller.budget.data.get('results',[]):self.queue_id=uuid.uuid4().hex
        match=pending['id'] if pending else self.queue_id
        if getattr(self,'roster_match',None)!=match:
            # 2026-11-26 15:19: the turn counter only reset at process start (옥절 033746 began at turn 23).
            # Reset on a real match change only (a fresh adapter already starts at 0).
            if getattr(self,'roster_match',None) is not None:self.turn_number=0
            self.roster_match=match;self.final_roster=[]
            self.panel.monster_ids=list(self.favorites)
            self.pool_alignment_pending=None;self.pool_alignment_tiles={}
        size=list(image.size)
        def points(controls):
            return {kind:({str(k):[round(p[0]*size[0]/1000),round(p[1]*size[1]/562)] for k,p in value.items()}
                          if isinstance(value,dict) else [round(value[0]*size[0]/1000),round(value[1]*size[1]/562)])
                    for kind,value in controls.items()}
        def frame(stage,verified=True,**fields):
            controls=fields.pop('controls',{})
            return {'account':self.account,'match_id':match,'captured_at':captured_at,
                    'size':size,'stage':stage,'stage_id':fields.pop('stage_id',stage),
                    'verified':verified,'controls':points(controls),**fields}
        deferred=self.controller.data.get('deferred_result')
        if all(n in self.vision.spec and self.vision.hit(pil,n)
               for n in ('spectator_notice_body','spectator_notice_yes','spectator_notice_no')):
            return frame('spectator_notice',controls={'decline_spectator':[591,374]})
        # 2026-11-26 09:38 account2 (10th match): '전투 정보 동기화에 실패하여 전투가 종료됩니다. 전투 결과는
        # 반영되지 않습니다.' was not recognised and the account sat on it for 29 minutes. It is a void result:
        # close it (확인); the lobby wings check then retires the match uncounted.
        if pending and all(n in self.vision.spec and self.vision.hit(pil,n)
                           for n in ('sync_failed_body','sync_failed_confirm')):
            return frame('result',stage_id='sync_failed',result='void',wings=None,controls={'close_result':[500,338]})
        if pending and deferred:
            badge=im[150:350,350:650]
            gold=(badge[...,0]>170)&(badge[...,1]>120)&(badge[...,2]<120)
            if gold.mean()>.12:
                notice=self.vision.caption(pil,(350,350,650,395))
                if '승급' in notice or '강등' in notice:
                    return frame('result',stage_id='rank_notice',result=deferred['result'],wings=None,
                                 controls={'close_result':[500,300]})
        if all(n in self.vision.spec and self.vision.hit(pil,n)
               for n in ('engraving_warning_body','engraving_warning_cancel')):
            # 2026-12-16 09:35 account2: the label became '7일간 다시 보지 않기' (shorter) and the square moved
            # 10 px right (383-404 -> 393-413); the old fixed box read 'unknown' and World Arena sat on the dialog.
            # Find the square by its two vertical edges (19-22 px apart), else keep the old place.
            region=im[316:342,376:430]
            edge=((region[...,0]>150)&(region[...,1]>130)&(region[...,2]>85)).sum(0)
            pairs=[(int(edge[l]+edge[r]),l+376) for l in range(0,25) for r in range(l+19,min(len(edge),l+23))
                   if edge[l]>=12 and edge[r]>=12]
            left=max(pairs)[1] if pairs else 383
            box=im[318:340,left:left+23]
            yellow=(box[...,0]>180)&(box[...,1]>150)&(box[...,2]<120)
            border=(box[...,0]>150)&(box[...,1]>130)&(box[...,2]>85)
            state='checked' if yellow.mean()>.12 else 'unchecked' if border.mean()>.10 else 'unknown'
            allowed=self.profile.get('allow_incomplete_engraving') is True
            controls={}
            if allowed and state=='unchecked':controls['remember_notice']=[left+11,329]
            if allowed and state=='checked':controls['confirm_notice']=[412,390]
            return frame('engraving_warning',allowed and state!='unknown',remember_state=state,
                         allow_incomplete_engraving=allowed,confirm_enabled=state=='checked',controls=controls)
        quit_path=self.vision.root/'quit-victory.png'
        if pending and quit_path.exists():
            if not hasattr(self,'quit_victory'):
                self.quit_victory=np.asarray(Image.open(quit_path).convert('RGB'),np.float32)
            text=im[202:250,312:685].astype(np.float32)
            button=im[317:358,434:565]
            gold=(button[...,0]>160)&(button[...,1]>110)&(button[...,2]<150)
            if (gold.mean()>.4 and 1-float(abs(text-self.quit_victory).mean())/255>.975):
                return frame('result',result='victory',wings=None,controls={'close_result':[500,338]})
        # Three independent RTA lobby anchors. The queue control is never
        # returned for a vaguely similar normal Arena or dungeon view.
        if all(self.vision.hit(pil,n) for n in ('lobby_title','ranking','challenge')):
            bank_path=self.vision.root/'wings-digits.json'
            revision=bank_path.stat().st_mtime_ns if bank_path.exists() else 0
            if revision!=getattr(self,'wings_bank_revision',None):
                extra=json.loads(bank_path.read_text()) if revision else {}
                self.vision.wings_bank={k:np.asarray(list(self.vision.bank.get(k,[]))+extra.get(k,[]),dtype=bool)
                                        for k in self.vision.bank.keys()|extra.keys()}
                self.wings_bank_revision=revision
            lobby=self.vision.facts(image)
            if lobby.get('wings') is None:
                from .numeric import _read_text
                import re
                crop=pil.crop((53,532,125,551));readings=[]
                for fraction in (.50,.55,.60,.65,.70,.75,.80,.85,.90,.95):
                    value=_read_text(crop,self.vision.wings_bank,fraction,digit_minimum=.72,margin=.08)
                    ratio=re.fullmatch(r'(\d{1,2})/30',value or '')
                    if ratio and 0<=int(ratio[1])<=30:readings.append(int(ratio[1]))
                if len(readings)>=3 and len(set(readings))==1:lobby['wings']=readings[0]
                else:
                    for method in (Image.Resampling.BICUBIC,Image.Resampling.BILINEAR):
                        alternate=self.vision.facts(image.resize((1000,562),method))
                        if type(alternate.get('wings')) is int:readings.append(alternate['wings'])
                    if readings and len(set(readings))==1:lobby['wings']=readings[0]
                if lobby.get('wings') is None and not getattr(self,'unread_wings_saved',False):
                    self.unread_wings_saved=True
                    from .world_arena_live import FRAME_POOL
                    path=self.root/'qa-native/world-arena-20261031'/('unread-wings-'+self.account+'.png')
                    FRAME_POOL.submit(crop.save,path)
                    logging.getLogger('swmanager').warning('%s unread RTA wings candidates=%s',self.account,readings)
            if pending is None:
                self.combat=False;self.committed=[];self.last_opponent=();self.own_turn=False
            # 2026-12-04 practice budget: the green 일반전 (normal match) button under 랭킹전, same lobby anchors.
            practice=getattr(getattr(self.controller,'budget',None),'data',{}).get('practice') is True
            controls={'queue':[862,331] if practice else [863,253]}
            if pending is None:controls['leave_world_arena']=[948,517]
            return frame('lobby',type(lobby.get('wings')) is int,mode='practice' if practice else 'ranking',
                         wings=lobby.get('wings'),controls=controls)
        if not pending:return frame('unknown',False)
        label_box=self.vision.spec['result_world']['roi']
        actual=np.asarray(pil.crop(label_box));reference=self.vision.templates['result_world']
        am=((actual.min(2)>150)&(actual.max(2)-actual.min(2)<100)).astype(np.uint8)
        rm=((reference.min(2)>150)&(reference.max(2)-reference.min(2)<100)).astype(np.uint8)
        label_match=(rm.sum()>50 and .7<am.sum()/rm.sum()<1.5
                     and np.logical_and(am,cv2.dilate(rm,np.ones((3,3),np.uint8))).sum()/max(1,am.sum())>.9
                     and np.logical_and(rm,cv2.dilate(am,np.ones((3,3),np.uint8))).sum()/rm.sum()>.9)
        label_match=label_match or float(cv2.matchTemplate(actual.astype(np.float32),reference,cv2.TM_CCOEFF_NORMED)[0,0])>.80
        if self.vision.hit(pil,'result_world') or label_match:
            result=self.vision.facts(image)
            if self.vision.hit(pil,'defeat_word'):result={'result':'defeat'}
            victory_path=self.vision.root/'victory-word.png'
            if victory_path.exists():
                if not hasattr(self,'victory_word'):self.victory_word=np.asarray(Image.open(victory_path).convert('RGB'),np.float32)
                text=im[66:119,321:674].astype(np.float32)
                am=(text[...,0]>170)&(text[...,1]>120)&(text[...,2]<text[...,0]*.8)
                rm=(self.victory_word[...,0]>170)&(self.victory_word[...,1]>120)&(self.victory_word[...,2]<self.victory_word[...,0]*.8)
                if (not self.vision.hit(pil,'defeat_word') and rm.sum()>100
                        and .8<am.sum()/rm.sum()<1.2 and np.logical_and(am,rm).sum()/rm.sum()>.9):result={'result':'victory'}
            draw_path=self.vision.root/'draw-word.png'
            if result.get('result') is None and draw_path.exists():
                # 2026-11-23 12:36 account3: a DRAW result was never recognized; the match
                # stayed pending (budget), later matches ran on top of it and every restart
                # restored it (startup blocked, old score shown). Same gold-word check.
                if not hasattr(self,'draw_word'):self.draw_word=np.asarray(Image.open(draw_path).convert('RGB'),np.float32)
                text=im[66:119,321:674].astype(np.float32)
                am=(text[...,0]>170)&(text[...,1]>120)&(text[...,2]<text[...,0]*.8)
                dm=(self.draw_word[...,0]>170)&(self.draw_word[...,1]>120)&(self.draw_word[...,2]<self.draw_word[...,0]*.8)
                if (not self.vision.hit(pil,'defeat_word') and dm.sum()>100
                        and .8<am.sum()/dm.sum()<1.2 and np.logical_and(am,dm).sum()/dm.sum()>.85):result={'result':'draw'}
            if result.get('result') in ('victory','defeat','draw'):
                self.combat=False
                # Any tap dismisses the result. 2026-11-11: [500,510] sits on the
                # lobby's "몬스터" button, so a retry landing after the fade-out
                # opened monster management. This sky spot is inert in the lobby.
                return frame('result',result=result['result'],wings=None,controls={'close_result':[677,156]})
            return frame('result_pending',False)
        practice_word=self.practice_result_word(im) if self.controller.budget.data.get('practice') is True else None
        if practice_word:
            # 2026-12-04 23:0x 일반전: no '월드 아레나' result panel, only the gold word centred 189 px lower
            # (evidence/practice-20261204/defeated.png). Same tap as the ranked result dismisses it.
            self.combat=False
            return frame('result',result=practice_word,wings=None,controls={'close_result':[677,156]})
        if self.vision.hit(pil,'world_title'):
            phase=self.caption_phase(im)
            self.pool_caption_phase=phase
            if phase!='pick':self.pool_alignment_pending=None
            checked=[]
            for x,y in (self.pool_grid(im) if phase not in ('ban','leader') else []):
                marker=im[y-15:y+27,x-15:x+40]
                yellow=(marker[...,0]>185)&(marker[...,1]>170)&(marker[...,2]<100)
                # A real check extends ABOVE the tile. Blond/orange hair
                # inside a portrait is not a selection acknowledgment.
                if yellow.sum()<80 or yellow[:12].sum()<12:continue
                identity,_=self.identity(im[y:y+73,x:x+73])
                if identity:identity=self.pool_variant(im[y:y+73,x:x+73],identity)
                if identity:checked.append(identity)
            # The checked pool portraits independently identify selected family
            # members whose dim roster artwork can look almost identical.
            # owned element variants stay candidates: a checked tile can still carry the other variant's id (see below)
            self.checked_favorites=({k for k in self.portraits for i in checked if k[:-1]==i[:-1]} if checked else None)
            self._layout_probe=True
            try:
                primary=self.roster(im,OWN);alternate=self.roster(im,OWN_ALTERNATE)
                primary_opp=self.roster(im,OPP,True);alternate_opp=self.roster(im,OPP_ALTERNATE,True)
            finally:self._layout_probe=False
            if (checked and not primary and not alternate
                    and len(primary_opp)==len(alternate_opp)):
                # Dim locked portraits can require the stricter local portrait
                # verifier, which is skipped during the cheap layout probe.
                # Unknown opponent slot occupancy cannot resolve this tie.
                # Re-read both own layouts and choose only positively identified
                # units; checked pool tiles alone never invent locked picks.
                primary=self.roster(im,OWN)
                alternate=self.roster(im,OWN_ALTERNATE)
            use_alternate=self.prefer_alternate(primary,alternate,primary_opp,alternate_opp)
            if phase=='leader' and len(getattr(self,'final_roster',[]))==5:
                own=[dict(r) for r in self.final_roster];opp=[]
            else:
                own=self.roster(im,OWN_ALTERNATE if use_alternate else OWN)
                opp=alternate_opp if use_alternate else primary_opp
            own_ids=[r['id'] for r in own];opp_ids=[r['id'] for r in opp]
            caption=({'pick':'몬스터선택','opponent_pick':'상대방선택','ban':'밴','leader':'리더','starting':'시작'}.get(phase,'')
                     or self.vision.caption(pil))
            confirm=self.vision.confirm(pil)
            if phase=='opponent_pick' or ('상대' in caption and '선택' in caption and '밴' not in caption):
                self.committed=own_ids;self.last_opponent=tuple(opp_ids);self.last_stage='opponent_pick'
                self.opponent_identities(im,opp,OPP_ALTERNATE if use_alternate else OPP)
                return frame('opponent_pick',own=own_ids,opponent=opp_ids,own_turn=False)
            if '시작' in caption:
                self.combat=True
                self.last_stage='animation'
                return frame('animation',own_turn=False)
            if any(word in caption for word in ('밴','제외','금지')):
                if len(own)!=5 or len(opp)!=5:return frame('ban',False)
                self.final_roster=[dict(r) for r in own]
                self.panel.monster_ids=list(own_ids)
                self.committed=own_ids;self.last_stage='ban'
                marked=[r['id'] for r in opp if r['banned']]
                selected=marked[0] if len(marked)==1 else None
                if selected and confirm:self.ban_confirm_cache=(match,selected,confirm,time.monotonic())
                cached=getattr(self,'ban_confirm_cache',None)
                # The small ban ring blinks during selection animation. Keep
                # the positively observed choice briefly while this same ban
                # action is pending; do not wait for the ring to light again.
                pending_action=self.controller.data.get('pending_action') or {}
                if (not selected and confirm and cached and len(cached)>3
                        and cached[0]==match and cached[1] in opp_ids
                        and time.monotonic()-cached[3]<.75
                        and pending_action.get('kind')=='ban' and pending_action.get('value')==cached[1]):
                    selected=cached[1]
                if (not selected and not confirm and cached and cached[0]==match and cached[1] in opp_ids
                        and self.disabled_confirm(im,cached[2])):selected=cached[1]
                if selected:
                    # 2026-11-26 19:21 (옥절 a28f5d7a): the confirmed red ban mark was never read in the ban stage,
                    # so the design-29 position identity had no banned slot and stayed off. Our own ban choice is
                    # remembered as the fallback.
                    choices=self.__dict__.setdefault('match_ban_choice',{});choices[match]=selected
                    if len(choices)>8:choices.pop(next(iter(choices)))
                controls={'ban':{r['id']:r['point'] for r in opp}}
                if confirm:controls['confirm_ban']=confirm
                monster_ids=self.opponent_identities(im,opp,OPP_ALTERNATE if use_alternate else OPP,stage='ban')
                return frame('ban',own_turn=bool(confirm or not selected),opponent=opp_ids,own=own_ids,selected_ban=selected,
                             monster_ids=monster_ids,roster_identity_verified=bool(monster_ids),
                             confirm_enabled=bool(confirm),controls=controls)
            if '리더' in caption:
                if len(getattr(self,'final_roster',[]))==5:
                    # Picks are locked once ban begins. Selection glow changes
                    # portrait colors; keep those verified identities and read
                    # only the current ban/leader marker from each fixed slot.
                    own=[dict(r) for r in self.final_roster]
                    for r in own:
                        x,y=r['point'];portrait=im[y-42:y+43,x-42:x+43]
                        r['banned']=self.red_mark(portrait);r['leader']=self.red_mark(portrait,True)
                    if not any(r['banned'] for r in own) and hasattr(self,'ban_variant'):
                        candidates=[]
                        for r in own:
                            x,y=r['point'];mark=self.red_region(im[y-42:y+43,x-42:x+43])
                            score=0
                            if 60<=mark.sum()<=260:
                                _,score,_,_=cv2.minMaxLoc(cv2.matchTemplate(np.pad(mark,6).astype(np.float32),self.ban_variant.astype(np.float32),cv2.TM_CCORR_NORMED))
                            candidates.append((score,r))
                        candidates.sort(key=lambda pair:pair[0],reverse=True)
                        if candidates[0][0]>.55 and candidates[0][0]-candidates[1][0]>.25:
                            candidates[0][1]['banned']=True
                remaining=[r['id'] for r in own if not r['banned']]
                if len(remaining)!=4:
                    if time.monotonic()-getattr(self,'leader_debug_at',0)>3:
                        self.leader_debug_at=time.monotonic()
                        logging.getLogger('swmanager').warning('%s RTA leader unavailable roster=%s frozen=%s',self.account,
                            [(r['id'],r['banned']) for r in own],len(getattr(self,'final_roster',[])))
                    return frame('leader',False)
                self.last_stage='leader'
                self.panel.monster_ids=list(remaining)
                self.combat=True
                marked=[r['id'] for r in own if r['leader'] and not r['banned']]
                selected=marked[0] if len(marked)==1 else None
                eligible=self.controller.planner.leader_candidates(remaining,arena_only=True)
                button=im[10:43,625:720]
                enabled=(button[...,0]>150)&(button[...,1]>100)&(button[...,2]<150)&(button[...,0]>button[...,2]*1.25)
                if enabled.mean()>.35:confirm=[672,28]
                if selected:
                    self.leader_choice_cache=(match,selected,time.monotonic())
                else:
                    cached=getattr(self,'leader_choice_cache',None)
                    if (not marked and confirm and cached and cached[0]==match and cached[1] in remaining
                            and time.monotonic()-cached[2]<.75):selected=cached[1]
                controls={'leader':{r['id']:r['point'] for r in own if not r['banned']}}
                if confirm:controls['confirm_leader']=confirm
                # 2026-11-30 17:25 (user: 상대가 밴한 우리 몬스터를 드래프트 기록에): the banned marks read above, for the
                # draft-reasons 'leader' record (policy.LocalController). No input decision uses it.
                return frame('leader',own_turn=bool(confirm or not selected),remaining=remaining,selected_leader=selected,
                             banned_own=[r['id'] for r in own if r['banned']],
                             leader_eligible=eligible,leader_selectable=remaining,
                             confirm_enabled=bool(confirm),controls=controls)
            is_pick=(phase=='pick' or ('몬스터' in caption and '선택' in caption and '상대' not in caption and '리더' not in caption))
            if is_pick:
                if self.profile.get('local_draft_protocol'):
                    expected={0:0,1:0,2:1,3:2,4:3,5:4}.get(len(opp_ids))
                    if expected is not None:
                        dim=[r['id'] for r in own if r.get('gain') is not None and r['gain']<.7]
                        if expected==0:self.committed=[]
                        elif len(own_ids)==expected:self.committed=list(own_ids)
                        elif len(dim)==expected:self.committed=dim
                    self.last_opponent=tuple(opp_ids)
                elif tuple(opp_ids)!=self.last_opponent:
                    self.committed=own_ids;self.last_opponent=tuple(opp_ids)
                tentative=[identity for identity in own_ids if identity not in self.committed]
                if self.profile.get('local_draft_protocol'):
                    # A checked, identified pool tile is an independent ACK
                    # when the newly filled large portrait is still glowing.
                    # 2026-12-04 01:01 옥절 da6a465b pick:2:3: the checked 물시즈카 25011 tile read as 풍기오우 25013 (the
                    # yellow check cuts the colour gap to .58, under the variant margin) while the large portrait read
                    # 25011 -> tentative [25011, 25013] filled both picks, confirm stayed disabled and the 5th pick timed
                    # out. A checked id absent from our portraits whose same-family variant is there is that variant.
                    checked=self.reconcile_checked(checked,own_ids)
                    tentative=list(dict.fromkeys(tentative+[i for i in checked if i not in self.committed]))
                available,coordinates=self.pool(im,tentative,opp_ids)
                page_ids=list(getattr(self,'pool_page_ids',()))
                known=[identity for identity in page_ids if identity is not None]
                pool_verified=(len(known)>=6 and len(set(known))==len(known))
                page_key=('pool-v1:'+hashlib.sha1(json.dumps(page_ids,separators=(',',':')).encode()).hexdigest()
                          if pool_verified else None)
                # Names describe the destination page, not the finger motion.
                # Both endpoints stay inside the verified portrait pool; fresh
                # dispatch resolves these points again at current resolution.
                gestures={direction:{'start':[round(a*size[0]/1000),round(430*size[1]/562)],
                                     'end':[round(b*size[0]/1000),round(430*size[1]/562)],'duration_ms':180}
                          for direction,a,b in (('right',850,250),('left',250,850))} if pool_verified else {}
                # The game enables Confirm only after its actual one/two
                # selection requirement is met. Never wait on the timer OCR.
                count=({0:1,1:2,2:2,3:2,4:2,5:1}.get(len(opp_ids),0)
                       if self.profile.get('local_draft_protocol') else len(tentative) if confirm else len(tentative)+1)
                controls={'pick':coordinates}
                if confirm:controls['confirm_pick']=confirm
                self.last_stage='pick'
                valid=(count in (1,2) and len(self.committed)+count<=5
                       and (bool(available) or bool(confirm and tentative)))
                if self.profile.get('local_draft_protocol'):
                    protocol_valid=(expected is not None and len(self.committed)==expected
                                    and set(self.committed).issubset(own_ids)
                                    and len(dim)<=expected and len(tentative)<=count)
                    if not protocol_valid:
                        return frame('draft_unknown',False,reason='draft_roster_inconsistent',
                                     own=list(self.committed),opponent=opp_ids,tentative=tentative)
                return frame('pick',valid,stage_id=f'pick:{len(self.committed)}:{len(opp_ids)}',own_turn=True,
                             own=self.committed,opponent=opp_ids,tentative=tentative,
                             monster_ids=self.opponent_identities(im,opp,OPP_ALTERNATE if use_alternate else OPP),
                             available=available,available_ordered=True,pick_count=count,
                             pool_verified=pool_verified,pool_page_key=page_key,
                             pool_page_ids=page_ids,pool_gestures=gestures,
                             pool_alignment=getattr(self,'pool_alignment_evidence',None),
                             confirm_enabled=bool(confirm),controls=controls)
            return frame('draft_unknown',False,caption=caption)
        timer_evidence=combat_timer(im)
        timer_fill=timer_evidence['fill']
        has_turn_timer=timer_evidence['present']
        # 2026-12-11 12:47 희옥 4ef95a47 (user: "희옥 방금 공격안해서 강제패배됐는데 왜이래"): a manager restart during a
        # battle left a fresh adapter (last_stage '') that never saw this match's draft, so every battle frame read
        # 'unknown' for 1 min 40 s and the game ended the match for inactivity. A fresh process whose budget still holds
        # this match as pending (queued by the previous process) may arm combat on the same independent evidence below
        # (turn timer, verified skill panel, target arrows).
        resumed=bool(pending) and self.last_stage==''
        if not self.combat and (not has_turn_timer or (self.last_stage not in
                               ('pick','ban','leader','animation','opponent_pick') and not resumed)):
            return frame('unknown',False)
        panel=self.panel.describe(im) if has_turn_timer else {}
        target_side=self.selected_target_side(panel)
        recovery_targets=None
        if not self.combat:
            # Arm combat only after an observed draft and independent skill,
            # timer and target evidence, using the same pixels for each reader.
            if panel.get('verified') is not True:return frame('unknown',False)
            recovery_targets=self.targets.describe(im,target_side=target_side)
            if not recovery_targets:return frame('unknown',False)
            self.combat=True
            if resumed:logging.getLogger('swmanager').warning('%s world_arena battle resumed after a restart (match %s)',
                                                              self.account,match)
        basic_ready=any(ready and self.controller.planner.skills[str(sid)]['slot']==1
                        for sid,ready in panel.get('ready_skills',{}).items())
        # 2026-11-29 (user: 매 턴 1초 안에 공격): right after our skill tap the turn timer is hidden for a moment while the
        # skill panel still shows the same actor. After 0.15 s that read as 'animation' (own turn dropped, turn id moved
        # on), and the target tap waited until the timer came back (1-3 s per attack). Same verified actor within 1 s
        # = still our turn; the last timer fill is kept.
        timer_grace=False
        if (not has_turn_timer and self.own_turn and panel.get('verified') is True
                and panel.get('actor_com2us_id')==self.turn_actor):
            since=self.__dict__.get('timer_grace_since')
            if since is None:since=self.timer_grace_since=time.monotonic()
            timer_grace=time.monotonic()-since<1.0
        elif has_turn_timer:
            self.timer_grace_since=None
        if timer_grace:
            timer_fill=getattr(self,'last_turn_timer',timer_fill)
        turn=panel.get('verified') is True and ((basic_ready and has_turn_timer) or timer_grace)
        if not turn:
            if has_turn_timer:
                # A temporarily obscured icon is not evidence that a turn
                # ended. Keep its ID and pending input until a real transition.
                self.turn_absent_since=None
                self.note_turn_pending(pil,match,panel)
                return frame('turn_pending',False,stage_id='turn:'+str(self.turn_number),own_turn=self.own_turn,
                             timer_evidence=timer_evidence,panel_reason=panel.get('reason'),
                             panel_ready={str(self.controller.planner.skills[str(k)]['slot']):bool(v)
                                          for k,v in (panel.get('ready_skills') or {}).items()
                                          if str(k) in self.controller.planner.skills},
                             panel_selected=panel.get('selected_skill'))
            if getattr(self,'turn_absent_since',None) is None:self.turn_absent_since=time.monotonic()
            if self.own_turn and time.monotonic()-self.turn_absent_since<.15:
                return frame('turn_pending',False,stage_id='turn:'+str(self.turn_number),own_turn=True,
                             timer_evidence=timer_evidence,panel_reason=panel.get('reason'))
            self.own_turn=False
            return frame('animation',stage_id='wait:'+str(self.turn_number),own_turn=False,
                         timer_evidence=timer_evidence,panel_reason=panel.get('reason'))
        self.turn_absent_since=None
        actor=panel['actor_com2us_id']
        timer_reset=bool(self.own_turn and self.turn_actor==actor
                         and timer_fill>getattr(self,'last_turn_timer',1)+.07)
        from .linked_skills import observed_form
        current_form=observed_form(self.controller.planner.catalog,panel['ready_skills'])
        form_changed=bool(self.own_turn and self.turn_actor==actor and current_form is not None
                          and current_form!=getattr(self,'turn_form',current_form))
        if not self.own_turn or self.turn_actor!=actor or timer_reset or form_changed:self.turn_number+=1
        self.turn_form=current_form
        self.last_turn_timer=timer_fill
        self.own_turn=True;self.turn_actor=actor
        # 2026-11-29 (user: 매 턴 1초 안에 공격): ally bars first, then the ally status scan (~450 ms) runs on the
        # vision pool in parallel with targets + enemy status instead of after them. Same frame, same cache key.
        _t0=time.perf_counter()
        ally_memo=self.__dict__.get('ally_bar_memo')
        if not ally_memo or ally_memo[0]!=match:ally_memo=self.ally_bar_memo=(match,[])
        ally_units=self.health(im,ally_memo[1])
        self._stage('health',_t0)
        ally_future=None
        cached_status=self.__dict__.get('ally_status_cache')
        if not cached_status or cached_status[0]!=(match,self.turn_number,len(ally_units)):
            from .framecache import POOL
            ally_future=POOL.submit(self.scan_ally_status,image,[tuple(u['bar']) for u in ally_units])
        _t0=time.perf_counter()   # 2026-11-26: stage timing for 'describe timing' (stale_frame evidence)
        targets=list(recovery_targets if recovery_targets is not None
                     else self.targets.describe(im,target_side=target_side))
        self._stage('targets',_t0)
        target_key=(match,self.turn_number,actor,panel.get('selected_skill'),target_side)
        if targets:
            self.arrow_target_cache=(target_key,time.monotonic(),[dict(u) for u in targets])
        elif panel.get('selected_skill') is not None:
            cached=getattr(self,'arrow_target_cache',None)
            if cached and cached[0]==target_key and time.monotonic()-cached[1]<1.5:
                # Selecting a skill can put debuff squares over its arrows.
                # Reuse only this turn's just-seen arrow, with a fresh live HP
                # bar still present underneath. Skill and side must also agree.
                for unit in cached[2]:
                    x,y=unit['arrow']
                    patch=im[max(0,y+8):min(562,y+105),max(0,x-75):min(1000,x+75)]
                    green=(patch[...,1]>95)&(patch[...,1]>patch[...,0]*1.35)&(patch[...,2]<120)
                    if green.size and green.sum(1).max()>=8:
                        targets.append(dict(unit,_cached_arrow=True))
        target_fallback=None
        if not targets and target_side!='ally':
            targets=self.targets.visible_enemy_health(im)
            if targets:target_fallback='visible_enemy_hp'
        _t0=time.perf_counter()
        # 2026-11-29 (user: 매 턴 1초 안에 공격): the dispatcher's pre-tap check (fast_verify) re-reads stage, panel and
        # target arrows only; enemy buffs/debuffs come from this turn's last full read (same tracked uid).
        memo=self.__dict__.get('enemy_status_memo')
        # 2026-11-29 01:10: every frame after the first full read of the same own turn reuses it (statuses do not
        # change while we choose; a new turn / extra turn has a new turn number and is read in full).
        fast=bool(memo and memo[0]==(match,self.turn_number))
        if not fast:targets=self.target_status(im,targets)
        self._stage('enemy_status',_t0)
        targets=self.drop_extra_enemies(targets,match)
        targets=self.track_enemy_targets(targets,match)
        if fast:
            for u in targets:
                st=memo[1].get(u.get('uid') or u.get('id'))
                if st:u.update({k:(list(v) if isinstance(v,(list,set,tuple)) else dict(v) if isinstance(v,dict) else v) for k,v in st.items()})
        else:
            self.enemy_status_memo=((match,self.turn_number),{u.get('uid') or u.get('id'):{k:u[k] for k in ('buffs','debuffs','status_turns') if k in u}
                                                               for u in targets})
        self.turn_min_hp(targets,(match,self.turn_number,actor))
        # 2026-11-26 15:19 (옥절 033746, turn 1: 샤하트 read 4 %, then 89 %): before our first turn no enemy can
        # have taken damage from us (the opponent does not hit its own units), so a low read on our first turn of
        # the match is a bar misread: it is shown full instead of becoming a 'finish' target.
        first=self.__dict__.setdefault('match_first_turn',{})
        if match not in first:
            first[match]=self.turn_number
            if len(first)>8:first.pop(next(iter(first)))
        if self.turn_number==first.get(match):
            for u in targets:
                if u.get('side')=='enemy' and isinstance(u.get('hp'),(int,float)) and u['hp']<.6:
                    logging.getLogger('swmanager').info('%s first-turn enemy hp %.2f read as full (%s)',self.account,u['hp'],u.get('id'))
                    u['hp']=1.0
        enemies=[{k:v for k,v in u.items() if k in ('id','uid','hp','affinity','debuffs','buffs','status_turns','point')} for u in targets if u['side']=='enemy']
        _t0=time.perf_counter()
        try:enemies=self.identify_enemies(match,actor,enemies)
        except Exception:logging.getLogger('swmanager').exception('%s enemy identification failed',self.account)
        for e in enemies:e.pop('point',None)   # used only for the design-29 position identity
        self._stage('identify',_t0)
        # Design 25 §14: immunity / unrecoverable / cleanse-block flags + catalog effect names for the planner.
        from rta_local.status_catalog import unit_fields
        for e in enemies:
            e.update(unit_fields(set(e.get('buffs') or ()),set(e.get('debuffs') or ())))
        allies=[{k:v for k,v in u.items() if k in ('id','hp','affinity','alive','selectable','bar')} for u in ally_units]
        # Design 25 §14 (2026-11-25): our own monsters' buffs/debuffs (provoke, silence, stun, immunity …)
        # for care skills (cleanse/immunity/shield need to know who has what) and the power balance.
        # Read once per own turn: statuses do not change while we choose.
        _t0=time.perf_counter()
        status_key=(match,self.turn_number,len(allies))
        cached=self.__dict__.get('ally_status_cache')
        if not cached or cached[0]!=status_key:
            found=ally_future.result() if ally_future is not None else self.scan_ally_status(image,[tuple(a['bar']) for a in allies])
            cached=self.ally_status_cache=(status_key,found)
        ally_status=[]
        for a,u,st in zip(allies,ally_units,cached[1]):
            a.pop('bar',None)
            from rta_local.status_catalog import unit_fields
            a.update(unit_fields(st['buffs'],st['debuffs']))
            a['status_turns']=dict(st.get('turns') or {})
            ally_status.append((u['point'],dict(a)))
        self._stage('ally_status',_t0)
        # Design 25 O1/D4 (2026-11-25): live threat file for the overlay + HP-loss observation.
        publisher=self.__dict__.get('threat_publisher')
        if publisher is None:
            from .wa_threat_live import ThreatPublisher
            publisher=self.threat_publisher=ThreatPublisher(self.account,self.root)
        opp=[str(c) for c in ((getattr(self,'match_opponents',{}) or {}).get(match,{}) or {}).values()]
        draft=[c for c in dict.fromkeys(opp) if c not in (self.__dict__.get('match_banned') or {}).get(match,set())]
        publisher.submit('update',match,self.turn_number,actor,targets,enemies,allies,draft_cids=draft,
                         ally_points=[u.get('point') for u in ally_units],
                         action={'selection':self.controller.data.get('selection'),'focus':self.controller.data.get('focus_fire')})
        selection=self.controller.data.get('selection');valid_targets=None
        if (selection and (selection.get('token')!=str(match)+':turn:'+str(self.turn_number)
                or str(selection.get('skill_id')) not in {str(s) for s in panel['ready_skills']})):
            selection=None
        if selection:
            sid=selection['skill_id'];skill=self.controller.planner.skills[str(sid)]
            if panel.get('selected_skill') is None:
                key=(match,self.turn_number,actor)
                if key!=getattr(self,'selection_debug_saved',None):
                    self.selection_debug_saved=key
                    from .world_arena_live import FRAME_POOL,save_evidence
                    FRAME_POOL.submit(save_evidence,self.root/'qa-native/world-arena-runtime'/str(match)/('selection-'+str(self.turn_number)),
                                      image.copy(),{'actor':actor,'selected':dict(selection),'panel':panel})
            side='enemy' if skill['target']=='enemy' else 'ally'
            valid_targets={sid:[u['id'] for u in targets if u['side']==side]}
            if target_fallback and skill['slot']>1 and side=='enemy':
                # Enemy HP bars may target a positively selected, ready enemy
                # skill. The dispatcher still rechecks its selected slot,
                # actor, turn, live HP control and target identity before tap.
                # An unconfirmed/other-side selection gets no inferred mask.
                ready=panel['ready_skills'].get(sid,panel['ready_skills'].get(str(sid)))
                if panel.get('selected_skill')!=skill['slot'] or ready is not True:
                    valid_targets={sid:[]}
            if side=='ally':
                # 2026-12-11 12:50 (빛아크 heal on a 94 %-read 2 % 이타도리): an arrow ally takes the HP of the
                # gauge-confirmed bar under it; without one, the strict fill read (ally_bar_hp); else the arrow read.
                from .world_arena_screen import ally_bar_hp
                for u in targets:
                    if u.get('side')!='ally' or not u.get('arrow'):continue
                    ax,ay=u['arrow']
                    bar=next((b for b in ally_units if abs(b['bar'][0]-(ax-40))<=30 and 20<=b['bar'][1]-ay<=90),None)
                    hp=bar['hp'] if bar is not None else ally_bar_hp(im,ax,ay+22)
                    if hp is not None:u['hp']=hp
                allies=[{k:v for k,v in u.items() if k in ('id','hp','affinity')} for u in targets if u['side']=='ally']
                # Ally-target skill: attach the statuses read above by nearest HP-bar point (≤60 px).
                for a,u in zip(allies,[u for u in targets if u['side']=='ally']):
                    near=min(ally_status,key=lambda s:abs(s[0][0]-u['point'][0])+abs(s[0][1]-u['point'][1]),default=None)
                    if near and abs(near[0][0]-u['point'][0])+abs(near[0][1]-u['point'][1])<=60:
                        a.update({k:near[1][k] for k in ('buffs','debuffs','immunity','heal_blocked','cleanse_blocked')})
        controls={'skill':panel['controls'],'target':{u['id']:u['point'] for u in targets}}
        return frame('turn',own_turn=True,stage_id='turn:'+str(self.turn_number),actor_id=actor,
                     timer_evidence=timer_evidence,
                     actor_com2us_id=actor,monster_identity_verified=True,combat_state_verified=True,
                     actor_state={'id':actor,'hp':None},allies=allies,enemies=enemies,
                     ready_skills=panel['ready_skills'],selected_skill=panel['selected_skill'],
                     valid_skill_targets=valid_targets,controls=controls,target_fallback=target_fallback,
                     force_basic_attack=bool(target_fallback and selection and selection.get('slot')==1))
