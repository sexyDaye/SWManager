"""Render live telemetry using the supplied dashboard's visual layout."""
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from PIL import Image, ImageDraw, ImageFont, ImageOps
from .reports import STATE_NAMES, REASONS, wings_text, arena_activity, status_text

def font(size, bold=False):
    candidates = [('C:/Windows/Fonts/malgunbd.ttf' if bold else 'C:/Windows/Fonts/malgun.ttf'),
                  '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf']
    for p in candidates:
        if Path(p).exists(): return ImageFont.truetype(p, size)
    return ImageFont.load_default()

def fit_font(text,size,width,bold=False):
    face=font(size,bold)
    while size>14 and face.getlength(text)>width:
        size-=1;face=font(size,bold)
    return face

def lines_for(text,face,width):
    lines=[];line=''
    for char in text:
        if char=='\n' or (line and face.getlength(line+char)>width):
            lines.append(line.strip());line='' if char=='\n' else char
        else:line+=char
    if line:lines.append(line.strip())
    return lines


CHIP_COLORS = {'energy':'#ffd17a','red':'#ff8f8f','wings':'#9fd0ff','ameria':'#6fe3dc',
               'crystal':'#e3a6ff','exploration':'#ffb27a','rta':'#9fd0ff','score':'#65dfb5'}
CHIP_DOTS = {'energy':'#f5b942','red':'#ff6b6b','wings':'#7cc4ff','ameria':'#3fd1c8',
             'crystal':'#c77dff','exploration':'#ff9a4d','rta':'#7cc4ff','score':'#4fd1a5'}


def chip_rows(chips,width,label_face,value_face):
    """Pack resource chips left to right into rows no wider than width."""
    rows=[[]];x=0
    for key,label,value,stale in chips:
        w=int(30+label_face.getlength(label)+8+value_face.getlength(value)+16)
        if rows[-1] and x+w>width:rows.append([]);x=0
        rows[-1].append((key,label,value,stale,w));x+=w+10
    return [r for r in rows if r]


def render_report(statuses, images, output, now=None):
    """Kakao status image (2026-11-12 user: show 아메리아 · 크리, cleaner cards)."""
    from .reports import readable_summary,resource_chips
    if not 1<=len(statuses)<=3:raise ValueError('Reports need 1–3 accounts')
    when=now or datetime.now(ZoneInfo('Asia/Seoul'))
    cards=[readable_summary(s,when.timestamp()) for s in statuses];layouts=[]
    label_face,value_face=font(21),font(23,True)
    for c,s in zip(cards,statuses):
        title=lines_for(c['title'],font(26,True),480)[:2]
        headline=lines_for(c['headline'],font(40,True),490)
        chips=chip_rows(resource_chips(s,when.timestamp()),500,label_face,value_face)
        notes=lines_for(c.get('refresh',''),font(23,True),800)+lines_for(c['detail'],font(23),800)+lines_for(c['next_step'],font(23),800)
        left=len(title)*34+len(headline)*50+(22 if c['bar'] is not None else 0)+14+len(chips)*48
        body=max(161,left)
        height=78+body+(18+len(notes)*33 if notes else 0)+46
        layouts.append((title,headline,chips,notes,body,height))
    width=900;height=118+sum(x[-1]+16 for x in layouts)+20
    im=Image.new('RGB',(width,height),'#0b111b');d=ImageDraw.Draw(im)
    d.text((30,22),'서머너즈 현황',font=font(34,True),fill='#eff5ff')
    stamp=when.strftime('%m.%d  %H:%M')
    d.text((width-30-font(24).getlength(stamp),32),stamp,font=font(24),fill='#a4b5cc')
    d.text((30,74),'지금 하는 일과 보유 자원',font=font(22),fill='#8c9fb9')
    y=118
    for i,(c,layout) in enumerate(zip(cards,layouts)):
        title,headline,chips,notes,body,ch=layout
        color={'good':'#65dfb5','wait':'#ffd17a','error':'#ff91a1'}[c['tone']]
        tint={'good':'#173e37','wait':'#443823','error':'#492b38'}[c['tone']]
        from .arena_tier import label as tier_label,style as tier_style
        info=statuses[i].get('arena_tier') or {};st=tier_style(info)
        # 2026-11-13 user: each card wears its Arena tier; more stars = more ornate.
        if st and st['glow']:
            for k,alpha in ((9,'#1c2638'),(6,'#222f45'),(3,'#2a3a55')):
                d.rounded_rectangle((20-k,y-k,880+k,y+ch+k),radius=22+k,outline=st['tint'],width=2)
        d.rounded_rectangle((20,y,880,y+ch),radius=22,fill='#162233',
                            outline=st['main'] if st else '#2b3a50',width=st['border'] if st else 2)
        if st and st['inner']:
            ib=st['border']+3
            d.rounded_rectangle((20+ib,y+ib,880-ib,y+ch-ib),radius=18,outline=st['tint'],width=1)
        if st:
            band=st['band']
            if st['gradient']:
                from PIL import ImageColor
                a,b=ImageColor.getrgb(st['main']),ImageColor.getrgb(st['light'])
                for xx in range(24,877):
                    t=abs((xx-450)/430);c2=tuple(int(a[j]+(b[j]-a[j])*(1-t)) for j in range(3))
                    d.line((xx,y+2,xx,y+band),fill=c2)
            else:d.rounded_rectangle((24,y+2,876,y+band),radius=3,fill=st['main'])
            for n in range(st['sparkles']):
                sx=120+n*120;sy=y+band//2+1
                d.polygon([(sx,sy-6),(sx+2,sy-2),(sx+6,sy),(sx+2,sy+2),(sx,sy+6),(sx-2,sy+2),(sx-6,sy),(sx-2,sy-2)],fill='#ffffff')
        main,tint,light=(st['main'],st['tint'],st['light']) if st else ('#2b3a50','#1f2e44','#a4b5cc')
        d.rounded_rectangle((20,y+20,26,y+56),radius=3,fill=color)
        d.text((46,y+18),c['name'],font=font(29,True),fill='#eff5ff')
        if info.get('tier'):
            text=tier_label(info);face=font(21,True);tx=46+int(font(29,True).getlength(c['name']))+14
            tw=int(face.getlength(text))+26
            solid=st and st['badge_solid']
            d.rounded_rectangle((tx,y+22,tx+tw,y+56),radius=17,fill=main if solid else tint,outline=light if solid else main,width=2)
            d.text((tx+13,y+26),text,font=face,fill='#1a1206' if solid else light)
        face=font(22,True);bw=int(face.getlength(c['badge']))+32
        d.rounded_rectangle((856-bw,y+20,856,y+58),radius=19,fill=tint)
        d.text((872-bw,y+24),c['badge'],font=face,fill=color)
        cy=y+78
        for line in title:d.text((46,cy),line,font=font(26,True),fill='#93a6c1');cy+=34
        for line in headline:
            d.text((46,cy),line,font=font(40,True),fill=color if c['tone']!='good' else '#eff5ff');cy+=50
        if c['bar'] is not None:
            d.rounded_rectangle((46,cy+4,540,cy+12),radius=4,fill='#2b3a50')
            if c['bar']>0:d.rounded_rectangle((46,cy+4,46+max(8,int(494*max(0,min(1,c['bar'])))),cy+12),radius=4,fill='#759cff')
            cy+=22
        cy+=14
        for row in chips:
            x=46
            for key,label,value,stale,w in row:
                d.rounded_rectangle((x,cy,x+w,cy+38),radius=19,fill='#1f2e44',outline='#2d3f59')
                d.ellipse((x+12,cy+14,x+22,cy+24),fill='#56657a' if stale else CHIP_DOTS.get(key,'#a4b5cc'))
                d.text((x+30,cy+8),label,font=label_face,fill='#8c9fb9')
                lx=x+30+label_face.getlength(label)+8
                d.text((lx,cy+6),value,font=value_face,fill='#7c8aa0' if stale else CHIP_COLORS.get(key,'#eff5ff'))
                x+=w+10
            cy+=48
        preview=images[i] if i<len(images) else None
        if preview is not None:
            thumb=ImageOps.pad(preview.convert('RGB'),(286,161),color='#101a29',method=Image.Resampling.LANCZOS)
            mask=Image.new('L',thumb.size);ImageDraw.Draw(mask).rounded_rectangle((0,0,285,160),radius=14,fill=255)
            im.paste(thumb,(570,y+78),mask)
        else:
            d.rounded_rectangle((570,y+78,856,y+239),radius=14,fill='#101a29',outline='#42516a')
            d.text((592,y+121),'화면 캡처 대기',font=font(24,True),fill='#ffd17a')
            d.text((592,y+160),'계정 화면 조회로 갱신',font=font(19),fill='#a4b5cc')
        ny=y+78+body+18
        if notes:
            d.line((46,ny-10,856,ny-10),fill='#2b3a50',width=1)
            for line in notes:d.text((46,ny),line,font=font(23),fill='#d8e3f3');ny+=33
        seen=c['seen']
        if not statuses[i].get('last_seen') and statuses[i].get('image_seen'):
            age=max(0,int(when.timestamp()-statuses[i]['image_seen']))
            seen=f'화면 촬영 {age}초 전 · 상태 판독 대기'
        d.text((46,y+ch-34),seen,font=font(19),fill='#7c8aa0')
        y+=ch+16
    output=Path(output);output.parent.mkdir(parents=True,exist_ok=True);im.save(output,'PNG');return output
