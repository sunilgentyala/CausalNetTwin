"""Closed-loop run: each policy decides online on fresh contexts. usage: live.py WORKER NWORKERS COUNT"""
import json, sys, time, random, joblib
import net, policy

KINDS = ["noop", "rule", "corr", "causal", "gate", "gate_rb", "gate_late", "causal_rb", "gate_nofb"]

def main():
    w, n, count = map(int, sys.argv[1:4])
    twin, corr = joblib.load("/w/data/models.joblib")
    srv = net.build()
    path = f"/w/data/live_{w}.jsonl"; out = open(path, "a")
    done = {(j["ctx"]["seed"], j["arm"]) for j in map(json.loads, open(path))}
    for i in range(w, count, n):
        ctx = net.context(40000 + i, net.SCEN[i % len(net.SCEN)])
        ks = list(KINDS); random.Random(i).shuffle(ks)
        for k in ks:
            if (ctx["seed"], k) in done: continue
            info = {}
            def dec(f, k=k):
                t = time.perf_counter()
                base = {"gate_rb": "gate", "gate_late": "gate", "causal_rb": "causal", "gate_nofb": "gate"}.get(k, k)
                a, pred = policy.decide(base, f, twin, corr)
                if k == "gate_nofb" and a == "noop": a = policy.greedy({x: pred[x] for x in net.ACTIONS[1:]}, net.ACTIONS[1:])
                info["decide_ms"] = (time.perf_counter() - t) * 1000
                return a
            try:
                res = net.episode(dict(ctx, delay=1.0) if k == "gate_late" else ctx, dec, verify=policy.make_verify(twin, 0.2) if k.endswith("_rb") else None, tag=f"live{w}")
            except Exception as e:
                print("ERR", ctx["seed"], k, repr(e), flush=True); continue
            res.update(ctx=ctx, arm=k, mode="live", t=time.time(), **info)
            out.write(json.dumps(res) + "\n"); out.flush()
    for s in srv: s.kill()

if __name__ == "__main__":
    main()
