"""Port only shared dungeon logic to the existing, stopped ADB checkout."""
import ast
import json
import shutil
from pathlib import Path

source=Path(__file__).resolve().parents[1]
target=Path(r'C:\Users\승준\Documents\Codex\2026-10-12\c-users-downloads-summonersmumumanager-v0-1\outputs\SummonersMuMuManager_v0.1.1\summoners_manager')
def methods(file,cls,names):
    a=(source/file).read_text(encoding='utf-8');b=(target/file).read_text(encoding='utf-8')
    a_lines=a.splitlines(keepends=True);b_lines=b.splitlines(keepends=True)
    def nodes(text):
        c=next(n for n in ast.parse(text).body if isinstance(n,ast.ClassDef) and n.name==cls)
        return {n.name:n for n in c.body if isinstance(n,ast.FunctionDef)}
    a_nodes,b_nodes=nodes(a),nodes(b)
    for name in sorted(names & b_nodes.keys(),key=lambda name:b_nodes[name].lineno,reverse=True):
        x,y=a_nodes[name],b_nodes[name]
        b_lines[y.lineno-1:y.end_lineno]=a_lines[x.lineno-1:x.end_lineno]
    for name in sorted(names-b_nodes.keys()):
        current=''.join(b_lines)
        c=next(n for n in ast.parse(current).body if isinstance(n,ast.ClassDef) and n.name==cls)
        x=a_nodes[name]
        b_lines[c.end_lineno:c.end_lineno]=['\n']+a_lines[x.lineno-1:x.end_lineno]+['\n']
    (target/file).write_text(''.join(b_lines),encoding='utf-8')

for file in ('startup.py','control.py','battle_continue.py','tower_failure.py','tower_text.py','activity.py','tower.py','dungeons.py','raid.py','dimension.py','dimension_drops.py','arena.py','arena_notice.py','exploration.py','windows_ocr.ps1','remote.py','channel_menu.py','channel_tools.py','reports.py','report_image.py'):
    shutil.copy2(source/'swmanager'/file,target/'swmanager'/file)
methods('swmanager/app.py','Manager',{'channel_report'})
methods('swmanager/engine.py','Worker',{'__init__','pause','finish_remote','start_remote','resume','restore_purchase','recover_sale_home','retire_recovered_sale','plan','check_recovery','_tick','status','record_progress','poll_delay','observe_battle_motion'})
methods('swmanager/vision.py','Recognizer',{'__init__','recognize','read_progress','read_building_progress'})
shutil.copytree(source/'profiles/templates/dungeon',target/'profiles/templates/dungeon',dirs_exist_ok=True)
shutil.copytree(source/'profiles/templates/startup',target/'profiles/templates/startup',dirs_exist_ok=True)
shutil.copytree(source/'profiles/templates/raid',target/'profiles/templates/raid',dirs_exist_ok=True)
shutil.copy2(source/'tests/test_raid.py',target/'tests/test_raid.py')
shutil.copytree(source/'qa-native/raid-20261022',target/'qa-native/raid-20261022',dirs_exist_ok=True)
shutil.copytree(source/'profiles/templates/dimension',target/'profiles/templates/dimension',dirs_exist_ok=True)
shutil.copytree(source/'profiles/templates/arena',target/'profiles/templates/arena',dirs_exist_ok=True)
shutil.copytree(source/'profiles/templates/exploration',target/'profiles/templates/exploration',dirs_exist_ok=True)
shutil.copytree(source/'profiles/templates/tower',target/'profiles/templates/tower',dirs_exist_ok=True)
for file in ('result_title_village_live.png','again_button_village_live.png','finish_complete_village_live.png','result_title_background.png','finish_complete_background.png','again_button_background.png','running_return_background.png','sold_mark_background.png','selection_button_background.png','selection_cancel_background.png','finish_energy_shortage_background.png','finished_progress_label.png','purchase_done_text_background.png','purchase_done_ok_background.png'):
    shutil.copy2(source/'profiles/templates/live'/file,target/'profiles/templates/live'/file)
shutil.copy2(source/'tests/test_mobile_presentation.py',target/'tests/test_mobile_presentation.py')
shutil.copy2(source/'tests/test_tower.py',target/'tests/test_tower.py')
shutil.copy2(source/'tests/test_activity_transition.py',target/'tests/test_activity_transition.py')
shutil.copy2(source/'tests/test_screen_reconcile.py',target/'tests/test_screen_reconcile.py')
shutil.copy2(source/'tests/test_tower_failure.py',target/'tests/test_tower_failure.py')
shutil.copy2(source/'tests/test_trial_watchdog.py',target/'tests/test_trial_watchdog.py')
for name in ('account1','account2','account3'):
    a=json.loads((source/'profiles'/f'{name}.json').read_text(encoding='utf-8'))
    path=target/'profiles'/f'{name}.json'
    if not path.exists():continue
    b=json.loads(path.read_text(encoding='utf-8'));b['dungeon_navigation']=True
    for name in ('result_title','finish_complete','again_button','running_return','sold_mark','selection_button','selection_cancel','finish_energy_shortage','purchase_done_text','purchase_done_ok'):
        b['signals'][name]['alternatives']=a['signals'][name].get('alternatives',[])
        if name=='sold_mark':b['signals'][name]['search_scales']=a['signals'][name]['search_scales']
    b['signals']['finished_progress_label']=a['signals']['finished_progress_label']
    for state in ('finished','sold'):
        if 'finished_progress_label' not in b['states'][state]['any']:b['states'][state]['any'].append('finished_progress_label')
    for key in ('stop_battle','confirm_stop_battle','select_dungeon','open_cairos','choose_giant',
                'choose_dragon','choose_death','choose_hard','set_repeat_30','close_promotion','open_repeat','open_battle_map','open_map_cairos','close_repeat_world','close_magic_shop','open_active_battle','cancel_preparation','select_battle_facility','return_home_map','close_map_list'):
        b['actions'][key]=[round(v*b['size'][i]/a['size'][i]) for i,v in enumerate(a['actions'][key])]
    for key,xy in a['actions'].items():
        if key.startswith('raid_'):b['actions'][key]=[round(v*b['size'][i]/a['size'][i]) for i,v in enumerate(xy)]
    path.write_text(json.dumps(b,ensure_ascii=False,indent=2),encoding='utf-8')
shutil.copy2(source/'tests/test_dungeons.py',target/'tests/test_dungeons.py')
shutil.copy2(source/'tests/test_promotion_close.py',target/'tests/test_promotion_close.py')
shutil.copy2(source/'tests/test_building_progress.py',target/'tests/test_building_progress.py')
shutil.copy2(source/'tests/test_complete_facility.py',target/'tests/test_complete_facility.py')
shutil.copy2(source/'tests/test_charge_probe_exit.py',target/'tests/test_charge_probe_exit.py')
shutil.copy2(source/'tests/test_arena.py',target/'tests/test_arena.py')
shutil.copy2(source/'tests/test_arena_notice.py',target/'tests/test_arena_notice.py')
shutil.copy2(source/'tests/test_wing_controls.py',target/'tests/test_wing_controls.py')
shutil.copy2(source/'tests/test_emergency_resume.py',target/'tests/test_emergency_resume.py')
shutil.copy2(source/'던전_변경.md',target/'던전_변경.md')
print('Shared dungeon logic ported; neither backend was launched by this script')

shutil.copy2(source/'tests/test_dimension.py',target/'tests/test_dimension.py')
shutil.copytree(source/'qa-native/dimension',target/'qa-native/dimension',dirs_exist_ok=True)

for file in ('selection_button_dimension.png','selection_cancel_dimension.png'):
    shutil.copy2(source/'profiles/templates/live'/file,target/'profiles/templates/live'/file)
shutil.copy2(source/'tests/test_dimension_policy.py',target/'tests/test_dimension_policy.py')
shutil.copytree(source/'qa-native/dimension-policy',target/'qa-native/dimension-policy',dirs_exist_ok=True)

for file in ("test_channel_context.py","test_channel_delivery.py","test_channel_convenience.py","test_remote_and_images.py"):
    shutil.copy2(source/"tests"/file,target/"tests"/file)
shutil.copytree(source/"qa-native/channel-context",target/"qa-native/channel-context",dirs_exist_ok=True)

shutil.copy2(source/"tests/test_uiux.py",target/"tests/test_uiux.py")
shutil.copy2(source/"카카오_PC_화면개편.md",target/"카카오_PC_화면개편.md")

shutil.copy2(source/"tests/test_energy_notice_route.py",target/"tests/test_energy_notice_route.py")
shutil.copytree(source/"qa-native/energy-notice-0.1.64",target/"qa-native/energy-notice-0.1.64",dirs_exist_ok=True)

shutil.copy2(source/"tests/test_readable_status.py",target/"tests/test_readable_status.py")
shutil.copytree(source/"qa-native/dark-readable-0.1.65",target/"qa-native/dark-readable-0.1.65",dirs_exist_ok=True)

shutil.copytree(source/"qa-native/dimension-six-0.1.66",target/"qa-native/dimension-six-0.1.66",dirs_exist_ok=True)

shutil.copy2(source/"swmanager/battle_continue.py",target/"swmanager/battle_continue.py")
shutil.copy2(source/"tests/test_battle_continue.py",target/"tests/test_battle_continue.py")
shutil.copytree(source/"qa-native/battle-continue-0.1.67",target/"qa-native/battle-continue-0.1.67",dirs_exist_ok=True)

for name in ("continue_remember_label.png","continue_remember_empty.png"):
    shutil.copy2(source/"profiles/templates/live"/name,target/"profiles/templates/live"/name)
shutil.copy2(source/"tests/test_remember_today.py",target/"tests/test_remember_today.py")
shutil.copy2(source/"tests/test_fast_transitions.py",target/"tests/test_fast_transitions.py")
shutil.copytree(source/"qa-native/remember-today-0.1.68",target/"qa-native/remember-today-0.1.68",dirs_exist_ok=True)

shutil.copy2(source/"tests/test_arena_map_recovery.py",target/"tests/test_arena_map_recovery.py")
shutil.copy2(source/"tests/test_adb_reconnect.py",target/"tests/test_adb_reconnect.py")
shutil.copytree(source/"qa-native/map-recovery-0.1.69",target/"qa-native/map-recovery-0.1.69",dirs_exist_ok=True)

for name in ("test_initial_entry.py","test_notifications_connector.py","test_numeric_reports.py","test_recovery_reports.py","test_promotions.py"):
    shutil.copy2(source/"tests"/name,target/"tests"/name)
