"""Observed Dimension Hole drop sets. Never infer sets from rune artwork."""
import json,time,hashlib,threading,uuid
from pathlib import Path

KINDS={'rune':'고대 룬','gem':'고대 보석','grind':'고대 연마석'}
LOCK=threading.RLock()

class Catalog:
    def __init__(self,directory):self.path=Path(directory)/'dimension-drops.json'
    def read(self):
        with LOCK:
            try:
                data=json.loads(self.path.read_text(encoding='utf-8'))
                from .tower_text import SET_LABELS
                for kinds in data.values():
                    for item in kinds.values():
                        if item.get('format')!=2 or any(name not in SET_LABELS for name in item.get('sets',[])):item['verified']=False
                return data
            except (OSError,ValueError):return {}
    def record(self,region,kind,sets,source):
        from .dimension import REGIONS
        if region not in REGIONS or kind not in KINDS or not sets or len(set(sets))!=len(sets):raise ValueError('dimension_drop_data_unverified')
        with LOCK:
            data=self.read();data.setdefault(region,{})[kind]={'sets':list(sets),'stage':5,'updated':time.time(),'source':source,'verified':True,'format':2}
            self.path.parent.mkdir(parents=True,exist_ok=True)
            temporary=self.path.with_name(self.path.name+'.'+uuid.uuid4().hex+'.tmp')
            temporary.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8');temporary.replace(self.path)
    def description(self,region):
        from .dimension import REGIONS
        from datetime import datetime
        from zoneinfo import ZoneInfo
        data=self.read().get(region,{})
        lines=[f'차원던전 · {REGIONS[region][0]} 5단계']
        for kind,label in KINDS.items():
            item=data.get(kind,{})
            lines.append(label+': '+(' · '.join(item['sets']) if item.get('verified') else '화면 확인 전'))
        stamps=[v['updated'] for v in data.values() if v.get('verified')]
        lines.append('화면 확인 '+datetime.fromtimestamp(min(stamps),ZoneInfo('Asia/Seoul')).strftime('%m/%d %H:%M') if stamps else '저장된 정보가 없습니다. 필요한 경우에만 게임에서 재수집을 요청하세요.')
        return '\n'.join(lines)

def menu(number,page=0):
    from .channel_menu import region_choices
    return region_choices(number,lookup=True)


def probe(cycle,o):
    """Return (owns frame, route); uses only registered, freshly checked UI."""
    w=cycle.w;t=cycle.task;s=o.state;f=o.facts
    # Static drop data is collected only by an explicit inspection task.
    # Also unwind a persisted automatic probe from an earlier release.
    if not t.get('inspect_only'):
        if 'drop_probe' in t or 'drops_done_for_entry' in t:
            t.pop('drop_probe',None);t.pop('drops_done_for_entry',None);cycle.save()
        if s=='dimension_drop_stage_options':
            return True,('dimension_drop_hide_stages',f.get('close_options_xy'))
        if s in {'dimension_drop_sets','dimension_drops'}:
            action='dimension_close_set_details' if s=='dimension_drop_sets' else 'dimension_close_drops'
            return True,(action,f.get('close_xy'))
        return False,None
    catalog=Catalog(w.cfg['data_dir']);p=t.get('drop_probe')
    if s=='dimension_list' and f.get('region')==cycle.current() and f.get('guardian_selected'):
        if p and p.get('done'):
            t['drops_done_for_entry']=cycle.current();t.pop('drop_probe',None);cycle.save();return False,None
        if t.get('drops_done_for_entry')==cycle.current():return False,None
        if not f.get('drop_xy'):return False,None
        if not p:
            p={'region':cycle.current(),'index':0,'started':time.time()};t['drop_probe']=p;cycle.save()
        return True,('dimension_drop_overview',f['drop_xy'])
    if not p or p.get('region')!=cycle.current():return False,None
    if s=='dimension_drops':
        if p.pop('closing_kind',False):
            p['index']+=1;p.pop('kind',None);cycle.save()
        if p.get('index',0)>=len(KINDS):
            p['done']=True;cycle.save()
            return True,('dimension_close_drops',f.get('close_xy'))
        kind=list(KINDS)[p['index']];p['kind']=kind
        p['reading_started']=time.time();cycle.save()
        return True,('dimension_drop_'+kind,f.get('items',{}).get(kind))
    if s=='dimension_drop_stage_options':
        if f.get('stage')==5:return True,('dimension_drop_hide_stages',f.get('close_options_xy'))
        return True,('dimension_drop_choose_five',f.get('five_xy'))
    if s=='dimension_drop_sets':
        kind=p.get('kind')
        if kind not in KINDS:return True,None
        if p.get('closing_kind'):return True,('dimension_close_set_details',f.get('close_xy'))
        if f.get('stage')!=5:
            p['reading_started']=time.time();cycle.save()
            return True,('dimension_drop_stage_selector',f.get('selector_xy'))
        if f.get('sets') and f.get('stage')==5:
            catalog.record(p['region'],kind,f['sets'],f.get('source','local-original-normalized-consensus'))
        elif time.time()-p.get('reading_started',time.time())<60:return True,None
        p['closing_kind']=True;cycle.save()
        return True,('dimension_close_set_details',f.get('close_xy'))
    return False,None
