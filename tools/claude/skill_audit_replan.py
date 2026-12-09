"""Re-plan every 'lost to basic' turn with the CURRENT planner (catalog_decision, record=False) and classify why a
ready higher skill still loses: probe the skill alone (None = filtered out) and compare scores."""
import json,os,sys,collections
ROOT=os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0,ROOT)
from swmanager.skill_catalog import SkillPlanner,UnitState
from swmanager.world_arena import catalog_decision
pl=SkillPlanner.load(os.path.join(ROOT,'data-reference/swarfarm/catalog.json'))
lost=json.load(open(os.path.join(ROOT,'qa-native/skill-audit-20261205/lost_to_basic.json'),encoding='utf8'))
ED=os.path.join(ROOT,'data-runtime/world-arena-evidence')
summary=collections.defaultdict(collections.Counter);examples=collections.defaultdict(list)
for key,items in lost.items():
    a,sid=key.split('/');sid=int(sid)
    for acc,path,reason in items:
        jp=os.path.join(ED,path.replace(chr(92),'/')+'.json')
        if not os.path.exists(jp):continue
        d=json.load(open(jp,encoding='utf8'));f=dict(d['frame']);f['valid_skill_targets']=None   # first decision of the turn has no selection mask
        now=catalog_decision(pl,f,record=False)
        if now is None:cls='now_none'
        elif now.skill_id==sid:cls='FIXED_now_uses'
        elif now.slot>1:cls='now_other_high_skill'
        else:
            alone=catalog_decision(pl,f,only_skill=sid,record=False)
            if alone is None:
                s=pl.skills[str(sid)]
                en=f.get('enemies') or [];al=f.get('allies') or []
                if s['target']=='enemy' and en and all(set(map(str.lower,u.get('buffs') or []))&{'invincible','defend'} for u in en):cls='filtered:all_enemies_invincible'
                elif s['target']=='enemy' and any(u.get('immunity') for u in en):cls='filtered:enemy_target_rule(immunity/invincible)'
                elif s['target'] in ('ally','self'):cls='filtered:ally/self_not_needed'
                else:cls='filtered:other'
            else:cls='scored_lower(%s<basic)'%alone.score
            if cls.startswith('scored'):cls='scored_lower'
        summary[key][cls]+=1
        if len(examples[(key,cls)])<2:examples[(key,cls)].append(path)
for key in sorted(summary,key=lambda k:-sum(summary[k].values())):
    a,sid=key.split('/');s=pl.skills[sid]
    print(a,pl.monsters[a]['name'],'S%d'%s['slot'],sid,s['name'],s['target'],s.get('roles'),dict(summary[key]))
json.dump({'%s|%s'%k:v for k,v in examples.items()},open(os.path.join(ROOT,'qa-native/skill-audit-20261205/replan_examples.json'),'w',encoding='utf8'),ensure_ascii=False,indent=0)
