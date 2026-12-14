"""Account-local, observed return to home before changing activity.

Emergency stop remains immediate. Ordinary pause settles the current battle
and rewards, then latches at home. Financial reconciliation is never bypassed.
"""
import time

class ActivityTransition:
    def __init__(self,worker):
        self.w=worker;self.task=worker.store.flag(worker.id,'activity_transition') or {};self.callback=None

    @property
    def active(self):return bool(self.task.get('enabled'))

    def save(self):self.w.store.flag(self.w.id,'activity_transition',self.task)

    def act(self,o,name,xy,now):
        if not xy:return False
        key=o.state+':'+name;attempts=self.task.setdefault('attempts',{})
        item=attempts.get(key,{'count':0,'last':-10})
        if item['count'] and now-item['last']<5:return False
        if item['count']>=3:
            self.w.pause('activity_route_unverified');return False
        if self.w.arena_cycle.tap(o,name,xy,now):
            attempts[key]={'count':item['count']+1,'last':now};self.save();return True
        return False

    def retire_expired(self):
        """Finish old navigation intent without extending it or touching a game."""
        if not self.active or time.time()-self.task.get('started',0)<=3600:return False
        w=self.w;detail=w.name+': 메인 복귀 요청 유효 시간이 지나 종료했습니다.'
        self.task.update(enabled=False,finished=time.time(),status='failed',failure='activity_home_timeout')
        callback,self.callback=self.callback,None
        self.save()
        ticket=w.remote_ticket or {}
        if ticket.get('home_only') and ticket.get('id')=='home-'+w.id:
            w.finish_remote('cancelled',detail)
        w.history.append((time.time(),detail))
        if callback:callback(self.task['id'],'failed',detail)
        return True

    def request(self,cid,goal,callback,*,channel_repeat=False):
        w=self.w
        if w.operation or w.store.unresolved(w.id):raise ValueError('미확인 구매·판매를 먼저 확인해야 합니다. 중복 실행하지 않습니다.')
        if (goal.startswith('tower:') and goal.rsplit(':',1)[1] in {'normal','hard','both'}
                and not w.state.startswith(('arena_','world_arena_'))
                and not getattr(getattr(w,'world_cycle',None),'active',False)):
            w.tower_cycle.follow_current(cid,goal.rsplit(':',1)[1],callback)
            return
        self.retire_expired()
        if goal in {'world_boss','rune_inventory_manage'}:
            if w.tower_cycle.active:w.tower_cycle.stop_at_home()
            darena=getattr(w,'dimension_arena',None)
            if darena and darena.active:darena.return_for_activity()
        if self.active and self.task.get('dimension_auto') and not cid.startswith('dimension-auto-'):
            # 2026-11-11 00:00 account3: '죽던' was refused because automatic Inferas
            # had just restarted. A user request always replaces an automatic job.
            self.task.update(enabled=False,finished=time.time(),replaced_by=cid);self.save()
        if self.active and self.task.get('goal')!='ameria_counter_unverified':
            # 2026-11-12 user: a newer request was refused while the previous
            # one was still returning home. The return continues; only its
            # destination changes to the latest request.
            old_id,old_callback=self.task.get('id'),self.callback
            self.task.update(goal=goal,id=cid,started=time.time(),channel_repeat=bool(channel_repeat))
            self.task.pop('unknown_since',None)
            self.callback=callback;self.save()
            if old_callback and old_id!=cid:
                old_callback(old_id,'cancelled',w.name+': 새 요청으로 목표 변경')
            return
        if self.active:raise ValueError('메인 화면 복귀 작업이 진행 중입니다. 현황에서 완료를 확인해 주세요.')
        world=getattr(w,'world_cycle',None)
        if world and getattr(world,'task',{}).get('start_requested'):
            world.stop_validation() # A newer normal activity supersedes queued entry, not match evidence.
        w.resume(allow_dungeon=True)
        if w.remote_ticket:w.finish_remote('cancelled',w.name+': 새 활동 요청으로 기존 이동 작업 종료')
        if w.arena_cycle.request:w.arena_cycle.finish_request('cancelled','새 활동으로 전환')
        self.task={'enabled':True,'id':cid,'goal':goal,'started':time.time()}
        if channel_repeat:
            self.task['channel_repeat'] = True
        self.callback=callback;self.save()
        if w.tower_cycle.active:w.tower_cycle.stop_at_home()

    def tick(self,o,now,*,repeat_progress=None):
        if not self.active:return False
        w=self.w;s=o.state;f=o.facts;t=self.task
        if w.paused.is_set() or w.emergency.is_set() or w.stop.is_set():return True
        if s=='dungeon_promotion':return False # Central verified ad handler owns this.
        if w.operation or w.store.unresolved(w.id):return False
        if self.retire_expired():return True
        # 2026-11-20 14:36 account3: a challenge entry over a finished Inferas
        # window (energy shortage) matched no route and paused after 180 s.
        # Settle it through the same audited dimension exit as World Boss.
        if t['goal'] in {'world_boss','rune_inventory_manage','challenge_entry'}:
            darena=getattr(w,'dimension_arena',None)
            if darena and darena.active:
                darena.return_for_activity()
                if darena.tick(o,now):return True
                if darena.active:return False
            if w.tower_cycle.active:
                # Leave an unpurchased resource dialog rather than refilling for
                # a Trial that is being stopped. An existing ledger was guarded above.
                exits={'charge_method':('close_activity_charge',f.get('charge_close_xy')),
                       'shop':('close_shop',self.point('close_shop')),
                       'purchase_confirm':('cancel_purchase',self.point('cancel_purchase')),
                       'energy_required':('open_charge',self.point('open_charge'))}
                if s in exits:
                    name,xy=exits[s];self.act(o,name,xy,now);return True
                return w.tower_cycle.tick(o,now)
            d=w.dimension_cycle
            if s=='dimension_rewards_pending':
                self.act(o,'cancel_unsettled_rewards',f.get('cancel_xy'),now);return True
            if s=='dimension_finished' and not d.exiting:
                if f.get('region') not in d.task.get('regions',[]) or f.get('stage')!=5:
                    w.pause('activity_dimension_context_unverified');return True
                d.task.update(enabled=True,user_stopped=True,sale_verified=False)
                d.begin_exit();w.expected=None
                return True # Next frame is adapted to the audited red-energy sale.
            if d.active and not d.exiting and s in {'dimension_preparation','dimension_list','dimension_regions'}:
                no_battle=not d.task.get('inflight')
                d.task['user_stopped']=True;d.begin_exit()
                d.task['sale_verified']=no_battle;d.save()
            if d.exiting and d.task.get('sale_verified') and s in {'dungeon_home','dungeon_map','dungeon_world'}:
                d.task.update(enabled=False,phase='exited',finished=time.time());d.save();w.expected=None
            ex=getattr(w,'exploration_cycle',None)
            if ex and (s.startswith('exploration_') or ex.active and s in {'dungeon_home','purchase_done'}):
                if ex.tick(o,now):return True
        # 2026-11-10/12: Arena, pause and Trial requests during an Inferas batch
        # waited 180 s on this window and paused (account3). Stop it as for a
        # dungeon change; the dimension exit settles its rewards.
        if s=='dimension_running' and (t['goal'].startswith(('dungeon:','tower:')) or t['goal'] in {'arena','pause','world_boss','rune_inventory_manage'}):
            # 2026-11-10 account3: a dungeon choice during Inferas waited 180 s
            # on this screen and paused. It is a running battle to stop; the
            # dimension exit settles its rewards afterwards.
            d=w.dimension_cycle
            if d.active or not d.task.get('user_stopped'):
                d.task.update(enabled=False,phase='background_for_world_arena',user_stopped=True,inflight=False);d.save()
            s='running';f={**f,'dungeon':'dimension'}
        elif w.dimension_cycle.task.get('user_stopped') and (s.startswith('dimension_') or w.dimension_cycle.active):
            # The stopped batch's result/sale/exit screens belong to the dimension
            # exit flow; the dungeon goal resumes from the world map afterwards.
            return w.dimension_cycle.tick(o,now) if t['goal'] in {'world_boss','rune_inventory_manage','challenge_entry'} else False
        if s=='running' and t['goal'].startswith('dungeon:'):
            target=t['goal'].split(':',1)[1]
            same=(f.get('dungeon')==target and f.get('difficulty')==('5' if target=='raid' else 'hard')
                  and f.get('battle_supported') is not False)
            progress=repeat_progress or {}
            if ((same and not progress) or
                    (not f.get('dungeon') and w.store.flag(w.id,'dungeon')==target)):
                return True
            if same and progress.get('total')==30 and progress.get('source')!='building':
                ticket=w.remote_ticket
                if ticket and (not ticket.get('home_only') or ticket.get('phase')!='requested'):
                    return False
                if ticket:w.finish_remote('cancelled','현재 던전 유지')
                t.update(enabled=False,finished=time.time());self.save()
                w.store.flag(w.id,'dungeon',target)
                w.store.flag(w.id,'dungeon_change_pending',False)
                w.store.flag(w.id,'arena_return_dragon',False)
                w.arena_cycle.set_phase('');w.arena_cycle.schedule_probe(now)
                if t.get('channel_repeat'):w.set_channel_repeat_batch(t['id'],target)
                w.expected=None
                from .dungeons import label
                (self.callback or (lambda *args:None))(t['id'],'succeeded',w.name+': 진행 중인 '+label(target)+' 유지')
                return True
        if s in {'running','finished','sold','dungeon_stop_confirm','sell_select','sell_confirm','sale_warning',
                 'arena_battle','arena_battle_off','arena_battle_paused','arena_notice','arena_server_notice',
                 'arena_victory','arena_match_result','arena_rival_result','arena_rival_popup','arena_rival_confirm'}:
            if t.pop('unknown_since',None) is not None:self.save()
        if t['goal']=='ameria_counter_unverified':
            ticket = w.remote_ticket or {}
            own_home_route = (ticket.get('id') == 'home-'+w.id and ticket.get('home_only')
                              and ticket.get('phase') == 'requested')
            if (s in {'running','finished','sold','charge_method'} and f.get('dungeon')=='dragon'
                    and f.get('difficulty')=='hard' and type(f.get('ameria_remaining')) is int
                    and 0 < f['ameria_remaining'] <= 500 and (not ticket or own_home_route)):
                if own_home_route:
                    w.finish_remote('cancelled', '아메리아 잔량 재확인')
                t.update(enabled=False,finished=time.time())
                self.save()
                w.expected=None
                return s!='charge_method'
            if s=='charge_method' and f.get('charge_close_xy'):
                if self.act(o,'close_ameria_recovery_dialog',f['charge_close_xy'],now):
                    t['started']=time.time()
                    t.pop('unknown_since',None)
                    w.expected=None
                    self.save()
                return True
        if w.tower_cycle.active:return False # Tower finishes its current group and closes its map.
        if s in {'dungeon_home','arena_home_basic','arena_home_repeat'}:
            # 2026-12-09 19:46 account3(훈익): the village did not reset the unknown-screen budget, so one
            # animation frame of a forced-stop result paused at once on a clock started 23 min earlier.
            if t.pop('unknown_since',None) is not None:self.save()
            if t['goal'].startswith('dimension:') and not t.get('background_stopped'):
                # A folded repeat battle is not an idle village. Open it and
                # settle the current fight/rewards through the audited path.
                if f.get('battle_button'):self.act(o,'open_active_battle',f['battle_button'],now)
                elif f.get('menu')=='repeat':self.act(o,'open_repeat',self.point('open_repeat'),now)
                elif f.get('facility_button'):self.act(o,'select_battle_facility',f['facility_button'],now)
                return True
            if f.get('battle_button') and not t.get('background_stopped'):
                self.act(o,'open_active_battle',f['battle_button'],now);return True
            if w.remote_ticket and w.remote_ticket.get('home_only'):w.finish_remote('succeeded','메인 화면 복귀 확인')
            goal=t['goal'];cid=t['id'];callback=self.callback or (lambda *args:None)
            if (goal=='arena' and s=='dungeon_home' and f.get('menu')=='basic'
                    and f.get('idle_facility_verified') and not w.remote_ticket):
                # Explicit Arena transition reached idle home. The superseded
                # dungeon route has no in-flight operation to reconcile.
                w.store.flag(w.id,'dungeon_change_pending',False)
            self.task['enabled']=False;self.save();w.expected=None
            w.arena_cycle.set_phase('');w.store.flag(w.id,'arena_return_dragon',False)
            if goal=='rune_inventory_manage':
                from .rune_inventory import managed
                managed(w)
                callback(cid,'succeeded',w.name+': 선택판매 정리 · 메인 복귀 · 아레나·탐색 관리')
            elif goal=='challenge_entry':
                w.challenge.activate(cid,callback)
            elif goal=='world_boss':
                w.world_boss.start(cid,callback)
            elif goal=='pause':
                w.pause('user_pause');callback(cid,'succeeded',w.name+': 진행 작업 종료 · 메인 화면 복귀 후 일시정지')
            elif goal=='home':     # 2026-11-24 state reset: main screen only, then normal management
                callback(cid,'succeeded',w.name+': 상태 리셋 · 메인 화면 복귀')
            elif goal in {'ameria_complete','ameria_counter_unverified'}:
                from . import blessing_mode
                if goal=='ameria_complete' and blessing_mode.managed(w):
                    blessing_mode.complete(w)
                    callback(cid,'succeeded','축복 모드 완료 · 메인 복귀 · 일반 던전·아레나·탐색 관리')
                else:
                    w.pause(goal)
                    callback(cid,'succeeded','아메리아 용던 작업 종료')
            elif goal.startswith('dimension:'):
                target=goal.split(':',1)[1]
                w.dimension_cycle.start('all' if target=='scanall' else target)
                w.dimension_cycle.task['inspect_only']=target=='scanall'
                w.dimension_cycle.task['automatic']=bool(t.get('dimension_auto'))
                w.dimension_cycle.save();w.store.flag(w.id,'dungeon_change_pending',False)
                w.resume(allow_dungeon=True)
                if target=='scanall':w.dimension_cycle.track_scan(cid,callback)
                else:callback(cid,'succeeded',w.name+': 차원 전투 모드를 적용했습니다. 실제 진행 횟수는 계정 현황에서 확인하세요.')
            elif goal.startswith('tower:') and goal.rsplit(':',1)[1] in {'normal','hard','both'}:
                w.tower_cycle.follow_current(cid,goal.rsplit(':',1)[1],callback)
            elif t.get('channel_repeat'):w.start_remote(cid,goal,callback,channel_repeat=True)
            else:w.start_remote(cid,goal,callback)
            return True
        if s=='arena_server_notice':
            self.act(o,f.get('arena_action') or 'arena_server_notice_close',f.get('arena_xy'),now)
            return True # Dismiss only; preserve the requested destination.
        if s=='arena_victory':
            self.act(o,'arena_reward',f.get('arena_xy'),now)
            return True
        if s=='arena_battle_off':
            self.act(o,'arena_auto',f.get('arena_xy'),now);return True
        if s in {'arena_battle','arena_battle_off','arena_battle_paused','arena_notice'}:
            # Finish only the current Arena battle, never select another rival.
            return w.arena_cycle.tick(o,now)
        routes={'arena_match_result':('arena_result_close',f.get('arena_xy')),
                'arena_rival_result':('arena_rival_stop',f.get('arena_xy')),   # 2026-12-14: '그만하기', never '라이벌'
                'arena_rival_not_ready':('arena_rival_not_ready_close',f.get('arena_xy')),
                'arena_rival_popup':('arena_rival_popup_close',f.get('arena_xy')),
                'arena_rival_confirm':('arena_rival_confirm_no',f.get('arena_xy')),   # '아니오': no next rival
                'arena_rivals':('arena_close_rivals',[880,86]),'arena_lobby':('arena_back',[950,514]),
                'arena_match':('arena_close_rivals',[880,86]),
                'arena_refresh_wait':('arena_dialog_close',f.get('close_xy')),'arena_no_wings':('arena_dialog_close',f.get('close_xy')),
                'arena_choice':('arena_choose',f.get('arena_xy') or [332,260]),
                'tower_choice':('tower_choose_trial',[343,280]),
                'arena_preparation':('arena_cancel_preparation',[972,20]),
                'dungeon_map':('return_home_map',f.get('tower_back_xy') or [949,514]),
                'dungeon_world':('close_repeat_world',[934,79]),
                'dungeon_list':('close_map_list',self.point('close_map_list')),
                'dungeon_return':(f.get('action'),self.point(f.get('action'))),
                'restart':('cancel_preparation',self.point('cancel_preparation')),
                'dungeon_restart':('cancel_preparation',self.point('cancel_preparation')),
                'charge_method':('close_activity_charge',f.get('charge_close_xy')),
                'shop':('close_shop',self.point('close_shop')),
                'purchase_confirm':('cancel_purchase',self.point('cancel_purchase'))}
        if s in {'tower_preparation','tower_map','tower_modes'}:
            routes[s]=('tower_cancel_preparation',[972,20]) if s=='tower_preparation' else (('tower_choose_normal',[336,340]) if s=='tower_modes' else ('tower_close_map',[878,58]))
        if s in routes:
            if s=='dungeon_world' and t['goal'].startswith('dimension:'):
                t['background_stopped']=True;self.save()
            t.pop('unknown_since',None)
            name,xy=routes[s]
            if name and self.act(o,name,xy,now):w.expected=None
            return True
        if s in {'finished','sold'} and w.expected=={'finished_no_sale'}:
            if self.act(o,'close_repeat_world',[934,79],now):
                w.expected=None;t['background_stopped']=True;self.save()
            return True
        if s in {'running','finished','sold','dungeon_stop_confirm','sell_select','sell_confirm','sale_warning'}:
            if not w.remote_ticket:
                from .dungeons import home_dungeon
                w.remote_ticket={'id':'home-'+w.id,'action':'dungeon:'+home_dungeon(w),'home_only':True,
                    'phase':'requested','expires':now+3600,'callback':lambda *a:None}
            return False
        if (t['goal']=='challenge_entry' and getattr(w,'last_image',None) is not None
                and w.challenge.mode_screen(w.last_image)):
            # SWC lobby / entry screen: the mode runner takes over (no 180 s wait).
            self.task['enabled']=False;self.save();w.expected=None
            w.challenge.activate(t['id'],self.callback or (lambda *args:None));return True
        # 2026-12-10: a timer left over from before a pause/restart must not expire on the first frame back.
        now_wall=time.time()
        if now_wall-t.get('unknown_seen',0)>60:t.pop('unknown_since',None)
        t['unknown_seen']=now_wall
        if not t.get('unknown_since'):t['unknown_since']=now_wall;self.save()
        elif now_wall-t['unknown_since']>180:w.pause('activity_unknown_screen')
        return True

    def point(self,name):
        if not name:return None
        p=self.w.rec.profile;xy=p.get('actions',{}).get(name)
        return [xy[i]*(1000,562)[i]/p['size'][i] for i in range(2)] if xy else None
