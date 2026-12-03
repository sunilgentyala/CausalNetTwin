"""Features, outcome models, conformal safety gate and the compared policies."""
import json, glob, random
import numpy as np
from sklearn.ensemble import RandomForestRegressor
from net import ACTIONS, SCEN

TARGETS = ["lp99", "loss", "jain", "goodput"]
BASEK = ["mbps", "loss", "mark", "q", "qmax"]

def load(mode, d="data"):
    rows = []
    for f in sorted(glob.glob(f"{d}/{mode}_*.jsonl")):
        rows += [json.loads(l) for l in open(f) if l.strip()]
    return rows

def vec(f, drop_place=False, miss=0.0, rng=None):
    """Orient the two uplinks as hot/cold so the learner sees link-symmetric features."""
    hot = max((0, 1), key=lambda s: f[f"q{s}"] + 1000 * f[f"loss{s}"] + f[f"mbps{s}"]); cold = 1 - hot
    v, names = [], []
    def add(n, x): names.append(n); v.append(float(x))
    for p in ("", "d_"):
        for k in BASEK:
            add(p + k + "_hot", f[f"{p}{k}{hot}"]); add(p + k + "_cold", f[f"{p}{k}{cold}"])
        for t in range(4): add(f"{p}ten{t}", f[f"{p}ten{t}"])
    for k in ("p50", "p95", "p99", "slo"):
        x = f.get("pre_" + k); add("pre_" + k, np.nan if x is None else x)
    add("cap", f["cap"])
    if not drop_place:
        for t in range(4): add(f"hot{t}", f[f"place{t}"] == hot)
    v = np.array(v)
    if miss:
        v = v.copy(); v[rng.random(v.size) < miss] = np.nan
    return np.nan_to_num(v, nan=-1.0)

def targets(o):
    return [np.log10(max(o["p99"], 0.1)), o["loss"], o["jain"], o["goodput"]]

class Twin:
    """One forest per action (T-learner) with split-conformal margins from held-out episodes."""
    def fit(self, rows, seed=0, cal_frac=0.25, drop_place=False):
        self.drop = drop_place
        idx = np.random.default_rng(seed).permutation(len(rows)); ncal = int(cal_frac * len(rows))
        cal = [rows[i] for i in idx[:ncal]]; tr = [rows[i] for i in idx[ncal:]]
        self.m, self.res = {}, {}
        for a in ACTIONS:
            r = [x for x in tr if x["action"] == a]
            X = np.array([vec(x["features"], drop_place) for x in r]); Y = np.array([targets(x["outcome"]) for x in r])
            self.m[a] = RandomForestRegressor(n_estimators=200, min_samples_leaf=2, max_features=0.5, random_state=seed, n_jobs=1).fit(X, Y)
            c = [x for x in cal if x["action"] == a]
            if c:
                P = self.m[a].predict(np.array([vec(x["features"], drop_place) for x in c]))
                self.res[a] = np.sort(np.array([targets(x["outcome"]) for x in c])[:, 0] - P[:, 0])
            else:
                self.res[a] = np.array([0.0])
        return self

    def margin(self, a, alpha):
        r = self.res[a]; k = int(np.ceil((len(r) + 1) * (1 - alpha))) - 1
        return float(r[min(max(k, 0), len(r) - 1)])

    def predict(self, v):
        c = self.__dict__.setdefault("cache", {}); k = v.tobytes()
        if k not in c:
            c[k] = {a: dict(zip(TARGETS, self.m[a].predict(v[None])[0])) for a in ACTIONS}
        return c[k]

    def prime(self, V):
        """Batch-predict many contexts at once to speed up offline analysis."""
        c = self.__dict__.setdefault("cache", {}); X = np.array(V)
        P = {a: self.m[a].predict(X) for a in ACTIONS}
        for i, v in enumerate(X):
            c[v.tobytes()] = {a: dict(zip(TARGETS, P[a][i])) for a in ACTIONS}
        return self

def gate(pred, margins, uncertainty=True, loss_lim=True, gp_lim=True, gp_frac=0.75, loss_pp=1.0, gain=0.0):
    base = pred["noop"]; ok = []
    for a in ACTIONS[1:]:
        p = pred[a]; ub = p["lp99"] + (margins[a] if uncertainty else 0.0)
        if ub >= base["lp99"] - gain: continue
        if loss_lim and p["loss"] > base["loss"] + loss_pp: continue
        if gp_lim and p["goodput"] < gp_frac * base["goodput"]: continue
        ok.append(a)
    return min(ok, key=lambda a: pred[a]["lp99"]) if ok else "noop"

def greedy(pred, acts=ACTIONS): return min(acts, key=lambda a: pred[a]["lp99"])

def rule(f):
    from collect import operator
    class R:
        def random(s): return 1.0
        def choice(s, x): return x[0]
    g = dict(f); g["pre_p99"] = g.get("pre_p99") or 1000
    return operator(g, R())

def decide(kind, f, twin, corr, alpha=0.2, **kw):
    if kind == "noop": return "noop", None
    if kind == "rule": return rule(f), None
    m = corr if kind == "corr" else twin
    pred = m.predict(vec(f, m.drop))
    if kind in ("corr", "causal"): return greedy(pred), pred
    return gate(pred, {a: m.margin(a, alpha) for a in ACTIONS}, **kw), pred

def make_verify(twin, alpha):
    """Roll back when early measured latency or loss leaves the approved envelope."""
    def verify(f, a, early):
        pred = twin.predict(vec(f, twin.drop))
        ub = 10 ** (pred[a]["lp99"] + twin.margin(a, alpha))
        pre = f.get("pre_p99") or 1000.0
        bad_lat = early["n_rpc"] >= 20 and early["p99"] > max(ub, 1.1 * pre)
        bad_loss = (early["loss0"] + early["loss1"]) / 2 > (f["loss0"] + f["loss1"]) / 2 + 1.0
        return bool(bad_lat or bad_loss)
    return verify
