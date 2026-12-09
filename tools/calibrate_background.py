"""Register inspected repeat-battle overlays without changing financial policy."""
import json
from pathlib import Path
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]/'profiles'
VARIANTS=[
    ('result_title','background_finished',(255,170,417,196)),
    ('finish_complete','background_finished',(283,204,385,231)),
    ('again_button','background_finished',(492,473,575,498)),
    ('running_return','background_running',(919,61,952,97)),
    ('selection_button','background_shortage_select',(715,487,793,514)),
    ('selection_cancel','background_shortage_select',(858,487,919,514)),
    ('finish_energy_shortage','background_shortage_sold',(104,392,566,422)),
    ('purchase_done_text','purchase_done_trial',(382,204,620,237)),
    ('purchase_done_ok','purchase_done_trial',(469,322,532,355)),
]

def main():
    entries={}
    for name,source,box in VARIANTS:
        path=ROOT/'templates/live'/f'{name}_background.png'
        Image.open(ROOT/'templates/tower'/f'{source}.png').convert('RGB').resize((1000,562),Image.Resampling.LANCZOS).crop(box).save(path)
        entries[name]={'sample_size':[1000,562],'roi':list(box),'template':'templates/live/'+path.name,'threshold':.98,'position_margin':6}
    path=ROOT/'templates/live/sold_mark_background.png'
    Image.open(ROOT/'templates/tower/background_sold.png').convert('RGB').resize((1000,562),Image.Resampling.LANCZOS).crop((648,253,704,289)).save(path)
    entries['sold_mark']={'sample_size':[1000,562],'roi':[640,198,955,450],'template':'templates/live/'+path.name,'threshold':.9,'search_scales':[.95,1.,1.05]}
    village=ROOT/'templates/tower/background_finished_village_live.png'
    village_entries={}
    if village.exists():
        im=Image.open(village).convert('RGB').resize((1000,562),Image.Resampling.LANCZOS)
        for key,box in [('result_title',[255,170,417,196]),('again_button',[492,473,575,498]),('finish_complete',[177,391,570,421])]:
            name=key+'_village_live.png';im.crop(box).save(ROOT/'templates/live'/name)
            village_entries[key]={'sample_size':[1000,562],'roi':box,'template':'templates/live/'+name,'threshold':.98,'position_margin':6}
    for profile in ROOT.glob('account[123].json'):
        data=json.loads(profile.read_text(encoding='utf8'))
        for name,entry in entries.items():
            spec=data['signals'][name]
            spec['alternatives']=[v for v in spec.get('alternatives',[]) if v['template']!=entry['template']]+[entry]
        for key,e in village_entries.items():
            a=data['signals'][key].setdefault('alternatives',[]);a[:]=[v for v in a if v.get('template')!=e['template']];a.append(e)
        # An ended-result title, retry control and progress label prove the
        # overlay is settled even before the statistics animation appears.
        # This does not depend on completing 30 runs (e.g. energy stops at 14).
        path=ROOT/'templates/live/finished_progress_label.png'
        Image.open(ROOT/'templates/tower/background_shortage_result.png').convert('RGB').resize((1000,562),Image.Resampling.LANCZOS).crop((52,123,132,149)).save(path)
        data['signals']['finished_progress_label']={'sample_size':[1000,562],'roi':[52,123,132,149],'template':'templates/live/'+path.name,'threshold':.98,'position_margin':6}
        for state in ('finished','sold'):
            if 'finished_progress_label' not in data['states'][state]['any']:data['states'][state]['any'].append('finished_progress_label')
        profile.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf8')

if __name__=='__main__':main()
