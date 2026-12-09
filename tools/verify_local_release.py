"""Release checks using saved images and mocked devices; sends no game input."""
import json,sys,time,unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

def main():
    import cv2
    cv2.setNumThreads(1)
    started=time.time();suite=unittest.TestSuite()
    for pattern in ['test_world_arena*.py','test_rta_local.py','test_skill_catalog.py',
                    'test_siege_overlay_local.py','test_full_manager_parity.py','test_dungeons.py',
                    'test_emergency_resume.py','test_initial_entry.py','test_navigation_ack.py',
                    'test_rta_entry_start.py','test_rta_user_failures.py','test_recharge_reserve_local.py']:
        suite.addTests(unittest.TestLoader().discover(str(ROOT/'tests'),pattern=pattern))
    with (ROOT/'evidence/release-tests.log').open('w',encoding='utf8') as stream:
        result=unittest.TextTestRunner(stream=stream,verbosity=2).run(suite)
    report={'version':'0.2.0','tests':result.testsRun,'success':result.wasSuccessful(),
            'failures':[t.id() for t,_ in result.failures],'errors':[t.id() for t,_ in result.errors],
            'seconds':round(time.time()-started,1),'game_input_sent':False,'live_input_verified':False,
            'matches_completed_by_release_checks':0}
    (ROOT/'evidence/release-tests.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps(report,ensure_ascii=False))
    return 0 if report['success'] else 1

if __name__=='__main__':raise SystemExit(main())
