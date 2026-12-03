"""Supplementary checks: load regime, abstention reference, paired tests. Appends to results/extra.json."""
import json, numpy as np
exec(open("analyze.py").read().split("def boot(")[0])
exec("def boot(" + open("analyze.py").read().split("def boot(")[1].split("# measurement noise floor")[0])
from scipy.stats import wilcoxon
X = {}
n = np.array([T[s]["noop"]["outcome"]["p99"] for s in seeds])
X["noop_p99_below"] = {str(l): 100 * float((n < l).mean()) for l in (30, 100, 500, 1000, 3000)}
X["noop_p99_quart"] = [float(np.percentile(n, q)) for q in (10, 25, 50, 75, 90)]
for name, mask in (("below1s", n < 1000), ("above1s", n >= 1000)):
    keep = {s for s, m in zip(seeds, mask) if m}; d = {"n": len(keep)}
    for k in ("corr", "causal", "gate", "oracle"): d[k] = summary(D[k][D[k].seed.isin(keep)])
    d["noise_harm"] = 100 * float(np.mean([any(harm(T[s]["noop2"]["outcome"], T[s]["noop"]["outcome"]).values()) for s in keep]))
    X[name] = d
g, q = D["gate"], D["causal"]
f = g.acted.mean() / q.acted.mean()
X["random_abstain"] = dict(gm_ratio=float(np.exp(f * np.log(q.ratio).mean())), harm=float(100 * f * q.harm.mean()))
rng = np.random.default_rng(3); idx = np.where(q.acted)[0]; sims = []
for _ in range(20000):
    pick = rng.choice(idx, int(g.acted.sum()), replace=False); r = np.ones(len(q)); r[pick] = q.ratio.values[pick]; sims.append(np.exp(np.log(r).mean()))
X["random_abstain"]["p_as_good"] = float(np.mean(np.array(sims) <= np.exp(np.log(g.ratio).mean())))
X["pvals"] = {k: float(wilcoxon(np.log(g.p99), np.log(D[k].p99)).pvalue) for k in ("noop", "rule", "corr", "causal")}
X["gate_vs_greedy"] = dict(same=int((g.action == q.action).sum()), gate_better=int((g.p99 < q.p99).sum()), greedy_better=int((g.p99 > q.p99).sum()))
X["actions"] = {k: D[k].action.value_counts().to_dict() for k in ("rule", "corr", "causal", "gate", "oracle")}
X["ai_ms_ratio"] = {k: float(np.nanmedian(D[k][D[k].acted].ai.values / D["noop"][D[k].acted.values].ai.values)) for k in ("rule", "corr", "causal", "gate", "oracle")}
live = policy.load("live"); L = {}
for r in live: L.setdefault(r["ctx"]["seed"], {})[r["arm"]] = r
ks = sorted(L)
lp = lambda a: np.log([L[s][a]["outcome"]["p99"] for s in ks])
X["live_p"] = {f"{a}|{b}": float(wilcoxon(lp(a), lp(b)).pvalue) for a, b in (("gate", "noop"), ("gate", "causal"), ("gate", "gate_rb"), ("gate", "gate_late"), ("gate", "gate_nofb"), ("gate", "corr"))}
X["live_noop_median"] = float(np.median([L[s]["noop"]["outcome"]["p99"] for s in ks]))
rb = [s for s in ks if L[s]["gate_rb"]["rolled_back"]]
X["rb"] = dict(n=len(rb), acted=sum(L[s]["gate_rb"]["action"] != "noop" for s in ks))
allr = [r for r in rand + obs + test + live]
X["load1"] = [float(np.percentile([r["load1"] for r in allr], p)) for p in (50, 90, 99, 100)]
X["n_episodes"] = len(allr)
json.dump(X, open("results/extra.json", "w"), indent=1, default=float)
print(json.dumps(X, default=lambda v: round(float(v), 3)))
