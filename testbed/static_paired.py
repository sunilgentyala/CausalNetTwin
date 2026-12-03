import json, glob, sys, os, numpy as np
from scipy.stats import wilcoxon
OUT = json.load(open("moderate/results/static.json")); root = os.getcwd()
for d in ("overload", "moderate"):
    os.chdir(d); sys.path.insert(0, os.getcwd())
    for m in ("net", "policy", "collect"): sys.modules.pop(m, None)
    ns = {"__name__": "x"}; exec(open("analyze.py").read().split("D = {k: evaluate")[0], ns)
    S = ns["seeds"]; T = ns["T"]; best = OUT[d]["best_fixed"]
    y = np.log([T[s][best]["outcome"]["p99"] for s in S])
    for k in ("gate", "causal"):
        G = ns["evaluate"](ns["mk"](k)).set_index("seed"); diff = np.log(G.loc[S].p99.values) - y
        r = np.random.default_rng(1); b = [np.exp(diff[r.integers(0, len(diff), len(diff))].mean()) for _ in range(4000)]
        OUT[d][k + "_vs_fixed"] = dict(ratio=float(np.exp(diff.mean())), ci=[float(np.percentile(b, 2.5)), float(np.percentile(b, 97.5))],
                                       p=float(wilcoxon(diff).pvalue), better=int((diff < -0.0953).sum()), worse=int((diff > 0.0953).sum()))
        print(d, k, best, OUT[d][k + "_vs_fixed"])
    sys.path.pop(0); os.chdir(root)
json.dump(OUT, open("moderate/results/static.json", "w"), indent=1)
