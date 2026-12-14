"""One independent local capture/decision/input thread and durable ledger per account."""
import json,logging,threading,time
from collections import Counter, deque
from pathlib import Path
import cv2
from swmanager.store import Store
from swmanager.vision import Recognizer
from swmanager.world_arena_live import WorldCycle
from swmanager.world_arena_adapter import WorldScreenAdapter
from .device import MuMuDevice,DeviceError,InputUncertain
from .policy import LocalController
from .status_effects import DebuffReader

LOG=logging.getLogger('rta_local')

def configure_local_frame_limits(runtime):
    """Use the same bounded age before planning and before each fresh input."""
    runtime.MAX_FRAME_AGE=1.0
    runtime.controller.MAX_FRAME_AGE=1.0
    runtime.dispatch.max_frame_age=1.0

class PolicyAdapter(WorldScreenAdapter):
    DENSE_NEW_SLOTS_PER_FRAME=2

    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.vision.local_title_tolerance=True
        from .portrait import DenseCatalogPortraits
        # Build the shared icon patches now, never inside a timed draft frame.
        self.dense_opponents=DenseCatalogPortraits((self.root/self.profile['catalog']).parent)
    def red_mark(self,portrait,left=False):
        if super().red_mark(portrait,left):return True
        if left:return False
        import numpy as np
        from PIL import Image
        if not hasattr(self,'local_ban_masks'):
            self.local_ban_masks=[(np.asarray(Image.open(p).convert('L'))>127).astype(np.uint8)
                                  for p in self.vision.root.glob('marker-ban-local-*.png')]
        actual=self.red_region(portrait)
        for ref in self.local_ban_masks:
            if not .7*ref.sum()<=actual.sum()<=1.6*ref.sum():continue
            kernel=np.ones((3,3),np.uint8)
            if min(np.logical_and(actual,cv2.dilate(ref,kernel)).sum()/max(1,actual.sum()),
                   np.logical_and(ref,cv2.dilate(actual,kernel)).sum()/max(1,ref.sum()))>.88:return True
        return False

    def identity(self,portrait,candidates=None,tall=False):
        # 20:35 speed (SWC): the same pool/roster portraits are matched on every
        # draft frame; cache each distinct portrait's full result (incl. SIFT).
        if self.profile.get('mode')=='swc':
            cache=self.__dict__.setdefault('_identity_cache',{})
            key=(portrait.shape,portrait[::4,::4].tobytes(),tuple(sorted(candidates)) if candidates else None,tall)
            if key in cache:return cache[key]
            if len(cache)>2048:cache.clear()
            cache[key]=result=self._identity_uncached(portrait,candidates,tall)
            return result
        return self._identity_uncached(portrait,candidates,tall)

    def _identity_uncached(self,portrait,candidates=None,tall=False):
        result=super().identity(portrait,candidates,tall=tall)
        if result[0] is not None:return result
        # A strong face match that failed only the colour check is another
        # elemental variant; grayscale SIFT would re-admit it, slowly.
        if getattr(self,'color_rejected',False):return result
        if getattr(self,'_layout_probe',False) or getattr(self,'_opponent_probe',False):return result
        if not hasattr(self,'portrait_verifier'):
            from .portrait import PortraitVerifier
            self.portrait_verifier=PortraitVerifier(self)
        return self.portrait_verifier.identify(portrait,candidates,tall=tall)

    def roster(self,im,boxes,opponent=False):
        self._opponent_probe=opponent
        try:entries=super().roster(im,boxes,opponent)
        finally:self._opponent_probe=False
        # 20:35 speed: only the ban/leader case (exactly one of five unidentified),
        # each portrait once; it ran on every draft frame and cost ~0.9 s.
        if opponent or len(boxes)!=5 or len(entries)!=4:return entries
        # 2026-11-20 SWC: one unidentified own pick (no saved portrait) made the
        # ban/leader screens unverified, so no ban and no leader were entered.
        # Match the missing own portrait against the catalog, pool members only.
        if not hasattr(self,'dense_opponents'):
            from .portrait import DenseCatalogPortraits
            self.dense_opponents=DenseCatalogPortraits((self.root/self.profile['catalog']).parent)
        # held favorites (pick_hold, 2026-12-04) are never picked, so they are not an own pick either
        known={e['index'] for e in entries};taken={e['id'] for e in entries};pool=set(map(str,self.favorites))-self.pick_hold_ids()
        cache=self.__dict__.setdefault('_own_catalog_cache',{})
        for index,box in enumerate(boxes):
            if index in known:continue
            x1,y1,x2,y2=box;p=im[y1:y2,x1:x2]
            if p.size==0 or float(p.std())<25:continue
            key=p[::6,::6].tobytes()
            if key not in cache:
                if len(cache)>64:cache.clear()
                cache[key]=self.dense_opponents.identify(p)
            identity=cache[key]
            if identity not in pool or identity in taken:continue
            taken.add(identity)
            entries.append({'id':identity,'monster_id':identity,'index':index,'point':[(x1+x2)//2,(y1+y2)//2],
                            'banned':self.red_mark(p),'leader':self.red_mark(p,True),'gain':None,'catalog_match':True})
        return sorted(entries,key=lambda e:e['index'])

    def opponent_identities(self,image,entries,boxes,stage='pick'):
        known=self._opponent_identities_frame(image,entries,boxes,stage)
        try:
            self.settle_element_variants(known,stage)
        except Exception:
            import logging
            logging.getLogger('swmanager').exception('%s element variant settle failed; store kept',getattr(self,'account','?'))
        try:
            return self.fill_from_match_store(known,entries)
        except Exception:
            import logging
            logging.getLogger('swmanager').exception('%s opponent store fill failed; frame reads used',getattr(self,'account','?'))
            return known

    VARIANT_READS_KEPT=400

    def settle_element_variants(self,known,stage='pick'):
        """2026-12-03 design 34 D1 fix 8 (R2 남은 오인식 = 같은 몬스터의 다른 속성): the store kept a slot's FIRST read
        for element variants (base method; dense/catalog reads never voted), and that read came from one early frame.
        Replay of the recorded draft reads 11-29~12-03 against battle affinity (qa-native/recog-d1-20261203/an23):
        on 35 judged variant disagreements the live store was right 8 times, the ban-stage majority of all readers'
        frame reads 28 (all-frame majority 26, first read 25). Every reader's read of a slot (this frame, before the
        store fill) is kept per match; when the reads of the stored monster name another element, the ban-stage
        majority (no ban read yet: the all-frame majority; tie: the stored one, else the latest) becomes the slot's variant. A different
        monster stays with the base rules; one id never goes to two slots."""
        key=getattr(self,'roster_match',None)
        if key is None or not known:return
        slots=(self.__dict__.get('match_opponents') or {}).get(key)
        if not slots:return
        reads=self.__dict__.setdefault('match_variant_reads',{}).setdefault(key,{})
        for slot,cid in known.items():
            seq=reads.setdefault(slot,[])
            seq.append((stage=='ban',str(cid)))
            if len(seq)>self.VARIANT_READS_KEPT:del seq[:len(seq)-self.VARIANT_READS_KEPT]
        if len(self.match_variant_reads)>8:self.match_variant_reads.pop(next(iter(self.match_variant_reads)))
        choice=self.__dict__.setdefault('match_variant_choice',{}).setdefault(key,{})
        if len(self.match_variant_choice)>8:self.match_variant_choice.pop(next(iter(self.match_variant_choice)))
        for slot in known:
            cur=slots.get(slot)
            if cur is None:continue
            cur=str(cur)
            same=[(ban,c) for ban,c in reads.get(slot,()) if c[:-1]==cur[:-1]]
            pool=[c for ban,c in same if ban] or [c for ban,c in same]
            if not pool:continue
            counts=Counter(pool);top=max(counts.values())
            # tie: the stored variant stays (alternating reads must not flip the slot every frame), else the latest
            best=cur if counts.get(cur)==top else next(c for c in reversed(pool) if counts[c]==top)
            if best==cur:
                choice[slot]=best
                continue
            if best in {str(v) for k,v in slots.items() if k!=slot}:continue
            import logging
            logging.getLogger('swmanager').info('%s opponent slot %s element variant %s -> %s (%s reads %s)',
                                                getattr(self,'account','?'),slot,cur,best,
                                                'ban' if any(ban for ban,_ in same) else 'draft',dict(counts))
            slots[slot]=best;choice[slot]=best

    def fill_from_match_store(self,known,entries):
        """2026-12-03 design 34 D1 (R1 밴 화면 상대 5명 이름 73~78%): 86 of 106 opponent slots missing from the ban
        decision had been read on the pick screens of the same match. The ban screen draws the opponent tiles washed
        (selectable), so the first ban frame often reads only 2-4 of 5, and the ban was decided on that one frame. A slot
        this frame did not read now takes the match store's name (pick-stage votes + ban-stage rule, base method);
        frame reads always win and one monster is never given to two slots. Only the returned dict is filled; the
        store votes are not fed with filled names."""
        key=getattr(self,'roster_match',None)
        slots=((self.__dict__.get('match_opponents') or {}).get(key) or {}) if key is not None else {}
        if not slots or not entries:return known
        out=dict(known);taken={str(v) for v in out.values()};filled={}
        for entry in entries:
            slot=entry.get('id')
            cid=slots.get(slot)
            if slot in out or not cid or str(cid) in taken:continue
            out[slot]=str(cid);taken.add(str(cid));filled[slot]=str(cid)
        if filled:
            logged=self.__dict__.setdefault('store_fill_logged',{})
            sig=tuple(sorted(filled.items()))
            if logged.get(key)!=sig:
                logged[key]=sig
                if len(logged)>8:logged.pop(next(iter(logged)))
                import logging
                logging.getLogger('swmanager').info('%s opponent slots filled from match store %s (frame read %d of %d)',
                                                    getattr(self,'account','?'),filled,len(known),len(entries))
        return out

    def _opponent_identities_frame(self,image,entries,boxes,stage='pick'):
        # 2026-11-30 17:55: stage passes through (the ban-stage read decides a slot, swmanager design 09)
        known=super().opponent_identities(image,entries,boxes,stage=stage)
        unknown=[entry for entry in entries if entry['id'] not in known]
        if not unknown:return known
        # 2026-11-09: dense face+colour match against every awakened icon.
        # New slots cost ~40 ms once; a cached slot is only re-verified.
        if not hasattr(self,'dense_opponents'):
            from .portrait import DenseCatalogPortraits
            self.dense_opponents=DenseCatalogPortraits((self.root/self.profile['catalog']).parent)
        dense={};fresh=0
        for entry in unknown:
            slot=(tuple(boxes[0]),entry['index'])
            if slot not in self.dense_opponents.slots and fresh>=self.DENSE_NEW_SLOTS_PER_FRAME:continue
            fresh+=slot not in self.dense_opponents.slots
            x1,y1,x2,y2=boxes[entry['index']]
            identity=self.dense_opponents.identify(image[y1:y2,x1:x2],slot)
            if identity is not None:dense[entry['id']]=identity
        dense_counts=Counter(dense.values())
        known={**known,**{slot:identity for slot,identity in dense.items()
                          if dense_counts[identity]==1 and identity not in known.values()}}
        unknown=[entry for entry in entries if entry['id'] not in known]
        if not unknown:return self.remember_catalog_opponents(known,stage)
        if not hasattr(self,'catalog_opponents'):
            from .portrait import CatalogOpponentPortraits
            self.catalog_opponents=CatalogOpponentPortraits((self.root/self.profile['catalog']).parent)
        # Partial probes resume on the same pixels. Keep the frame budget
        # independent of how many unknown opponents are visible.
        deadline=time.perf_counter()+.05
        candidates={}
        for entry in unknown:
            x1,y1,x2,y2=boxes[entry['index']]
            identity=self.catalog_opponents.identify(image[y1:y2,x1:x2],deadline)
            if identity is not None:candidates[entry['id']]=identity
        counts=Counter(candidates.values())
        return self.remember_catalog_opponents({**known,**{slot:identity for slot,identity in candidates.items()
                           if counts[identity]==1 and identity not in known.values()}},stage)

    def remember_catalog_opponents(self,known,stage='pick'):
        """2026-11-27 18:25 (옥절 9·10·12·14판째 적 식별 실패 53~66%): opponents found here by catalog portraits
        reached the draft policy but not the per-match store that design 29 position identity reads (the base
        method stores before this override adds them) -> enemies outside our roster stayed unnamed in battle."""
        key=getattr(self,'roster_match',None)
        if key is not None and known:
            store=self.__dict__.setdefault('match_opponents',{})
            slots=store.setdefault(key,{})
            taken={str(v) for k,v in slots.items()}
            for slot,identity in known.items():
                if slot not in slots and str(identity) not in taken:
                    slots[slot]=str(identity);taken.add(str(identity))
                elif (stage=='ban' and slot in slots and str(slots[slot])[:-1]!=str(identity)[:-1]
                      and str(identity) not in taken):
                    # 2026-11-30 18:30: 'Karl' (20015) stood in for 8 different monsters across the 19 wrong-name
                    # matches — a fallback read at the pick stage; the ban screen had the right one every time.
                    # Same rule as the roster path: a ban-screen read of a DIFFERENT monster replaces the slot.
                    import logging
                    logging.getLogger('swmanager').info('%s opponent slot %s ban-stage catalog read %s over %s',
                                                        getattr(self,'account','?'),slot,identity,slots[slot])
                    taken.discard(str(slots[slot]));slots[slot]=str(identity);taken.add(str(identity))
        return known

    def target_status(self,image,targets):
        if not hasattr(self,'debuff_reader'):self.debuff_reader=DebuffReader()
        # One own turn = one cache scope for the named status icons (design 03 step 3).
        key=(getattr(self,'roster_match',None),getattr(self,'turn_number',None)) if getattr(self,'own_turn',False) else None
        return self.debuff_reader.read(image,targets,raw=getattr(self,'raw_frame',None),cache_key=key)

def install_local_policy(cycle):
    import uuid
    cycle.task.update(require_wing_provenance=True,wing_session=uuid.uuid4().hex,
                      device_serial=getattr(cycle.w,'account',{}).get('serial'),remaining=None)
    if (cycle.task.get('phase')=='halted' and cycle.task.get('entry_pending')
            and cycle.task.get('start_error')=='월드아레나 이동 입력 후 화면이 바뀌지 않았습니다.'):
        cycle.task.update(start_requested={'batch':(cycle.task.get('batch_request') or {}).get('limit',30),
                          'at':time.time(),'recovered_by':'entry_path_fix_3'},phase='starting')
        cycle.task.pop('start_error',None)
    old=cycle.runtime.controller
    # Design 43 (user 2026-12-14): the Special League 20-star engine, only while manager-config.json says
    # {"special_league": {"enabled": true}}; otherwise the World Arena engine is unchanged.
    from .special_league import controller_class_for
    controller_class=controller_class_for(getattr(cycle.w,'cfg',None),cycle.w.id)
    local=controller_class(cycle.w.id,old.favorites,data=old.data,planner=old.planner)
    local.planner.target_policy='debuff_hp'
    local.planner.target_account=cycle.w.id
    local.prepare_policy() # File parsing and draft mechanics stay outside live turns.
    cycle.runtime.controller=local;cycle.adapter.controller=local
    cycle.adapter.__class__=PolicyAdapter
    cycle.adapter.vision.local_title_tolerance=True
    from .portrait import CatalogOpponentPortraits,PortraitVerifier
    cycle.adapter.portrait_verifier=PortraitVerifier(cycle.adapter)
    cycle.adapter.catalog_opponents=CatalogOpponentPortraits((cycle.adapter.root/cycle.adapter.profile['catalog']).parent)
    from .portrait import DenseCatalogPortraits
    cycle.adapter.dense_opponents=DenseCatalogPortraits((cycle.adapter.root/cycle.adapter.profile['catalog']).parent)
    cycle.task['hot_reload']=False # Do not replace the installed local subclasses with legacy ones.
    def fresh():
        # 2026-11-29: the pre-tap re-check skips the enemy status read (adapter.fast_verify, same turn only).
        image=cycle.w.device.capture()
        cycle.adapter.fast_verify=True
        try:return cycle.facts(image,cycle.w.device.last_capture_at)
        finally:cycle.adapter.fast_verify=False
    cycle.fresh_facts=fresh;cycle.runtime.dispatch.capture_facts=fresh
    # 2026-11-13: account2 skill taps were refused 91 times at 0.76-0.85 s
    # (describing the fresh skill frame takes ~0.5 s). The dispatcher still
    # re-verifies stage/actor/target on that frame; 1.0 s is its upper bound.
    configure_local_frame_limits(cycle.runtime)
    # 2026-11-11: probes re-enabled. With them off, a tap on a unit hidden by the
    # skill tooltip or without a target arrow was resent twice and the turn then
    # ran out (~10 s, 24 turns today across three accounts).
    cycle.runtime.allow_target_probes=True

class AccountSession:
    def __init__(self,root,config,account,stop,device_factory=MuMuDevice):
        self.root=Path(root);self.id=account['id'];self.account=account;self.stop=stop
        self.cfg={'data_dir':str(self.root/'data-runtime'),'mode':'live',
                  '_config_path':str(self.root/'rta-config.json'),
                  'world_arena_validation_accounts':[a['id'] for a in config['accounts']]}
        Path(self.cfg['data_dir']).mkdir(parents=True,exist_ok=True)
        self.store=Store(Path(self.cfg['data_dir'])/'ledger.sqlite3')
        self.paused=threading.Event();self.emergency=stop
        self.history=deque(maxlen=60);self.state='waiting';self.operation=None
        self.last_image=None;self.expected=None;self.frame={};self.observed_activity={};self.last_action=None
        self.rec=Recognizer(self.root/account['profile'])
        self.device=device_factory(config['adb_executable'],account['vm_config'],account['serial'],stop)
        self.world_cycle=WorldCycle(self)
        install_local_policy(self.world_cycle)
        # The dedicated transport has no global pointer coordinator and checks
        # the instance binding before every command, independently per account.
        self.world_cycle.fresh_facts=self.fresh_facts
        self.world_cycle.runtime.dispatch.capture_facts=self.fresh_facts
        # Measured 1080p raw ADB transfers take ~0.3s on this host. The older
        # 0.25s desktop bound would reject every input. Both planner and final
        # dispatcher use the shared bounded capture age, still requiring another
        # current matching account/stage/actor/target frame before each touch.
        configure_local_frame_limits(self.world_cycle.runtime)
        self.state_path=Path(self.cfg['data_dir'])/('status-'+self.id+'.json');self.last_saved=0

    def fresh_facts(self):
        image=self.device.capture()
        adapter=self.world_cycle.adapter;adapter.fast_verify=True
        try:return self.world_cycle.facts(image,self.device.last_capture_at)
        finally:adapter.fast_verify=False

    def pause(self,reason):
        self.paused.set();self.reason=reason;self.world_cycle.stop_validation()
        self.store.flag(self.id,'manual_pause',reason)

    def snapshot(self):
        path=self.state_path;tmp=path.with_suffix('.tmp')
        try:
            tmp.write_text(json.dumps({'account':self.id,'state':self.state,'paused':self.paused.is_set(),
                'reason':getattr(self,'reason',None),'world_arena':self.world_cycle.task,
                'transport':self.device.metrics,'runtime':self.world_cycle.runtime.metrics,
                'adapter':self.world_cycle.adapter.metrics,'updated_at':time.time()},ensure_ascii=False,indent=2),encoding='utf8')
            tmp.replace(path)
        except OSError:LOG.warning('%s status file is busy; gameplay state retained',self.id)

    def run(self,matches=30):
        try:
            if self.store.flag(self.id,'manual_pause'):
                self.paused.set();self.reason='Saved stop: use explicit resume';return
            self.device.connect()
            self.world_cycle.request_batch_start(matches)
            while not self.stop.is_set() and not self.paused.is_set():
                if (self.root/'data-runtime'/'STOP').exists():self.stop.set();break
                started=time.monotonic();self.last_image=self.device.capture()
                if (self.world_cycle.active or self.world_cycle.task.get('start_requested')) and hasattr(self.device,'prime_capture'):
                    self.device.prime_capture()
                from swmanager.siege_overlay import handle as handle_siege_overlay
                if handle_siege_overlay(self,self.last_image,self.device.last_capture_at):continue
                if self.world_cycle.task.get('start_requested'):
                    self.world_cycle.process_start(self.last_image,self.device.last_capture_at)
                elif self.world_cycle.active:
                    self.world_cycle.tick(self.last_image,self.device.last_capture_at)
                elif self.world_cycle.task.get('phase')=='request_waiting_wings':
                    self.world_cycle.refresh_budget_day(self.world_cycle.runtime.controller)
                    self.world_cycle.observe_preflight(self.last_image)
                phase=self.world_cycle.task.get('phase')
                if time.monotonic()-self.last_saved>=1:
                    self.snapshot();self.last_saved=time.monotonic()
                if phase in ('request_complete','halted','stopped') and not self.world_cycle.active:
                    break
                self.stop.wait(1 if phase=='request_waiting_wings' else max(0,.05-(time.monotonic()-started)))
        except InputUncertain:
            self.pause('device_input_uncertain');LOG.exception('%s uncertain input; no retry',self.id)
        except Exception:
            self.pause('local_runtime_error');LOG.exception('%s stopped; other account is independent',self.id)
        finally:
            if self.stop.is_set():
                self.world_cycle.stop_validation();self.store.flag(self.id,'manual_pause','explicit_stop')
            self.snapshot();self.world_cycle.journal.db.close();self.store.db.close()

class LocalManager:
    def __init__(self,root,config):
        self.root=Path(root);self.config=config;self.stop=threading.Event();self.sessions=[]
        accounts=config['accounts'];ids=[a['id'] for a in accounts];serials=[a['serial'] for a in accounts]
        if len(ids)!=len(set(ids)) or len(serials)!=len(set(serials)):raise ValueError('Duplicate account or MuMu serial')
        if not ids or any(i not in ('account1','account2') for i in ids):raise ValueError('Only requested accounts 1 and 2 are enabled')

    def run(self,accounts,matches):
        from .emergency import EmergencyKey
        cv2.setNumThreads(1)
        selected=[a for a in self.config['accounts'] if a['id'] in accounts]
        if set(a['id'] for a in selected)!=set(accounts):raise ValueError('Account not configured')
        self.sessions=[AccountSession(self.root,self.config,a,self.stop) for a in selected]
        # Bootstrap the shared adb server once, before independent per-device
        # loops, avoiding competing cold server startup processes.
        self.sessions[0].device.command(['start-server'],device=False,timeout=15)
        threads=[threading.Thread(target=s.run,args=(matches,),name=s.id) for s in self.sessions]
        with EmergencyKey(self.root,self.stop):
            for thread in threads:thread.start()
            try:
                while any(t.is_alive() for t in threads):
                    for thread in threads:thread.join(.2)
            except KeyboardInterrupt:
                self.stop.set()
                for thread in threads:thread.join(5)
