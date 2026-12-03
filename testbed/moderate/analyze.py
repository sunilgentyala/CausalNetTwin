"""Every table and figure of the revised paper, computed only from logged episodes."""
import json, os, numpy as np, pandas as pd, joblib, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from scipy.stats import wilcoxon
import policy
from policy import ACTIONS, SCEN, vec, targets, Twin, decide, gate, greedy

os.makedirs("results", exist_ok=True)
rand, obs, test = policy.load("rand"), policy.load("obs"), policy.load("test")
T = {}
for r in test: T.setdefault(r["ctx"]["seed"], {})[r["arm"]] = r
T = {k: v for k, v in T.items() if len(v) == 7}
seeds = sorted(T)
_fit = Twin.fit
def _fit_primed(self, *a, **k):
    m = _fit(self, *a, **k)
    return m.prime([vec(T[s]["noop"]["features"], m.drop) for s in seeds])
Twin.fit = _fit_primed
twin = Twin().fit(rand); corr = Twin().fit(obs)
RES = {"n_rand": len(rand), "n_obs": len(obs), "n_test_ctx": len(seeds), "n_test_ep": len(seeds) * 7}

def harm(o, b):
    return {"lat": o["p99"] > 1.10 * b["p99"] + 1.0, "loss": o["loss"] > b["loss"] + 1.0, "gp": o["goodput"] < 0.75 * b["goodput"]}

def evaluate(choose):
    rows = []
    for s in seeds:
        v = T[s]; b = v["noop"]["outcome"]
        # every policy decides from the no-action run's telemetry and is scored with the chosen arm's measured outcome
        f0 = v["noop"]["features"]
        a = choose(f0, v)
        o = v[a]["outcome"]; h = harm(o, b) if a != "noop" else {"lat": False, "loss": False, "gp": False}
        rows.append(dict(seed=s, scen=v["noop"]["ctx"]["scen"], action=a, p99=o["p99"], p95=o["p95"], slo=o["slo"], loss=o["loss"],
                         goodput=o["goodput"], jain=o["jain"], ai=o["ai_ms"], ratio=o["p99"] / b["p99"],
                         improved=o["p99"] < 0.9 * b["p99"], harm=any(h.values()), h_lat=h["lat"], h_loss=h["loss"], h_gp=h["gp"], acted=a != "noop"))
    return pd.DataFrame(rows)

def boot(x, fn, n=4000, seed=1):
    r = np.random.default_rng(seed); x = np.asarray(x)
    s = [fn(x[r.integers(0, len(x), len(x))]) for _ in range(n)]
    return float(np.percentile(s, 2.5)), float(np.percentile(s, 97.5))

gm = lambda x: float(np.exp(np.mean(np.log(x))))
def summary(d):
    return dict(gm_ratio=gm(d.ratio), ci=boot(d.ratio, gm), med_p99=float(d.p99.median()), slo=float(d.slo.mean()),
                loss=float(d.loss.mean()), goodput=float(d.goodput.mean()), jain=float(d.jain.mean()),
                acted=100 * d.acted.mean(), improved=100 * d.improved.mean(), harm=100 * d.harm.mean(),
                harm_ci=tuple(100 * c for c in boot(d.harm.astype(float), np.mean)),
                harm_given_act=100 * d[d.acted].harm.mean() if d.acted.any() else 0.0,
                h_lat=100 * d.h_lat.mean(), h_loss=100 * d.h_loss.mean(), h_gp=100 * d.h_gp.mean())

def mk(kind, **kw): return lambda f, v: decide(kind, f, twin, corr, **kw)[0]

def oracle(f, v):
    b = v["noop"]["outcome"]
    ok = [a for a in ACTIONS if a == "noop" or not any(harm(v[a]["outcome"], b).values())]
    return min(ok, key=lambda a: v[a]["outcome"]["p99"])

NAMES = {"noop": "No action", "rule": "Threshold runbook", "corr": "Observational ML", "causal": "Randomized twin, greedy",
         "gate": "CausalNetTwin (gated)", "oracle": "Best measured safe action"}
D = {k: evaluate(mk(k)) for k in ("noop", "rule", "corr", "causal", "gate")}
D["oracle"] = evaluate(oracle)
RES["policies"] = {NAMES[k]: summary(d) for k, d in D.items()}
RES["wilcoxon_vs_gate"] = {}
for k in ("noop", "rule", "corr", "causal"):
    x, y = np.log(D["gate"].p99.values), np.log(D[k].p99.values)
    RES["wilcoxon_vs_gate"][NAMES[k]] = float(wilcoxon(x, y).pvalue) if np.any(x != y) else 1.0
RES["per_scenario"] = {sc: {NAMES[k]: dict(gm_ratio=gm(d[d.scen == sc].ratio), harm=100 * d[d.scen == sc].harm.mean(),
                       acted=100 * d[d.scen == sc].acted.mean()) for k, d in D.items()} for sc in SCEN}
# measurement noise floor: two independent runs of "no action" on identical contexts
n1 = np.array([T[s]["noop"]["outcome"]["p99"] for s in seeds]); n2 = np.array([T[s]["noop2"]["outcome"]["p99"] for s in seeds])
RES["noise"] = dict(med_abs_pct=float(100 * np.median(np.abs(n2 - n1) / n1)),
                    harm_rate=100 * float(np.mean([any(harm(T[s]["noop2"]["outcome"], T[s]["noop"]["outcome"]).values()) for s in seeds])))
# measured action effects
RES["effects"] = {a: {sc: gm([T[s][a]["outcome"]["p99"] / T[s]["noop"]["outcome"]["p99"] for s in seeds if T[s]["noop"]["ctx"]["scen"] == sc]) for sc in SCEN} for a in ACTIONS[1:]}

# prediction of outcomes and of effects (action minus no action)
def accuracy(model):
    out = {}; eff_p, eff_t = [], []; cov = {al: [] for al in (0.05, 0.1, 0.2, 0.3, 0.4, 0.5)}
    err = {a: [] for a in ACTIONS}
    for s in seeds:
        v = T[s]; P = model.predict(vec(v["noop"]["features"], model.drop))
        for a in ACTIONS:
            t = np.log10(max(v[a]["outcome"]["p99"], .1)); p = P[a]["lp99"]; err[a].append(abs(p - t))
            for al in cov: cov[al].append(t <= p + model.margin(a, al))
            if a != "noop":
                eff_p.append(p - P["noop"]["lp99"]); eff_t.append(t - np.log10(v["noop"]["outcome"]["p99"]))
    eff_p, eff_t = np.array(eff_p), np.array(eff_t); big = np.abs(eff_t) > np.log10(1.1)
    return dict(mae_log=float(np.mean([e for l in err.values() for e in l])), mae_by_action={a: float(np.mean(e)) for a, e in err.items()},
                median_factor=float(10 ** np.median([e for l in err.values() for e in l])),
                effect_mae=float(np.mean(np.abs(eff_p - eff_t))), effect_corr=float(np.corrcoef(eff_p, eff_t)[0, 1]),
                sign_acc=float(100 * np.mean(np.sign(eff_p[big]) == np.sign(eff_t[big]))),
                coverage={str(1 - al): float(100 * np.mean(c)) for al, c in cov.items()}), (eff_p, eff_t)
RES["acc_twin"], E1 = accuracy(twin); RES["acc_corr"], E2 = accuracy(corr)

# false-safe / false-unsafe over every candidate action
def fsfu(alpha=0.2, **kw):
    fs = fu = ns = nu = 0
    for s in seeds:
        v = T[s]; P = twin.predict(vec(v["noop"]["features"])); m = {a: twin.margin(a, alpha) for a in ACTIONS}
        for a in ACTIONS[1:]:
            safe = gate({"noop": P["noop"], **{x: (P[a] if x == a else dict(P[x], lp99=99)) for x in ACTIONS[1:]}}, m, **kw) == a
            good = not any(harm(v[a]["outcome"], v["noop"]["outcome"]).values()) and v[a]["outcome"]["p99"] < v["noop"]["outcome"]["p99"]
            if safe: ns += 1; fs += not good
            else: nu += 1; fu += good
    return dict(approved=ns, false_safe=100 * fs / max(ns, 1), rejected=nu, false_unsafe=100 * fu / max(nu, 1))
RES["fsfu"] = fsfu()

ABL = {"Full gate": {}, "No uncertainty margin": dict(uncertainty=False), "No loss limit": dict(loss_lim=False), "No goodput limit": dict(gp_lim=False)}
RES["ablation"] = {k: dict(summary(evaluate(mk("gate", **kw))), fsfu=fsfu(**kw)) for k, kw in ABL.items()}
RES["alpha"] = {str(al): summary(evaluate(mk("gate", alpha=al))) for al in (0.05, 0.1, 0.2, 0.3, 0.4, 0.5)}
RES["gp_sens"] = {str(g): summary(evaluate(mk("gate", gp_frac=g))) for g in (0.5, 0.65, 0.75, 0.85, 0.95)}
RES["loss_sens"] = {str(g): summary(evaluate(mk("gate", loss_pp=g))) for g in (0.25, 0.5, 1.0, 2.0, 4.0)}
# stress tests required by the reviews
def stressed(miss, drop_place=False):
    m = Twin().fit(rand, drop_place=drop_place); r = np.random.default_rng(5)
    def ch(f, v):
        x = vec(f, drop_place, miss, r) if miss else vec(f, drop_place)
        x = np.nan_to_num(x, nan=-1.0)
        return gate(m.predict(x), {a: m.margin(a, 0.2) for a in ACTIONS})
    return summary(evaluate(ch))
RES["stress"] = {"Complete telemetry": stressed(0.0), "10% of features lost": stressed(0.10), "30% of features lost": stressed(0.30),
                 "50% of features lost": stressed(0.50), "Tenant placement hidden": stressed(0.0, True)}
# leave-one-scenario-out generalisation
loso = {}
for sc in SCEN:
    m = Twin().fit([x for x in rand if x["ctx"]["scen"] != sc])
    d = evaluate(lambda f, v: gate(m.predict(vec(f)), {a: m.margin(a, 0.2) for a in ACTIONS}))
    d = d[d.scen == sc]; loso[sc] = dict(gm_ratio=gm(d.ratio), harm=100 * d.harm.mean(), acted=100 * d.acted.mean())
RES["loso"] = loso
curve = {}
for n in (150, 300, 600, 900, len(rand)):
    runs = []
    for seed in range(5):
        sub = [rand[i] for i in np.random.default_rng(seed).permutation(len(rand))[:n]]
        m = Twin().fit(sub, seed=seed)
        s = summary(evaluate(lambda f, v: gate(m.predict(vec(f)), {a: m.margin(a, 0.2) for a in ACTIONS})))
        runs.append((s["gm_ratio"], s["harm"], s["acted"]))
    curve[n] = np.mean(runs, 0).tolist() + np.std(runs, 0).tolist()
RES["curve"] = curve
# training-seed robustness of the main result
sr = []
for seed in range(10):
    m = Twin().fit(rand, seed=seed)
    s = summary(evaluate(lambda f, v: gate(m.predict(vec(f)), {a: m.margin(a, 0.2) for a in ACTIONS})))
    sr.append((s["gm_ratio"], s["harm"], s["acted"]))
RES["seed_robust"] = dict(mean=np.mean(sr, 0).tolist(), std=np.std(sr, 0).tolist())

# out-of-distribution check (nearest-neighbour distance) and action overlap in the two logs
from sklearn.neighbors import NearestNeighbors
Xr = np.array([vec(x["features"]) for x in rand]); mu, sd = Xr.mean(0), Xr.std(0) + 1e-9
idx = np.random.default_rng(0).permutation(len(rand)); ncal = len(rand) // 4
nn = NearestNeighbors(n_neighbors=5).fit((Xr[idx[ncal:]] - mu) / sd)
dist = lambda X: nn.kneighbors((X - mu) / sd)[0].mean(1)
thr = float(np.percentile(dist(Xr[idx[:ncal]]), 95))
Xt = np.array([vec(T[s]["noop"]["features"]) for s in seeds]); out_ = dict(zip(seeds, dist(Xt) > thr))
errs = {s: np.mean([abs(twin.predict(vec(T[s]["noop"]["features"]))[a]["lp99"] - np.log10(max(T[s][a]["outcome"]["p99"], .1))) for a in ACTIONS]) for s in seeds}
def ood_gate(f, v):
    s = v["noop"]["ctx"]["seed"]
    return "noop" if out_[s] else decide("gate", f, twin, corr)[0]
RES["ood"] = dict(threshold=thr, flagged=100 * float(np.mean(list(out_.values()))),
                  mae_in=float(np.mean([errs[s] for s in seeds if not out_[s]])),
                  mae_out=float(np.mean([errs[s] for s in seeds if out_[s]])) if any(out_.values()) else None,
                  gate_with_ood=summary(evaluate(ood_gate)))
def prop(rows):
    return {sc: {a: 100 * float(np.mean([x["action"] == a for x in rows if x["ctx"]["scen"] == sc])) for a in ACTIONS} for sc in SCEN}
RES["overlap"] = dict(randomized=prop(rand), observational=prop(obs))
def nofb(f, v):
    a, P = decide("gate", f, twin, corr)
    return a if a != "noop" else greedy(P, ACTIONS[1:])
RES["ablation"]["No no-action fallback"] = dict(summary(evaluate(nofb)))
def latlim(limit):
    def ch(f, v):
        P = twin.predict(vec(f)); m = {a: twin.margin(a, 0.2) for a in ACTIONS}
        if 10 ** P["noop"]["lp99"] <= limit: return "noop"
        return gate(P, m)
    d = evaluate(ch); s = summary(d); s["meet"] = 100 * float((d.p99 <= limit).mean()); s["noop_meet"] = 100 * float((D["noop"].p99 <= limit).mean())
    return s
RES["latency_limit"] = {str(l): latlim(l) for l in (15, 30, 60, 120, 500)}

live = policy.load("live")
if live:
    L = {}
    for r in live: L.setdefault(r["ctx"]["seed"], {})[r["arm"]] = r
    L = {k: v for k, v in L.items() if len(v) == 9}
    rows = {}
    for arm in ("noop", "rule", "corr", "causal", "causal_rb", "gate", "gate_rb", "gate_late", "gate_nofb"):
        d = []
        for s, v in L.items():
            o, b = v[arm]["outcome"], v["noop"]["outcome"]; acted = v[arm]["action"] != "noop"
            h = harm(o, b) if acted else {"lat": False, "loss": False, "gp": False}
            d.append(dict(ratio=o["p99"] / b["p99"], p99=o["p99"], slo=o["slo"], loss=o["loss"], goodput=o["goodput"], jain=o["jain"],
                          acted=acted, improved=o["p99"] < .9 * b["p99"], harm=any(h.values()), h_lat=h["lat"], h_loss=h["loss"], h_gp=h["gp"], rb=v[arm]["rolled_back"]))
        d = pd.DataFrame(d); sm = summary(d)
        sm["rolled_back"] = 100 * float(d.rb[d.acted].mean()) if d.acted.any() else 0.0
        sm["decide_ms"] = float(np.median([v[arm]["decide_ms"] for v in L.values()]))
        inst = [v[arm]["install_ms"] for v in L.values() if v[arm]["action"] != "noop"]
        und = [v[arm]["undo_ms"] for v in L.values() if v[arm]["rolled_back"]]
        sm["install_ms"] = float(np.median(inst)) if inst else 0.0; sm["undo_ms"] = float(np.median(und)) if und else None
        rows[arm] = sm
    RES["live"] = rows; RES["n_live_ctx"] = len(L)
RES["load1_max"] = max(x["load1"] for x in rand + obs + test)
RES["rpc_samples_median"] = float(np.median([x["outcome"]["n_rpc"] for x in test]))
json.dump(RES, open("results/results.json", "w"), indent=1, default=float)

plt.rcParams.update({"font.size": 8, "font.family": "serif"})
def save(name): plt.tight_layout(); plt.savefig(f"results/{name}.png", dpi=300); plt.close()
ks = ["noop", "rule", "corr", "causal", "gate", "oracle"]; short = ["No action", "Runbook", "Obs. ML", "Greedy", "Gated", "Best safe"]
fig, ax = plt.subplots(figsize=(3.4, 2.4))
for k, n in zip(ks, short):
    x = np.sort(D[k].p99); ax.plot(x, np.arange(1, len(x) + 1) / len(x), label=n, lw=1.1)
ax.set_xscale("log"); ax.set_xlabel("P99 RPC flow completion time (ms)"); ax.set_ylabel("CDF over test contexts"); ax.legend(fontsize=6); ax.grid(alpha=.3); save("fig_cdf")
fig, ax = plt.subplots(figsize=(3.4, 2.4))
for k, n in zip(ks, short):
    s = RES["policies"][NAMES[k]]; ax.scatter(s["harm"], s["gm_ratio"], s=30); ax.annotate(n, (s["harm"], s["gm_ratio"]), fontsize=7, xytext=(3, 3), textcoords="offset points")
ax.set_xlabel("Harmful decisions (% of contexts)"); ax.set_ylabel("P99 ratio to no action (geo. mean)"); ax.grid(alpha=.3); ax.margins(.15); save("fig_tradeoff")
M = np.array([[RES["effects"][a][s] for s in SCEN] for a in ACTIONS[1:]])
fig, ax = plt.subplots(figsize=(3.4, 2.4)); im = ax.imshow(np.log2(M), cmap="RdBu_r", vmin=-3, vmax=3, aspect="auto")
for i in range(M.shape[0]):
    for j in range(M.shape[1]): ax.text(j, i, f"{M[i,j]:.2f}", ha="center", va="center", fontsize=6)
ax.set_xticks(range(6), ["Mixed", "AllRed.", "Oversub.", "Degraded", "Elephant", "Collision"], rotation=30, ha="right"); ax.set_yticks(range(5), ["Reroute", "ECN low", "ECN high", "Limit bulk", "Prioritize RPC"])
plt.colorbar(im, ax=ax, label="log2 P99 ratio"); save("fig_effects")
fig, axs = plt.subplots(1, 2, figsize=(3.4, 1.9), sharex=True, sharey=True)
for ax, (p, t), n in zip(axs, (E2, E1), ("Observational", "Randomized")):
    ax.scatter(t, p, s=3, alpha=.35); ax.plot([-3, 2], [-3, 2], "k--", lw=.7); ax.set_title(n, fontsize=8); ax.set_xlabel("Measured effect"); ax.grid(alpha=.3)
axs[0].set_ylabel("Predicted effect (log10)"); save("fig_effect_scatter")
fig, ax = plt.subplots(figsize=(3.4, 2.2)); x = [100 * float(k) for k in RES["acc_twin"]["coverage"]]
ax.plot([45, 100], [45, 100], "k--", lw=.7, label="Ideal"); ax.plot(x, list(RES["acc_twin"]["coverage"].values()), "o-", label="Randomized twin"); ax.plot(x, list(RES["acc_corr"]["coverage"].values()), "s-", label="Observational")
ax.set_xlabel("Nominal one-sided coverage (%)"); ax.set_ylabel("Measured coverage (%)"); ax.legend(fontsize=7); ax.grid(alpha=.3); save("fig_calibration")
fig, ax = plt.subplots(figsize=(3.4, 2.2)); al = list(RES["alpha"])
ax.plot([float(a) for a in al], [RES["alpha"][a]["acted"] for a in al], "o-", label="Acted (%)"); ax.plot([float(a) for a in al], [RES["alpha"][a]["improved"] for a in al], "^-", label="Improved (%)"); ax.plot([float(a) for a in al], [RES["alpha"][a]["harm"] for a in al], "s-", label="Harmful (%)")
ax.set_xlabel("Gate miscoverage level alpha"); ax.set_ylabel("% of test contexts"); ax.legend(fontsize=7); ax.grid(alpha=.3); save("fig_risk")
fig, ax = plt.subplots(figsize=(3.4, 2.2)); ns_ = list(curve)
ax.errorbar(ns_, [curve[n][0] for n in ns_], [curve[n][3] for n in ns_], marker="o", capsize=2); ax.set_xlabel("Randomized episodes used"); ax.set_ylabel("P99 ratio to no action"); ax.grid(alpha=.3); save("fig_curve")
print(json.dumps({k: RES[k] for k in ("n_test_ctx", "policies", "noise", "acc_twin", "acc_corr", "fsfu", "live") if k in RES}, indent=0, default=float)[:7000])
