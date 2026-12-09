"""Measure cached policy calculation only, never game input or network."""
import json, statistics, time
from pathlib import Path
from swmanager.skill_catalog import SkillPlanner, UnitState


def main():
    root = Path(__file__).resolve().parents[1] / 'data-reference' / 'swarfarm'
    planner = SkillPlanner.load(root / 'catalog.json')
    actor = UnitState('actor', 1)
    ally = UnitState('ally', .2, debuffs={'Stun'})
    enemies = [UnitState('enemy', 1, affinity='green')]
    ready = {sid: True for sid in planner.monsters['19114']['active_skill_ids']}
    for _ in range(100):
        planner.choose(19114, actor, [actor, ally], enemies, ready)
    durations = []
    for _ in range(5000):
        start = time.perf_counter_ns()
        decision = planner.choose(19114, actor, [actor, ally], enemies, ready)
        durations.append((time.perf_counter_ns() - start) / 1_000_000)
        if decision is None:
            raise RuntimeError('benchmark_decision_missing')
    durations.sort()
    result = {
        'iterations': len(durations),
        'median_ms': round(statistics.median(durations), 4),
        'p95_ms': round(durations[int(len(durations) * .95) - 1], 4),
        'maximum_ms': round(max(durations), 4),
        'catalog_sha256': json.loads((root / 'catalog.manifest.json').read_text())['catalog_sha256'],
        'scope': 'in-memory policy decision only; excludes screen recognition and input',
    }
    (root / 'decision-benchmark.json').write_text(json.dumps(result, indent=2), encoding='utf8')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
