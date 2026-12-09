"""Explicit Twin Angels two-form catalog binding, shared by both RTA modes.

Only reciprocal same-slot Horn/Shot pairs from the five awakened Twin Angels
are admitted. Other linked/transformation/resource skills retain their guards.
The visible icons, not this binding, decide the current form and readiness.
"""
def prepare_twin_angels(catalog):
    monsters=dict(catalog['monsters']);skills=dict(catalog['skills'])
    for mid,monster in list(monsters.items()):
        if str(mid) not in {'29111','29112','29113','29114','29115'}:continue
        primary=[sid for sid in monster['skill_ids'] if skills[str(sid)].get('name','').startswith('Horn of ')]
        if len(primary)!=3:continue
        pairs=[]
        for sid in primary:
            horn=skills[str(sid)];other=skills.get(str(horn.get('other_skill')))
            if (not other or other.get('other_skill')!=sid or other.get('slot')!=horn.get('slot')
                    or horn.get('slot') not in (1,2,3) or other.get('target')!='enemy'
                    or 'linked_skill' not in horn.get('review',[]) and not horn.get('linked_form')):
                break
            pairs.append((sid,other['id']))
        if len(pairs)!=3:continue
        allids=[]
        for horn_id,shot_id in pairs:
            for sid,form in ((horn_id,'horn'),(shot_id,'shot')):
                s=dict(skills[str(sid)]);s['review']=[r for r in s['review'] if r!='linked_skill']
                s['linked_form']=form;s['linked_actor']=str(mid)
                # The fire variant's structured self_effect contradicts its
                # explicit ally-target description. The live green arrows bind it.
                if form=='horn' and s['slot']==1:s['target']='ally'
                skills[str(sid)]=s;allids.append(sid)
        m=dict(monster);m['skill_ids']=allids;m['active_skill_ids']=[sid for sid in allids if not skills[str(sid)]['passive']]
        monsters[mid]=m
    return {**catalog,'monsters':monsters,'skills':skills}

def observed_form(catalog,ready):
    forms={catalog['skills'].get(str(sid),{}).get('linked_form') for sid in ready}
    forms.discard(None)
    return next(iter(forms)) if len(forms)==1 else None
