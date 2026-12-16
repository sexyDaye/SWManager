"""Bounded local RTA action loop over verified facts and guarded input.

No OCR, network, sleeps, image encoding or persistence in this module. Call
step with the newest frame at <=50 ms intervals; discard queued older frames.
This is not a screen recognizer. A verified adapter must provide fresh facts.
"""
import math
import logging,time
from .world_arena import catalog_decision


import logging
LOG=logging.getLogger('swmanager')

from pathlib import Path as _Path
RESTART_HOLD=_Path(__file__).resolve().parents[1]/'data-runtime'/'RESTART_HOLD'


class GuardedDispatcher:
    """Recheck the actual action control from a fresh local frame before tap.

    capture_facts returns facts, not an OCR job/future. tap returns True only
    after the existing window/account/mouse guards sent the input.
    """
    def identity_flicker(self,planned,fresh,target_id,old_uid):
        """2026-11-30 17:40 (다에 500e0130: a 67% enemy's uid read enemy:5 / enemy:2 / none on alternate frames; every
        target tap was rejected target_identity_changed for 5 s, rope burnt). The same slot is the same monster when
        no enemy appeared or disappeared (same count -> slots did not shift), the planned uid is not on another slot
        of the fresh frame, and the slot's HP is unchanged (<= 3%). Coordinates are still checked separately
        (target_control_moved)."""
        old=list(planned.get('enemies',()));new=list(fresh.get('enemies',()))
        if not old or len(old)!=len(new):return False
        if any(u.get('uid')==old_uid for u in new):return False
        a=next((u.get('hp') for u in old if u.get('id')==target_id),None)
        b=next((u.get('hp') for u in new if u.get('id')==target_id),None)
        if not isinstance(a,(int,float)) or not isinstance(b,(int,float)) or abs(a-b)>.03:return False
        self.identity_flicker_accepted=getattr(self,'identity_flicker_accepted',0)+1
        return True

    def __init__(self,capture_facts,tap,clock,stopped,max_frame_age=None):
        self.turn_transition=False
        self.capture_facts=capture_facts;self.tap=tap;self.clock=clock;self.stopped=stopped
        self.max_frame_age=LocalRunner.MAX_FRAME_AGE if max_frame_age is None else max_frame_age
        # 2026-11-21 user rule (one engine for every mode): reaim(fresh) returns the
        # catalog target for the current selection on the fresh pre-tap frame.
        self.reaim=None;self.reaimed=set();self.sent_targets=set()
        if not isinstance(self.max_frame_age,(int,float)) or not .1<=self.max_frame_age<=1:
            raise ValueError('Invalid local capture age bound')

    def __call__(self,action,planned):
        from .windows_input import WindowsInputError
        self.last_checked_facts=None
        self.last_dispatched_facts=None
        self.last_rejection='stopped_before_fresh_capture'
        self.last_attempt={'sequence':getattr(self,'last_attempt',{}).get('sequence',0)+1,
            'at':self.clock(),'action':{'kind':action.kind,'value':action.value,'token':action.token},
            'planned_key':LocalRunner.key(planned),'planned_captured_at':planned.get('captured_at'),
            'fresh':None,'sent':None,'outcome':'error','reason':None}
        try:
            result=self.checked(action,planned)
            self.last_attempt.update(sent=result,outcome='sent' if result else 'rejected',
                                     reason=None if result else self.last_rejection)
            if not result and time.monotonic()-getattr(self,'last_rejection_log',0)>2:
                self.last_rejection_log=time.monotonic()
                logging.getLogger('swmanager').warning('%s RTA guard rejected %s: %s',planned.get('account'),action.kind,getattr(self,'last_rejection','guard'))
            return result
        except WindowsInputError as exc:
            self.last_attempt.update(outcome='uncertain',reason=str(exc))
            # These guards reject before a simple tap's DOWN. An uncertain
            # SendInput outcome is deliberately not in this retryable list.
            if str(exc) in {'windows_realtime_yield','windows_focus_changed','windows_focus_denied',
                    'windows_window_obscured','windows_window_minimized','windows_geometry_changed',
                    'windows_frame_expired','windows_fresh_capture_required','windows_user_active'}:
                self.last_rejection=str(exc)
                self.last_attempt.update(sent=False,outcome='rejected')
                if time.monotonic()-getattr(self,'last_rejection_log',0)>2:
                    self.last_rejection_log=time.monotonic()
                    logging.getLogger('swmanager').warning('%s RTA input rejected %s: %s',planned.get('account'),action.kind,str(exc))
                return False
            raise
        except Exception as exc:
            from rta_local.device import expired_before_send
            if expired_before_send(exc):
                self.last_rejection='device_frame_expired_before_send'
                self.last_attempt.update(sent=False,outcome='rejected',reason=self.last_rejection)
                return False
            self.last_attempt.update(outcome='error',reason=type(exc).__name__+': '+str(exc))
            raise
        finally:
            self.last_attempt['fresh']=self.last_checked_facts

    def checked(self,action,planned):
        def reject(reason):
            self.last_rejection=reason
            return False
        self.turn_transition=False
        self.target_list_changed=False
        self.phase_transition=False
        self.last_dispatched_facts=None
        self.last_checked_facts=None
        self.fallback_selection_arrived=False
        if self.stopped():return reject('stopped_before_fresh_capture')
        if action.kind in {'pick','confirm_pick','ban','confirm_ban','leader','confirm_leader','skill','target','scroll_pool'}:
            owner=getattr(self.tap,'__self__',None)
            coordinator=getattr(getattr(getattr(owner,'w',None),'device',None),'coordinator',None)
            if coordinator:coordinator.prioritize(planned['account'],seconds=1)
        # 2026-11-30 01:30 (user: 밧줄을 10% 미만으로 태우고 스킬이 나가게): every tap was planned on one frame and
        # re-checked on a second full capture+describe (2 per skill, 2 per target -> ~0.9 s between skill and target,
        # rope used at the target tap p50 11% / p90 22-32% / max 58-82%). The re-check frame may be up to
        # max_frame_age (0.75 s) old; a verified planning frame younger than fast_age (0.3 s) is fresher than that, so
        # it serves as the check frame for skill / target taps. Every check below still runs on it.
        # Off unless the live loop sets fast_age (world_arena_live: weights rta.fast_dispatch_age, 0.3 s); the live
        # tap() re-checks STOP/F8/pause right before sending.
        # 2026-11-30 17:35 (다에 49a9ec77: 24 taps rejected windows_fresh_capture_required over ~75 s, match lost): the
        # device authorizes a tap only with the input frame of its LATEST capture; a passive capture in between (banner
        # watch, prefetched loop frame) clears it. The fast path now runs only while that input frame exists
        # (input_ready, set by the live loop); otherwise the normal fresh capture registers one.
        fast_age=getattr(self,'fast_age',0) or 0
        stamp0=planned.get('captured_at')
        ready=getattr(self,'input_ready',None)
        if (action.kind in ('skill','target') and fast_age>0 and planned.get('verified') is True
                and isinstance(stamp0,(int,float)) and 0<=self.clock()-stamp0<=fast_age
                and (ready is None or ready())):
            fresh=planned
            self.fast_dispatches=getattr(self,'fast_dispatches',0)+1
        else:
            fresh=self.capture_facts()
        self.last_checked_facts=fresh
        self.last_rejection='fresh='+str((fresh.get('verified'),LocalRunner.key(fresh)))+' planned='+str(LocalRunner.key(planned))
        self.turn_transition = (
            action.kind in ('skill', 'target')
            and fresh.get('account') == planned.get('account')
            and LocalRunner.key(fresh) == (planned.get('match_id'), 'turn_pending', planned.get('stage_id'))
        )
        if fresh.get('account')!=planned.get('account'):return reject('account_mismatch')
        if fresh.get('paused'):return reject('account_paused')
        if fresh.get('emergency'):return reject('emergency_stop')
        if fresh.get('unresolved_transaction'):return reject('unresolved_transaction')
        stamp=fresh.get('captured_at')
        self.last_rejection='frame_age='+str(self.clock()-stamp if isinstance(stamp,(int,float)) else stamp)
        if not isinstance(stamp,(int,float)) or not 0<=self.clock()-stamp<=self.max_frame_age:
            return reject('frame_expired '+self.last_rejection+' limit='+str(self.max_frame_age))
        if fresh.get('verified') is not True:
            # 2026-11-28: the panel's reason / slot readiness / selected slot tell why the turn read as pending.
            return reject('fresh_unverified stage='+str(fresh.get('stage'))
                          +(' panel='+str(fresh.get('panel_reason'))+' ready='+str(fresh.get('panel_ready'))
                            +' selected='+str(fresh.get('panel_selected')) if fresh.get('stage')=='turn_pending' else ''))
        if LocalRunner.key(fresh)!=LocalRunner.key(planned):
            forward = {
                'pick': {'opponent_pick','ban','leader','animation'},
                'ban': {'leader','animation','turn'},
                'leader': {'animation','turn'},
                'turn': {'animation','result'},
            }
            same_match = fresh.get('match_id') == planned.get('match_id')
            new_turn = (planned.get('stage') == fresh.get('stage') == 'turn'
                        and fresh.get('own_turn') is True and bool(fresh.get('actor_id'))
                        and fresh.get('stage_id') != planned.get('stage_id'))
            self.phase_transition = same_match and (
                fresh.get('stage') in forward.get(planned.get('stage'), set()) or new_turn)
            return reject(('phase_transition' if self.phase_transition else 'stage_mismatch')
                          +' fresh='+str(LocalRunner.key(fresh))+' planned='+str(LocalRunner.key(planned)))
        if action.kind in ('skill','target'):
            if not fresh.get('actor_id'):return reject('actor_unverified')
            if fresh['actor_id']!=planned.get('actor_id'):
                return reject('actor_changed planned='+str(planned.get('actor_id'))+' fresh='+str(fresh['actor_id']))
            if fresh.get('own_turn') is not True:return reject('not_own_turn')
        if (action.kind == 'skill' and action.value == 1
                and planned.get('_fallback_from_skill') in (2, 3)
                and fresh.get('selected_skill') == planned['_fallback_from_skill']
                and fresh.get('selected_skill') != planned.get('selected_skill')):
            # The requested skill became selected after fallback planning.
            # Do not overwrite its fresh ACK with a stale basic selection.
            self.fallback_selection_arrived=True
            self.last_rejection='requested_skill_selected_before_fallback'
            return False
        if action.kind=='decline_spectator' and (fresh.get('stage')!='spectator_notice' or action.value is not False):return reject('spectator_notice_mismatch')
        if (action.kind=='pick' and fresh.get('account')=='account2'
                and str(action.value) in {str(i) for i in (fresh.get('monster_ids') or {}).values()}):
            return reject('pick_taken_by_opponent')
        if action.kind=='scroll_pool':
            proof=LocalRunner.pool_scroll_proof(planned)
            if (planned.get('account')!='account2' or action.value not in ('left','right') or proof is None
                    or LocalRunner.pool_scroll_proof(fresh)!=proof):
                return reject('pool_scroll_context_changed')
            gesture=fresh.get('pool_gestures',{}).get(action.value) or {}
            start,end=gesture.get('start'),gesture.get('end')
            size=fresh.get('size',())
            if (gesture.get('duration_ms')!=180 or len(size)!=2
                    or any(isinstance(d,bool) or not isinstance(d,(int,float)) or not math.isfinite(d) or d<=0 for d in size)
                    or any(not isinstance(p,(list,tuple)) or len(p)!=2 for p in (start,end))):
                return reject('pool_scroll_gesture_invalid')
            for point in (start,end):
                if (any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in point)
                        or not 150/1000<=point[0]/size[0]<=950/1000
                        or not 400/562<=point[1]/size[1]<=550/562):
                    return reject('pool_scroll_outside_pool')
            if (abs(start[1]-end[1])>size[1]*.01
                    or not size[0]*.35<=abs(start[0]-end[0])<=size[0]*.70
                    or (end[0]>start[0])!=(action.value=='left')):
                return reject('pool_scroll_direction_invalid')
            owner=getattr(self.tap,'__self__',None)
            drag=getattr(owner,'drag_pool',None)
            if not callable(drag):return reject('pool_scroll_transport_unavailable')
            if self.stopped():return reject('stopped_before_pool_drag')
            sent=drag(tuple(start),tuple(end)) is True
            if sent:self.last_dispatched_facts=fresh
            else:self.last_rejection='pool_drag_not_sent'
            return sent
        if action.kind in ('pick','ban','leader','confirm_pick','confirm_ban','confirm_leader') and fresh.get('own_turn') is not True:return reject('draft_not_own_turn')
        if action.kind.startswith('confirm_'):
            self.last_rejection='confirm_enabled='+str(fresh.get('confirm_enabled'))+' selected='+str(fresh.get('selected_leader',fresh.get('selected_ban')))
            if fresh.get('confirm_enabled') is not True:return reject('confirm_disabled kind='+action.kind)
            if action.kind=='confirm_notice' and fresh.get('remember_state')!='checked':return reject('notice_checkbox_unverified')
            if action.kind=='confirm_ban' and fresh.get('selected_ban')!=planned.get('selected_ban'):return reject('confirm_ban_selection_changed')
            if action.kind=='confirm_leader' and fresh.get('selected_leader')!=planned.get('selected_leader'):return reject('confirm_leader_selection_changed')
            if action.kind=='confirm_pick' and set(fresh.get('tentative',[]))!=set(planned.get('tentative',[])):return reject('confirm_pick_selection_changed')
        if action.kind=='confirm_pick' and planned.get('_retry_pick_proof') is not None:
            if LocalRunner.pick_confirmation(fresh) != planned['_retry_pick_proof']:
                return reject('confirm_pick_retry_proof_changed')
        if action.kind=='target' and fresh.get('selected_skill')!=planned.get('selected_skill'):
            self.last_rejection='selected_skill changed '+str((planned.get('selected_skill'),fresh.get('selected_skill')));return False
        if (action.kind=='target' and fresh.get('selected_skill') in (2,3)
                and fresh.get('target_fallback')=='visible_enemy_hp'
                and planned.get('selected_skill_enemy') is not True):
            self.last_rejection='higher_skill_requires_fresh_target_arrows';return False
        if action.kind=='target':
            old_uid=next((u.get('uid') for u in planned.get('enemies',()) if u.get('id')==action.value),None)
            new_uid=next((u.get('uid') for u in fresh.get('enemies',()) if u.get('id')==action.value),None)
            if old_uid is not None and old_uid!=new_uid and not self.identity_flicker(planned,fresh,action.value,old_uid):
                self.target_list_changed=True
                self.last_rejection='target_identity_changed'
                return False
            rebind=planned.get('_pending_target_rebind')
            if rebind:
                bound=[u for u in fresh.get('enemies',()) if u.get('uid')==rebind['uid']]
                masks=fresh.get('valid_skill_targets');sid=rebind.get('skill_id')
                if (len(bound)!=1 or bound[0].get('id')!=action.value
                        or fresh.get('target_fallback')=='visible_enemy_hp'
                        or masks is not None and sid is not None and action.value not in masks.get(sid,masks.get(str(sid),()))):
                    self.target_list_changed=True;self.last_rejection='target_rebind_not_verified';return False
        if (action.kind=='target' and str(action.value).startswith('enemy:') and callable(self.reaim)
                and not planned.get('_pending_target_rebind')
                and action.token not in self.reaimed and action.token not in self.sent_targets):
            # 2026-11-21 (same rule as challenge/SWC since 2026-11-20 21:35): the target
            # was planned on an older frame (a 6% enemy once read as 34%). Aim on the
            # fresh frame; a different enemy is replanned on the next frame. Once per
            # turn token so pixel noise cannot ping-pong between two enemies.
            try:better=self.reaim(fresh)
            except Exception:better=None
            if better is not None and str(better).startswith('enemy:') and better!=action.value:
                if len(self.reaimed)>200:self.reaimed.clear()
                self.reaimed.add(action.token)
                self.target_list_changed=True
                return reject('target_reaimed planned='+str(action.value)+' fresh='+str(better))
        controls=fresh.get('controls',{})
        self.last_rejection='controls='+str(list(controls))+' kind='+action.kind+' value='+str(action.value)
        point=controls.get(action.kind)
        if isinstance(point,dict):
            if (action.kind == 'target' and planned.get('combat_state_verified') is True
                    and fresh.get('combat_state_verified') is True):
                side = str(action.value).split(':', 1)[0]
                legal_side = side in {'enemy', 'ally'} and any(
                    str(target).startswith(side + ':') for target in point)
                previous = planned.get('controls', {}).get('target', {}).get(str(action.value))
                current = point.get(str(action.value))
                size = fresh.get('size', ())
                moved = (isinstance(previous, (list, tuple)) and len(previous) == 2
                         and isinstance(current, (list, tuple)) and len(current) == 2
                         and len(size) == 2 and all(isinstance(d, (int, float)) and d > 0 for d in size)
                         and all(isinstance(v, (int, float)) for v in (*previous, *current))
                         and any(abs(a-b) > dimension*.035 for a,b,dimension in zip(previous,current,size)))
                self.target_list_changed = legal_side and (current is None or moved)
                if self.target_list_changed:
                    return reject('target_control_missing' if current is None else 'target_control_moved')
            point=point.get(str(action.value))
        if point is None:return reject('control_missing kind='+action.kind+' value='+str(action.value))
        if (not isinstance(point,(list,tuple)) or len(point)!=2
            or any(isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) for v in point)):
            return reject('control_invalid kind='+action.kind+' value='+str(action.value))
        size=fresh.get('size',())
        if len(size)!=2 or not all(0<=point[i]<size[i] for i in range(2)):return reject('control_out_of_bounds')
        if self.stopped():return reject('stopped_before_tap')
        sent=self.tap(tuple(point)) is True
        if sent:
            self.last_dispatched_facts=fresh
            if action.kind=='target':
                if len(self.sent_targets)>200:self.sent_targets.clear()
                self.sent_targets.add(action.token)
            # Reuse the Windows backend's guarded chrome parking. Hovering a
            # skill opens its tooltip and covers the icon needed for the ACK.
            owner=getattr(self.tap,'__self__',None)
            device=getattr(getattr(owner,'w',None),'device',None)
            coordinator=getattr(device,'coordinator',None)
            if coordinator:coordinator.prioritize(planned['account'],seconds=1)
            completed=getattr(device,'completed_input',None)
            if completed:
                window,last=completed
                try:
                    device.check_stop(window)
                    rect=device.geometry(window)
                    point=(rect[0]+(rect[2]-rect[0])//2,rect[3]-10)
                    if (device.desktop.last_input()==last and not device.desktop.held_buttons()
                            and device.desktop.foreground()==window.handle
                            and device.desktop.window(window.handle)==window
                            and device.desktop.target_at(point)==window.handle):
                        # MuMu does not deliver a mouse-out to Android when
                        # parking on host chrome. Move over the known empty
                        # bottom-center of the RTA canvas, without clicking.
                        device.desktop.move(point)
                        device.coordinator.own_last_input=device.desktop.last_input()
                        device.completed_input=None
                except WindowsInputError:pass
        if not sent:self.last_rejection='tap_not_sent'
        return sent


class LocalRunner:
    def enemy_skill_selected(self,frame):
        """The selected (and on-screen) skill of this turn targets an enemy."""
        c=self.controller;selection=c.data.get('selection') or {}
        planner=getattr(c,'planner',None)
        if planner is None or selection.get('skill_id') is None:return False
        if selection.get('token')!=str(frame.get('match_id'))+':'+str(frame.get('stage_id')):return False
        if frame.get('selected_skill')!=selection.get('slot'):return False
        return planner.skills.get(str(selection['skill_id']),{}).get('target')=='enemy'

    POLL_SECONDS = .05
    MAX_FRAME_AGE = .25
    SCROLL_SETTLE_SECONDS = 2.5   # 2026-12-04: an unacknowledged pool scroll may not hold a pick turn
    ACK_SECONDS = .20
    CONFIRM_PICK_RETRY_SECONDS = .45
    TARGET_RETRY_SECONDS = .60
    TARGET_PROBE_AFTER_SECONDS = 1.1   # one same-target resend first, then other targets
    TARGET_ACK_SECONDS = 12.0
    FALLBACK_SECONDS = .45
    SKILL_SELECTION_GRACE_SECONDS = 1.2
    STALL_SECONDS = 2.0
    TARGET_REPLAN_SECONDS = 1.5
    MAX_RETRIES = 2
    SAFE_RETRY = {'pick', 'ban', 'leader', 'skill', 'confirm_pick', 'confirm_ban', 'confirm_leader'}

    def __init__(self, controller, dispatch, report, persist_queue=None):
        self.controller=controller;self.dispatch=dispatch;self.report=report
        self.persist_queue=persist_queue
        self.pending=None;self.stage=None;self.last_frame=-1
        self.pending_pick_proof=None
        self.pending_scroll_proof=None
        self.pending_draft_choice=None
        self.pending_target_proof=None
        self.pending_target_started=None
        self.pending_target_rebound=False
        self.draft_wait=None
        self.started=None;self.last_progress=None;self.alerted=False
        self.target_replan_since=None
        self.guard_replan_since=None
        self.skill_selection_at=None
        self.queue_blocked=False;self.retries={};self.metrics={'inputs':0,'retries':0,'stalls':0}

    @staticmethod
    def key(frame):
        return (frame.get('match_id'),frame.get('stage'),frame.get('stage_id'))

    @staticmethod
    def pick_confirmation(frame):
        if (frame.get('stage') != 'pick' or frame.get('verified') is not True
                or frame.get('own_turn') is not True or frame.get('confirm_enabled') is not True
                or not frame.get('controls', {}).get('confirm_pick')):
            return None
        tentative = frozenset(frame.get('tentative', ()))
        own = frozenset(frame.get('own', ()))
        if (frame.get('pick_count') not in (1, 2) or len(tentative) != frame['pick_count']
                or len(frame.get('tentative', ())) != len(tentative) or own & tentative):
            return None
        return own, tentative, tuple(frame.get('opponent', ()))

    @staticmethod
    def pool_scroll_proof(frame):
        if (frame.get('stage')!='pick' or frame.get('verified') is not True
                or frame.get('own_turn') is not True or frame.get('pool_verified') is not True
                or not frame.get('account') or not frame.get('match_id') or not frame.get('stage_id')
                or frame.get('pick_count') not in (1,2)
                or frame.get('confirm_enabled') is not False
                or not isinstance(frame.get('pool_page_key'),str) or not frame['pool_page_key']):return None
        page=frame.get('pool_page_ids')
        if not isinstance(page,(list,tuple)) or not 12<=len(page)<=22:return None
        known=[identity for identity in page if identity is not None]
        if (len(known)<6 or any(not isinstance(i,str) or not i for i in known)
                or len(known)!=len(set(known))):return None
        own=tuple(frame.get('own',()));opponent=tuple(frame.get('opponent',()))
        tentative=tuple(frame.get('tentative',()))
        if (len(set(own))!=len(own) or len(set(opponent))!=len(opponent)
                or len(set(tentative))!=len(tentative) or set(own)&set(tentative)
                or len(tentative)>=frame['pick_count']):return None
        return (frame['account'],frame['match_id'],frame['stage_id'],own,opponent,tentative,
                frame['pick_count'],frame.get('confirm_enabled'),frame['pool_page_key'],tuple(page))

    @staticmethod
    def pool_scroll_observation(frame,proof):
        current=LocalRunner.pool_scroll_proof(frame)
        if not isinstance(proof,dict) or current is None:return None
        before=proof.get('frame');sent_at=proof.get('sent_at');stamp=frame.get('captured_at')
        if (before is None or not isinstance(sent_at,(int,float)) or not isinstance(stamp,(int,float))
                or not math.isfinite(sent_at) or not math.isfinite(stamp) or stamp-sent_at<.4
                or current[:8]!=before[:8] or len(current[9])!=len(before[9])):return None
        unchanged=current[8:]==before[8:]
        # Missing/flickering portrait recognition alone is not a page change.
        changed=(current[8]!=before[8] and sum(a is not None and b is not None and a!=b
                 for a,b in zip(current[9],before[9]))>=2)
        if not (unchanged or changed):return None
        return {'account':current[0],'match_id':current[1],'stage_id':current[2],
                'before_page_key':before[8],'after_page_key':current[8],'changed':changed,
                'sent_at':sent_at,'observed_at':stamp}

    @staticmethod
    def accepted(action,frame,old_key,pick_proof=None,draft_choice=None,scroll_proof=None):
        if action.kind=='scroll_pool':
            # 2026-11-26 09:04 account2 (7th match, lost): the pick timer moved the draft on while a pool
            # scroll was unacknowledged; scroll_pool was only accepted on the SAME stage key, so it stayed
            # pending for the whole battle (input_ack_timeout x12, no combat input at all). A verified
            # frame of the same match on another stage settles it: the pool page no longer exists.
            if (LocalRunner.key(frame)!=old_key and frame.get('verified') is True
                    and (frame.get('match_id')==old_key[0] or frame.get('stage') in ('result','lobby'))):
                return True
            return (LocalRunner.key(frame)==old_key
                    and LocalRunner.pool_scroll_observation(frame,scroll_proof) is not None)
        if frame.get('action_accepted')==action.token:return True
        if action.kind == 'confirm_pick':
            if frame.get('match_id') != old_key[0] or frame.get('verified') is not True:
                return False
            if frame.get('stage') in {'opponent_pick','ban','leader','animation','turn','result'}:
                return True
            # Reading a different slot count can merely be portrait flicker.
            # If the opponent turn was missed, require the submitted picks
            # to appear in the positively locked own roster.
            return (frame.get('stage') == 'pick' and LocalRunner.key(frame) != old_key
                    and pick_proof is not None
                    and (pick_proof[0] | pick_proof[1]).issubset(frame.get('own', ())))
        if action.kind in ('confirm_ban', 'confirm_leader'):
            if frame.get('match_id') != old_key[0] or frame.get('verified') is not True:
                return False
            if LocalRunner.key(frame) != old_key:
                stages = {'animation','turn','result'}
                if action.kind == 'confirm_ban':stages.add('leader')
                return frame.get('stage') in stages
            selected = frame.get('selected_ban' if action.kind == 'confirm_ban' else 'selected_leader')
            return draft_choice is not None and selected == draft_choice and frame.get('confirm_enabled') is False
        if LocalRunner.key(frame)!=old_key:
            return frame.get('match_id')==old_key[0]
        if action.kind=='pick':return action.value in frame.get('tentative',[]) or action.value in frame.get('own',[])
        if action.kind=='ban':return frame.get('selected_ban')==action.value
        if action.kind=='leader':return frame.get('selected_leader')==action.value
        if action.kind=='skill':return frame.get('selected_skill')==action.value
        if action.kind=='remember_notice':return frame.get('remember_state')=='checked'
        return False

    @staticmethod
    def retry_proven(action,frame):
        # Dismissing the same positively identified result is idempotent.
        # Games can ignore taps during their result entrance animation.
        if action.kind=='close_result':return frame.get('stage')=='result' and frame.get('verified') is True
        if action.kind=='decline_spectator':return frame.get('stage')=='spectator_notice' and frame.get('verified') is True
        if action.kind=='target':
            return (frame.get('stage')=='turn' and frame.get('own_turn') is True
                    and frame.get('combat_state_verified') is True and frame.get('selected_skill') is not None
                    and str(action.value) in frame.get('controls',{}).get('target',{}))
        # The adapter must positively identify an unchanged, enabled control.
        # Silence/absence of ACK alone is never permission to duplicate input.
        if action.kind not in LocalRunner.SAFE_RETRY:return False
        if frame.get('action_unapplied')!=action.token:return False
        if action.kind.startswith('confirm_'):
            return frame.get('confirm_enabled') is True
        return True

    @classmethod
    def ack_seconds(cls, action):
        return {'queue':600, 'confirm_notice':600, 'close_result':30,
                'confirm_ban':35, 'confirm_leader':35,
                'confirm_pick':4, 'leader':6, 'target':cls.TARGET_ACK_SECONDS,
                'scroll_pool':cls.SCROLL_SETTLE_SECONDS+.5}.get(action.kind,cls.STALL_SECONDS)

    UNACCEPTED_QUEUE_SECONDS=3

    LIVE_QUEUE_MIN_AGE=5.0

    def retire_unaccepted_queue(self,frame,now,live=False):
        """A queue tap the game never took (restart cut-off, or matchmaking cancelled by hand).

        Proof: a verified idle ranking lobby of this account (the Ranked button,
        not the 'matching' timer) whose wing count still equals the reserved
        'before' value, unchanged for several seconds, with no result. A queue
        sent in this process must also be at least LIVE_QUEUE_MIN_AGE old.
        """
        c=self.controller;action=c.data.get('pending_action') or {};p=c.budget.data.get('pending')
        in_memory=self.pending
        if in_memory and not (live and in_memory[0].kind=='queue'
                              and now-in_memory[1]>=self.LIVE_QUEUE_MIN_AGE):
            self.unaccepted_queue_since=None;return False
        if (action.get('kind')!='queue' or not p or c.data.get('deferred_result')
                or not str(action.get('token','')).startswith(str(p.get('id'))+':')
                or frame.get('verified') is not True or frame.get('stage')!='lobby'
                or frame.get('account')!=c.account or frame.get('wings')!=p.get('before')):
            self.unaccepted_queue_since=None;return False
        since=getattr(self,'unaccepted_queue_since',None)
        if since is None or since[0]!=p['id']:
            self.unaccepted_queue_since=(p['id'],now);return True
        if now-since[1]<self.UNACCEPTED_QUEUE_SECONDS:return True
        c.budget.data['pending']=None;c.data['pending_action']=None;self.pending=None
        self.unaccepted_queue_since=None;self.queue_blocked=False;self.alerted=False
        if self.persist_queue is not None and self.persist_queue(c.data) is not True:
            self.alert('queue_release_persistence_failed');return True
        logging.getLogger('swmanager').warning('%s world_arena retired unaccepted queue after restart match=%s wings=%s',
                                               c.account,p['id'],frame.get('wings'))
        return True

    def alert(self,reason):
        self.queue_blocked=True
        if not self.alerted:
            self.alerted=True;self.metrics['stalls']+=1
            self.report({'reason':reason,'queue_blocked':True,'stage':self.stage})

    def pending_target_matches(self,frame):
        proof=self.pending_target_proof
        if not proof or not isinstance(proof.get('uid'),str) or not proof['uid']:return None
        if (frame.get('verified') is not True or frame.get('combat_state_verified') is not True
                or frame.get('paused') or frame.get('emergency') or frame.get('unresolved_transaction')
                or not proof.get('actor') or proof.get('skill') not in (1,2,3,4)
                or frame.get('own_turn') is not True or frame.get('account')!=proof['account']
                or self.key(frame)!=proof['key'] or frame.get('actor_id')!=proof['actor']
                or frame.get('selected_skill')!=proof['skill']):return []
        return [u for u in frame.get('enemies',()) if u.get('uid')==proof['uid']]

    def rebind_pending_target(self,action,frame,now,old_key):
        matches=self.pending_target_matches(frame)
        if (self.pending_target_rebound or not matches or len(matches)!=1
                or action.kind!='target' or self.key(frame)!=old_key
                or frame.get('action_accepted')==action.token
                or self.retries.get(action.token,0)>=self.MAX_RETRIES
                or now-self.pending_target_started>=self.TARGET_ACK_SECONDS):return None
        if len(frame.get('enemies',()))>self.pending_target_proof.get('enemy_count',99):
            # 2026-11-25 옥절 5d53cbf1 turn 143: the first tap was planned while one enemy bar
            # was hidden (98% target); the retry re-sent it although a 74% enemy had appeared.
            # More enemies than at the tap: no rebind, the next frame plans on the full list.
            return None
        target=matches[0];raw=target.get('id')
        hp=target.get('hp')
        if (raw==action.value or not str(raw).startswith('enemy:')
                or str(raw).startswith('enemy:hp:') or frame.get('target_fallback')=='visible_enemy_hp'
                or not isinstance(hp,(int,float)) or not math.isfinite(hp) or not 0<hp<=1
                or target.get('alive') is False or target.get('selectable') is False
                or raw not in frame.get('controls',{}).get('target',{})):return None
        masks=frame.get('valid_skill_targets');skill_id=self.pending_target_proof.get('skill_id')
        if masks is not None and skill_id is not None and raw not in masks.get(skill_id,masks.get(str(skill_id),())):return None
        rebound=type(action)('target',raw,action.token)
        guarded={**frame,'_pending_target_rebind':{'uid':self.pending_target_proof['uid'],'skill_id':skill_id}}
        if self.dispatch(rebound,guarded) is not True:return None
        # Only the same uniquely tracked enemy is rebound. Preserve the first
        # input's deadline and total retry cap, never a new uncertain attack.
        self.pending_target_rebound=True
        self.retries[action.token]=self.retries.get(action.token,0)+1
        self.metrics['retries']+=1;self.metrics['inputs']+=1;self.last_progress=now
        self.pending=(rebound,now,old_key)
        self.controller.data['pending_action']={'kind':'target','value':raw,'token':action.token}
        dispatched=getattr(self.controller,'on_action_dispatched',None)
        if callable(dispatched):dispatched(rebound,getattr(self.dispatch,'last_dispatched_facts',None) or frame)
        return rebound

    def step(self,frame,now):
        c=self.controller
        fallback_state=None
        stamp=frame.get('captured_at')
        if frame.get('paused') or frame.get('emergency') or frame.get('unresolved_transaction'):return None
        if frame.get('verified') is not True or frame.get('account')!=c.account:
            owned=getattr(self,'last_owned_turn',False)
            if getattr(self,'unverified_since',None) is None:self.unverified_since=self.last_frame if owned else now
            limit=self.ack_seconds(self.pending[0]) if self.pending else self.STALL_SECONDS if owned else 10
            if frame.get('match_id') == (self.stage or (None,))[0]:
                if frame.get('stage') in ('ban', 'leader', 'draft_unknown') or (
                        frame.get('stage') == 'turn_pending' and frame.get('stage_id') == self.stage[2]):
                    limit = max(limit, 6.0)
            if self.pending and self.pending[0].kind=='scroll_pool':limit=self.ack_seconds(self.pending[0])
            since = (self.pending_target_started if self.pending and self.pending[0].kind=='target'
                     and self.pending_target_started is not None else self.pending[1] if self.pending else self.unverified_since)
            if self.stage and now-since>=limit:self.alert('screen_facts_unverified')
            return None
        self.unverified_since=None
        previously_owned=getattr(self,'last_owned_turn',False)
        if not isinstance(stamp,(float,int)) or not 0<=now-stamp<=self.MAX_FRAME_AGE:
            passive_wait=(frame.get('stage') in {'animation','opponent_pick','matching'}
                          and frame.get('own_turn') is False and not previously_owned
                          and not self.pending and not c.data.get('pending_action'))
            # A loading/opponent frame has no timed input to miss. Drop its
            # old pixels without turning a normal wait into a batch stop.
            # Pending ACKs and a previously owned turn keep their deadline.
            if (not passive_wait and self.stage and self.last_progress is not None
                    and now-self.last_progress>=self.STALL_SECONDS):self.alert('stale_frame')
            return None
        self.last_owned_turn=frame.get('own_turn') is True
        if stamp<=self.last_frame:return None
        self.last_frame=stamp
        key=self.key(frame)
        if key!=self.stage:
            self.stage=key;self.started=now;self.last_progress=now;self.alerted=False
            self.target_replan_since=None
            self.guard_replan_since=None
            self.draft_wait=None
            self.skill_selection_at=None
        saved=c.data.get('pending_action')
        if not self.pending and saved and frame.get('stage')=='spectator_notice':
            pending=c.budget.data.get('pending')
            if (saved.get('kind')=='queue' and pending and pending['id']==frame.get('match_id')
                    and saved.get('token')==pending['id']+':queue'):
                # The named modal proves the queued request reached this UI.
                # Only its No button may run; an uncertain queue is never replayed here.
                c.acknowledge(saved['token'],True)
            elif saved.get('kind')=='decline_spectator' and saved.get('token')==str(frame.get('match_id'))+':spectator_notice:no':
                from .world_arena import Action
                self.pending=(Action('decline_spectator',False,saved['token']),now,key)
        if self.pending:
            action,sent_at,old_key=self.pending
            last_sent_at=sent_at
            if action.kind=='target' and self.pending_target_started is not None:sent_at=self.pending_target_started
            # The ban screen may stay visible until the opponent's timer expires.
            ack_limit = self.ack_seconds(action)
            if action.kind=='target' and now-last_sent_at>=self.TARGET_RETRY_SECONDS:
                rebound=self.rebind_pending_target(action,frame,now,old_key)
                if rebound is not None:return rebound
            if self.accepted(action,frame,old_key,self.pending_pick_proof,self.pending_draft_choice,self.pending_scroll_proof):
                if action.kind=='scroll_pool':
                    observation=self.pool_scroll_observation(frame,self.pending_scroll_proof)
                    # 2026-11-27 20:20 account2 (worker_error:TypeError): a pool scroll settled because the draft moved
                    # to another stage (accepted(), 11-26 09:04 rule) has no page comparison -> observation None.
                    # That page is gone; record nothing (the next stage starts its own pool search).
                    if observation is not None:
                        c.data['pool_navigation_observation']={**observation,'token':action.token,'direction':action.value}
                c.acknowledge(action.token,True);self.pending=None;self.last_progress=now
                self.pending_target_proof=None;self.pending_target_started=None;self.pending_target_rebound=False
                if action.kind == 'skill' and key == old_key:self.skill_selection_at=now
                if action.kind in ('confirm_ban', 'confirm_leader') and key == old_key:
                    self.draft_wait=(old_key,self.pending_draft_choice,now,action.token)
                self.pending_pick_proof=None
                self.pending_scroll_proof=None
                self.pending_draft_choice=None
                self.guard_replan_since=None
            elif (action.kind=='scroll_pool' and key==old_key and now-sent_at>=self.SCROLL_SETTLE_SECONDS
                    and frame.get('stage')=='pick' and frame.get('own_turn') is True
                    and frame.get('match_id')==old_key[0]):
                # 00:17 (same day): after a right scroll the page read one portrait twice (25013) -> pool_verified
                # False -> the proof-gated settle never ran and the round's 2nd pick was lost again. Any verified
                # pick frame of the same stage settles it; the policy then picks from the visible tiles.
                # 2026-12-04 00:09 account2 (user: "옥절은 왜 또 픽 안 하냐"): the opener's pool scroll was never
                # acknowledged (no page comparison matched the strict proof) and stayed pending on the SAME pick
                # stage for 35 s -> no pick, the game auto-picked. Other inputs have ack timeouts; a scroll had
                # none. After SCROLL_SETTLE_SECONDS on a verified pick frame of the same stage, settle it: the
                # direction counts as used (the policy then tries the other one once or takes the best visible).
                before=(self.pending_scroll_proof or {}).get('frame');after_key=frame.get('pool_page_key')
                c.data['pool_navigation_observation']={
                    'account':frame.get('account'),'match_id':frame.get('match_id'),'stage_id':frame.get('stage_id'),
                    'before_page_key':before[8] if before else None,'after_page_key':after_key,
                    'changed':bool(before) and after_key!=before[8],'sent_at':sent_at,'observed_at':stamp,
                    'token':action.token,'direction':action.value,'settled':'timeout'}
                logging.getLogger('swmanager').warning('%s world_arena pool scroll %s settled by timeout (%.1fs, page %s)',
                                                       c.account,action.value,now-sent_at,
                                                       'changed' if c.data['pool_navigation_observation']['changed'] else 'same')
                c.acknowledge(action.token,True);self.pending=None;self.last_progress=now
                self.pending_scroll_proof=None
            elif action.kind=='target' and now-sent_at>=ack_limit:
                self.alert('input_ack_timeout');return None
            elif (getattr(self,'allow_target_probes',True) and action.kind=='target'
                    and frame.get('own_turn') is True and now-last_sent_at>=.55
                    and key==old_key and frame.get('selected_skill') is not None
                    and ((frame.get('target_fallback')=='visible_enemy_hp'
                          and (frame.get('selected_skill')==1 or self.enemy_skill_selected(frame)))
                         or now-sent_at>=self.TARGET_PROBE_AFTER_SECONDS)):
                # Provoke may reject an enemy whose arrow is hidden, and the skill
                # tooltip can cover the chosen unit (2026-11-11: 24 turns timed out
                # after ~10 s re-tapping one such target). After one same-target
                # resend, try each other target of the same side once, lowest HP
                # first, only while the same actor/turn/selection is confirmed.
                if not hasattr(self,'target_probes'):self.target_probes={}
                attempted=self.target_probes.setdefault(old_key,{str(action.value)})
                ally_ids={u.get('id') for u in frame.get('allies',())}
                enemy_ids={u.get('id') for u in frame.get('enemies',())}
                same_side=(ally_ids if action.value in ally_ids or str(action.value).startswith('ally') else enemy_ids)
                selection=c.data.get('selection') or {}
                masks=frame.get('valid_skill_targets') or {}
                skill_id=selection.get('skill_id')
                allowed=masks.get(skill_id,masks.get(str(skill_id))) if skill_id is not None else None
                hp={u.get('id'):u.get('hp',1) for u in list(frame.get('enemies',()))+list(frame.get('allies',()))}
                choices=sorted((v for v in frame.get('controls',{}).get('target',{})
                                if v not in attempted and v in same_side
                                and (allowed is None or v in allowed)),
                               key=lambda v:(hp.get(v,1) if isinstance(hp.get(v,1),(int,float)) else 1,str(v)))
                if choices:
                    probe=type(action)('target',choices[0],action.token+':next:'+choices[0])
                    if self.dispatch(probe,{**frame,'selected_skill_enemy':self.enemy_skill_selected(frame)}) is True:
                        attempted.add(choices[0]);self.pending=(probe,now,old_key)
                        c.data['pending_action']={'kind':probe.kind,'value':probe.value,'token':probe.token}
                        self.metrics['inputs']+=1;self.last_progress=now
                        return probe
            elif (action.kind=='skill' and action.value!=1 and c.planner is not None
                and (now-sent_at>=self.SKILL_SELECTION_GRACE_SECONDS or frame.get('action_unapplied')==action.token)
                and frame.get('selected_skill')!=action.value and frame.get('own_turn') is True
                and catalog_decision(c.planner,{**frame,'force_basic_attack':True,'valid_skill_targets':None},record=False) is not None):
                # Replace an unconfirmed skill selection with a legal basic
                # selection. This never repeats an uncertain target/attack.
                fallback_state=(c.data.get('selection'),c.data.get('pending_action'),self.pending,list(c.data['acked']))
                self.pending=None;c.data['pending_action']=None;c.data['selection']=None
                frame={**frame,'force_basic_attack':True,'valid_skill_targets':None,
                       '_fallback_from_skill':action.value}
            elif action.kind == 'confirm_pick':
                proof = self.pending_pick_proof
                # An enabled button with the exact original picks on two new
                # screens (this frame and the dispatcher frame) permits one retry.
                if (now-sent_at >= self.CONFIRM_PICK_RETRY_SECONDS and stamp > sent_at
                        and key == old_key and proof is not None and proof == self.pick_confirmation(frame)
                        and not self.retries.get(action.token)
                        and self.dispatch(action,{**frame,'_retry_pick_proof':proof}) is True):
                    self.retries[action.token]=1
                    self.metrics['retries']+=1
                    self.pending=(action,now,old_key);self.metrics['inputs']+=1;self.last_progress=now
                    return action
            elif (now-last_sent_at >= {'close_result': .5, 'target': self.TARGET_RETRY_SECONDS}.get(action.kind,self.ACK_SECONDS)
                    and self.retry_proven(action,frame)):
                count=self.retries.get(action.token,0)
                matches=self.pending_target_matches(frame) if action.kind=='target' else None
                enemy_target=action.kind=='target' and str(action.value).startswith('enemy:')
                # A raw enemy:N label can move when the target set changes.
                # Only the same positively tracked enemy may receive a retry.
                same_target=(not enemy_target or matches is not None
                             and len(matches)==1 and matches[0].get('id')==action.value)
                if count<(10 if action.kind=='close_result' else self.MAX_RETRIES):
                    # Same-stage evidence only. Revalidate coordinates in dispatch.
                    if same_target and self.dispatch(action,frame) is True:
                        self.retries[action.token]=count+1;self.metrics['retries']+=1
                        self.pending=(action,now,old_key);self.metrics['inputs']+=1;self.last_progress=now
                        return action
                    elif action.kind=='target' and getattr(self.dispatch,'target_list_changed',False):
                        rebound=self.rebind_pending_target(action,getattr(self.dispatch,'last_checked_facts',None) or {},now,old_key)
                        if rebound is not None:return rebound
                elif now-sent_at>=ack_limit:self.alert('input_ack_timeout')
            if self.pending and action.kind=='queue' and self.retire_unaccepted_queue(frame,now,live=True):
                return None
            if self.pending:
                # Draft portraits animate for longer than a combat selection.
                # Keep polling/replanning immediately; only the diagnostic
                # deadline is longer, never the next input's dispatch time.
                limit=600 if action.kind in ('queue','confirm_notice') else ack_limit
                if now-sent_at>=limit:self.alert('input_ack_timeout')
                return None
        # Persisted in-flight actions from a previous process are uncertain.
        if c.data.get('pending_action'):
            if self.retire_unaccepted_queue(frame,now):return None
            saved=c.data['pending_action']
            if (saved.get('kind')=='queue' and frame.get('verified') is True and frame.get('account')==c.account
                    and (frame.get('stage') in ('pick','ban','leader','turn','result')
                         # 2026-12-16 09:35 account2: the engraving warning appears only after the queue tap was
                         # accepted; a restart left that queue unacknowledged and the dialog was never answered.
                         or (frame.get('stage')=='engraving_warning'
                             and str(saved.get('token','')).startswith(str(frame.get('match_id'))+':')))):
                # 2026-11-10 account1: a restart during matchmaking left the queue
                # tap unacknowledged; the match was played (and lost) and its
                # result screen was never closed. A verified draft/battle/result
                # frame proves the queue was accepted.
                c.acknowledge(saved['token'],True)
                LOG.warning('%s world_arena queue from the previous process acknowledged by stage=%s',c.account,frame.get('stage'))
            elif (saved.get('kind') in ('skill','target') and frame.get('verified') is True
                    and frame.get('account')==c.account
                    and (frame.get('stage') in ('result','lobby')
                         or (frame.get('stage')=='turn' and ':'+str(frame.get('stage_id'))+':' not in str(saved.get('token'))))):
                # 2026-11-12 account2: an update restart landed mid-battle; the
                # match then ended and the DEFEATED screen was never closed. A
                # verified result/lobby/next-turn frame proves that old combat
                # input no longer matters; it is never resent.
                c.data['pending_action']=None
                LOG.warning('%s world_arena %s from the previous process dropped at stage=%s',
                            c.account,saved.get('kind'),frame.get('stage'))
            elif (saved.get('kind') in ('scroll_pool','pick','ban','leader','confirm_pick','confirm_ban','confirm_leader')
                    and frame.get('verified') is True and frame.get('account')==c.account
                    and (frame.get('stage') in ('turn','animation','result','lobby')
                         or (frame.get('match_id') and not str(saved.get('token','')).startswith(str(frame.get('match_id'))+':')))):
                # 2026-11-26 09:09 account2: a draft scroll_pool from the 7th match survived the restart and
                # held the account on unresolved_input_after_restart in the lobby. Draft input is meaningless
                # once that draft is over (battle/result/lobby or another match); it is never resent.
                c.data['pending_action']=None
                LOG.warning('%s world_arena draft %s from the previous process dropped at stage=%s',
                            c.account,saved.get('kind'),frame.get('stage'))
            else:
                self.alert('unresolved_input_after_restart');return None
        # 2026-11-12: a restart for an update waits for every account to be in
        # the lobby. RESTART_HOLD (removed at start-up) holds new matchmaking
        # only; a match in progress is played to its end.
        # 2026-11-26 user: after every 옥절 match pause for review (rta_local.match_review creates the file,
        # the reviewer deletes it to continue). Same effect as RESTART_HOLD, one account only.
        hold=RESTART_HOLD.exists() or (RESTART_HOLD.parent/('WA_REVIEW_HOLD-%s'%c.account)).exists()
        if frame.get('stage')=='lobby' and (self.queue_blocked or self.persist_queue is None or hold):
            # Blocking new matchmaking must not block a finished match's
            # independently verified result/wing reconciliation.
            if c.data.get('deferred_result') and c.budget.data.get('pending'):
                c.plan(frame,now)
            return None
        f=dict(frame)
        if f.get('stage')=='turn' and now-self.started>=self.FALLBACK_SECONDS:
            # Fast, verified basic skill avoids spending the clock optimizing.
            # It still requires active monster, readiness and legal targets.
            f['force_basic_attack']=True
            selection=c.data.get('selection')
            if selection and selection.get('token')==str(f.get('match_id'))+':'+str(f.get('stage_id')):
                ready=f.get('ready_skills',{})
                selected_ready=ready.get(selection.get('skill_id'),ready.get(str(selection.get('skill_id')))) is True
                masks = f.get('valid_skill_targets') or {}
                skill_id = selection.get('skill_id')
                legal_targets = masks.get(skill_id, masks.get(str(skill_id)))
                target_lost = legal_targets is not None and not legal_targets
                settled=(getattr(self,'skill_selection_at',None) is None
                         or now-self.skill_selection_at>=self.SKILL_SELECTION_GRACE_SECONDS)
                # 2026-11-12: all 80 basic-attack fallbacks today were 'visible_enemy_hp'
                # (enemy arrows hidden under buff icons/text, e.g. '보호'). An
                # enemy-target skill 2/3 may use the same verified HP-bar enemies
                # as skill 1; ally/self skills still need their arrows.
                if (settled and selection.get('slot')!=1 and (target_lost or f.get('selected_skill')!=selection.get('slot') or not selected_ready
                        or (f.get('target_fallback')=='visible_enemy_hp' and not self.enemy_skill_selected(f)))
                        and catalog_decision(c.planner,{**f,'force_basic_attack':True,'valid_skill_targets':None},record=False) is not None):
                    fallback_state=(selection,c.data.get('pending_action'),self.pending,list(c.data['acked']))
                    f['_fallback_from_skill']=selection.get('slot')
                    c.data['selection']=None
                    f['valid_skill_targets']=None # Select basic; its next fresh frame must verify targets.
                    # A proven no-op can use a new attempt token without
                    # repeating an already accepted turn action.
                    c.data['acked']=[t for t in c.data['acked'] if t!=selection['token']+':skill']
                else:f.pop('force_basic_attack',None)
        action=c.plan(f,now)
        if action is None:
            if fallback_state is not None:
                c.data['selection'],c.data['pending_action'],self.pending,c.data['acked']=fallback_state
                return None
            wait=getattr(self,'draft_wait',None)
            if (f.get('stage') in ('ban','leader') and wait and wait[0] == key
                    and wait[1] is not None and wait[3] in c.data.get('acked',[])
                    and f.get('selected_'+f['stage']) == wait[1]
                    and f.get('confirm_enabled') is False and 0 <= now-wait[2] < 35.0):
                # Own confirmation is positively ACKed. The same disabled
                # screen may remain while the opponent's timer expires.
                return None
            limit = self.STALL_SECONDS
            if f.get('stage') == 'turn':
                token = str(f.get('match_id')) + ':' + str(f.get('stage_id')) + ':target'
                if token in c.data.get('acked', []):
                    return None
                if not f.get('enemies'):
                    limit = 6.0
            if now-self.last_progress>=limit and f.get('own_turn') is True:
                self.alert('no_usable_action')
            return None
        if action.kind in ('queue','decline_spectator'):
            # Atomic durable reserve must succeed before touching the queue UI.
            if self.persist_queue is None or self.persist_queue(c.data) is not True:
                self.alert('queue_persistence_failed');return None
        if action.kind=='target':f['selected_skill_enemy']=self.enemy_skill_selected(f)
        if self.dispatch(action,f) is True:
            dispatched=getattr(c,'on_action_dispatched',None)
            if callable(dispatched):dispatched(action,getattr(self.dispatch,'last_dispatched_facts',None) or f)
            if action.kind == 'skill':self.skill_selection_at=now
            self.pending_pick_proof=self.pick_confirmation(f) if action.kind=='confirm_pick' else None
            self.pending_scroll_proof=({'frame':self.pool_scroll_proof(getattr(self.dispatch,'last_dispatched_facts',None) or f),
                                       'sent_at':self.dispatch.clock() if callable(getattr(self.dispatch,'clock',None)) else now}
                                       if action.kind=='scroll_pool' else None)
            self.pending_draft_choice = (f.get('selected_ban') if action.kind == 'confirm_ban' else
                                         f.get('selected_leader') if action.kind == 'confirm_leader' else None)
            self.target_replan_since=None
            self.guard_replan_since=None
            self.pending=(action,now,key);self.metrics['inputs']+=1;self.last_progress=now
            if action.kind=='target':
                actual=getattr(self.dispatch,'last_dispatched_facts',None) or f
                uid=next((u.get('uid') for u in actual.get('enemies',()) if u.get('id')==action.value),None)
                self.pending_target_proof={'account':actual.get('account'),'key':self.key(actual),
                    'actor':actual.get('actor_id'),'skill':actual.get('selected_skill'),'uid':uid,
                    'skill_id':(c.data.get('selection') or {}).get('skill_id'),
                    'enemy_count':len(actual.get('enemies',()))}
                self.pending_target_started=now;self.pending_target_rebound=False
            return action
        # A guarded non-dispatch is known not to have clicked. The next fresh
        # frame may replan it, including selecting a different legal skill.
        c.data['pending_action']=None
        if action.kind=='skill':c.data['selection']=None
        if fallback_state is not None:
            c.data['selection'],c.data['pending_action'],self.pending,c.data['acked']=fallback_state
            if getattr(self.dispatch,'fallback_selection_arrived',False):
                self.guard_replan_since=None
                if now-self.last_progress>=self.TARGET_ACK_SECONDS:self.alert('no_usable_action')
                return None
        if action.kind=='queue':
            c.budget.data['pending']=None
            if self.persist_queue(c.data) is not True:self.alert('queue_release_persistence_failed')
        if getattr(self.dispatch, 'phase_transition', False) is True:
            self.last_progress=now
            self.target_replan_since=None
            self.guard_replan_since=None
            return None
        if getattr(self.dispatch, 'target_list_changed', False) is True:
            if self.target_replan_since is None:
                self.target_replan_since = now
            if now - self.target_replan_since >= self.TARGET_REPLAN_SECONDS:
                self.alert('guarded_input_blocked')
            return None
        # Rejected input was never sent. Measure a continuous block from the
        # first rejection, not from the preceding skill or another action.
        if self.guard_replan_since is None:self.guard_replan_since=now
        if (now-self.guard_replan_since>=self.STALL_SECONDS
                and not getattr(self.dispatch,'turn_transition',False)):
            self.alert('guarded_input_blocked')
        return None
