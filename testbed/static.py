"""Fixed single-action policies on both test sets, and their paired comparison with the learned controllers."""
import json, glob, os, sys, numpy as np
A = ["reroute", "ecn_low", "ecn_high", "limit_bulk", "prio_rpc"]
def load(d):
    T = {}
    for f in glob.glob(f"{d}/data/test_*.jsonl"):
        for l in open(f): r = json.loads(l); T.setdefault(r["ctx"]["seed"], {})[r["arm"]] = r["outcome"]
    return T
harm = lambda o, b: o["p99"] > 1.10 * b["p99"] + 1 or o["loss"] > b["loss"] + 1 or o["goodput"] < .75 * b["goodput"]
gm = lambda x: float(np.exp(np.mean(np.log(x))))
for d in ("overload", "moderate"):
    T = load(d); S = list(T); R = json.load(open(f"{d}/results/results.json"))["policies"]
    print("==", d, len(S))
    for a in A:
        r = [T[s][a]["p99"] / T[s]["noop"]["p99"] for s in S]; h = 100 * np.mean([harm(T[s][a], T[s]["noop"]) for s in S])
        gp = np.median([T[s][a]["goodput"] / T[s]["noop"]["goodput"] for s in S]); ai = np.nanmedian([T[s][a]["ai_ms"] / T[s]["noop"]["ai_ms"] for s in S])
        print(f"always {a:11s} gm {gm(r):.3f} harm {h:5.1f} goodput x{gp:.3f} ai x{ai:.3f}")
    for k, v in R.items(): print(f"{k:28s} gm {v['gm_ratio']:.3f} harm {v['harm']:.1f} acted {v['acted']:.0f}")

from scipy.stats import wilcoxon
import collections, joblib
OUT = {}
for d in ("overload", "moderate"):
    ns = {"__name__": "x"}
    T = load(d); S = sorted(T); C = {}
    C["fixed"] = {a: dict(gm=gm([T[s][a]["p99"] / T[s]["noop"]["p99"] for s in S]), harm=100 * float(np.mean([harm(T[s][a], T[s]["noop"]) for s in S])),
                          goodput=float(np.median([T[s][a]["goodput"] / T[s]["noop"]["goodput"] for s in S]))) for a in A}
    n = np.array([T[s]["noop"]["p99"] for s in S])
    C["noop_q"] = [float(np.percentile(n, q)) for q in (25, 50, 75)]; C["above30"] = 100 * float((n > 30).mean()); C["below1s"] = 100 * float((n < 1000).mean())
    rows = [json.loads(l) for m in ("test", "rand", "obs", "live") for f in glob.glob(f"{d}/data/{m}_*.jsonl") for l in open(f)]
    C["load"] = [float(np.percentile([r["load1"] for r in rows], q)) for q in (50, 90, 100)]; C["episodes"] = len(rows)
    for m in ("rand", "obs"):
        C[m + "_actions"] = dict(collections.Counter(json.loads(l)["action"] for f in glob.glob(f"{d}/data/{m}_*.jsonl") for l in open(f)))
    # learned gate against the best fixed action, paired on contexts
    best = min(A, key=lambda a: C["fixed"][a]["gm"]); C["best_fixed"] = best
    sys.path.insert(0, os.path.abspath(d))
    code = open(f"{d}/analyze.py").read().split("D = {k: evaluate")[0]
    import os, importlib
    cwd = os.getcwd(); os.chdir(d)
    for mod in ("net", "policy", "collect"): sys.modules.pop(mod, None)
    exec(code, ns); os.chdir(cwd); sys.path.remove(os.path.abspath(os.path.join(cwd, d)))
    G = ns["evaluate"](ns["mk"]("gate")).set_index("seed")
    x = np.log(G.loc[S].p99.values); y = np.log([T[s][best]["p99"] for s in S])
    C["gate_gm_check"] = gm(G.ratio); C["p_gate_vs_best_fixed"] = float(wilcoxon(x, y).pvalue)
    C["gate_over_best_fixed"] = float(np.exp(np.mean(x - y)))
    C["gate_actions"] = G.action.value_counts().to_dict()
    OUT[d] = C
json.dump(OUT, open("moderate/results/static.json", "w"), indent=1, default=float)
print(json.dumps(OUT, default=float))
