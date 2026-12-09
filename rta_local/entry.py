"""Verified, account-local navigation to RTA. This route never starts a battle."""
import json,time,logging
from pathlib import Path
import numpy as np
from PIL import Image

SIZE=(1000,562)

class LobbyEntry:
    def __init__(self,worker):
        self.w=worker
        root=Path(worker.cfg['_config_path']).resolve().parent/'profiles/templates/world_arena/entry'
        self.spec=json.loads((root/'rules.json').read_text(encoding='utf8'))
        self.templates={a['file']:np.asarray(Image.open(root/a['file']).convert('RGB'),dtype=np.float32)
                        for rule in self.spec.values() for a in rule['anchors']}

    def describe(self,image,service=False):
        w=self.w;im=image.convert('RGB').resize(SIZE,Image.Resampling.LANCZOS)
        from swmanager.vision import action_coordinates
        # Reuse the close-control detector. The limited package artwork and
        # prices can change independently of its registered top-right X.
        overlay = w.rec.navigation.facts(image, promotion_only=True, normalized=im)
        if overlay:
            if not overlay.get('close_verified'):
                return None
            point = overlay.get('close_xy')
            if point is None and 'close_promotion' in w.rec.profile.get('actions', {}):
                point = action_coordinates(w.rec.profile, 'close_promotion', SIZE)
            if point is not None:
                return {'stage': overlay.get('overlay', 'dungeon_promotion'),
                        'action': 'rta_close_promotion', 'xy': point}
            return None
        # 2026-11-18 23:57 account3: 'WORLD ARENA 2vs2 TEAM BATTLE!' notice over
        # the lobby (top-right X) was unknown and stopped the challenge entry.
        for name,action in [('team_battle_notice','rta_close_team_battle_notice'),
                            ('wish_temple','rta_close_wish_temple'),
                            ('support_notice','rta_close_support_notice'),
                            ('normal_lobby','rta_open_tab'),('world_choice','rta_choose_world')]:
            if name not in self.spec:continue
            rule=self.spec[name]
            if all(1-float(abs(np.asarray(im.crop(a['roi']),np.float32)-self.templates[a['file']]).mean())/255>=a['threshold']
                   for a in rule['anchors']):
                return {'stage':name,'action':action,'xy':rule['xy']}
        # navigation_only is HOME-only in ArenaVision; world map and chooser
        # transitions require its complete, independently anchored route rules.
        f=w.rec.arena.facts(image,normalized=im,navigation_only=True) if not service else {}
        if not f:f=w.rec.arena.facts(image,normalized=im,entry_only=True)
        stage=f.get('state')
        if service and stage=='arena_home_basic' and f.get('dungeon_complete') and f.get('facility_button'):
            return {'stage':stage,'action':'rta_open_completed_dungeon','xy':f['facility_button']}
        if stage=='arena_home_basic' and f.get('arena_action')=='arena_world':
            return {'stage':stage,'action':'rta_open_world','xy':f['arena_xy']}
        if stage and stage.startswith('arena_home_repeat'):
            point=w.rec.arena.locate_ground(im)
            if point:return {'stage':'village_selected','action':'rta_deselect_village','xy':point}
        if stage and stage.startswith('arena_world') and f.get('arena_action')=='arena_building':
            return {'stage':stage,'action':'rta_open_building','xy':f['arena_xy']}
        if stage=='arena_choice' and f.get('world_maintenance'):
            # 2026-11-27 17:11 account2: the World Arena card showed '점검 중' (game maintenance after
            # the 17:01 client update). Its emblem is covered, the chooser was unknown and the entry
            # paused as world_arena_entry_unacknowledged. The request now ends; the chooser's back
            # arrow returns to the world map and normal management continues.
            return {'stage':'arena_choice_maintenance','action':'rta_world_maintenance','xy':[950,514]}
        if stage=='arena_choice':
            # Chooser captions + emblem are independently matched by
            # ArenaVision. The World Arena card position depends on the layout:
            # right card (legacy 2-card) or middle card (Arena/World/Dimension).
            return {'stage':stage,'action':'rta_choose_world','xy':f.get('world_xy',[660,260])}
        # An explicitly requested activity switch may close a verified menu or
        # hide the repeat window. It never buys, sells, confirms or stops a fight.
        o=w.rec.recognize(image)
        # 2026-11-26 19:14 (옥절 'world_arena_entry_screen_required'): a '차원홀 에너지 부족·충전?' 예/아니오 dialog left by
        # normal management blocked the entry route for 90 s. It is declined with 아니오 (never a purchase), the same
        # test and point as swmanager.dimension (peer fix 19:30).
        try:
            from swmanager.dimension import DimensionCycle
            if DimensionCycle.charge_prompt(o):
                return {'stage':'charge_prompt','action':'rta_decline_charge','xy':[586,340]}
        except Exception:
            pass
        # After 아니오 the dimension windows stay open (peer 19:40, DimensionVision coordinates at 1000x562):
        # preparation -> cancel, stage list -> X, region chooser (repeat window, 차원홀 tab) -> X -> village.
        # The entry gate taps again only after the screen changed, so the same X is never double-tapped.
        dimension_exits={'dimension_preparation':('rta_cancel_dimension_preparation','cancel_xy',[870,515]),
                         'dimension_list':('rta_close_dimension_list','close_xy',[899,51]),
                         'dimension_regions':('rta_close_dimension_regions',None,[934,79])}
        if o.state in dimension_exits:
            action,key,default=dimension_exits[o.state]
            return {'stage':o.state,'action':action,'xy':(o.facts.get(key) if key else None) or default}
        if (service and o.state in {'finished','sold'} and o.facts.get('battle_supported') is not False
                and (o.facts.get('battle_supported') is True or o.facts.get('result_verified')
                     or o.facts.get('arena_layout')=='dungeon_energy_result')):
            return {'stage':o.state,'action':'rta_service_completed_dungeon','xy':None}
        if (o.state == 'dungeon_home' and o.facts.get('menu') in {'repeat', 'facility'}
                and o.facts.get('arena_action') == 'arena_deselect' and o.facts.get('deselect_xy')):
            return {'stage': 'village_selected', 'action': 'rta_deselect_village',
                    'xy': o.facts['deselect_xy']}
        exits={'shop':'close_shop','dungeon_world':'close_repeat_world','dungeon_list':'close_map_list',
               'restart':'cancel_preparation','dungeon_restart':'cancel_preparation',
               'running':'close_repeat_world','finished':'close_repeat_world','sold':'close_repeat_world',
               # The repeat window's X only hides it; the batch keeps running.
               'dimension_running':'close_repeat_world'}
        name=exits.get(o.state)
        if o.state=='dungeon_return' and o.facts.get('action')=='close_magic_shop':
            name='close_magic_shop'
        if name and name in w.rec.profile.get('actions',{}):
            return {'stage':o.state,'action':'rta_exit_'+name,'xy':action_coordinates(w.rec.profile,name,SIZE)}
        return None

    def tick(self,cycle,image):
        w=self.w;task=cycle.task;request=task.get('start_requested')
        if not request:return False
        dimension=getattr(w,'dimension_cycle',None)
        if dimension is not None and dimension.active:
            # User 2026-11-10: World Arena does not wait. The running repeat
            # battle (Inferas included) keeps going in the background.
            background_dimension(w)
        service = getattr(cycle, 'can_service_dungeon', lambda: False)()
        route = self.describe(image, service=service)
        now = time.time()
        promotion = route is not None and route['action'] in {'rta_close_promotion','rta_close_wish_temple','rta_close_team_battle_notice'}
        promo_gate = task.get('entry_promotion_pending')
        slot = 'entry_promotion_pending' if promotion or (promo_gate and route is None) else 'entry_pending'
        # A modal appearing after a navigation tap cannot acknowledge that tap.
        # Resume its deadline only after a recognizable underlying route returns.
        if promo_gate and route and not promotion:
            task.pop('entry_promotion_pending')
            if task.get('entry_pending'):
                task['entry_pending']['sent_at'] += max(0, now - promo_gate['sent_at'])
            cycle.save()
        gate = task.get(slot)
        if not promotion and not promo_gate:
            task.pop('promotion_retries', None)
        # 2026-11-30 17:11 account3: closing one ad revealed the next (초특가 패키지) with its X at the same point; the
        # identical signature read as 'first popup still closing' and the entry paused after 12 s. A verified popup
        # that is still there 3 s after its close tap is closed again (fresh capture re-verifies the X below), max 4.
        if (gate and promotion and slot == 'entry_promotion_pending' and self.signature(route) == self.signature(gate)
                and now - gate['sent_at'] > 3 and task.get('promotion_retries', 0) < 4):
            task['promotion_retries'] = task.get('promotion_retries', 0) + 1
            task.pop(slot, None); cycle.save()
            logging.getLogger('rta_local').info('%s RTA entry popup still open after close; closing again (%d)',
                                                w.id, task['promotion_retries'])
            return True
        if gate and (route is None or self.signature(route) == self.signature(gate)):
            task['start_wait_reason'] = '팝업이 닫혔는지 확인 중입니다.' if promo_gate and slot == 'entry_promotion_pending' else '월드아레나 이동 입력의 화면 전환을 확인 중입니다.'
            if now-gate['sent_at']>12 and gate.get('action')=='rta_deselect_village' and gate.get('retries',0)<2:
                # 2026-11-10 23:58 account3: one ground tap did not clear the
                # selected building (another building/animation took it). A fresh
                # ground point is tried again; only a third failure stops.
                retries=gate.get('retries',0)+1
                task.pop(slot,None);task['deselect_retries']=retries;cycle.save()
                return True
            if now-gate['sent_at']>12:
                error = '팝업 닫기 후 화면이 바뀌지 않았습니다.' if slot == 'entry_promotion_pending' else '월드아레나 이동 입력 후 화면이 바뀌지 않았습니다.'
                task.update(start_error=error,phase='halted')
                task.pop('start_requested',None);cycle.save();w.pause('world_arena_entry_unacknowledged')
            return True # Never repeat an unacknowledged input.
        if gate:
            task.pop(slot);task.pop('deselect_retries',None);cycle.save()
        if route and route['action']=='rta_world_maintenance':
            return self.end_for_maintenance(cycle,route)
        if not route:
            reason='현재 화면에서 월드아레나 입장 경로를 확인 중입니다. 마을 또는 아레나 로비가 필요합니다.'
            task['start_wait_reason']=reason
            if now-request.get('at',now)>90:
                task.update(start_error=reason,phase='halted');task.pop('start_requested',None)
                cycle.save();w.pause('world_arena_entry_screen_required')
            elif getattr(self,'last_wait_reason',None)!=reason:
                self.last_wait_reason=reason;cycle.save()
            return True
        if cycle.stopped():return True
        if hasattr(w,'retire_stale_sale_for_entry'):w.retire_stale_sale_for_entry()
        if w.operation or w.store.unresolved(w.id):
            task.update(start_error='이전 구매·판매 결과 확인이 필요합니다.',phase='halted')
            task.pop('start_requested',None);cycle.save();w.pause('world_arena_start_rejected');return True
        fresh=w.device.capture()
        fresh_route = self.describe(fresh, service=service)
        if self.signature(fresh_route) != self.signature(route):return True
        if cycle.stopped():return True
        route = fresh_route
        if route['action'] in {'rta_open_completed_dungeon','rta_service_completed_dungeon'}:
            point = route['xy']
            cycle.start_dungeon_service('opening' if point else 'settling')
            if point:
                cycle.tap(tuple(round(v*fresh.size[i]/SIZE[i]) for i,v in enumerate(point)))
            return True
        task[slot]={**route,'sent_at':now,
                    'retries':task.get('deselect_retries',0) if route['action']=='rta_deselect_village' else 0}
        task['start_wait_reason']={'rta_close_promotion':'확인된 팝업을 닫고 있습니다.',
            'rta_close_wish_temple':'소원의 신전 화면을 닫고 있습니다.',
            'rta_close_team_battle_notice':'월드아레나 2vs2 팀 배틀 안내를 닫고 있습니다.',
            'rta_deselect_village':'마을의 건물 선택을 해제하고 있습니다.',
            'rta_open_world':'마을에서 월드맵으로 이동 중입니다.',
            'rta_open_building':'아레나 건물로 이동 중입니다.',
            'rta_choose_world':'월드아레나를 선택했습니다. 로비를 확인 중입니다.',
            'rta_close_support_notice':'지원 몬스터 명단 갱신 안내를 닫고 있습니다.',
            'rta_open_tab':'일반 아레나에서 월드아레나 탭으로 이동 중입니다.'}.get(route['action'],
                '확인된 메뉴를 닫고 월드아레나로 이동 중입니다.')
        cycle.save() # Persist before input; exceptions retain the uncertain intent.
        try:w.device.tap(tuple(round(v*fresh.size[i]/SIZE[i]) for i,v in enumerate(route['xy'])))
        except Exception as exc:
            from swmanager.windows_input import WindowsInputError
            if isinstance(exc,WindowsInputError) and str(exc) in {'windows_emergency_stop','windows_frame_expired','windows_fresh_capture_required'}:
                task.pop(slot,None);cycle.save()
            raise
        w.last_image=fresh;w.last_action=route['action'];w.history.append((now,route['action']))
        logging.getLogger('rta_local').info('%s RTA entry action=%s stage=%s',w.id,route['action'],route['stage'])
        return True

    def end_for_maintenance(self,cycle,route):
        """World Arena under game maintenance: end this request (no pause, no retry) and leave the chooser."""
        w=self.w;task=cycle.task
        task.update(enabled=False,no_more_matches=True,phase='request_complete',
                    start_error='월드아레나 점검 중입니다. 점검이 끝난 뒤 다시 요청하세요.',
                    start_wait_reason='월드아레나 점검 중 — 요청을 종료하고 일반 관리로 돌아갑니다.')
        for key in ('start_requested','entry_pending','entry_promotion_pending','deselect_retries'):
            task.pop(key,None)
        cycle.save()
        log=logging.getLogger('rta_local')
        log.warning('%s World Arena under maintenance; request ended without pause',w.id)
        fresh=w.device.capture()
        if self.signature(self.describe(fresh))!=self.signature(route):
            return True
        w.device.tap(tuple(round(v*fresh.size[i]/SIZE[i]) for i,v in enumerate(route['xy'])))
        w.last_image=fresh;w.last_action=route['action'];w.history.append((time.time(),route['action']))
        log.info('%s RTA entry action=%s stage=%s',w.id,route['action'],route['stage'])
        return True

    @staticmethod
    def signature(route):
        if route is None:
            return None
        stage, action = route['stage'], route['action']
        # A verified empty point may move as the village animates. A new
        # point still belongs to the same selected state, so it is not an ACK.
        return (stage, action) if action == 'rta_deselect_village' else (stage, action, route['xy'])


def background_dimension(w):
    """Leave a running dimension batch to the game; World Arena owns the screen now."""
    d=w.dimension_cycle
    if not d.active:return False
    d.task.update(enabled=False,phase='background_for_world_arena',inflight=False,
                  backgrounded_at=time.time())
    d.save()
    import logging
    logging.getLogger('swmanager').info('%s dimension batch left running in the background for World Arena',w.id)
    return True
