"""Cache official public portrait/skill assets without requests during combat."""
import hashlib
import io
import json
from pathlib import Path
from urllib.request import Request, urlopen
from zipfile import ZipFile
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]/'data-reference/swarfarm'
PREFIX='herders/static/herders/images/'

def main():
    headers={'User-Agent':'Summoners-local-asset-calibration'}
    tree=json.load(urlopen(Request('https://api.github.com/repos/swarfarm/swarfarm/git/trees/master?recursive=1',headers=headers),timeout=30))
    commit=tree['sha']
    source=f'https://codeload.github.com/swarfarm/swarfarm/zip/{commit}'
    archive=ROOT/'official-assets.zip'
    digest=hashlib.sha256()
    with urlopen(Request(source,headers=headers),timeout=60) as response,archive.open('wb') as output:
        while chunk:=response.read(1024*1024):output.write(chunk);digest.update(chunk)
    folder=ROOT/'icons';folder.mkdir(parents=True,exist_ok=True)
    expected={x['path']:x for x in tree['tree'] if x.get('type')=='blob'
              and x['path'].startswith((PREFIX+'monsters/',PREFIX+'skills/')) and x['path'].endswith('.png')}
    files={}
    with ZipFile(archive) as z:
        for member in z.infolist():
            relative=member.filename.partition('/')[2]
            if relative not in expected:continue
            short=relative.removeprefix(PREFIX)
            target=(folder/short).resolve()
            if not target.is_relative_to(folder.resolve()):raise ValueError('asset_path_invalid')
            data=z.read(member)
            git_digest=hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
            if git_digest!=expected[relative]['sha']:raise ValueError('asset_digest_mismatch')
            with Image.open(io.BytesIO(data)) as image:image.verify()
            target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
            files[short]=hashlib.sha256(data).hexdigest()
    if len(files)!=len(expected):raise ValueError('asset_archive_incomplete')
    manifest={'source':source,'commit':commit,'archive_sha256':digest.hexdigest(),'files':files}
    (folder/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
    print(json.dumps({'portraits':sum(k.startswith('monsters/') for k in files),
                      'skill_icons':sum(k.startswith('skills/') for k in files),'commit':commit}))

if __name__=='__main__':main()
