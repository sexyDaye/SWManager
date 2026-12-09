"""Run every unittest module in two isolated processes and retain coverage/results."""
import argparse
import concurrent.futures
import json
from pathlib import Path
import subprocess
import sys
import time
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

def shard(index,output):
    modules=sorted((ROOT/'tests').glob('test_*.py'))[index::2]
    suite=unittest.TestSuite()
    for module in modules:
        suite.addTests(unittest.TestLoader().discover(str(ROOT/'tests'),pattern=module.name))
    with (output/f'shard-{index}.txt').open('w',encoding='utf8') as stream:
        result=unittest.TextTestRunner(stream=stream,verbosity=2).run(suite)
    data={'modules':[m.name for m in modules],'tests':result.testsRun,
          'failures':[t.id() for t,_ in result.failures],'errors':[t.id() for t,_ in result.errors],
          'skipped':[t.id() for t,_ in result.skipped],'success':result.wasSuccessful()}
    (output/f'shard-{index}.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    return 0 if result.wasSuccessful() else 1

def main():
    parser=argparse.ArgumentParser();parser.add_argument('output',type=Path);parser.add_argument('--shard',type=int)
    args=parser.parse_args();output=args.output.resolve();output.mkdir(parents=True,exist_ok=True)
    if args.shard is not None:return shard(args.shard,output)
    started=time.time()
    # 2026-11-20 14:25: a full QA run at normal priority starved the live
    # manager; challenge turns aged past the 1 s input limit and every skill
    # tap was dropped (account2 retired). QA always yields to the manager.
    flags=getattr(subprocess,'IDLE_PRIORITY_CLASS',0)
    if flags:
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(),flags)
    (output/'summary.json').write_text(json.dumps({'status':'running','success':False,'complete':False}),encoding='utf8')
    def launch(index):
        return subprocess.run([sys.executable,'-X','utf8',str(Path(__file__).resolve()),str(output),'--shard',str(index)],cwd=ROOT,creationflags=flags).returncode
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:codes=list(pool.map(launch,range(2)))
    shards=[json.loads((output/f'shard-{i}.json').read_text(encoding='utf8')) for i in range(2)]
    modules=[m for s in shards for m in s['modules']]
    expected=[m.name for m in (ROOT/'tests').glob('test_*.py')]
    complete=sorted(modules)==sorted(expected) and len(modules)==len(set(modules))
    result={'modules':len(modules),'tests':sum(s['tests'] for s in shards),'seconds':round(time.time()-started,1),
            'complete':complete,'success':complete and not any(codes),
            'failures':[f for s in shards for f in s['failures']],
            'errors':[e for s in shards for e in s['errors']],
            'skipped':[t for s in shards for t in s['skipped']]}
    (output/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(result,ensure_ascii=False))
    return 0 if result['success'] else 1

if __name__=='__main__':raise SystemExit(main())
