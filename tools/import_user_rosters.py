"""Read the two user supplied inventory photos; no emulator or input access."""
import hashlib,json
from pathlib import Path
import cv2
import numpy as np
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]

def main():
    catalog=json.loads((ROOT/'data-reference/swarfarm/catalog.json').read_text(encoding='utf8'))
    archive=np.load(ROOT/'data-reference/swarfarm/portrait-sift.npz')
    matcher=cv2.FlannBasedMatcher(dict(algorithm=1,trees=5),dict(checks=100))
    matcher.add([archive['bank']]);matcher.train();sift=cv2.SIFT_create()
    by_image={}
    for identity,m in catalog['monsters'].items():by_image.setdefault(m['image_filename'],[]).append(identity)
    names=archive['names'];owners=archive['owners']
    slots1=[(0,c) for c in range(1,6)]+[(1,c) for c in range(6)]+[(2,c) for c in range(4)]+[(3,c) for c in range(1,6)]+[(4,c) for c in range(2)]
    slots2=[(0,c) for c in range(1,6)]+[(r,c) for r in range(1,6) for c in range(6)]
    output={}
    for account,slots in [('account1',slots1),('account2',slots2)]:
        source=ROOT/f'evidence/user-rosters-20261103/{account}.png'
        image=Image.open(source).convert('RGB').resize((987,596))
        rows=[]
        for row,col in slots:
            x=13+77.5*col;y=(96 if account=='account1' else 87)+77.5*row
            crop=image.crop((round(x),round(y),round(x+70),round(y+70)))
            scene=np.asarray(crop.resize((100,100))).astype(np.float32)
            gray=cv2.cvtColor(scene.astype(np.uint8),cv2.COLOR_RGB2GRAY)
            kp,des=sift.detectAndCompute(gray,None);votes={}
            if des is not None:
                for pair in matcher.knnMatch(des,k=2):
                    if len(pair)==2 and pair[0].distance<pair[1].distance*.72:
                        owner=int(owners[pair[0].trainIdx]);votes[owner]=votes.get(owner,0)+1
            shortlist=sorted(votes,key=votes.get,reverse=True)[:8]
            scored=[]
            for owner in shortlist:
                filename=str(names[owner]);refpath=ROOT/'data-reference/swarfarm/icons/monsters'/filename
                if not refpath.exists():continue
                ref=np.asarray(Image.open(refpath).convert('RGB').resize((100,100))).astype(np.float32)
                patch=ref[30:72,35:85];area=scene[15:90,15:99]
                _,score,_,xy=cv2.minMaxLoc(cv2.matchTemplate(area,patch,cv2.TM_CCOEFF_NORMED))
                actual=area[xy[1]:xy[1]+42,xy[0]:xy[0]+50]
                gain=float((actual*patch).sum()/max(1,(patch*patch).sum()))
                error=float(np.abs(actual-patch*gain).mean())/255
                scored.append({'image':filename,'ids':by_image.get(filename,[]),'matches':votes[owner],
                               'ncc':round(score,4),'color_error':round(error,4)})
            scored.sort(key=lambda r:(r['ncc']-r['color_error']*2,r['matches']),reverse=True)
            best=scored[0] if scored else None
            ids=best['ids'] if best else []
            top=scene[:20]
            awakened_stars=((top[...,0]>150)&(top[...,2]>130)&(top[...,1]<145)).sum()>25
            if ids and awakened_stars:
                highest=max(catalog['monsters'][i]['awaken_level'] for i in ids)
                ids=[i for i in ids if catalog['monsters'][i]['awaken_level']==highest]
            # Do not silently resolve same-art but different monster/skill aliases.
            signatures={(catalog['monsters'][i]['element'],tuple(catalog['monsters'][i]['skill_ids']),
                         json.dumps(catalog['monsters'][i].get('leader_skill'),sort_keys=True)) for i in ids}
            margin=(best['ncc']-best['color_error']*2)-(scored[1]['ncc']-scored[1]['color_error']*2) if len(scored)>1 else 1
            resolved=(max(ids,key=lambda i:(catalog['monsters'][i]['awaken_level'],-int(i))) if best
                      and (best['matches']>=4 or best['matches']>=1 and best['ncc']>.85 and best['color_error']<.08 and margin>.04)
                      and best['ncc']>.72 and best['color_error']<.12
                      and margin>.04 and len(signatures)==1 else None)
            saved=ROOT/f'evidence/user-rosters-20261103/portraits/{account}-{row}-{col}.png'
            saved.parent.mkdir(exist_ok=True);crop.save(saved)
            variants=[]
            for identity in ids:
                m=catalog['monsters'][identity]
                variants.append({**m,'skill_policy':[catalog['skills'][str(sid)] for sid in m['skill_ids']]})
            rows.append({'row':row,'column':col,'resolved_id':resolved,'candidates':scored[:3],
                         'variants':variants,'portrait':saved.relative_to(ROOT).as_posix(),'margin':round(margin,4),
                         'level_40_visible':not (account=='account1' and ((row==3 and col==5) or row==4))})
        output[account]={'source':source.relative_to(ROOT).as_posix(),'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
                         'complete_visible_slots':len(slots),'partial_bottom_slot':account=='account2',
                         'whole_account_inventory_complete':False,'monsters':rows}
        output[account]['visible_selected_build']=({'id':'35915','name':'슈타르크','element':'Dark','level':40,
            'hp':50932,'attack':801,'defense':1221,'speed':242,'crit_rate':46,'crit_damage':50,'resistance':64,'accuracy':20}
            if account=='account1' else {'id':'13812','name':'바네사','element':'Fire','level':40,
            'hp':41540,'attack':1103,'defense':1474,'speed':281,'crit_rate':15,'crit_damage':50,'resistance':61,'accuracy':60})
    path=ROOT/'evidence/user-rosters-20261103/inventory.json'
    path.write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    lines=['# 사진별 로스터·로컬 스킬 계획','',
           '사용자가 제공한 2026-11-03 사진 기준. 전체 120칸 확인이 아니며 화면 밖 몬스터는 추가하지 않았습니다.',
           '약화+낮은 체력 → 약화 → 낮은 체력. 같은 단계에서는 약화 수, 체력 순으로 선택하며 속성은 타깃 순서에 사용하지 않습니다.',
           '일반 공격 스킬은 사용 가능한 3→2→1, 부활·긴급 회복·행동불가 해제는 예외. 패시브·쿨타임·확인 안 된 변신/특수 자원 스킬은 클릭하지 않습니다.','']
    for account,data in output.items():
        profilepath=ROOT/f'profiles/rta-local-{account}.json'
        profile=json.loads((ROOT/f'profiles/world-arena-{account}.json').read_text(encoding='utf8'))
        eligible=[r for r in data['monsters'] if r['resolved_id'] and r['level_40_visible']]
        profile['favorites']=list(dict.fromkeys(r['resolved_id'] for r in eligible))
        profile['portraits']={r['resolved_id']:r['portrait'] for r in eligible}
        profile['offline_verified']=False
        profile['inventory_evidence']=data['source'];profile['whole_inventory_complete']=False
        profile['known_builds']={data['visible_selected_build']['id']:data['visible_selected_build']}
        profilepath.write_text(json.dumps(profile,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        lines += [f"## {account} · 보이는 {data['complete_visible_slots']}칸 / 현재 프로필 {len(profile['favorites'])}종",'']
        for row in data['monsters']:
            identity=row['resolved_id'];m=catalog['monsters'].get(identity) if identity else None
            label=f"{m['name']} · {m['element']} · {identity}" if m else ' / '.join(f"{m['name']}({m['element']}, {m['com2us_id']})" for m in row['variants'])+' — 미확정'
            lines.append(f"- {row['row']+1}행 {row['column']+1}열: {label}"+(' · 레벨 1 표시, 플레이 프로필 제외' if not row['level_40_visible'] else ''))
            if m:
                for sid in m['skill_ids']:
                    s=catalog['skills'][str(sid)]
                    lines.append(f"  - S{s['slot']} {s['name']}: "+('패시브, 입력 없음' if s['passive'] else f"대상 {s['target']}, 기본 쿨타임 {s['base_cooldown']}, 역할 {', '.join(s['roles'])}; {' / '.join(s['rules'])}"))
        lines+=['']
    (ROOT/'evidence/user-rosters-20261103/roster-plans.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    for account,data in output.items():
        print(account)
        for row in data['monsters']:
            print(row['row'],row['column'],row['resolved_id'],[(m['com2us_id'],m['name'],m['element']) for m in row['variants']],row['candidates'][:1])

if __name__=='__main__':main()
