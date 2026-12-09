"""Register the user's original exploration walkthrough, excluding host chrome."""
import json
from pathlib import Path
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'profiles/templates/exploration'
SOURCES={
 'home':'ad535ac8-e582-489a-987b-f7a2be2a1241',
 'home_selected':'af6fb94e-3568-465b-b2e9-c145617dbe77',
 'result_closed':'6f0569b0-b394-47c6-8318-168b30f115e1',
 'loot':'0069a5a1-7b67-4856-8072-a58014d8d837',
 'selection':'9a87f277-cef7-40c4-a2fe-bded3e789415',
 'sale_confirm':'7a0301cc-4eb6-494e-8b02-2a093a770534',
 'sold':'8d1f91a5-e36d-4a4d-8cd3-1ec55d36e548',
 'result_open':'2fd22ece-f99d-49cd-936b-23a733ec3a1a',
 'preparation':'8df48ded-1da2-4864-92c9-d36ce5f4a0dc',
 'charge':'4088fd5c-a3a9-4a58-aed6-76ef74694a3e',
 'shop':'ba1aa7c5-617e-4e77-a11b-324be805f974',
 'wrong_purchase':'652339b7-e5b0-4e4b-811c-1545c60b2340',
 'purchase':'e84bece5-69db-4bf5-ae61-c2c99d48959e'}

def main():
 OUT.mkdir(parents=True,exist_ok=True);frames={}
 for name,uid in SOURCES.items():
  im=Image.open(Path('C:/Users/승준/AppData/Local/Temp')/f'codex-clipboard-{uid}.png').convert('RGB')
  im=im.crop((1,40,im.width-1,im.height-1)).resize((1000,562),Image.Resampling.LANCZOS)
  im.save(OUT/(name+'.png'));frames[name]=im
 rules={}
 def rule(name,source,boxes,xy,private=False):
  anchors=[]
  for i,box in enumerate(boxes):
   fn=f'{name}_{i}.png';frames[source].crop(box).save(OUT/fn)
   anchors.append({'file':fn,'roi':box,'threshold':.973})
  rules[name]={'anchors':anchors,'xy':xy,'private':private}
 rule('purchase','purchase',[[349,200,658,240],[365,326,463,372],[544,326,641,372]],[414,344],True)
 rule('wrong_purchase','wrong_purchase',[[352,200,649,240],[365,326,463,372],[544,326,641,372]],[587,344],True)
 rule('sale_confirm','sale_confirm',[[390,202,734,240],[365,322,465,370],[544,322,646,370]],[414,341],True)
 rule('selection','selection',[[465,18,542,58],[607,470,730,514],[759,470,864,514]],[668,494],True)
 rule('loot','loot',[[463,18,545,58],[731,470,856,511],[51,127,98,157]],[790,491],True)
 rule('loot_sold','sold',[[463,18,545,58],[731,470,856,511],[51,127,98,157]],[790,491],True)
 rule('charge','charge',[[340,198,662,238],[369,327,449,369],[549,327,631,369]],[409,350],True)
 rule('shop','shop',[[474,33,532,66],[788,300,868,344],[799,374,891,412]],[830,389],True)
 rule('preparation','preparation',[[430,36,582,72],[541,189,826,234],[438,297,642,332]],[652,483])
 rule('result_open','result_open',[[67,64,208,103],[864,273,942,302],[486,469,596,514]],[534,487])
 rule('result_closed','result_closed',[[67,64,208,103],[864,273,942,302],[685,452,931,482]],[335,303])
 extras={
 'eight_selected':('preparation',[726,336,866,438]),
 'eight_option':('preparation',[748,355,860,391]),
 'tick':('selection',[148,140,198,183]),
 'sold_mark':('sold',[148,148,202,184]),
 'view_minimize':('result_closed',[916,62,953,101]),
 'view_close':('result_open',[916,62,953,101]),
 'home_crystal':('home',[826,110,862,149])}
 for name,(source,box) in extras.items():frames[source].crop(box).save(OUT/(name+'.png'))
 (OUT/'rules.json').write_text(json.dumps(rules,indent=2)+'\n',encoding='utf8')
 print('Registered',len(frames),'original game frames')

if __name__=='__main__':main()
