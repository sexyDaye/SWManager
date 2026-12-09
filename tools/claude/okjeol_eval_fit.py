"""Design 33 stage 2 (O1): fit a board-state win model on 옥절 match logs and compare it with power_balance.

Outcome data = 옥절 only (user rule 2026-11-25). Read-only unless --write.
  .venv\\Scripts\\python.exe -X utf8 tools\\claude\\okjeol_eval_fit.py            # 5-fold by match + time split
  .venv\\Scripts\\python.exe -X utf8 tools\\claude\\okjeol_eval_fit.py --write    # also save data-reference/okjeol-eval-model.json

Model: logistic regression (numpy Newton, L2) on per-snapshot features; every snapshot of a match carries the
match result. Evaluated per turn (AUC at our 3rd/6th/10th action) on matches never seen in training.
"""
import glob
import json
import os
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ACC = "account2"
OUT = os.path.join(ROOT, "data-reference", "okjeol-eval-model.json")
FEATURES = ["hp_diff", "alive_diff", "ally_hp_sum", "enemy_hp_sum", "enemy_dealers_alive", "ally_disabled_turns",
            "enemy_tempo_ready", "turn_scaled", "hp_diff_x_turn"]


def row(f, turn):
    hd = f.get("ally_hp_sum", 0) - f.get("enemy_hp_sum", 0)
    t = min(turn, 30) / 30.0
    return [hd, f.get("ally_alive", 0) - f.get("enemy_alive", 0), f.get("ally_hp_sum", 0), f.get("enemy_hp_sum", 0),
            f.get("enemy_usage_dealers_alive", 0), min(f.get("ally_disabled_turns", 0), 6),
            f.get("enemy_tempo_ready", 0) or 0, t, hd * t]


def load():
    ms = []
    for p in glob.glob(os.path.join(ROOT, "data-runtime", "wa-matchlog", "*.jsonl")):
        snaps, res = [], None
        with open(p, encoding="utf-8") as fh:
            for line in fh:
                try:
                    j = json.loads(line)
                except ValueError:
                    continue
                if "result" in j and "turn" not in j:
                    res = j
                elif j.get("features") and j.get("turn", 0) >= 1:
                    snaps.append(j)
        if res and res.get("account") == ACC and res.get("result") in ("victory", "defeat") and snaps:
            ms.append({"y": 1.0 if res["result"] == "victory" else 0.0, "at": res.get("at", 0), "snaps": snaps})
    ms.sort(key=lambda m: m["at"])
    return ms


def fit(X, y, l2=1.0, iters=30):
    mu, sd = X.mean(0), X.std(0) + 1e-9
    Z = np.hstack([np.ones((len(X), 1)), (X - mu) / sd])
    w = np.zeros(Z.shape[1])
    for _ in range(iters):
        p = 1 / (1 + np.exp(-Z @ w))
        g = Z.T @ (p - y) + l2 * np.r_[0, w[1:]]
        H = (Z * (p * (1 - p))[:, None]).T @ Z + l2 * np.diag(np.r_[0, np.ones(len(w) - 1)])
        w -= np.linalg.solve(H, g)
    return {"w": w.tolist(), "mu": mu.tolist(), "sd": sd.tolist()}


def predict(model, X):
    Z = np.hstack([np.ones((len(X), 1)), (X - np.array(model["mu"])) / np.array(model["sd"])])
    return 1 / (1 + np.exp(-Z @ np.array(model["w"])))


def auc(y, s):
    y, s = np.asarray(y), np.asarray(s)
    pos, neg = s[y == 1], s[y == 0]
    if not len(pos) or not len(neg):
        return float("nan")
    return float(((pos[:, None] > neg[None, :]).sum() + 0.5 * (pos[:, None] == neg[None, :]).sum()) / len(pos) / len(neg))


def design(ms):
    X, y = [], []
    for m in ms:
        for s in m["snaps"]:
            X.append(row(s["features"], s["turn"]))
            y.append(m["y"])
    return np.array(X, float), np.array(y)


def at_turn(m, t):
    c = [s for s in m["snaps"] if s["turn"] == t]
    return c[0] if c else None


def evaluate(train, test, turns=(3, 6, 10)):
    model = fit(*design(train))
    out = {}
    for t in turns:
        ys, pb, hd, md = [], [], [], []
        for m in test:
            s = at_turn(m, t)
            if not s:
                continue
            f = s["features"]
            ys.append(m["y"])
            pb.append(f.get("power_balance", 0))
            hd.append(f.get("ally_hp_sum", 0) - f.get("enemy_hp_sum", 0))
            md.append(float(predict(model, np.array([row(f, t)]))[0]))
        out[t] = (len(ys), ys, pb, hd, md)
    return model, out


def main():
    ms = load()
    print(f"옥절 경기 기록 {len(ms)}판")
    # 5-fold grouped by match (pooled predictions -> one AUC per turn)
    pool = {}
    for k in range(5):
        test = ms[k::5]
        train = [m for i, m in enumerate(ms) if i % 5 != k]
        _, out = evaluate(train, test)
        for t, (n, ys, pb, hd, md) in out.items():
            P = pool.setdefault(t, ([], [], [], []))
            for L, v in zip(P, (ys, pb, hd, md)):
                L.extend(v)
    print("5겹 교차검증 AUC (경기 단위 분할)")
    for t, (ys, pb, hd, md) in sorted(pool.items()):
        print(f"  턴{t:>2} n={len(ys):>3}  power_balance {auc(ys, pb):.3f}  체력차 {auc(ys, hd):.3f}  모델 {auc(ys, md):.3f}")
    cut = int(len(ms) * 0.7)
    model, out = evaluate(ms[:cut], ms[cut:])
    print(f"시간순 분할 (앞 {cut}판 학습 / 뒤 {len(ms) - cut}판 평가)")
    for t, (n, ys, pb, hd, md) in sorted(out.items()):
        print(f"  턴{t:>2} n={n:>3}  power_balance {auc(ys, pb):.3f}  체력차 {auc(ys, hd):.3f}  모델 {auc(ys, md):.3f}")
    full = fit(*design(ms))
    print("계수(표준화):", {k: round(v, 3) for k, v in zip(["bias"] + FEATURES, full["w"])})
    if "--write" in sys.argv:
        full.update({"features": FEATURES, "matches": len(ms), "built": time.strftime("%Y-%m-%d %H:%M"),
                     "note": "design 33 stage 2: 옥절 board-state win model (tools/claude/okjeol_eval_fit.py)"})
        with open(OUT, "w", encoding="utf-8") as fh:
            json.dump(full, fh, ensure_ascii=False, indent=1)
        print("saved", OUT)


if __name__ == "__main__":
    main()
