import json
import re
import random
from dataclasses import dataclass
from pathlib import Path
import numpy as np
from PIL import Image, ImageOps

STATES = {'battle_continue_confirm', 'running', 'finished', 'sell_select', 'sell_confirm', 'sale_warning', 'sold',
          'restart', 'energy_required', 'charge_method', 'shop',
          'purchase_confirm', 'purchase_done', 'macro_test',
          'crystal_shortage', 'battle_failed', 'loading', 'rune_inventory_full'}


@dataclass
class Observation:
    state: str
    facts: dict
    evidence: dict


def resolution_scale(profile, size):
    base = profile.get('size', list(size))
    if len(base) != 2 or any(not isinstance(v, int) or v <= 0 for v in base):
        raise ValueError('invalid_profile_resolution')
    sx, sy = size[0] / base[0], size[1] / base[1]
    if list(size) != list(base):
        if not profile.get('auto_scale_resolution', False):
            raise ValueError('resolution_mismatch')
        # Only proportional resizing preserves calibrated game layouts.
        if abs(sx / sy - 1) > 0.01:
            raise ValueError('aspect_ratio_changed: 화면 비율이 달라 새 화면 등록이 필요합니다')
    return sx, sy


def action_coordinates(profile, name, size, offset_pixels=0):
    xy = profile.get('actions', {}).get(name)
    if not xy or len(xy) != 2:
        raise ValueError(f'Uncalibrated action: {name}')
    sx, sy = resolution_scale(profile, size)
    base = profile.get('size', list(size))
    if not all(isinstance(v, int) and 0 <= v < limit for v, limit in zip(xy, base)):
        raise ValueError(f'Invalid action coordinate: {name}')
    if isinstance(offset_pixels, bool) or not isinstance(offset_pixels, int) or not 0 <= offset_pixels <= 2:
        raise ValueError('tap_offset_pixels must be an integer from 0 to 2')
    if offset_pixels:
        xy = [max(0, min(limit - 1, value + random.randint(-offset_pixels, offset_pixels)))
              for value, limit in zip(xy, base)]
    return [min(size[0] - 1, round(xy[0] * sx)), min(size[1] - 1, round(xy[1] * sy))]


class RegionSample:
    """A lazily resampled frame: crop() resizes only the requested box."""
    def __init__(self, image, size):
        self.image, self.size = image, tuple(size)
        self.width, self.height = self.size
        self.full = None

    def crop(self, box):
        if self.full is not None:
            return self.full.crop(box)
        x0, y0, x1, y1 = (int(round(v)) for v in box)
        if x1 <= x0 or y1 <= y0:
            return self._whole().crop(box)
        if x0 < 0 or y0 < 0 or x1 > self.size[0] or y1 > self.size[1]:
            # Out-of-frame margins: keep PIL's zero padding semantics exactly.
            return self._whole().crop(box)
        sx, sy = self.image.size[0] / self.size[0], self.image.size[1] / self.size[1]
        return self.image.resize((x1 - x0, y1 - y0), Image.Resampling.LANCZOS,
                                 box=(x0 * sx, y0 * sy, x1 * sx, y1 * sy))

    def _whole(self):
        if self.full is None:
            self.full = self.image.resize(self.size, Image.Resampling.LANCZOS)
        return self.full

    def __getattr__(self, name):
        return getattr(self._whole(), name)


class Recognizer:
    """Multiple positive/negative ROIs; unrecognized overlays fail closed.

    Normalized pixel difference is used so no external vision API is required.
    Profiles can opt into proportional resolution scaling. OCR is never guessed.
    """
    def __init__(self, path, tesseract=None):
        self.path = Path(path)
        self.profile = json.loads(self.path.read_text(encoding='utf-8'))
        self.templates = {}
        self.tesseract = tesseract
        from .dungeons import Navigation
        self.navigation = Navigation(self.path.parent)
        from .startup import StartupVision
        self.startup = StartupVision(self.path.parent)
        from .raid import RaidVision
        self.raid=RaidVision(self.path.parent)
        from .dimension import DimensionVision
        self.dimension = DimensionVision(self.path.parent)
        self.numeric_bank = json.loads((self.path.parent / self.profile['numeric_digits']).read_text()) if self.profile.get('numeric_digits') else {}
        self.energy_bank = json.loads((self.path.parent / self.profile['energy_digits']).read_text()) if self.profile.get('energy_digits') else self.numeric_bank
        self.energy_bank = {k:self.numeric_bank.get(k,[])+self.energy_bank.get(k,[]) for k in self.numeric_bank.keys()|self.energy_bank.keys()}
        building_path=self.path.parent/'templates/dungeon/building_digits.json'
        building_extra=json.loads(building_path.read_text()) if building_path.exists() else {}
        self.building_bank={k:np.asarray(list(self.energy_bank.get(k,[]))+building_extra.get(k,[]),dtype=bool)
                            for k in self.energy_bank.keys()|building_extra.keys()}
        # Compile glyph arrays once; repeated list conversions delayed fresh clicks.
        self.numeric_bank = {k: np.asarray(v, dtype=bool) for k,v in self.numeric_bank.items()}
        self.energy_bank = {k: np.asarray(v, dtype=bool) for k,v in self.energy_bank.items()}
        from .arena import ArenaVision
        self.arena = ArenaVision(self.path.parent,self.energy_bank)
        from .dimension_arena import DimensionArenaVision
        self.darena = DimensionArenaVision(self.path.parent)   # 2026-11-13 차원 아레나 (enabled only while running)
        from .exploration import ExplorationVision
        self.exploration=ExplorationVision(self.path.parent,self.numeric_bank,self.energy_bank)
        from .tower import TowerVision
        self.tower=TowerVision(self.path.parent,self.energy_bank)
        from .tower_charge import TowerChargeVision
        self.tower_charge=TowerChargeVision(self.path.parent,self.tower.text)
        from .world_boss import WorldBossVision
        self.world_boss=WorldBossVision(self.path.parent,self.energy_bank)
        progress = self.profile.get('progress_reader', {})
        self.digits = {k: np.asarray(v, dtype=bool) for k, v in json.loads((self.path.parent / progress['digits']).read_text()).items()} if progress else {}
        for name, spec in self.profile.get('signals', {}).items():
            if 'template' in spec:
                im = Image.open(self.path.parent / spec['template']).convert('RGB')
                self.templates[name] = np.asarray(im, dtype=np.float32)
            for index, alternative in enumerate(spec.get('alternatives', [])):
                im = Image.open(self.path.parent / alternative['template']).convert('RGB')
                self.templates[f'{name}:{index}'] = np.asarray(im, dtype=np.float32)

    def recognize(self, image):
        original_image = image
        original_size = list(image.size)
        try:
            resolution_scale(self.profile, image.size)
        except ValueError as exc:
            return Observation('unknown', {}, {'error': str(exc), 'resolution': original_size})
        # Resize each resolution once per frame, never once per signal.
        # This cache is local: no stale pixels survive a capture/window move.
        samples = {tuple(original_image.size): original_image}
        def sample(size):
            size = tuple(size)
            if size not in samples:
                # 2026-11-11 speed: signals only crop small ROIs from these
                # scales. Resampling just the ROI's source box gives the same
                # pixels (max diff 1) ~25x faster than a full-frame LANCZOS.
                # The shared 1000x562 frame stays whole for the sub-visions.
                from .framecache import normalized
                samples[size] = (normalized(original_image)
                                 if size == (1000, 562) else RegionSample(original_image, size))
            return samples[size]
        if original_size != self.profile.get('size'):
            image = sample(self.profile['size'])
        signals, evidence = {}, {}
        evidence['resolution'] = original_size
        specs = self.profile.get('signals', {})

        def signal(name):
            if name in signals or name not in specs:
                return signals.get(name)
            spec = specs[name]
            source = sample(spec['sample_size']) if spec.get('sample_size') else image
            crop = source.crop(spec['roi'])
            if spec.get('numeric'):
                from .numeric import read_number, read_energy
                number = (read_energy(crop, self.energy_bank, spec.get('numeric_fraction', .75)) if spec.get('numeric') == 'energy_ratio'
                          else read_number(crop, self.numeric_bank, spec.get('numeric_fraction', .9)))
                if number is None or spec.get('prefer_numeric_fallbacks'):
                    for candidate in spec.get('numeric_fallbacks', []):
                        source = sample(candidate['sample_size'])
                        numeric_crop=source.crop(candidate['roi'])
                        if candidate.get('upscale'):
                            numeric_crop=numeric_crop.resize((numeric_crop.width*candidate['upscale'],numeric_crop.height*candidate['upscale']),Image.Resampling.NEAREST)
                        alternative_number = (read_number(numeric_crop, self.numeric_bank, candidate.get('numeric_fraction', .9))
                                  if candidate.get('numeric') == 'number' else
                                  read_energy(numeric_crop, self.energy_bank, candidate.get('numeric_fraction', .75)))
                        if alternative_number is not None:
                            number = alternative_number
                            break
                if number is None:
                    # Preserve original pixels when downsampling the full frame
                    # would destroy thin glyphs. ROI coordinates scale with image.
                    reference=spec.get('sample_size',self.profile['size'])
                    box=[round(v*original_image.size[i%2]/reference[i%2]) for i,v in enumerate(spec['roi'])]
                    native=original_image.crop(box)
                    reader=read_energy if spec.get('numeric')=='energy_ratio' else read_number
                    number=reader(native,self.energy_bank if reader==read_energy else self.numeric_bank,spec.get('numeric_fraction',.9))
                signals[name] = str(number) if number is not None else False
                evidence[name] = {'numeric_verified': number is not None}
                return signals[name]
            if 'template' in spec:
                target = self.templates[name]
                actual = np.asarray(crop.convert('RGB'), dtype=np.float32)
                if spec.get('search'):
                    import cv2
                    if spec.get('color_mask') == 'selected':
                        mask = lambda a: ((a[..., 0] >= 180) & (a[..., 1] >= 210) & (a[..., 2] <= 100)).astype(np.float32)
                        target, actual = mask(target), mask(actual)
                    elif spec.get('color_mask') == 'sold':
                        mask = lambda a: ((a[..., 1] >= 120) & (a[..., 0] < 190) & (a[..., 2] < 120)).astype(np.float32)
                        target, actual = mask(target), mask(actual)
                    if target.shape[0] > actual.shape[0] or target.shape[1] > actual.shape[1] or not np.any(target):
                        signals[name] = False
                        evidence[name] = 'invalid_search_template'
                        return signals[name]
                    score = 0.0
                    for scale in spec.get('search_scales', [1.0]):
                        needle = cv2.resize(target, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
                        if needle.shape[0] > actual.shape[0] or needle.shape[1] > actual.shape[1]:
                            continue
                        scores = cv2.matchTemplate(actual, needle, cv2.TM_SQDIFF_NORMED)
                        score = max(score, 1.0 - float(np.min(np.nan_to_num(scores, nan=1.0, posinf=1.0, neginf=1.0))))
                    for index, alternative in enumerate(spec.get('alternatives', [])):
                        region=np.asarray(sample(alternative['sample_size']).crop(alternative['roi']).convert('RGB'),dtype=np.float32)
                        needle=self.templates[f'{name}:{index}']
                        if spec.get('color_mask') in {'selected','sold'}:region,needle=mask(region),mask(needle)
                        if not np.any(needle):continue
                        for scale in alternative.get('search_scales',[1.0]):
                            pattern=cv2.resize(needle,None,fx=scale,fy=scale,interpolation=cv2.INTER_NEAREST)
                            if pattern.shape[0]>region.shape[0] or pattern.shape[1]>region.shape[1]:continue
                            scores=cv2.matchTemplate(region,pattern,cv2.TM_SQDIFF_NORMED)
                            variant_score=1-float(np.min(np.nan_to_num(scores,nan=1.,posinf=1.,neginf=1.)))
                            if variant_score>=alternative.get('threshold',spec.get('threshold',.98)):score=max(score,1.)
                    matched = score >= spec.get('threshold', 0.98)
                    evidence[name] = round(score, 5)
                    signals[name] = str(spec.get('value', '1')) if matched else (
                        str(spec['absent_value']) if 'absent_value' in spec else False)
                    return signals[name]
                if target.shape != actual.shape:
                    signals[name] = False
                    evidence[name] = 'template_shape_mismatch'
                    return signals[name]
                # Compare in the profile's reference resolution.
                score = 1.0 - float(np.mean(np.abs(target - actual))) / 255.0
                margin = spec.get('position_margin', 0)
                if margin and score < spec.get('threshold', .98):
                    import cv2
                    x0,y0,x1,y1=spec['roi']
                    region=np.asarray(source.crop((x0-margin,y0-margin,x1+margin,y1+margin)).convert('RGB'),dtype=np.float32)
                    scores=cv2.matchTemplate(region,target,cv2.TM_SQDIFF)
                    _,_,loc,_=cv2.minMaxLoc(scores)
                    aligned=region[loc[1]:loc[1]+target.shape[0],loc[0]:loc[0]+target.shape[1]]
                    aligned_score=1.0-float(np.mean(np.abs(target-aligned)))/255.0
                    if aligned_score>score:
                        score,actual=aligned_score,aligned
                if (original_size != self.profile.get('size') and
                        score >= spec.get('threshold', .98)-.035):
                    # Only near matches may use a 7px antialias filter. Coordinates,
                    # original thresholds and multi-anchor state rules stay intact.
                    import cv2
                    filtered=1.0-float(np.mean(np.abs(cv2.GaussianBlur(target,(7,7),0)-cv2.GaussianBlur(actual,(7,7),0))))/255.0
                    score=max(score,filtered)
                for index, alternative in enumerate(spec.get('alternatives', [])):
                    variant_image = sample(alternative['sample_size'])
                    variant = np.asarray(variant_image.crop(alternative['roi']).convert('RGB'), dtype=np.float32)
                    needle = self.templates[f'{name}:{index}']
                    if variant.shape == needle.shape:
                        variant_score = 1.0 - float(np.mean(np.abs(needle - variant))) / 255.0
                        margin = alternative.get('position_margin', 0)
                        if margin and variant_score < alternative.get('threshold', .98):
                            import cv2
                            x0,y0,x1,y1=alternative['roi']
                            region=np.asarray(variant_image.crop((x0-margin,y0-margin,x1+margin,y1+margin)).convert('RGB'),dtype=np.float32)
                            scores=cv2.matchTemplate(region,needle,cv2.TM_SQDIFF)
                            _,_,loc,_=cv2.minMaxLoc(scores)
                            aligned=region[loc[1]:loc[1]+needle.shape[0],loc[0]:loc[0]+needle.shape[1]]
                            variant_score=max(variant_score,1.0-float(np.mean(np.abs(needle-aligned)))/255.0)
                        if variant_score >= alternative.get('threshold', .98)-.035:
                            import cv2
                            aligned_variant=aligned if margin and variant_score < alternative.get('threshold', .98) else variant
                            filtered=1.0-float(np.mean(np.abs(cv2.GaussianBlur(needle,(7,7),0)-cv2.GaussianBlur(aligned_variant,(7,7),0))))/255.0
                            variant_score=max(variant_score,filtered)
                        if variant_score >= alternative.get('threshold', .98):
                            score = max(score, 1.0)
                evidence[name] = round(score, 5)
                signals[name] = str(spec['value']) if score >= spec.get('threshold', 0.98) and 'value' in spec else score >= spec.get('threshold', 0.98)
            else:
                try:
                    import pytesseract
                    if self.tesseract:
                        pytesseract.pytesseract.tesseract_cmd = self.tesseract
                    data = pytesseract.image_to_data(
                        ImageOps.grayscale(crop).resize((crop.width * 3, crop.height * 3)),
                        lang=spec.get('lang', 'eng'), config='--psm 7',
                        output_type=pytesseract.Output.DICT)
                    tokens = [(t, float(c)) for t, c in zip(data['text'], data['conf'])
                              if t.strip() and float(c) >= spec.get('confidence', 80)]
                    text = ''.join(t for t, _ in tokens)
                    matched = re.fullmatch(spec['regex'], text)
                    signals[name] = matched.group(1) if matched and matched.lastindex else bool(matched)
                    evidence[name] = {'matched': bool(matched), 'tokens': len(tokens)}
                except Exception:
                    signals[name] = False
                    evidence[name] = 'ocr_unavailable_or_failed'
            return signals[name]

        matches = []
        for state, rule in self.profile.get('states', {}).items():
            if state not in STATES:
                continue
            required = rule.get('all', ())
            # Cheap anchors eliminate impossible routes before reading digits
            # or scanning a large reward grid. The same state rules still apply.
            ordered = sorted(required, key=lambda name: bool(
                specs.get(name, {}).get('search') or specs.get(name, {}).get('numeric')))
            if (required and all(signal(name) for name in ordered)
                    and (not rule.get('any') or any(signal(name) for name in rule['any']))
                    and not any(signal(name) for name in rule.get('none', []))):
                matches.append(state)
        for hazard in ('macro_test', 'crystal_shortage'):
            if hazard in matches:
                return Observation(hazard, {}, evidence)
        startup=self.startup.facts(original_image,sample((1000,562)))
        if startup:
            return Observation(startup.pop('state'),startup,{'startup':True})
        if 'battle_continue_confirm' in matches:
            from .battle_continue import remember_facts
            return Observation('battle_continue_confirm',{'confirmed':'true',**remember_facts(original_image,self.path.parent)},evidence)
        boss=self.world_boss.facts(original_image,sample((1000,562)))
        if boss:return Observation(boss.pop('state'),boss,{'world_boss':True})
        exploration=self.exploration.facts(original_image,sample((1000,562)))
        if exploration:
            return Observation(exploration.pop('state'),exploration,{'exploration':True})
        promotion=self.navigation.facts(original_image,promotion_only=True,normalized=sample((1000,562)))
        if promotion.get('state')=='dungeon_promotion':
            return Observation('dungeon_promotion',{k:v for k,v in promotion.items() if k!='state'},{'promotion':True})
        dimension=self.dimension.facts(original_image,sample((1000,562)),signals,matches)
        if dimension:
            if dimension.get('state') in {'dimension_running','dimension_finished'}:
                progress=self.read_progress(original_image)
                if progress:dimension['count']=progress['count']
            if dimension.get('state') in {'dimension_running','dimension_finished','dimension_regions'}:
                value=signal('game_energy')
                if str(value).isdigit():dimension['red_energy']=int(value)
            state=dimension.pop('state')
            if state == 'dimension_finished':
                dimension.update(complete_verified=signal('finish_complete') is True,
                                 energy_shortage_verified=bool(dimension.get('energy_shortage_verified')
                                                               or signal('finish_energy_shortage') is True),
                                 retry_verified=signal('again_button') is True)
            if state=='dimension_finished' and getattr(self.dimension,'exiting',False):
                # Keep verified red-resource facts; never relabel them as yellow
                # energy. Only the existing sale engine consumes this adapter.
                state='finished';dimension['dimension_sale_context']=True
            return Observation(state,dimension,{'dimension':True})
        raid=self.raid.facts(original_image,sample((1000,562)))
        if raid:
            state = raid.pop('state')
            if state == 'dungeon_energy_notice' and raid.get('dungeon') == 'dragon':
                from .ameria import read_shortage_remaining
                remaining = read_shortage_remaining(original_image, self.path.parent)
                if remaining is not None:
                    raid['ameria_remaining'] = remaining
            return Observation(state, raid, {'raid':True})
        if getattr(self,'darena',None) is not None and self.darena.enabled:
            darena=self.darena.facts(original_image,sample((1000,562)),self.arena.bank)
            if darena:return Observation(darena.pop('state'),darena,{'darena':True})
        arena=self.arena.facts(original_image,normalized=sample((1000,562)))
        if arena and arena['state'].startswith('arena_offer'):
            return Observation('dungeon_promotion',{'close_verified':True},{'promotion':True,'arena_offer':arena['state']})
        if self.tower_charge.enabled:
            confirm=bool(signal('purchase_yes') and signal('purchase_no'))
            charge=self.tower_charge.facts(original_image,sample((1000,562)),
                shop=bool(signal('shop_title')),confirm=confirm,
                balance=signal('recharge_balance'),energy=signal('recharge_energy'))
            if charge:return Observation(charge.pop('state'),charge,{'tower_charge':True})
            if confirm:
                # 2026-12-16 12:12 옥절 시탑 II: the '60에 구입하시겠습니까?' prompt was caught mid-animation (prompt .953,
                # digits unmatched); the general shop reader then labelled it III/300/90 from the card behind it and the
                # engine paused at once ('Unverified recharge product or price'). During a Trial charge an unverified
                # prompt is a wait (no input); a real 90/150 prompt stays unknown and the Trial clock pauses later.
                return Observation('unknown',{},{'tower_charge':True,'tower_charge_confirm_unverified':True})
        tower=self.tower.facts(original_image,normalized=sample((1000,562)),allow_failure=not matches or matches==['battle_failed'])
        if tower:return Observation(tower.pop('state'),tower,{'tower':True})
        if 'battle_failed' in matches:return Observation('battle_failed',{},evidence)
        # The same image was already classified above. Repeating the full
        # facility search can expire the fresh frame before a guarded click.
        if arena:
            if arena['state']=='dungeon_energy_notice' and signal('charge_shop_button'):
                xy=self.profile.get('actions',{}).get('charge_shop')
                if xy:arena['charge_shop_xy']=[v*(1000,562)[i]/self.profile['size'][i] for i,v in enumerate(xy)]
            if arena['state']=='dungeon_energy_result':
                # Preserve the existing native, consensus resource telemetry.
                names=self.profile.get('states',{}).get('finished',{}).get('facts',{}).get('energy',[])
                names=names if isinstance(names,list) else [names]
                values=[value for n in names if (value := signal(n)) is not False and value is not None]
                if len(values)==1:arena['energy']=values[0]
                signal('finish_complete')
                arena['energy_shortage']='true'
                arena.pop('state')
                arena.update(self.navigation.battle_context(original_image))
                self.read_dragon_ameria(original_image, arena)
                return Observation('finished',{**arena,'arena_layout':'dungeon_energy_result'},evidence)
            if arena['state'].startswith('arena_offer'):
                return Observation('dungeon_promotion',{'close_verified':True},{'promotion':True,'arena_offer':arena['state']})
            if arena['state'].startswith(('arena_home','arena_world')):
                layout=arena.pop('state')
                nav=self.navigation.facts(original_image,normalized=sample((1000,562)))
                if layout.startswith('arena_home'):
                    nav.setdefault('menu','repeat' if 'repeat' in layout else 'basic')
                    if 'repeat' in layout and nav.get('menu')!='basic':nav['menu']='repeat'
                    layout='arena_home_repeat' if nav.get('menu')=='repeat' else 'arena_home_basic'
                    rule=self.arena.rules.get(layout,{})
                    if rule:arena.update(arena_action=rule.get('action'),arena_xy=rule.get('xy'))
                state=nav.pop('state','dungeon_home' if layout.startswith('arena_home') else 'dungeon_map')
                if state=='dungeon_map':nav.update(self.tower.world_facts(sample((1000,562))))
                if state=='dungeon_home':
                    # 2026-11-11 speed: pure/always-run detectors in parallel.
                    from .framecache import POOL
                    normalized_frame=sample((1000,562))
                    ground=POOL.submit(self.arena.locate_ground,normalized_frame)
                    crystals=POOL.submit(self.read_home_crystals,original_image)
                    facility=(POOL.submit(self.arena.locate_facility,normalized_frame)
                              if nav.get('menu')!='repeat' and layout!='arena_home_basic' else None)
                    nav.update(self.exploration.home(original_image,normalized_frame,arena))
                    nav.update(self.dimension.home_resources(original_image,normalized_frame,self.energy_bank))
                    crystals.result()
                    if nav.get('menu')!='repeat' and layout!='arena_home_basic' and not (nav.get('facility_button') or arena.get('facility_button')):
                        point=facility.result()
                        if point:nav['facility_button']=point
                    point=ground.result()
                    if point:arena['deselect_xy']=point
                return Observation(state,{**nav,**arena,'arena_layout':layout},{'arena':True})
            return Observation(arena.pop('state'),arena,{'arena':True})
        if 'battle_continue_confirm' in matches:
            from .battle_continue import remember_facts
            return Observation('battle_continue_confirm',{'confirmed':'true',**remember_facts(original_image,self.path.parent)},evidence)
        promotion=self.navigation.facts(original_image,promotion_only=True,normalized=sample((1000,562)))
        if promotion.get('state')=='dungeon_promotion':
            return Observation('dungeon_promotion',{k:v for k,v in promotion.items() if k!='state'},{'promotion':True})
        if len(matches) != 1:
            nav = self.navigation.facts(original_image,normalized=sample((1000,562)))
            if nav:
                if nav.get('state')=='dungeon_map':nav.update(self.tower.world_facts(sample((1000,562))))
                if nav.get('state')=='dungeon_home':
                    # 2026-11-11 speed: pure/always-run detectors in parallel;
                    # results are applied in the original order.
                    from .framecache import POOL
                    normalized_frame=sample((1000,562))
                    wings_pending=POOL.submit(self.arena.read_home_wings,original_image,normalized_frame)
                    crystals=POOL.submit(self.read_home_crystals,original_image)
                    ground=POOL.submit(self.arena.locate_ground,normalized_frame)
                    facility=(POOL.submit(self.arena.locate_facility,normalized_frame)
                              if nav.get('menu')!='repeat' else None)
                    nav.update(self.dimension.home_resources(original_image,normalized_frame,self.energy_bank))
                    nav['arena_layout']='arena_home_repeat' if nav.get('menu')=='repeat' else 'arena_home_basic'
                    rule=self.arena.rules.get('arena_home_basic' if nav.get('menu')=='basic' else 'arena_home_repeat',{})
                    nav.update(arena_action=rule.get('action'),arena_xy=rule.get('xy'))
                    nav.update(self.arena.home_completion(normalized_frame,basic=nav.get('menu')=='basic'))
                    nav.update(self.exploration.home(original_image,normalized_frame,nav))
                    if nav.get('menu')!='repeat' and not nav.get('facility_button'):
                        point=facility.result()
                        if point:nav['facility_button']=point
                    wings=wings_pending.result()
                    if wings is not None:nav['wings']=wings
                    crystals.result()
                    point=ground.result()
                    if point:nav['deselect_xy']=point
                if nav.get('state') == 'dungeon_restart':
                    self.read_dragon_ameria(original_image, nav)
                if nav.get('state') in {'finished', 'sold'}:
                    signal('finish_complete')
                return Observation(nav.pop('state'), nav, {'navigation': True, **evidence})
            return Observation('unknown', {}, {'matches': matches, **evidence})
        facts = {}
        for key, names in self.profile['states'][matches[0]].get('facts', {}).items():
            names = names if isinstance(names, list) else [names]
            values = [value for n in names if (value := signal(n)) is not False and value is not None]
            if len(values) == 1:
                facts[key] = values[0]
        if matches[0] == 'charge_method':
            facts.update(self.navigation.battle_context(original_image))
            self.read_dragon_ameria(original_image, facts)
            from .dungeons import charge_method_close
            point = charge_method_close(sample((1000,562)), self.path.parent)
            if point:
                facts['charge_close_xy'] = point
        if matches[0] == 'restart':
            nav = self.navigation.facts(original_image,normalized=sample((1000,562)))
            if nav.get('state')=='dungeon_return':
                return Observation(nav.pop('state'),nav,{'navigation':True,**evidence})
            if nav.get('state') == 'dungeon_restart':
                facts.update({k:v for k,v in nav.items() if k!='state' and v is not None})
        state='finished' if matches[0]=='rune_inventory_full' else matches[0]
        if state in {'finished', 'sold'}:
            signal('finish_complete')
        if state in {'running','finished','sold'}:
            facts.update(self.navigation.battle_context(original_image))
        if state in {'restart','running','finished','sold'}:
            self.read_dragon_ameria(original_image, facts)
        return Observation(state, facts, evidence)

    def read_home_crystals(self, image):
        """Village resource bar, 4th row (display only; never 'balance').

        2026-11-11 user: the dashboard must show held crystals. Two shifted
        crops and three glyph thresholds must all agree.
        """
        if not self.numeric_bank:
            return None
        from .numeric import read_number
        sx, sy = image.size[0] / 1920, image.size[1] / 1080
        values = set()
        for box in ((1760, 232, 1890, 272), (1790, 234, 1886, 268)):
            crop = image.crop([round(v * (sx if i % 2 == 0 else sy)) for i, v in enumerate(box)])
            for fraction in (.6, .75, .9):
                values.add(read_number(crop, self.numeric_bank, fraction))
        value = values.pop() if len(values) == 1 else None
        if type(value) is not int or not 0 <= value <= 999999:
            return None
        # Kept off the observation facts: tap guards compare facts exactly.
        import time
        self.home_crystals = {'count': value, 'updated': time.time()}
        return value

    def read_dragon_ameria(self, image, facts):
        if facts.get('dungeon') in {'dragon','giant','death'} and facts.get('difficulty') == 'hard':
            from .ameria import read_remaining
            remaining = read_remaining(image, self.energy_bank, self.path.parent)
            if remaining is not None:
                facts['ameria_remaining'] = remaining

    def validate_live(self, sale, recharge):
        p = self.profile
        if not p.get('live_verified'):
            raise ValueError('Profile must be calibrated and live_verified before live mode')
        required = {'running', 'finished', 'sell_select', 'sell_confirm', 'sold', 'restart'}
        if 'sale_warning' in p.get('states', {}):
            required.add('sale_warning')
            if not p.get('actions', {}).get('confirm_sale_warning'):
                raise ValueError('Sale warning confirmation coordinate missing')
        if recharge:
            required |= {'charge_method', 'shop', 'purchase_confirm', 'purchase_done'}
            if not p.get('direct_recharge'):
                required.add('energy_required')
        if not sale:
            raise ValueError('Confirm in-game selection-sale conditions first')
        if not required <= set(p.get('states', {})):
            raise ValueError('Missing required screen rules')
        for state in required:
            rule = p['states'][state]
            if len(rule.get('all', [])) + bool(rule.get('any')) < 2:
                raise ValueError(f'{state}: at least two independent screen signals required')
            for name in rule['all'] + rule.get('any', []) + rule.get('none', []):
                if name not in p['signals']:
                    raise ValueError(f'Undefined signal: {name}')
        needs = {'sell_select': {'targets'},
                 'sell_confirm': {'sale_confirmed'}, 'restart': {'repeat'}}
        if recharge:
            needs.update({'shop': {'product', 'gain', 'price', 'balance', 'energy'},
                          'purchase_confirm': {'product', 'gain', 'price', 'balance', 'energy'},
                          'purchase_done': {'balance', 'energy'}})
        for state, keys in needs.items():
            if not keys <= set(p['states'][state].get('facts', {})):
                raise ValueError(f'{state}: missing fact signals {keys}')
            for names in p['states'][state].get('facts', {}).values():
                names = names if isinstance(names, list) else [names]
                if not names or any(n not in p['signals'] for n in names):
                    raise ValueError(f'{state}: undefined fact signal')
        for action in ('open_sell', 'sell', 'confirm_sell', 'cancel_sell', 'restart', 'start') + (
                ('open_charge', 'charge_shop', 'select_product', 'confirm_purchase', 'cancel_purchase', 'close_purchase', 'close_shop')
                if recharge else ()):
            xy = p.get('actions', {}).get(action)
            if not xy or len(xy) != 2 or not all(isinstance(v, int) for v in xy):
                raise ValueError(f'Action coordinate missing: {action}')
            if not (0 <= xy[0] < p['size'][0] and 0 <= xy[1] < p['size'][1]):
                raise ValueError(f'Invalid action coordinate: {action}')

    def read_observed_progress(self,image,state,*,allow_building=True):
        if state=='dungeon_home':
            return self.read_building_progress(image,home_verified=True) if allow_building else None
        return self.read_progress(image,building_fallback=False)

    def read_progress(self, image, *, building_fallback=True):
        """Telemetry only: agreement across masks, native pixels on scale failure."""
        if not self.digits:
            return None
        from .numeric import glyphs
        resolution_scale(self.profile, image.size)
        spec = self.profile['progress_reader']
        base = self.profile['size']
        scaled = image if list(image.size) == base else image.resize(tuple(base), Image.Resampling.LANCZOS)
        crops = [scaled.crop(spec['roi'])]
        if list(image.size) != base:
            box = [round(v*image.size[i % 2]/base[i % 2]) for i,v in enumerate(spec['roi'])]
            crops.append(image.crop(box))
        for crop in crops:
            readings = []
            for fraction in (.50, .60, .65, .70, .75, .80, .85, .90, .95):
                tokens = []
                for glyph in glyphs(crop, fraction):
                    scores = []
                    for digit, variants in self.digits.items():
                        intersections = np.logical_and(glyph, variants).sum(axis=(1, 2))
                        unions = np.logical_or(glyph, variants).sum(axis=(1, 2))
                        scores.append((float(np.max(intersections / np.maximum(1, unions))), digit))
                    scores.sort(reverse=True)
                    # Thin slash needs a separate threshold; digits retain their
                    # original confidence and runner-up separation requirements.
                    minimum = .62 if scores[0][1] == '/' else .72
                    if scores[0][0] < minimum or scores[0][0] - scores[1][0] < .035:
                        break
                    tokens.append(scores[0][1])
                else:
                    match = re.fullmatch(r'(\d{1,2})/(\d{1,2})', ''.join(tokens))
                    if match:
                        count, total = map(int, match.groups())
                        if 0 <= count <= total <= 30 and total > 0:
                            readings.append((count, total))
            if len(set(readings)) > 1:
                return None  # Conflicting masks are not settled by majority vote.
            if len(readings) >= 2:
                count, total = readings[0]
                return {'count': count, 'total': total}
        return self.read_building_progress(image) if building_fallback else None

    def read_building_progress(self,image,*,home_verified=False):
        from .numeric import _read_text
        if (not home_verified and self.navigation.facts(image).get('state')!='dungeon_home'
                and not self.arena.facts(image).get('state','').startswith('arena_home')):return None
        boxes=self.navigation.building_progress_rois(image)
        if not boxes:return None
        normalized=image.resize((1000,562),Image.Resampling.LANCZOS)
        accepted=[]
        for box in boxes:
            native=[round(v*image.size[i%2]/(1000,562)[i%2]) for i,v in enumerate(box)]
            consensus=[]
            for source,roi in ((normalized,box),(image,native)):
                crop=source.crop(roi)
                crop=crop.resize((round(crop.width*32/crop.height),32),Image.Resampling.LANCZOS)
                values=[]
                for fraction in (.45,.48,.5,.52,.55,.58,.6,.62,.65,.68,.7,.72,.75,.78,.8,.82,.85,.88,.9,.92,.95):
                    text=_read_text(crop,self.building_bank,fraction,.72,.035)
                    match=re.fullmatch(r'(\d{1,2})/30',text or '')
                    if match and 0<=int(match[1])<=30:values.append(int(match[1]))
                if len(values)<2 or len(set(values))!=1:break
                consensus.append(values[0])
            if len(consensus)==2 and len(set(consensus))==1:accepted.append(consensus[0])
        if not accepted or len(set(accepted))!=1:return None
        return {'count':accepted[0],'total':30,'source':'building'}
