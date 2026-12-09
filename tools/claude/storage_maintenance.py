"""Recording / evidence storage maintenance (2026-11-30 21:45, user: 디렉터리 용량이 엄청 큰데 왜 — 녹화 때문이면
2단계 압축해서 용량 최대한 줄이고, 보관기간 7일 이상이면 자동 삭제).

Measured 21:30: data-runtime 158.5 GB + qa-native 103.2 GB. Replay banner PNGs (full frames) 86.6 GB, World Arena
evidence 102 GB (72 GB older than 7 days), challenge 36.7 GB, SWC 13.1 GB. Learning data (logs, jsonl) < 1 GB.

Targets (image evidence only; logs / jsonl / learning data are never touched):
  data-runtime/world-arena-evidence, challenge/evidence, swc/evidence, screens, arena-focus, startup-login-evidence,
  banner-debug; qa-native/replay-rec, replay-focus, replay-popups, enemy-capture
Kept forever: any file whose path contains a match id / file stem named in the test code or in a case file a test
  opens (qa-native/<dir>/*.json, evidence/*) — the regression tests read those frames.
Stage 1 (>= 1 day old):  replay banners -> banner strip crop (rec_store, ~4% of the PNG); JPEG re-saved once at
  quality 60 (folder marker .stage1, loose files listed in the state file).
Stage 2 (>= 3 days old):  a match / recording folder -> one <folder>.zip (JSON deflated, images stored), folder removed.
Delete (>= 7 days old):   files and zips past retention; empty folders removed.
State: data-runtime/storage-maintenance.json (last run, freed bytes, loose files done). Lock: storage-maintenance.lock.
Usage: .venv/Scripts/python.exe -X utf8 tools/claude/storage_maintenance.py [--dry-run] [--daemon]
       (--daemon: every 6 h, below-normal priority; started by run-manager.bat)
"""
import json
import os
import re
import sys
import time
import zipfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from rec_store import banner_crop_box  # noqa: E402

DAY = 86400
STAGE1_AGE, STAGE2_AGE, KEEP_DAYS = 1 * DAY, 3 * DAY, 7 * DAY
TARGETS = ['data-runtime/world-arena-evidence', 'data-runtime/challenge/evidence', 'data-runtime/swc/evidence',
           'data-runtime/screens', 'data-runtime/arena-focus', 'data-runtime/startup-login-evidence',
           'data-runtime/banner-debug', 'qa-native/replay-rec', 'qa-native/replay-focus', 'qa-native/replay-popups',
           'qa-native/enemy-capture']
# World Arena evidence is not packed: swmanager/honor.py reads result frames of past matches from the folder.
PACK_ROOTS = {'qa-native/replay-rec'}
CROP_IDLE = 1800        # a recording idle for 30 min gets its banners cropped (no analysis input is lost)
STATE = ROOT / 'data-runtime/storage-maintenance.json'
LOCK = ROOT / 'data-runtime/storage-maintenance.lock'
TOKEN = re.compile(r'\b(?:[0-9a-f]{32}|[0-9a-f]{12}|\d{19}-\d+|\d{8}-\d{6}-[0-9a-f]{8})\b')


def keep_tokens():
    """Match ids / file stems the regression tests read: the test code itself plus every case file under
    qa-native/ or evidence/ that a test opens (21:58: taking every id of every old QA folder kept 244k files)."""
    toks = set()
    tests = sorted((ROOT / 'tests').glob('*.py'))
    case_files = set()
    for p in tests:
        try:
            text = p.read_text(encoding='utf8', errors='ignore')
        except OSError:
            continue
        toks.update(TOKEN.findall(text))
        for m in re.findall(r"(?:qa-native|evidence)/[\w./-]+?\.(?:json|jsonl|csv|md|txt)", text):
            case_files.add(ROOT / m)
    for p in case_files:
        try:
            if p.is_file() and p.stat().st_size <= 20_000_000:
                toks.update(TOKEN.findall(p.read_text(encoding='utf8', errors='ignore')))
        except OSError:
            pass
    return toks


def kept(path, toks):
    s = str(path).replace('\\', '/')
    return any(t in s for t in TOKEN.findall(s) if t in toks)


def newest(folder):
    m = 0.0
    for root, _, files in os.walk(folder):
        for f in files:
            try:
                m = max(m, os.path.getmtime(os.path.join(root, f)))
            except OSError:
                pass
    return m


def boxes_of(key):
    p = ROOT / 'data-runtime/replay-rec' / (key + '.jsonl')
    out = {}
    if p.exists():
        for l in p.read_text(encoding='utf8', errors='ignore').splitlines():
            if '"banner"' in l and '"file"' in l:
                try:
                    r = json.loads(l)
                    out[r['file']] = r['box']
                except ValueError:
                    pass
    return out


def stage1_folder(folder, rel_root, stats, dry, jpeg=True):
    """Crop replay banners, re-save JPEGs once. Marker .stage1 makes the JPEG pass run once per folder."""
    marker = folder / '.stage1'
    if marker.exists():
        return
    before = sum(p.stat().st_size for p in folder.iterdir() if p.is_file())
    if rel_root == 'qa-native/replay-rec':
        boxes = boxes_of(folder.name)
        cpath = folder / 'crops.json'
        crops = json.loads(cpath.read_text(encoding='utf8')) if cpath.exists() else {}
        for p in sorted(folder.glob('banner-*.png')):
            if p.name in crops or p.name not in boxes:
                continue
            try:
                im = Image.open(p)
                im.load()
                if im.size[0] < 1000:          # already a crop
                    continue
                c = banner_crop_box(im.size, boxes[p.name])
                if not dry:
                    im.crop(c).save(p, optimize=True)
                crops[p.name] = {'offset': [c[0], c[1]], 'size': list(im.size)}
            except OSError:
                continue
        if not dry and crops:
            cpath.write_text(json.dumps(crops), encoding='utf8')
    for p in (folder.glob('*.jpg') if jpeg else ()):
        if dry:
            continue
        side = p.with_suffix('.json')
        try:
            if side.exists() and '"stage": "result"' in side.read_text(encoding='utf8', errors='ignore'):
                continue           # honor reward digits are OCR'd from result frames: keep their quality
        except OSError:
            pass
        try:
            im = Image.open(p)
            im.load()
            im.convert('RGB').save(p, 'JPEG', quality=60, optimize=True)
        except OSError:
            continue
    if not dry and jpeg:
        marker.write_text(time.strftime('%Y-%m-%d %H:%M'), encoding='utf8')
    after = sum(p.stat().st_size for p in folder.iterdir() if p.is_file())
    stats['stage1'] += before - after


def stage2_folder(folder, stats, dry):
    """Pack one finished match / recording folder into <folder>.zip and remove the folder."""
    z = folder.with_suffix('.zip') if folder.suffix == '' else Path(str(folder) + '.zip')
    before = sum(p.stat().st_size for p in folder.rglob('*') if p.is_file())
    if dry:
        stats['stage2'] += int(before * 0.03)
        return
    tmp = Path(str(z) + '.tmp')
    with zipfile.ZipFile(tmp, 'w') as zf:
        for p in sorted(folder.rglob('*')):
            if p.is_file():
                comp = zipfile.ZIP_STORED if p.suffix.lower() in ('.jpg', '.png', '.webp') else zipfile.ZIP_DEFLATED
                zf.write(p, p.relative_to(folder).as_posix(), compress_type=comp)
    tmp.replace(z)
    os.utime(z, (newest(folder), newest(folder)))         # age of the zip = age of its newest record
    for p in sorted(folder.rglob('*'), reverse=True):
        p.unlink() if p.is_file() else p.rmdir()
    folder.rmdir()
    stats['stage2'] += before - z.stat().st_size


def run(dry=False):
    now = time.time()
    toks = keep_tokens()
    state = json.loads(STATE.read_text(encoding='utf8')) if STATE.exists() else {}
    stats = {'deleted': 0, 'deleted_files': 0, 'stage1': 0, 'stage2': 0, 'kept_for_tests': 0}
    for rel in TARGETS:
        base = ROOT / rel
        if not base.exists():
            continue
        # 1) retention: files / zips older than 7 days
        for root, dirs, files in os.walk(base, topdown=False):
            for f in files:
                p = Path(root) / f
                try:
                    age = now - p.stat().st_mtime
                except OSError:
                    continue
                if age < KEEP_DAYS:
                    continue
                if kept(p, toks):
                    stats['kept_for_tests'] += 1
                    continue
                size = p.stat().st_size
                if not dry:
                    try:
                        p.unlink()
                    except OSError:
                        continue
                stats['deleted'] += size
                stats['deleted_files'] += 1
            if not dry and Path(root) != base:
                try:
                    # 2026-12-04: only folders that have themselves been idle past retention. The 11:26 run removed
                    # the live manager's empty screens/<run> folders (created 11:22) -> 옥절 worker_error 12:20.
                    if not any(Path(root).iterdir()) and now - Path(root).stat().st_mtime >= KEEP_DAYS:
                        Path(root).rmdir()
                except OSError:
                    pass
        # 2) per match / recording folder: stage 1 then stage 2
        for folder in [p for p in base.iterdir() if p.is_dir()]:
            if kept(folder, toks):
                continue
            age = now - (newest(folder) or now)
            if rel == 'qa-native/replay-rec' and CROP_IDLE <= age < STAGE1_AGE:
                stage1_folder(folder, rel, stats, dry, jpeg=False)      # banner crop only
                continue
            if rel in PACK_ROOTS and age >= STAGE2_AGE:
                if age >= STAGE1_AGE:
                    stage1_folder(folder, rel, stats, dry)
                stage2_folder(folder, stats, dry)
            elif age >= STAGE1_AGE:
                stage1_folder(folder, rel, stats, dry)
                for sub in [p for p in folder.rglob('*') if p.is_dir()]:
                    if now - (newest(sub) or now) >= STAGE1_AGE:
                        stage1_folder(sub, rel, stats, dry)
    summary = {k: (round(v / 1e9, 2) if k in ('deleted', 'stage1', 'stage2') else v) for k, v in stats.items()}
    summary['at'] = time.strftime('%Y-%m-%d %H:%M')
    summary['dry_run'] = dry
    if not dry:
        state.setdefault('runs', []).append(summary)
        state['runs'] = state['runs'][-30:]
        STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding='utf8')
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return summary


def main():
    dry = '--dry-run' in sys.argv
    try:
        fd = os.open(str(LOCK), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
    except FileExistsError:
        if time.time() - LOCK.stat().st_mtime < 12 * 3600:
            print('another maintenance run holds the lock'); return
        LOCK.unlink(missing_ok=True)
    try:
        if '--daemon' in sys.argv:
            try:                                   # below-normal priority: the emulators come first
                import ctypes
                k = ctypes.windll.kernel32
                k.GetCurrentProcess.restype = ctypes.c_void_p      # the pseudo handle overflows a plain int
                k.SetPriorityClass(ctypes.c_void_p(k.GetCurrentProcess()), 0x00004000)
            except Exception:
                pass
            while True:
                LOCK.touch()
                run(dry)
                time.sleep(6 * 3600)
        else:
            run(dry)
    finally:
        LOCK.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
