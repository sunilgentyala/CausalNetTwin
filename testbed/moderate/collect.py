"""Run episodes in one worker container. usage: collect.py MODE WORKER NWORKERS COUNT"""
import json, random, sys, os, time
import net

def operator(f, r):
    """Alarm-driven threshold runbook: used for the observational log (with exploration) and as the rule baseline."""
    if r.random() < 0.30: return r.choice(net.ACTIONS)
    if max(f["loss0"], f["loss1"]) > 1.0: return "limit_bulk"
    if f["pre_p99"] is None: return "limit_bulk"
    if f["pre_p99"] <= 50: return "noop"
    if abs(f["mbps0"] - f["mbps1"]) > 0.7 * f["cap"]: return "reroute"
    if max(f["mark0"], f["mark1"]) > 0.30: return "limit_bulk"
    if max(f["mark0"], f["mark1"]) > 0.20: return "ecn_high"
    return "prio_rpc"

def main():
    mode, w, n, count = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
    base = {"rand": 10000, "obs": 20000, "test": 30000, "smoke": 1}[mode]
    srv = net.build()
    out = open(f"/w/data/{mode}_{w}.jsonl", "a")
    done = set()
    for l in open(f"/w/data/{mode}_{w}.jsonl"):
        j = json.loads(l); done.add((j["ctx"]["seed"], j["arm"]))
    for i in range(w, count, n):
        ctx = net.context(base + i, net.SCEN[i % len(net.SCEN)])
        r = random.Random(base + i)
        if mode == "test":
            arms = [(a, a) for a in net.ACTIONS] + [("noop2", "noop")]; r.shuffle(arms)
        elif mode == "smoke":
            arms = [(a, a) for a in net.ACTIONS]
        else:
            arms = [("log", None)]
        for arm, a in arms:
            if (ctx["seed"], arm) in done: continue
            if mode == "rand": dec = lambda f: r.choice(net.ACTIONS)
            elif mode == "obs": dec = lambda f: operator(f, r)
            else: dec = lambda f, a=a: a
            try:
                res = net.episode(ctx, dec, tag=f"{mode}{w}")
            except Exception as e:
                print("ERR", ctx["seed"], arm, repr(e), flush=True); continue
            res.update(ctx=ctx, arm=arm, mode=mode, t=time.time())
            out.write(json.dumps(res) + "\n"); out.flush()
            if mode == "smoke":
                print(ctx["scen"], ctx["cap"], ctx["place"], a, {k: round(v, 3) for k, v in res["outcome"].items()}, round(res["load1"], 1), flush=True)
    for s in srv: s.kill()

if __name__ == "__main__":
    main()
