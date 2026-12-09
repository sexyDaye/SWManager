"""옥절(account2) 월드아레나 정량 KPI — 설계 33.

읽기 전용. 런타임 파일을 쓰지 않는다.
  .venv\\Scripts\\python.exe -X utf8 tools\\claude\\okjeol_kpi.py [--since YYYY-MM-DD]

출력
 K0 장기 승률(world-arena.sqlite3, 11-01~)            — 매칭이 실력 기반이라 50%면 '제자리'
 K1 평가 함수 품질: 턴별 AUC(power_balance vs 단순 체력차) — 엔진이 판세를 아는가
 K2 판세 전환: 6·10턴 체력차 구간별 승률                — 초반 붕괴 vs 역전패
 K3 패배 분해: 6턴에 크게 뒤짐 / 비슷 / 앞섰는데 짐       — 어디를 고칠지
 K4 드래프트 다양성: 판당 서로 다른 조합 수, 상위 조합 성적
"""
from __future__ import annotations

import argparse
import collections
import csv
import glob
import json
import os
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ACC = "account2"


def load_matchlogs(since: str | None):
    out = []
    for f in glob.glob(os.path.join(ROOT, "data-runtime", "wa-matchlog", "*.jsonl")):
        snaps, res = [], None
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                if "result" in j and "turn" not in j:
                    res = j
                else:
                    snaps.append(j)
        if not res or res.get("account") != ACC or res.get("result") not in ("victory", "defeat"):
            continue
        out.append((res["result"] == "victory", snaps, res))
    if since:
        # matchlog 결과 줄의 at(유닉스초)로 거르면 시간대가 꼬일 수 있어 matches.csv 날짜로 거른다
        days = {r["match"]: r["day"] for r in load_csv()}
        out = [m for m in out if days.get(m[2].get("match"), "9999") >= since]
    return out


def load_csv():
    p = os.path.join(ROOT, "wa_audit", "logs", "okjeol", "matches.csv")
    with open(p, encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def snap(s, t):
    c = [x for x in s if x.get("turn") == t and x.get("features")]
    return c[0]["features"] if c else None


def auc(pairs):
    pos = [v for y, v in pairs if y]
    neg = [v for y, v in pairs if not y]
    if not pos or not neg:
        return None
    c = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return round(c / len(pos) / len(neg), 3)


def hpd(f):
    return f["ally_hp_sum"] - f["enemy_hp_sum"]


def wr(xs):
    n = len(xs)
    return f"{sum(xs)}/{n}={sum(xs) / n:.0%}" if n else "-"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since")
    a = ap.parse_args()

    db = sqlite3.connect(os.path.join(ROOT, "data-runtime", "world-arena.sqlite3"))
    q = "select sum(result='victory'), sum(result='defeat'), count(*) from rta_matches where account=?"
    args = [ACC]
    if a.since:
        q += " and day>=?"
        args.append(a.since)
    w, l, n = db.execute(q, args).fetchone()
    print(f"K0 장기 전적({a.since or '전체'}): {w}승 {l}패 / {n}판 = {w / max(1, w + l):.1%}")

    try:
        rdb = sqlite3.connect(os.path.join(ROOT, "data-runtime", "wa-rating.sqlite3"))
        q = "select at, points, rank from rating where account=? and points is not null order by at"
        s = rdb.execute(q, (ACC,)).fetchall()
        if a.since:
            import time as _t
            s = [x for x in s if _t.strftime("%Y-%m-%d", _t.localtime(x[0])) >= a.since]
        if s:
            print(f"K5 승점(로비, 경기 직전): 처음 {s[0][1]} → 최근 {s[-1][1]} ({s[-1][1] - s[0][1]:+d}), "
                  f"최고 {max(x[1] for x in s)} · 최저 {min(x[1] for x in s)}, 순위 최근 {s[-1][2]}  (목표 심판자3 1200)")
    except sqlite3.Error:
        print("K5 승점: wa-rating.sqlite3 없음 (python -m wa_audit.rating)")

    ms = load_matchlogs(a.since)
    print(f"   경기 기록(matchlog) 있는 판: {len(ms)}")

    print("K1 평가 함수 AUC (0.5=동전 던지기, 목표 6턴 ≥0.70)")
    for t in (1, 3, 6, 10, 15):
        pr = [(y, f) for y, s, _ in ms if (f := snap(s, t))]
        print(f"   턴{t:>2} n={len(pr):>3}  power_balance {auc([(y, f.get('power_balance', 0)) for y, f in pr])}"
              f"  체력차 {auc([(y, hpd(f)) for y, f in pr])}")

    print("K2 판세 구간별 승률 (체력차 = 아군 체력합 − 적 체력합, 4마리 기준 −4~+4)")
    bands = [(-9, -0.5, "크게 뒤짐"), (-0.5, -0.15, "뒤짐"), (-0.15, 0.15, "비슷"), (0.15, 0.5, "앞섬"), (0.5, 9, "크게 앞섬")]
    for t in (6, 10):
        cells = []
        for lo, hi, lab in bands:
            xs = [y for y, s, _ in ms if (f := snap(s, t)) and lo <= hpd(f) < hi]
            cells.append(f"{lab} {wr(xs)}")
        print(f"   턴{t}: " + " | ".join(cells))

    print("K3 패배 분해 (6턴 판세 기준)")
    lost = [(s) for y, s, _ in ms if not y]
    cat = collections.Counter()
    for s in lost:
        f = snap(s, 6)
        if not f:
            cat["6턴 전에 끝남(초반 붕괴)"] += 1
        elif hpd(f) < -0.5:
            cat["6턴에 크게 뒤짐(드래프트·속도·오프닝)"] += 1
        elif hpd(f) < 0.15:
            cat["6턴에 비슷(중반 운영)"] += 1
        else:
            cat["6턴에 앞섰는데 짐(마무리·역전패)"] += 1
    for k, v in cat.most_common():
        print(f"   {k}: {v} ({v / max(1, len(lost)):.0%})")

    # K6 pick order from pick timing (draft-reasons): first picker = picks 1 | 4,5 (gap1 long, gap2 ~1 s);
    # second picker = picks 2,3 back to back (gap1 ~1 s). The 'opponents empty at our first pick' rule was wrong:
    # 30 of 77 second-pick drafts had not yet recognised the opponent's first pick (blind first pick).
    res = {m[2].get("match"): m[0] for m in ms}
    dr = collections.defaultdict(list)
    for f in glob.glob(os.path.join(ROOT, "data-runtime", "draft-reasons", "*.jsonl")):
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                if j.get("account") == ACC and j.get("kind") == "pick" and j.get("match_id") in res:
                    dr[j["match_id"]].append(j)
    order, blind = collections.defaultdict(list), collections.defaultdict(list)
    for m, ev in dr.items():
        ev.sort(key=lambda e: e["at"])
        if len(ev) < 3:
            continue
        g1, g2 = ev[1]["at"] - ev[0]["at"], ev[2]["at"] - ev[1]["at"]
        second = g1 < 2.5 and g1 < g2
        order["후픽" if second else "선픽"].append(res[m])
        if second:
            blind["상대 첫 픽 못 보고 픽" if not ev[0].get("opponents") else "상대 첫 픽 보고 픽"].append(res[m])
    # K8 (design 33 stage 4): first-pick choices and final matchup margin (our five x their fielded four, Lucksack vs)
    try:
        import sys as _sys
        _sys.path.insert(0, ROOT)
        from rta_local.meta_stats import account_stats
        S = account_stats(ACC)
        allev = collections.defaultdict(list)
        for f in glob.glob(os.path.join(ROOT, "data-runtime", "draft-reasons", "*.jsonl")):
            with open(f, encoding="utf-8") as fh:
                for line in fh:
                    try:
                        j = json.loads(line)
                    except ValueError:
                        continue
                    if j.get("account") == ACC and j.get("match_id") in res:
                        allev[j["match_id"]].append(j)
        firsts, margins = collections.Counter(), []
        for m, ev in allev.items():
            picks = sorted((e for e in ev if e["kind"] == "pick"), key=lambda e: e["at"])
            if picks:
                firsts[picks[0]["picked"]] += 1
            bans = [e for e in ev if e["kind"] == "ban"]
            if bans and bans[-1].get("slots"):
                b = bans[-1]
                opp = [s["id"] for s in b["slots"] if s["id"] != b.get("chosen_id")]
                margins.append((res[m], sum(S.vs(x, y) for x in b["own"] for y in opp)))
        if margins:
            margins.sort(key=lambda t: t[1])
            third = max(1, len(margins) // 3)
            print(f"K8 최종 상성 합(우리 5 × 상대 4, 승률 %p): 평균 {100 * sum(v for _, v in margins) / len(margins):+.1f}, "
                  f"AUC {auc(margins):.3f} | 하위 1/3 {wr([y for y, _ in margins[:third]])} · 상위 1/3 {wr([y for y, _ in margins[-third:]])}")
        print("   첫 픽: " + ", ".join(f"{k} {v}" for k, v in firsts.most_common(6)))
    except Exception as exc:  # report only
        print("K8 계산 실패:", exc)

    print("K6 선픽/후픽(픽 시간 간격 판별): " + " | ".join(f"{k} {wr(v)}" for k, v in sorted(order.items())))
    print("   후픽 첫 픽: " + " | ".join(f"{k} {wr(v)}" for k, v in sorted(blind.items())))

    rows = load_csv()
    if a.since:
        rows = [r for r in rows if r["day"] >= a.since]
    # K7 battle mistakes per match (wa_audit matches.csv): hitting a defended/guarded enemy, hits that did not drop HP
    def num(r, k):
        try:
            return float(r[k])
        except (KeyError, ValueError):
            return None
    print("K7 전투 실수(판당 평균, 승 vs 패 · AUC는 낮을수록 이김과 연결)")
    for k, lab in (("hit_guarded", "보호(방어·보호막) 대상 공격"), ("target_no_drop", "피해 안 들어간 공격"),
                   ("not_top_threat", "최고 위협 아닌 대상"), ("stalls", "입력 정체")):
        v = [(r["result"] == "victory", num(r, k)) for r in rows if num(r, k) is not None]
        wv = [x for y, x in v if y]
        lv = [x for y, x in v if not y]
        if wv and lv:
            print(f"   {lab}: 승 {sum(wv) / len(wv):.2f} · 패 {sum(lv) / len(lv):.2f} · AUC {auc(v):.3f} (n={len(v)})")

    comps = collections.defaultdict(list)
    for r in rows:
        if len(r["our_picks"].split("/")) == 5:
            comps["/".join(sorted(r["our_picks"].split("/")))].append(r["result"] == "victory")
    print(f"K4 드래프트 다양성: 5픽 완성 {sum(map(len, comps.values()))}판에 서로 다른 조합 {len(comps)}개")
    for k, v in sorted(comps.items(), key=lambda kv: -len(kv[1]))[:6]:
        print(f"   {k}: {wr(v)}")


if __name__ == "__main__":
    main()
